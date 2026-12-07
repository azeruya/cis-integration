
from collections.abc import Mapping
from uuid import UUID

from app.database.connection import (
    get_db_pool,
)

from app.repositories.outbox_repository import (
    lock_outbox_by_id,
    complete_claimed_outbox,
    reschedule_claimed_outbox,
    UNCERTAIN_DELIVERY_REASONS,
    SAFE_RETRY_REASONS,
)

from app.outbound.retry_policy import (
    RetryPolicy,
    DEFAULT_RETRY_POLICY,
)

from app.outbound.ack_parser import (
    ADTAcknowledgement,
    correlate_ack,
)


# ---------------------------------------------------------
# Delivery service exceptions
# ---------------------------------------------------------

class DeliveryOutcomeError(RuntimeError):
    pass


class DeliveryOwnershipError(DeliveryOutcomeError):
    pass


# ---------------------------------------------------------
# Claimed message validation
# ---------------------------------------------------------

def validate_claim_context(claimed):

    if not isinstance(claimed, Mapping):

        raise ValueError(
            "Claimed message must be a mapping"
        )

    for field in (
        "outbox_id",
        "claim_token",
    ):

        if not isinstance(
            claimed.get(field),
            UUID,
        ):

            raise ValueError(
                f"Invalid claim field: {field}"
            )

    worker_id = claimed.get("claimed_by")

    if (
        not isinstance(worker_id, str)
        or not worker_id.strip()
        or len(worker_id) > 128
        or worker_id != worker_id.strip()
    ):

        raise ValueError(
            "Invalid claim worker ID"
        )

    control_id = claimed.get(
        "message_control_id"
    )

    if (
        not isinstance(control_id, str)
        or not control_id.strip()
    ):

        raise ValueError(
            "Invalid message control ID"
        )

    if claimed.get("message_type") not in (
        "ADT^A01",
        "ADT^A02",
        "ADT^A03",
        "ADT^A08",
    ):

        raise ValueError(
            "Unsupported claimed message type"
        )

    if (
        claimed.get("destination_system")
        != "MINDRAY"
    ):

        raise ValueError(
            "Unsupported delivery destination"
        )

    if claimed.get("status") != "sending":

        raise ValueError(
            "Invalid claimed message status"
        )


# ---------------------------------------------------------
# Verify current database ownership
# ---------------------------------------------------------

async def verify_delivery_ownership(
    connection,
    claimed,
):

    if not connection.is_in_transaction():

        raise RuntimeError(
            "Delivery ownership verification "
            "requires a database transaction"
        )

    validate_claim_context(claimed)

    stored = await lock_outbox_by_id(
        connection,
        claimed["outbox_id"],
    )

    if stored is None:

        raise DeliveryOwnershipError(
            "Claimed outbox record not found"
        )

    if stored["status"] != "sending":

        raise DeliveryOwnershipError(
            "Outbox record is no longer sending"
        )

    for field in (
        "claimed_by",
        "claim_token",
        "message_control_id",
        "message_type",
        "destination_system",
    ):

        if stored[field] != claimed[field]:

            raise DeliveryOwnershipError(
                "Delivery ownership no longer matches"
            )

    if (
        not isinstance(stored["payload"], str)
        or not stored["payload"].strip()
        or stored["payload"] != claimed.get("payload")
    ):

        raise DeliveryOwnershipError(
            "Claimed delivery payload does not match"
        )

    return stored


# ---------------------------------------------------------
# Safe delivery result
# ---------------------------------------------------------

def build_delivery_result(record):

    if record is None:

        raise DeliveryOwnershipError(
            "Delivery completion lost ownership"
        )

    # Return operational metadata only.
    #
    # Do not return the raw HL7 payload,
    # patient snapshot or original ACK text.

    return {
        "outbox_id": record["outbox_id"],
        "destination_system": (
            record["destination_system"]
        ),
        "delivery_sequence": (
            record["delivery_sequence"]
        ),
        "message_type": record["message_type"],
        "message_control_id": (
            record["message_control_id"]
        ),
        "status": record["status"],
        "attempt_count": record["attempt_count"],
        "ack_code": record["ack_code"],
        "ack_message": record["ack_message"],
        "sent_at": record["sent_at"],
        "acknowledged_at": (
            record["acknowledged_at"]
        ),
        "last_error": record["last_error"],
    }


# ---------------------------------------------------------
# Transactional ACK outcome processing
# ---------------------------------------------------------

async def apply_delivery_ack(
    connection,
    claimed,
    ack,
):

    """
    Validate a parsed ACK and complete the
    currently owned delivery attempt.

    The caller owns the database transaction.
    """

    if not connection.is_in_transaction():

        raise RuntimeError(
            "ACK processing requires "
            "a database transaction"
        )

    if not isinstance(
        ack,
        ADTAcknowledgement,
    ):

        raise ValueError(
            "Parsed acknowledgement is required"
        )

    if ack.ack_code not in (
        "AA",
        "AE",
        "AR",
    ):

        raise ValueError(
            "Unsupported acknowledgement code"
        )

    stored = await verify_delivery_ownership(
        connection,
        claimed,
    )

    expected_event_code = (
        stored["message_type"].split("^")[1]
    )

    # Recheck correlation at the persistence boundary.
    #
    # Use the authoritative database values rather
    # than trusting only the caller's claim object.

    correlated_ack = correlate_ack(
        ack,
        expected_control_id=(
            stored["message_control_id"]
        ),
        expected_event_code=expected_event_code,
    )

    updated = await complete_claimed_outbox(
        connection,
        outbox_id=stored["outbox_id"],
        worker_id=stored["claimed_by"],
        claim_token=stored["claim_token"],
        expected_control_id=(
            stored["message_control_id"]
        ),
        ack_code=correlated_ack.ack_code,
    )

    return build_delivery_result(updated)


# ---------------------------------------------------------
# Transactional uncertain outcome processing
# ---------------------------------------------------------

async def apply_uncertain_delivery(
    connection,
    claimed,
    reason,
):

    """
    Complete an owned delivery attempt whose
    actual gateway outcome cannot be established.

    Does not authorize retransmission.
    """

    if not connection.is_in_transaction():

        raise RuntimeError(
            "Uncertain delivery processing "
            "requires a database transaction"
        )

    if (
        not isinstance(reason, str)
        or reason not in UNCERTAIN_DELIVERY_REASONS
    ):

        raise ValueError(
            "Unsupported delivery uncertainty reason"
        )

    stored = await verify_delivery_ownership(
        connection,
        claimed,
    )

    updated = await complete_claimed_outbox(
        connection,
        outbox_id=stored["outbox_id"],
        worker_id=stored["claimed_by"],
        claim_token=stored["claim_token"],
        expected_control_id=(
            stored["message_control_id"]
        ),
        uncertainty_reason=reason,
    )

    return build_delivery_result(updated)


# ---------------------------------------------------------
# Public ACK outcome service
# ---------------------------------------------------------

async def record_delivery_ack(
    claimed,
    ack,
):

    """
    Persist a validated ACK outcome.

    Returns only after successful database commit.
    """

    pool = await get_db_pool()

    async with pool.acquire() as connection:

        async with connection.transaction(
            isolation="read_committed",
        ):

            result = await apply_delivery_ack(
                connection,
                claimed=claimed,
                ack=ack,
            )

    return result


# ---------------------------------------------------------
# Public uncertain delivery service
# ---------------------------------------------------------

async def record_uncertain_delivery(
    claimed,
    reason,
):

    """
    Persist an uncertain delivery outcome.

    Returns only after successful database commit.
    """

    pool = await get_db_pool()

    async with pool.acquire() as connection:

        async with connection.transaction(
            isolation="read_committed",
        ):

            result = await apply_uncertain_delivery(
                connection,
                claimed=claimed,
                reason=reason,
            )

    return result


# ---------------------------------------------------------
# Transactional confirmed pre-transmission failure
# ---------------------------------------------------------

async def apply_safe_delivery_failure(
    connection,
    claimed,
    reason="CONNECTION_FAILED",
    policy=DEFAULT_RETRY_POLICY,
    random_source=None,
):

    """
    Handle a confirmed pre-transmission failure.

    Schedule another attempt if permitted,
    otherwise mark the message as failed.

    The caller owns the database transaction.

    This function must only be called after the
    transport failure has been classified as safe
    to retry.
    """

    if not connection.is_in_transaction():

        raise RuntimeError(
            "Retry processing requires "
            "a database transaction"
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
    # 1. Verify current delivery ownership
    # -----------------------------------------------------

    stored = await verify_delivery_ownership(
        connection,
        claimed,
    )

    # -----------------------------------------------------
    # 2. Schedule retry or mark attempts exhausted
    # -----------------------------------------------------

    updated = await reschedule_claimed_outbox(
        connection,
        outbox_id=stored["outbox_id"],
        worker_id=stored["claimed_by"],
        claim_token=stored["claim_token"],
        expected_control_id=(
            stored["message_control_id"]
        ),
        reason=reason,
        policy=policy,
        random_source=random_source,
    )

    result = build_delivery_result(
        updated
    )

    # Include retry-specific operational metadata.

    result["next_attempt_at"] = (
        updated["next_attempt_at"]
    )

    result["retry_scheduled"] = (
        updated["status"] == "retry"
    )

    result["retry_limit_exhausted"] = (
        updated["status"] == "failed"
    )

    return result


# ---------------------------------------------------------
# Public safe delivery failure service
# ---------------------------------------------------------

async def record_safe_delivery_failure(
    claimed,
    reason="CONNECTION_FAILED",
    policy=DEFAULT_RETRY_POLICY,
    random_source=None,
):

    """
    Persist a confirmed pre-transmission failure.

    Returns only after successful database commit.

    The caller must supply the appropriate runtime
    retry policy when using custom configuration.
    """

    pool = await get_db_pool()

    async with pool.acquire() as connection:

        async with connection.transaction(
            isolation="read_committed",
        ):

            result = await apply_safe_delivery_failure(
                connection,
                claimed=claimed,
                reason=reason,
                policy=policy,
                random_source=random_source,
            )

    return result
