
import pytest

from asyncpg.exceptions import (
    RaiseError,
)

from app.api.schemas.adt import (
    AdmissionEvent,
)

from app.repositories.outbox_repository import (
    find_outbox_by_id,
)

from tests.test_admission_service import (
    db_test,
    event_payload,
    configure_identity,
)

from tests.test_admission_lifecycle import (
    make_transfer,
    make_discharge,
)

from tests.test_adt_service import (
    process_event,
    make_patient_update,
)


# ---------------------------------------------------------
# Shared test helper
# ---------------------------------------------------------

async def create_admission_outbox(
    connection,
    event_payload,
):

    event = AdmissionEvent(
        **event_payload
    )

    result = await process_event(
        connection,
        event,
    )

    record = await find_outbox_by_id(
        connection,
        result["outbox_id"],
    )

    return event, result, record


# ---------------------------------------------------------
# Automatic delivery metadata
# ---------------------------------------------------------

def test_automatic_delivery_metadata(
    event_payload,
):

    async def scenario(connection):

        event, result, record = (
            await create_admission_outbox(
                connection,
                event_payload,
            )
        )

        assert record["patient_id"] == (
            result["patient_id"]
        )

        assert isinstance(
            record["delivery_sequence"],
            int,
        )

        assert (
            record["delivery_sequence"] > 0
        )

        assert record["status"] == "pending"

        assert record["attempt_count"] == 0

        assert record["claimed_by"] is None

        assert record["claimed_at"] is None

        assert record["claim_token"] is None

    db_test(scenario)


# ---------------------------------------------------------
# Patient lifecycle ordering
# ---------------------------------------------------------

def test_patient_lifecycle_delivery_order(
    event_payload,
):

    async def scenario(connection):

        admission, result, first = (
            await create_admission_outbox(
                connection,
                event_payload,
            )
        )

        transfer = make_transfer(
            admission,
            effective_at=(
                "2026-12-04T10:00:00+07:00"
            ),
        )

        update = make_patient_update(
            admission,
            name="Updated Test Patient",
            occurred_at=(
                "2026-12-04T11:00:00+07:00"
            ),
        )

        discharge = make_discharge(
            admission,
            discharged_at=(
                "2026-12-04T15:00:00+07:00"
            ),
        )

        records = [first]

        for event in (
            transfer,
            update,
            discharge,
        ):

            result = await process_event(
                connection,
                event,
            )

            record = await find_outbox_by_id(
                connection,
                result["outbox_id"],
            )

            records.append(record)

        assert [
            record["message_type"]
            for record in records
        ] == [
            "ADT^A01",
            "ADT^A02",
            "ADT^A08",
            "ADT^A03",
        ]

        sequences = [
            record["delivery_sequence"]
            for record in records
        ]

        assert sequences == sorted(
            sequences
        )

        assert len(set(sequences)) == 4

        assert all(
            record["patient_id"]
            == first["patient_id"]
            for record in records
        )

        assert all(
            record["status"] == "pending"
            for record in records
        )

    db_test(scenario)


# ---------------------------------------------------------
# Patient-only update ordering
# ---------------------------------------------------------

def test_patient_update_without_admission(
    event_payload,
):

    async def scenario(connection):

        admission, result, first = (
            await create_admission_outbox(
                connection,
                event_payload,
            )
        )

        update = make_patient_update(
            admission,
            name="Updated Test Patient",
        )

        result = await process_event(
            connection,
            update,
        )

        record = await find_outbox_by_id(
            connection,
            result["outbox_id"],
        )

        assert record["admission_id"] is None

        assert record["patient_id"] == (
            first["patient_id"]
        )

        assert (
            record["delivery_sequence"]
            > first["delivery_sequence"]
        )

        assert record["message_type"] == (
            "ADT^A08"
        )

    db_test(scenario)


# ---------------------------------------------------------
# Idempotency remains intact
# ---------------------------------------------------------

def test_duplicate_event_does_not_add_sequence(
    event_payload,
):

    async def scenario(connection):

        event, result, first = (
            await create_admission_outbox(
                connection,
                event_payload,
            )
        )

        duplicate = await process_event(
            connection,
            event,
        )

        assert duplicate["status"] == (
            "duplicate"
        )

        rows = await connection.fetch(
            """
            SELECT delivery_sequence
            FROM integration_outbox
            WHERE adt_event_id = $1;
            """,
            first["adt_event_id"],
        )

        assert len(rows) == 1

        assert rows[0]["delivery_sequence"] == (
            first["delivery_sequence"]
        )

    db_test(scenario)


# ---------------------------------------------------------
# Delivery sequence immutability
# ---------------------------------------------------------

def test_reject_delivery_sequence_change(
    event_payload,
):

    async def scenario(connection):

        event, result, record = (
            await create_admission_outbox(
                connection,
                event_payload,
            )
        )

        with pytest.raises(
            RaiseError,
            match="immutable",
        ):

            async with connection.transaction():

                await connection.execute(
                    """
                    UPDATE integration_outbox

                    SET delivery_sequence =
                        delivery_sequence + 1000000

                    WHERE outbox_id = $1;
                    """,
                    record["outbox_id"],
                )

        unchanged = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert unchanged["delivery_sequence"] == (
            record["delivery_sequence"]
        )

    db_test(scenario)


def test_reject_patient_identity_change(
    event_payload,
):

    async def scenario(connection):

        event, result, record = (
            await create_admission_outbox(
                connection,
                event_payload,
            )
        )

        with pytest.raises(
            RaiseError,
            match="immutable",
        ):

            async with connection.transaction():

                await connection.execute(
                    """
                    UPDATE integration_outbox
                    SET patient_id = NULL
                    WHERE outbox_id = $1;
                    """,
                    record["outbox_id"],
                )

        unchanged = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert unchanged["patient_id"] == (
            record["patient_id"]
        )

    db_test(scenario)


# ---------------------------------------------------------
# Normal status updates remain possible
# ---------------------------------------------------------

def test_status_update_preserves_metadata(
    event_payload,
):

    async def scenario(connection):

        event, result, record = (
            await create_admission_outbox(
                connection,
                event_payload,
            )
        )

        await connection.execute(
            """
            UPDATE integration_outbox
            SET status = 'needs_reconciliation'
            WHERE outbox_id = $1;
            """,
            record["outbox_id"],
        )

        updated = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert updated["status"] == (
            "needs_reconciliation"
        )

        assert updated["patient_id"] == (
            record["patient_id"]
        )

        assert updated["delivery_sequence"] == (
            record["delivery_sequence"]
        )

    db_test(scenario)
