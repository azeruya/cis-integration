
from app.database.connection import (
    get_db_pool,
)

from app.repositories.outbox_repository import (
    lock_outbox_by_id,
    persist_outbox_payload,
    lock_next_eligible_outbox,
    claim_prepared_outbox,
)

from app.outbound.adt_builder import (
    build_validated_message_from_outbox,
)

from app.outbound.adt_validator import (
    validate_adt_message,
)


class OutboxNotFoundError(Exception):
    pass


class OutboxStateError(Exception):
    pass


# ---------------------------------------------------------
# Transactional payload materialization
# ---------------------------------------------------------

async def materialize_outbox_payload(
    connection,
    outbox_id,
    message_timestamp=None,
    sending_application="CIS",
    processing_id="T",
):

    """
    Generate and persist an HL7 payload exactly once.

    The caller owns the database transaction.

    Existing payloads are validated and reused
    rather than regenerated.
    """

    if not connection.is_in_transaction():

        raise RuntimeError(
            "Outbox materialization requires a transaction"
        )

    # -----------------------------------------------------
    # 1. Lock the outbox record
    # -----------------------------------------------------

    record = await lock_outbox_by_id(
        connection,
        outbox_id,
    )

    if record is None:

        raise OutboxNotFoundError(
            "Outbox record not found"
        )

    if record["destination_system"] != "MINDRAY":

        raise OutboxStateError(
            "Unsupported outbox destination"
        )

    # -----------------------------------------------------
    # 2. Validate the current delivery state
    # -----------------------------------------------------

    if record["status"] not in (
        "pending",
        "retry",
    ):

        raise OutboxStateError(
            "Outbox record is not eligible "
            "for payload materialization"
        )

    # -----------------------------------------------------
    # 3. Reuse an existing persisted payload
    # -----------------------------------------------------

    if record["payload"] is not None:

        validation = validate_adt_message(
            payload=record["payload"],
            snapshot=record["event_snapshot"],
            expected_control_id=(
                record["message_control_id"]
            ),
            expected_sending_application=(
                sending_application
            ),
            expected_processing_id=(
                processing_id
            ),
        )

        if (
            validation["message_type"]
            != record["message_type"]
        ):

            raise OutboxStateError(
                "Stored payload message type mismatch"
            )

        return {
            "status": "existing",
            "outbox_id": record["outbox_id"],
            "message_control_id": (
                record["message_control_id"]
            ),
            "message_type": record["message_type"],
            "payload": record["payload"],
            "validation": validation,
        }

    # -----------------------------------------------------
    # 4. A previously attempted message must
    #    already have a persisted payload
    # -----------------------------------------------------

    if (
        record["status"] != "pending"
        or record["attempt_count"] != 0
    ):

        raise OutboxStateError(
            "Cannot generate a new payload "
            "for a previously attempted message"
        )

    # -----------------------------------------------------
    # 5. Generate and validate the message
    # -----------------------------------------------------

    generated = (
        build_validated_message_from_outbox(
            record,
            message_timestamp=message_timestamp,
            sending_application=sending_application,
            processing_id=processing_id,
        )
    )

    # -----------------------------------------------------
    # 6. Persist the exact HL7 representation
    # -----------------------------------------------------

    updated = await persist_outbox_payload(
        connection,
        outbox_id=outbox_id,
        payload=generated["payload"],
    )

    return {
        "status": "generated",
        "outbox_id": updated["outbox_id"],
        "message_control_id": (
            updated["message_control_id"]
        ),
        "message_type": updated["message_type"],
        "payload": updated["payload"],
        "validation": generated["validation"],
    }


# ---------------------------------------------------------
# Public service entry point
# ---------------------------------------------------------

async def prepare_outbox_message(
    outbox_id,
    message_timestamp=None,
    sending_application="CIS",
    processing_id="T",
):

    """
    Public entry point that owns the database
    connection and transaction.

    Returns only after successful transaction commit.
    """

    pool = await get_db_pool()

    async with pool.acquire() as connection:

        async with connection.transaction(
            isolation="read_committed",
        ):

            result = await materialize_outbox_payload(
                connection,
                outbox_id=outbox_id,
                message_timestamp=message_timestamp,
                sending_application=sending_application,
                processing_id=processing_id,
            )

    return result


# ---------------------------------------------------------
# Transactional payload preparation and claiming
# ---------------------------------------------------------

async def prepare_and_claim_next_outbox(
    connection,
    worker_id,
    message_timestamp=None,
    sending_application="CIS",
    processing_id="T",
):

    """
    Prepare and claim the earliest eligible
    Mindray outbound message atomically.

    The caller owns the database transaction.

    No network transmission occurs here.
    """

    if not connection.is_in_transaction():

        raise RuntimeError(
            "Outbox preparation and claiming "
            "requires a database transaction"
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

    # -----------------------------------------------------
    # 1. Identify and lock the eligible queue head
    # -----------------------------------------------------

    candidate = await lock_next_eligible_outbox(
        connection,
        destination_system="MINDRAY",
    )

    if candidate is None:

        return None

    outbox_id = candidate["outbox_id"]

    # -----------------------------------------------------
    # 2. Generate or reuse the persisted HL7 payload
    # -----------------------------------------------------

    prepared = await materialize_outbox_payload(
        connection,
        outbox_id=outbox_id,
        message_timestamp=message_timestamp,
        sending_application=sending_application,
        processing_id=processing_id,
    )

    # -----------------------------------------------------
    # 3. Acquire exclusive delivery ownership
    # -----------------------------------------------------

    claimed = await claim_prepared_outbox(
        connection,
        outbox_id=outbox_id,
        worker_id=worker_id,
        destination_system="MINDRAY",
    )

    if claimed is None:

        raise OutboxStateError(
            "Prepared queue head could not be claimed"
        )

    # -----------------------------------------------------
    # 4. Verify preparation and claim consistency
    # -----------------------------------------------------

    if claimed["outbox_id"] != prepared["outbox_id"]:

        raise OutboxStateError(
            "Claimed outbox ID mismatch"
        )

    if claimed["payload"] != prepared["payload"]:

        raise OutboxStateError(
            "Claimed payload differs from prepared payload"
        )

    if (
        claimed["message_control_id"]
        != prepared["message_control_id"]
    ):

        raise OutboxStateError(
            "Claimed message control ID mismatch"
        )

    if (
        claimed["message_type"]
        != prepared["message_type"]
    ):

        raise OutboxStateError(
            "Claimed message type mismatch"
        )

    if claimed["status"] != "sending":

        raise OutboxStateError(
            "Claimed message has invalid delivery status"
        )

    if (
        claimed["claim_token"] is None
        or claimed["claimed_by"] != worker_id
    ):

        raise OutboxStateError(
            "Invalid delivery ownership"
        )

    # -----------------------------------------------------
    # 5. Return the prepared delivery record
    # -----------------------------------------------------

    return {
        "outbox_id": claimed["outbox_id"],
        "patient_id": claimed["patient_id"],
        "admission_id": claimed["admission_id"],
        "adt_event_id": claimed["adt_event_id"],
        "destination_system": (
            claimed["destination_system"]
        ),
        "delivery_sequence": (
            claimed["delivery_sequence"]
        ),
        "message_type": claimed["message_type"],
        "message_control_id": (
            claimed["message_control_id"]
        ),
        "payload": claimed["payload"],
        "status": claimed["status"],
        "attempt_count": claimed["attempt_count"],
        "claimed_by": claimed["claimed_by"],
        "claimed_at": claimed["claimed_at"],
        "claim_token": claimed["claim_token"],
        "last_attempt_at": claimed["last_attempt_at"],
        "payload_status": prepared["status"],
        "validation": prepared["validation"],
    }


# ---------------------------------------------------------
# Public outbound claiming service
# ---------------------------------------------------------

async def claim_next_outbox_message(
    worker_id,
    message_timestamp=None,
    sending_application="CIS",
    processing_id="T",
):

    """
    Prepare and claim the next eligible outbound
    ADT message.

    Owns the database connection and transaction.

    Returns only after successful transaction commit.

    Returns None when no eligible message exists.
    """

    pool = await get_db_pool()

    async with pool.acquire() as connection:

        async with connection.transaction(
            isolation="read_committed",
        ):

            result = await prepare_and_claim_next_outbox(
                connection,
                worker_id=worker_id,
                message_timestamp=message_timestamp,
                sending_application=sending_application,
                processing_id=processing_id,
            )

    return result
