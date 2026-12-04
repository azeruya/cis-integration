
from app.database.connection import (
    get_db_pool,
)

from app.repositories.outbox_repository import (
    lock_outbox_by_id,
    persist_outbox_payload,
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
