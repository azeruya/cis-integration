
from datetime import datetime
from uuid import uuid4

import pytest

from app.api.schemas.adt import (
    AdmissionEvent,
)

from app.repositories.outbox_repository import (
    find_outbox_by_id,
    persist_outbox_payload,
)

from app.outbound.outbox_service import (
    materialize_outbox_payload,
    OutboxNotFoundError,
    OutboxStateError,
)

from app.outbound.adt_validator import (
    ADTValidationError,
    get_field,
)

from tests.test_admission_service import (
    configure_identity,
    event_payload,
    db_test,
)

from tests.test_adt_service import (
    process_event,
)


FIRST_TIMESTAMP = datetime.fromisoformat(
    "2026-12-04T16:00:00+07:00"
)

SECOND_TIMESTAMP = datetime.fromisoformat(
    "2026-12-04T17:00:00+07:00"
)


# ---------------------------------------------------------
# Helpers
# ---------------------------------------------------------

async def create_test_outbox(
    connection,
    event_payload,
):

    event = AdmissionEvent.model_validate(
        event_payload
    )

    result = await process_event(
        connection,
        event,
    )

    return await find_outbox_by_id(
        connection,
        result["outbox_id"],
    )


async def materialize(
    connection,
    outbox_id,
    timestamp=FIRST_TIMESTAMP,
    **kwargs,
):

    async with connection.transaction():

        return await materialize_outbox_payload(
            connection,
            outbox_id,
            message_timestamp=timestamp,
            **kwargs,
        )


# ---------------------------------------------------------
# Successful persistence
# ---------------------------------------------------------

def test_materialize_outbox_payload(
    event_payload,
):

    async def scenario(connection):

        before = await create_test_outbox(
            connection,
            event_payload,
        )

        assert before["payload"] is None

        result = await materialize(
            connection,
            before["outbox_id"],
        )

        assert result["status"] == "generated"

        assert result["validation"]["valid"] is True

        after = await find_outbox_by_id(
            connection,
            before["outbox_id"],
        )

        assert after["payload"] == result["payload"]

        assert after["payload"].startswith("MSH|")
        assert after["payload"].endswith("\r")

        assert after["message_control_id"] == (
            before["message_control_id"]
        )

        assert after["event_snapshot"] == (
            before["event_snapshot"]
        )

        assert after["status"] == "pending"
        assert after["attempt_count"] == 0

    db_test(scenario)


# ---------------------------------------------------------
# Idempotent payload generation
# ---------------------------------------------------------

def test_existing_payload_is_reused(
    event_payload,
):

    async def scenario(connection):

        record = await create_test_outbox(
            connection,
            event_payload,
        )

        first = await materialize(
            connection,
            record["outbox_id"],
            FIRST_TIMESTAMP,
        )

        second = await materialize(
            connection,
            record["outbox_id"],
            SECOND_TIMESTAMP,
        )

        assert first["status"] == "generated"
        assert second["status"] == "existing"

        assert first["payload"] == second["payload"]

        msh = second["payload"].split("\r")[0]

        assert get_field(msh, 7) == (
            "20261204160000+0700"
        )

        assert get_field(msh, 10) == (
            record["message_control_id"]
        )

    db_test(scenario)


def test_existing_payload_cannot_be_overwritten(
    event_payload,
):

    async def scenario(connection):

        record = await create_test_outbox(
            connection,
            event_payload,
        )

        original = await materialize(
            connection,
            record["outbox_id"],
        )

        with pytest.raises(
            RuntimeError,
            match="could not be persisted",
        ):

            async with connection.transaction():

                await persist_outbox_payload(
                    connection,
                    record["outbox_id"],
                    "Replacement payload",
                )

        stored = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert stored["payload"] == original["payload"]

    db_test(scenario)


# ---------------------------------------------------------
# Retry handling
# ---------------------------------------------------------

def test_retry_reuses_persisted_payload(
    event_payload,
):

    async def scenario(connection):

        record = await create_test_outbox(
            connection,
            event_payload,
        )

        first = await materialize(
            connection,
            record["outbox_id"],
        )

        await connection.execute(
            """
            UPDATE integration_outbox
            SET status = 'retry',
                attempt_count = 1
            WHERE outbox_id = $1;
            """,
            record["outbox_id"],
        )

        second = await materialize(
            connection,
            record["outbox_id"],
            SECOND_TIMESTAMP,
        )

        assert second["status"] == "existing"
        assert second["payload"] == first["payload"]

        stored = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert stored["status"] == "retry"
        assert stored["attempt_count"] == 1

    db_test(scenario)


def test_retry_without_payload_rejected(
    event_payload,
):

    async def scenario(connection):

        record = await create_test_outbox(
            connection,
            event_payload,
        )

        await connection.execute(
            """
            UPDATE integration_outbox
            SET status = 'retry',
                attempt_count = 1
            WHERE outbox_id = $1;
            """,
            record["outbox_id"],
        )

        with pytest.raises(OutboxStateError):

            await materialize(
                connection,
                record["outbox_id"],
            )

        stored = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert stored["payload"] is None

    db_test(scenario)


# ---------------------------------------------------------
# Invalid state handling
# ---------------------------------------------------------

def test_missing_outbox_rejected():

    async def scenario(connection):

        with pytest.raises(OutboxNotFoundError):

            await materialize(
                connection,
                uuid4(),
            )

    db_test(scenario)


@pytest.mark.parametrize(
    "status",
    [
        "sending",
        "sent",
        "acknowledged",
        "failed",
        "needs_reconciliation",
    ],
)
def test_ineligible_outbox_status(
    event_payload,
    status,
):

    async def scenario(connection):

        record = await create_test_outbox(
            connection,
            event_payload,
        )

        await connection.execute(
            """
            UPDATE integration_outbox
            SET status = $2
            WHERE outbox_id = $1;
            """,
            record["outbox_id"],
            status,
        )

        with pytest.raises(OutboxStateError):

            await materialize(
                connection,
                record["outbox_id"],
            )

        stored = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert stored["payload"] is None
        assert stored["status"] == status

    db_test(scenario)


# ---------------------------------------------------------
# Existing payload integrity
# ---------------------------------------------------------

def test_corrupted_payload_is_not_regenerated(
    event_payload,
):

    async def scenario(connection):

        record = await create_test_outbox(
            connection,
            event_payload,
        )

        await materialize(
            connection,
            record["outbox_id"],
        )

        # Deliberately corrupt the database payload
        # to simulate an inconsistent stored record.

        await connection.execute(
            """
            UPDATE integration_outbox
            SET payload = 'Corrupted HL7 payload'
            WHERE outbox_id = $1;
            """,
            record["outbox_id"],
        )

        with pytest.raises(ADTValidationError):

            await materialize(
                connection,
                record["outbox_id"],
            )

        stored = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert stored["payload"] == (
            "Corrupted HL7 payload"
        )

    db_test(scenario)


def test_processing_id_cannot_silently_change(
    event_payload,
):

    async def scenario(connection):

        record = await create_test_outbox(
            connection,
            event_payload,
        )

        first = await materialize(
            connection,
            record["outbox_id"],
            processing_id="T",
        )

        with pytest.raises(
            ADTValidationError,
            match="Processing ID mismatch",
        ):

            await materialize(
                connection,
                record["outbox_id"],
                processing_id="P",
            )

        stored = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert stored["payload"] == first["payload"]

    db_test(scenario)


# ---------------------------------------------------------
# Transaction rollback
# ---------------------------------------------------------

def test_payload_persistence_rolls_back(
    event_payload,
):

    async def scenario(connection):

        record = await create_test_outbox(
            connection,
            event_payload,
        )

        class SimulatedFailure(Exception):
            pass

        with pytest.raises(SimulatedFailure):

            async with connection.transaction():

                result = (
                    await materialize_outbox_payload(
                        connection,
                        record["outbox_id"],
                        message_timestamp=FIRST_TIMESTAMP,
                    )
                )

                assert result["payload"]

                raise SimulatedFailure(
                    "Simulated transaction failure"
                )

        stored = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert stored["payload"] is None
        assert stored["status"] == "pending"
        assert stored["attempt_count"] == 0

    db_test(scenario)
