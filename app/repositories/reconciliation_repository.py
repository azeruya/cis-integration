import hashlib

from typing import Optional
from uuid import UUID


SUPPORTED_DECISIONS = {
    "confirm_applied",
    "authorize_retry",
}

RECONCILABLE_STATUSES = {
    "needs_reconciliation",
    "failed",
}

SUPPORTED_MESSAGE_TYPES = {
    "ADT^A01",
    "ADT^A02",
    "ADT^A03",
    "ADT^A08",
}


# =========================================================
# Exceptions
# =========================================================

class ReconciliationRepositoryError(RuntimeError):
    pass


class ReconciliationStateError(
    ReconciliationRepositoryError
):
    pass


# =========================================================
# Validation helpers
# =========================================================

def require_transaction(connection):

    if not connection.is_in_transaction():

        raise ReconciliationRepositoryError(
            "Reconciliation requires an active transaction"
        )


def require_text(value, field, max_length):

    if not isinstance(value, str):

        raise ValueError(
            f"{field} must be a string"
        )

    value = value.strip()

    if not value:

        raise ValueError(
            f"{field} must not be empty"
        )

    if len(value) > max_length:

        raise ValueError(
            f"{field} exceeds maximum length"
        )

    if any(ord(char) < 32 for char in value):

        raise ValueError(
            f"{field} contains control characters"
        )

    return value


def calculate_payload_fingerprint(payload):

    if not isinstance(payload, str) or not payload:

        raise ReconciliationStateError(
            "Original HL7 payload is unavailable"
        )

    return hashlib.sha256(
        payload.encode("utf-8")
    ).hexdigest()


# =========================================================
# 1. List unresolved deliveries
# =========================================================

async def list_unresolved_deliveries(
    connection,
    limit: int = 50,
):

    if type(limit) is not int or not 1 <= limit <= 200:

        raise ValueError(
            "limit must be between 1 and 200"
        )

    records = await connection.fetch(
        """
        SELECT
            outbox_id,
            destination_system,
            delivery_sequence,
            message_type,
            message_control_id,
            status,
            attempt_count,
            last_attempt_at,
            last_error,
            ack_code,
            created_at
        FROM integration_outbox
        WHERE destination_system = 'MINDRAY'
          AND status IN (
              'needs_reconciliation',
              'failed'
          )
        ORDER BY delivery_sequence
        LIMIT $1
        """,
        limit,
    )

    return [
        dict(record)
        for record in records
    ]


# =========================================================
# 2. Inspect individual delivery
# =========================================================

async def find_delivery_for_reconciliation(
    connection,
    delivery_sequence: int,
):

    if (
        type(delivery_sequence) is not int
        or delivery_sequence < 1
    ):

        raise ValueError(
            "Invalid delivery sequence"
        )

    record = await connection.fetchrow(
        """
        SELECT
            outbox_id,
            destination_system,
            delivery_sequence,
            message_type,
            message_control_id,
            status,
            attempt_count,
            next_attempt_at,
            last_attempt_at,
            last_error,
            ack_code,
            ack_message,
            sent_at,
            acknowledged_at,
            claimed_by,
            claimed_at,
            claim_token,
            created_at,
            payload IS NOT NULL AS payload_available
        FROM integration_outbox
        WHERE destination_system = 'MINDRAY'
          AND delivery_sequence = $1
        """,
        delivery_sequence,
    )

    return dict(record) if record else None


# =========================================================
# 3. Retrieve reconciliation audit history
# =========================================================

async def find_reconciliation_history(
    connection,
    outbox_id: UUID,
):

    records = await connection.fetch(
        """
        SELECT
            reconciliation_id,
            outbox_id,
            decision,
            previous_status,
            resulting_status,
            operator_identity,
            reason,
            evidence_reference,
            attempt_count,
            message_control_id,
            payload_fingerprint,
            previous_ack_code,
            previous_last_error,
            created_at
        FROM outbox_reconciliation_audit
        WHERE outbox_id = $1
        ORDER BY created_at, reconciliation_id
        """,
        outbox_id,
    )

    return [
        dict(record)
        for record in records
    ]


# =========================================================
# 4. Lock earliest unresolved delivery
# =========================================================

async def lock_reconciliation_queue_head(
    connection,
):

    require_transaction(connection)

    record = await connection.fetchrow(
        """
        SELECT *
        FROM integration_outbox
        WHERE destination_system = 'MINDRAY'
          AND status NOT IN (
              'acknowledged',
              'resolved'
          )
        ORDER BY delivery_sequence
        LIMIT 1
        FOR UPDATE
        """
    )

    return dict(record) if record else None


# =========================================================
# 5. Apply reconciliation decision
# =========================================================

async def apply_reconciliation_decision(
    connection,
    *,
    outbox_id: UUID,
    expected_status: str,
    expected_attempt_count: int,
    expected_control_id: str,
    decision: str,
    operator_identity: str,
    reason: str,
    evidence_reference: str,
    max_attempts: Optional[int] = None,
):

    require_transaction(connection)

    if decision not in SUPPORTED_DECISIONS:

        raise ValueError(
            "Unsupported reconciliation decision"
        )

    if expected_status not in RECONCILABLE_STATUSES:

        raise ValueError(
            "Invalid expected reconciliation status"
        )

    if (
        type(expected_attempt_count) is not int
        or expected_attempt_count < 1
    ):

        raise ValueError(
            "Invalid expected attempt count"
        )

    expected_control_id = require_text(
        expected_control_id,
        "expected_control_id",
        1024,
    )

    operator_identity = require_text(
        operator_identity,
        "operator_identity",
        128,
    )

    reason = require_text(
        reason,
        "reason",
        2000,
    )

    evidence_reference = require_text(
        evidence_reference,
        "evidence_reference",
        2000,
    )

    if decision == "authorize_retry":

        if (
            type(max_attempts) is not int
            or max_attempts < 1
        ):

            raise ValueError(
                "A valid retry limit is required"
            )

    # The nested transaction acts as a savepoint.
    # Audit insertion and state transition must
    # either both succeed or both roll back.

    async with connection.transaction():

        record = await lock_reconciliation_queue_head(
            connection
        )

        if record is None:

            raise ReconciliationStateError(
                "No unresolved delivery exists"
            )

        if record["outbox_id"] != outbox_id:

            raise ReconciliationStateError(
                "Only the current queue head "
                "may be reconciled"
            )

        if record["status"] != expected_status:

            raise ReconciliationStateError(
                "Delivery status has changed"
            )

        if (
            record["attempt_count"]
            != expected_attempt_count
        ):

            raise ReconciliationStateError(
                "Delivery attempt count has changed"
            )

        if (
            record["message_control_id"]
            != expected_control_id
        ):

            raise ReconciliationStateError(
                "Message control ID mismatch"
            )

        if (
            record["message_type"]
            not in SUPPORTED_MESSAGE_TYPES
        ):

            raise ReconciliationStateError(
                "Unsupported ADT message type"
            )

        if any(
            record[field] is not None
            for field in (
                "claimed_by",
                "claimed_at",
                "claim_token",
            )
        ):

            raise ReconciliationStateError(
                "Delivery has an active claim"
            )

        if (
            record["ack_code"] == "AA"
            or record["acknowledged_at"] is not None
        ):

            raise ReconciliationStateError(
                "Delivery already contains "
                "acknowledgement evidence"
            )

        fingerprint = calculate_payload_fingerprint(
            record["payload"]
        )

        # -------------------------------------------------
        # Determine the authorized transition
        # -------------------------------------------------

        if decision == "confirm_applied":

            resulting_status = "resolved"

        else:

            # Initial retry support is intentionally
            # restricted to deliveries without recorded
            # ACK or receipt evidence.

            if (
                record["ack_code"] is not None
                or record["sent_at"] is not None
            ):

                raise ReconciliationStateError(
                    "Delivery contains gateway receipt "
                    "evidence; retry requires further review"
                )

            if (
                record["attempt_count"]
                >= max_attempts
            ):

                raise ReconciliationStateError(
                    "Configured retry limit exhausted"
                )

            resulting_status = "retry"

        # -------------------------------------------------
        # Insert immutable audit record
        # -------------------------------------------------

        audit_record = await connection.fetchrow(
            """
            INSERT INTO outbox_reconciliation_audit (
                outbox_id,
                decision,
                previous_status,
                resulting_status,
                operator_identity,
                reason,
                evidence_reference,
                attempt_count,
                message_control_id,
                payload_fingerprint,
                previous_ack_code,
                previous_last_error
            )
            VALUES (
                $1, $2, $3, $4,
                $5, $6, $7, $8,
                $9, $10, $11, $12
            )
            RETURNING reconciliation_id, created_at
            """,
            record["outbox_id"],
            decision,
            record["status"],
            resulting_status,
            operator_identity,
            reason,
            evidence_reference,
            record["attempt_count"],
            record["message_control_id"],
            fingerprint,
            record["ack_code"],
            record["last_error"],
        )

        # -------------------------------------------------
        # Apply authorized state transition
        # -------------------------------------------------

        updated = await connection.fetchrow(
            """
            UPDATE integration_outbox
            SET
                status = $2,
                next_attempt_at = CASE
                    WHEN $2 = 'retry'
                    THEN statement_timestamp()
                    ELSE next_attempt_at
                END
            WHERE outbox_id = $1
              AND status = $3
              AND attempt_count = $4
              AND message_control_id = $5
              AND claimed_by IS NULL
              AND claimed_at IS NULL
              AND claim_token IS NULL
            RETURNING
                outbox_id,
                delivery_sequence,
                destination_system,
                message_type,
                message_control_id,
                status,
                attempt_count,
                next_attempt_at,
                ack_code,
                sent_at,
                acknowledged_at
            """,
            record["outbox_id"],
            resulting_status,
            expected_status,
            expected_attempt_count,
            expected_control_id,
        )

        if updated is None:

            raise ReconciliationStateError(
                "Delivery changed during reconciliation"
            )

        result = dict(updated)

        result.update({
            "decision": decision,
            "reconciliation_id": (
                audit_record["reconciliation_id"]
            ),
            "reconciled_at": audit_record["created_at"],
            "payload_fingerprint": fingerprint,
        })

        return result