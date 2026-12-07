
import json

from uuid import uuid4


async def create_outbox_message(
    connection,
    adt_event_id,
    destination_system,
    message_type,
    event_snapshot,
    admission_id=None,
):
    """
    Create a pending outbound message.

    The caller owns the database transaction.

    The HL7 payload will be generated later from
    the stored event snapshot.
    """

    if not connection.is_in_transaction():
        raise RuntimeError(
            "Outbox creation requires a database transaction"
        )

    message_control_id = uuid4().hex

    snapshot_json = json.dumps(
        event_snapshot,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )

    row = await connection.fetchrow(
        """
        INSERT INTO integration_outbox (
            adt_event_id,
            admission_id,
            destination_system,
            message_type,
            message_control_id,
            event_snapshot,
            status
        )
        VALUES (
            $1, $2, $3, $4, $5, $6::jsonb, 'pending'
        )
        RETURNING *;
        """,
        adt_event_id,
        admission_id,
        destination_system,
        message_type,
        message_control_id,
        snapshot_json,
    )

    return dict(row)


async def find_outbox_by_event(
    connection,
    adt_event_id,
):
    """
    Retrieve outbound records associated with
    a particular ADT event.
    """

    rows = await connection.fetch(
        """
        SELECT *
        FROM integration_outbox
        WHERE adt_event_id = $1
        ORDER BY created_at, outbox_id;
        """,
        adt_event_id,
    )

    return [dict(row) for row in rows]


async def find_outbox_by_id(
    connection,
    outbox_id,
):
    """
    Retrieve an individual outbound message.
    """

    row = await connection.fetchrow(
        """
        SELECT *
        FROM integration_outbox
        WHERE outbox_id = $1;
        """,
        outbox_id,
    )

    return dict(row) if row is not None else None


async def lock_outbox_by_id(
    connection,
    outbox_id,
):
    """
    Retrieve and lock an outbox record.

    The row remains locked until the caller's
    database transaction ends.
    """

    if not connection.is_in_transaction():

        raise RuntimeError(
            "Outbox row locking requires a transaction"
        )

    row = await connection.fetchrow(
        """
        SELECT *
        FROM integration_outbox
        WHERE outbox_id = $1
        FOR UPDATE;
        """,
        outbox_id,
    )

    return dict(row) if row is not None else None


async def persist_outbox_payload(
    connection,
    outbox_id,
    payload,
):
    """
    Persist the generated HL7 payload exactly once.

    Does not change delivery status or attempt count.
    """

    if not connection.is_in_transaction():

        raise RuntimeError(
            "Payload persistence requires a transaction"
        )

    if not isinstance(payload, str) or not payload:

        raise ValueError(
            "HL7 payload is required"
        )

    row = await connection.fetchrow(
        """
        UPDATE integration_outbox
        SET payload = $2
        WHERE outbox_id = $1
          AND payload IS NULL
          AND status = 'pending'
          AND attempt_count = 0
        RETURNING *;
        """,
        outbox_id,
        payload,
    )

    if row is None:

        raise RuntimeError(
            "Outbox payload could not be persisted"
        )

    return dict(row)


# ---------------------------------------------------------
# Queue head selection
# ---------------------------------------------------------

async def find_outbox_queue_head(
    connection,
    destination_system="MINDRAY",
):

    """
    Retrieve the earliest unresolved outbound record.

    This function is read-only.

    It does not claim or lock the returned record.
    """

    row = await connection.fetchrow(
        """
        SELECT *
        FROM integration_outbox

        WHERE destination_system = $1
            AND status NOT IN (
                'acknowledged',
                'resolved'
            )

        ORDER BY delivery_sequence ASC

        LIMIT 1;
        """,
        destination_system,
    )

    return (
        dict(row)
        if row is not None
        else None
    )


# ---------------------------------------------------------
# Eligible message selection
# ---------------------------------------------------------

async def find_next_eligible_outbox(
    connection,
    destination_system="MINDRAY",
):

    """
    Retrieve the earliest unresolved record only
    if it is currently eligible for delivery.

    Later messages cannot bypass a blocked
    or unresolved predecessor.

    This function does not claim the record.
    """

    row = await connection.fetchrow(
        """
        WITH queue_head AS (

            SELECT *

            FROM integration_outbox

            WHERE destination_system = $1
                AND status NOT IN (
                    'acknowledged',
                    'resolved'
                )

            ORDER BY delivery_sequence ASC

            LIMIT 1

        )

        SELECT *

        FROM queue_head

        WHERE status IN (
            'pending',
            'retry'
        )

          AND next_attempt_at <=
              statement_timestamp()

          AND claimed_by IS NULL

          AND claimed_at IS NULL

          AND claim_token IS NULL

          AND patient_id IS NOT NULL

          AND adt_event_id IS NOT NULL

          AND event_snapshot IS NOT NULL

          AND message_control_id IS NOT NULL

          AND message_type IN (
              'ADT^A01',
              'ADT^A02',
              'ADT^A03',
              'ADT^A08'
          );
        """,
        destination_system,
    )

    return (
        dict(row)
        if row is not None
        else None
    )


# ---------------------------------------------------------
# Lock the eligible queue head
# ---------------------------------------------------------

async def lock_next_eligible_outbox(
    connection,
    destination_system="MINDRAY",
):

    """
    Lock the earliest unresolved outbox record,
    provided it is currently eligible.

    Never bypass a locked or blocked queue head.

    The caller owns the database transaction.
    """

    if not connection.is_in_transaction():

        raise RuntimeError(
            "Outbox selection locking requires "
            "a database transaction"
        )

    row = await connection.fetchrow(
        """
        WITH queue_head AS MATERIALIZED (

            SELECT outbox_id

            FROM integration_outbox

            WHERE destination_system = $1

              AND status NOT IN (
                  'acknowledged',
                  'resolved'
              )

            ORDER BY delivery_sequence ASC

            LIMIT 1

        )

        SELECT io.*

        FROM integration_outbox io

        JOIN queue_head qh

            ON io.outbox_id = qh.outbox_id

        WHERE io.destination_system = $1

          AND io.status IN (
              'pending',
              'retry'
          )

          AND io.next_attempt_at <=
              statement_timestamp()

          AND io.claimed_by IS NULL

          AND io.claimed_at IS NULL

          AND io.claim_token IS NULL

          AND io.patient_id IS NOT NULL

          AND io.adt_event_id IS NOT NULL

          AND io.event_snapshot IS NOT NULL

          AND io.message_control_id IS NOT NULL

          AND io.message_type IN (
              'ADT^A01',
              'ADT^A02',
              'ADT^A03',
              'ADT^A08'
          )

        FOR UPDATE OF io SKIP LOCKED;
        """,
        destination_system,
    )

    return (
        dict(row)
        if row is not None
        else None
    )


# ---------------------------------------------------------
# Claim a prepared outbound message
# ---------------------------------------------------------

async def claim_prepared_outbox(
    connection,
    outbox_id,
    worker_id,
    destination_system="MINDRAY",
):

    """
    Claim the earliest eligible outbound message.

    The HL7 payload must already have been
    generated, validated and persisted.

    The caller owns the transaction.

    No network transmission occurs here.
    """

    if not connection.is_in_transaction():

        raise RuntimeError(
            "Outbox claiming requires "
            "a database transaction"
        )

    if (
        not isinstance(worker_id, str)
        or not worker_id.strip()
    ):

        raise ValueError(
            "Worker ID is required"
        )

    worker_id = worker_id.strip()

    if len(worker_id) > 128:

        raise ValueError(
            "Worker ID exceeds maximum length"
        )

    # Recheck and lock the actual queue head.
    #
    # This prevents callers from claiming arbitrary
    # pending records out of sequence.

    candidate = await lock_next_eligible_outbox(
        connection,
        destination_system=destination_system,
    )

    if candidate is None:

        return None

    if candidate["outbox_id"] != outbox_id:

        return None

    # Payload preparation must occur before claiming.

    if (
        not isinstance(candidate["payload"], str)
        or not candidate["payload"].strip()
    ):

        raise RuntimeError(
            "Outbox payload must be prepared "
            "before claiming"
        )

    claim_token = uuid4()

    row = await connection.fetchrow(
        """
        UPDATE integration_outbox

        SET
            status = 'sending',

            claimed_by = $2,

            claimed_at =
                statement_timestamp(),

            claim_token = $3,

            attempt_count =
                attempt_count + 1,

            last_attempt_at =
                statement_timestamp()

        WHERE outbox_id = $1

          AND destination_system = $4

          AND status IN (
              'pending',
              'retry'
          )

          AND next_attempt_at <=
              statement_timestamp()

          AND claimed_by IS NULL

          AND claimed_at IS NULL

          AND claim_token IS NULL

          AND payload IS NOT NULL

          AND length(payload) > 0

        RETURNING *;
        """,
        outbox_id,
        worker_id,
        claim_token,
        destination_system,
    )

    if row is None:

        raise RuntimeError(
            "Outbox state changed during claim"
        )

    return dict(row)


# ---------------------------------------------------------
# Delivery outcome mappings
# ---------------------------------------------------------

ACK_DELIVERY_OUTCOMES = {
    "AA": "acknowledged",
    "AE": "needs_reconciliation",
    "AR": "failed",
}


ACK_DELIVERY_MESSAGES = {
    "AA": "Application acknowledgement accepted",
    "AE": "Application error returned by gateway",
    "AR": "Application rejection returned by gateway",
}


UNCERTAIN_DELIVERY_REASONS = {
    "ACK_TIMEOUT": (
        "Acknowledgement timeout"
    ),
    "ACK_PROTOCOL_ERROR": (
        "Invalid or uncorrelated acknowledgement"
    ),
    "CONNECTION_LOST": (
        "Connection lost during delivery"
    ),
    "DELIVERY_CANCELLED": (
        "Delivery interrupted after claiming"
    ),
    "UNKNOWN_DELIVERY_OUTCOME": (
        "Delivery outcome could not be established"
    ),
    "INTERRUPTED_DELIVERY": (
        "Delivery interrupted; gateway outcome requires reconciliation"
    ),
}


# ---------------------------------------------------------
# Complete an owned delivery attempt
# ---------------------------------------------------------

async def complete_claimed_outbox(
    connection,
    outbox_id,
    worker_id,
    claim_token,
    expected_control_id,
    ack_code=None,
    uncertainty_reason=None,
):

    """
    Complete a currently owned outbound delivery attempt.

    Supported outcomes:

        AA -> acknowledged
        AE -> needs_reconciliation
        AR -> failed

        Uncertain transmission ->
            needs_reconciliation

    Returns the updated record, or None when
    the delivery ownership no longer matches.

    The caller owns the database transaction.

    Automatic retry is not implemented here.
    """

    if not connection.is_in_transaction():

        raise RuntimeError(
            "Delivery completion requires "
            "a database transaction"
        )

    if (
        not isinstance(worker_id, str)
        or not worker_id.strip()
    ):

        raise ValueError(
            "Worker ID is required"
        )

    worker_id = worker_id.strip()

    if len(worker_id) > 128:

        raise ValueError(
            "Worker ID exceeds maximum length"
        )

    if claim_token is None:

        raise ValueError(
            "Claim token is required"
        )

    if (
        not isinstance(expected_control_id, str)
        or not expected_control_id.strip()
    ):

        raise ValueError(
            "Message control ID is required"
        )

    # -----------------------------------------------------
    # 1. Validate the delivery outcome
    # -----------------------------------------------------

    if (
        ack_code is not None
        and uncertainty_reason is not None
    ):

        raise ValueError(
            "ACK and uncertainty reason "
            "cannot both be provided"
        )

    if (
        ack_code is None
        and uncertainty_reason is None
    ):

        raise ValueError(
            "Delivery outcome is required"
        )

    # -----------------------------------------------------
    # 2. Resolve the next delivery status
    # -----------------------------------------------------

    if ack_code is not None:

        if ack_code not in ACK_DELIVERY_OUTCOMES:

            raise ValueError(
                "Unsupported ACK code"
            )

        next_status = (
            ACK_DELIVERY_OUTCOMES[ack_code]
        )

        ack_message = (
            ACK_DELIVERY_MESSAGES[ack_code]
        )

        last_error = (
            None
            if ack_code == "AA"
            else ack_message
        )

    else:

        if (
            uncertainty_reason
            not in UNCERTAIN_DELIVERY_REASONS
        ):

            raise ValueError(
                "Unsupported delivery uncertainty reason"
            )

        next_status = "needs_reconciliation"

        ack_message = None

        last_error = (
            UNCERTAIN_DELIVERY_REASONS[
                uncertainty_reason
            ]
        )

    # -----------------------------------------------------
    # 3. Complete only the matching delivery claim
    # -----------------------------------------------------

    row = await connection.fetchrow(
        """
        UPDATE integration_outbox

        SET

            status = $5,

            ack_code = $6::text,

            ack_message = $7,

            last_error = $8,

            acknowledged_at = CASE

                WHEN $6::text = 'AA'

                THEN statement_timestamp()

                ELSE NULL

            END,

            sent_at = CASE

                WHEN $6::text IS NOT NULL

                THEN COALESCE(
                    sent_at,
                    statement_timestamp()
                )

                ELSE sent_at

            END,

            claimed_by = NULL,

            claimed_at = NULL,

            claim_token = NULL

        WHERE outbox_id = $1

          AND destination_system = 'MINDRAY'

          AND status = 'sending'

          AND claimed_by = $2

          AND claim_token = $3

          AND message_control_id = $4

          AND payload IS NOT NULL

        RETURNING *;
        """,
        outbox_id,
        worker_id,
        claim_token,
        expected_control_id,
        next_status,
        ack_code,
        ack_message,
        last_error,
    )

    return (
        dict(row)
        if row is not None
        else None
    )

# ---------------------------------------------------------
# Confirmed pre-transmission failure reasons
# ---------------------------------------------------------

SAFE_RETRY_REASONS = {
    "CONNECTION_FAILED": (
        "Gateway connection failed before transmission"
    ),
    "ATTEMPT_LIMIT_CHANGED": (
        "Transmission prevented by configured attempt limit"
    ),
}


# ---------------------------------------------------------
# Schedule retry or exhaust delivery attempts
# ---------------------------------------------------------

async def reschedule_claimed_outbox(
    connection,
    outbox_id,
    worker_id,
    claim_token,
    expected_control_id,
    reason,
    policy,
    random_source=None,
):

    """
    Release an owned delivery claim following a
    confirmed pre-transmission connection failure.

    Schedule another attempt if permitted by policy,
    otherwise mark the record as failed.

    The caller owns the database transaction.

    Returns None when delivery ownership no longer
    matches the current database record.
    """

    from app.outbound.retry_policy import (
        RetryPolicy,
        can_retry,
        calculate_retry_delay,
    )

    if not connection.is_in_transaction():

        raise RuntimeError(
            "Retry transition requires "
            "a database transaction"
        )

    if (
        not isinstance(worker_id, str)
        or not worker_id.strip()
        or len(worker_id.strip()) > 128
    ):

        raise ValueError(
            "Invalid worker ID"
        )

    worker_id = worker_id.strip()

    if claim_token is None:

        raise ValueError(
            "Claim token is required"
        )

    if (
        not isinstance(expected_control_id, str)
        or not expected_control_id.strip()
    ):

        raise ValueError(
            "Message control ID is required"
        )

    if (
        not isinstance(reason, str)
        or reason not in SAFE_RETRY_REASONS
    ):

        raise ValueError(
            "Unsupported safe retry reason"
        )

    if not isinstance(policy, RetryPolicy):

        raise ValueError(
            "Valid retry policy is required"
        )

    # -----------------------------------------------------
    # 1. Retrieve and lock the current outbox record
    # -----------------------------------------------------

    stored = await lock_outbox_by_id(
        connection,
        outbox_id,
    )

    if stored is None:

        return None

    if (
        stored["destination_system"] != "MINDRAY"
        or stored["status"] != "sending"
        or stored["claimed_by"] != worker_id
        or stored["claim_token"] != claim_token
        or stored["message_control_id"]
            != expected_control_id
    ):

        return None

    if (
        not isinstance(stored["payload"], str)
        or not stored["payload"].strip()
    ):

        raise RuntimeError(
            "Claimed message has no persisted payload"
        )

    # A message with existing receipt evidence
    # must not enter the automatic retry path.

    if any(
        stored[field] is not None
        for field in (
            "ack_code",
            "acknowledged_at",
            "sent_at",
        )
    ):

        raise RuntimeError(
            "Existing delivery evidence prevents "
            "automatic retry"
        )

    # -----------------------------------------------------
    # 2. Evaluate the current attempt count
    # -----------------------------------------------------

    attempt_count = stored["attempt_count"]

    retry_allowed = can_retry(
        attempt_count,
        policy=policy,
    )

    if (
        reason == "ATTEMPT_LIMIT_CHANGED"
        and attempt_count <= policy.max_attempts
    ):

        raise ValueError(
            "Configured attempt limit has not been exceeded"
        )

    if retry_allowed:

        next_status = "retry"

        delay_seconds = calculate_retry_delay(
            attempt_count,
            policy=policy,
            random_source=random_source,
        )

        last_error = SAFE_RETRY_REASONS[
            reason
        ]

    else:

        next_status = "failed"

        delay_seconds = None

        last_error = (
            SAFE_RETRY_REASONS[reason]
            + "; maximum delivery attempts reached"
        )

    # -----------------------------------------------------
    # 3. Apply the ownership-protected transition
    # -----------------------------------------------------

    row = await connection.fetchrow(
        """
        UPDATE integration_outbox

        SET

            status = $5,

            next_attempt_at = CASE

                WHEN $5::text = 'retry'

                THEN statement_timestamp()
                     + (
                         $6::double precision
                         * INTERVAL '1 second'
                     )

                ELSE next_attempt_at

            END,

            last_error = $7,

            claimed_by = NULL,

            claimed_at = NULL,

            claim_token = NULL

        WHERE outbox_id = $1

          AND destination_system = 'MINDRAY'

          AND status = 'sending'

          AND claimed_by = $2

          AND claim_token = $3

          AND message_control_id = $4

          AND attempt_count = $8

          AND payload IS NOT NULL

          AND ack_code IS NULL

          AND acknowledged_at IS NULL

          AND sent_at IS NULL

        RETURNING *;
        """,
        outbox_id,
        worker_id,
        claim_token,
        expected_control_id,
        next_status,
        delay_seconds,
        last_error,
        attempt_count,
    )

    return (
        dict(row)
        if row is not None
        else None
    )


# ---------------------------------------------------------
# Detect potentially interrupted delivery claims
# ---------------------------------------------------------

async def find_stale_delivery_claims(
    connection,
    stale_after_seconds=120.0,
):

    """
    Return operational metadata for potentially
    interrupted Mindray delivery claims.

    This function is read-only.

    A stale claim is not necessarily abandoned.
    """

    import math

    if (
        isinstance(stale_after_seconds, bool)
        or not isinstance(
            stale_after_seconds,
            (int, float),
        )
        or not math.isfinite(stale_after_seconds)
        or not 30 <= stale_after_seconds <= 86400
    ):

        raise ValueError(
            "Invalid stale claim timeout"
        )

    rows = await connection.fetch(
        """
        SELECT

            outbox_id,

            destination_system,

            delivery_sequence,

            message_type,

            message_control_id,

            status,

            attempt_count,

            claimed_by,

            claimed_at,

            claim_token,

            last_attempt_at,

            EXTRACT(
                EPOCH FROM (
                    statement_timestamp()
                    - claimed_at
                )
            )::double precision AS claim_age_seconds

        FROM integration_outbox

        WHERE destination_system = 'MINDRAY'

          AND status = 'sending'

          AND claimed_by IS NOT NULL

          AND claimed_at IS NOT NULL

          AND claim_token IS NOT NULL

          AND claimed_at <= (
              statement_timestamp()
              - (
                  $1::double precision
                  * INTERVAL '1 second'
              )
          )

        ORDER BY delivery_sequence ASC;
        """,
        stale_after_seconds,
    )

    return [
        dict(row)
        for row in rows
    ]


# ---------------------------------------------------------
# Recover a confirmed interrupted delivery
# ---------------------------------------------------------

async def recover_stale_outbox_claim(
    connection,
    outbox_id,
    worker_id,
    claim_token,
    expected_control_id,
    stale_after_seconds=120.0,
):

    """
    Move a confirmed abandoned delivery claim
    to needs_reconciliation.

    The caller must establish that the owning
    worker is no longer transmitting this message.

    Never schedules automatic retransmission.

    Returns None if the claim is no longer eligible
    for recovery or ownership does not match.

    The caller owns the database transaction.
    """

    import math
    from uuid import UUID

    if not connection.is_in_transaction():

        raise RuntimeError(
            "Interrupted delivery recovery requires "
            "a database transaction"
        )

    if not isinstance(outbox_id, UUID):

        raise ValueError(
            "Valid outbox ID is required"
        )

    if not isinstance(claim_token, UUID):

        raise ValueError(
            "Valid claim token is required"
        )

    if (
        not isinstance(worker_id, str)
        or not worker_id.strip()
        or len(worker_id) > 128
    ):

        raise ValueError(
            "Invalid worker ID"
        )

    if (
        not isinstance(expected_control_id, str)
        or not expected_control_id.strip()
    ):

        raise ValueError(
            "Message control ID is required"
        )

    if (
        isinstance(stale_after_seconds, bool)
        or not isinstance(
            stale_after_seconds,
            (int, float),
        )
        or not math.isfinite(stale_after_seconds)
        or not 30 <= stale_after_seconds <= 86400
    ):

        raise ValueError(
            "Invalid stale claim timeout"
        )

    reason = UNCERTAIN_DELIVERY_REASONS[
        "INTERRUPTED_DELIVERY"
    ]

    row = await connection.fetchrow(
        """
        UPDATE integration_outbox

        SET

            status = 'needs_reconciliation',

            last_error = $6,

            claimed_by = NULL,

            claimed_at = NULL,

            claim_token = NULL

        WHERE outbox_id = $1

          AND destination_system = 'MINDRAY'

          AND status = 'sending'

          AND claimed_by = $2

          AND claim_token = $3

          AND message_control_id = $4

          AND claimed_at IS NOT NULL

          AND claimed_at <= (
              statement_timestamp()
              - (
                  $5::double precision
                  * INTERVAL '1 second'
              )
          )

        RETURNING *;
        """,
        outbox_id,
        worker_id,
        claim_token,
        expected_control_id,
        stale_after_seconds,
        reason,
    )

    return (
        dict(row)
        if row is not None
        else None
    )
