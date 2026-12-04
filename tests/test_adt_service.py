
from copy import deepcopy
from uuid import uuid4

import pytest

from app.api.schemas.adt import (
    AdmissionEvent,
    PatientUpdateEvent,
)

from app.services.adt_service import (
    process_adt_event,
    ADTEventConflictError,
    ADTEventStateError,
)

from app.services.patient_service import (
    PatientNotFoundError,
)

from app.services.admission_service import (
    AdmissionConflictError,
    LocationConflictError,
    EventTimeConflictError,
)

from app.repositories.adt_event_repository import (
    register_adt_event,
)

from app.repositories.outbox_repository import (
    find_outbox_by_event,
)

from tests.test_admission_service import (
    configure_identity,
    event_payload,
    db_test,
)

from tests.test_admission_lifecycle import (
    make_transfer,
    make_discharge,
)

from tests.test_outbox_service import (
    read_snapshot,
)


# ---------------------------------------------------------
# Helpers
# ---------------------------------------------------------

def make_patient_update(
    admission_event,
    name,
    occurred_at="2026-12-04T11:00:00+07:00",
):

    return PatientUpdateEvent.model_validate({
        "event_id": f"TEST-EVT-{uuid4().hex}",
        "event_type": "PATIENT_UPDATE",
        "occurred_at": occurred_at,
        "source_system": admission_event.source_system,
        "facility_code": admission_event.facility_code,
        "data": {
            "patient": {
                "mrn": admission_event.data.patient.mrn,
                "name": name,
            },
        },
    })


async def process_event(connection, event):
    """
    Use a nested transaction to simulate the production
    transaction boundary while allowing the outer test
    transaction to roll back all test records.
    """

    async with connection.transaction():

        return await process_adt_event(
            connection,
            event,
        )


async def get_event_count(connection, event):

    return await connection.fetchval(
        """
        SELECT COUNT(*)
        FROM adt_events
        WHERE source_system = $1
          AND facility_code = $2
          AND event_id = $3;
        """,
        event.source_system,
        event.facility_code,
        event.event_id,
    )


# ---------------------------------------------------------
# Successful admission
# ---------------------------------------------------------

def test_process_admission(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        result = await process_event(
            connection,
            event,
        )

        assert result["status"] == "accepted"
        assert result["persisted"] is True
        assert result["patient_id"] is not None
        assert result["admission_id"] is not None
        assert result["outbox_id"] is not None
        assert result["delivery_status"] == "pending"

        record = await connection.fetchrow(
            """
            SELECT *
            FROM adt_events
            WHERE adt_event_id = $1;
            """,
            result["adt_event_id"],
        )

        assert record["processing_status"] == "processed"

        assert record["patient_id"] == (
            result["patient_id"]
        )

        assert record["admission_id"] == (
            result["admission_id"]
        )

        records = await find_outbox_by_event(
            connection,
            result["adt_event_id"],
        )

        assert len(records) == 1

        assert records[0]["message_type"] == "ADT^A01"

    db_test(scenario)


# ---------------------------------------------------------
# Complete admission lifecycle
# ---------------------------------------------------------

def test_complete_adt_lifecycle(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        admitted = await process_event(
            connection,
            event,
        )

        transfer = make_transfer(event)

        transferred = await process_event(
            connection,
            transfer,
        )

        update = make_patient_update(
            event,
            "Updated Patient",
        )

        updated = await process_event(
            connection,
            update,
        )

        discharge = make_discharge(event)

        discharged = await process_event(
            connection,
            discharge,
        )

        assert (
            admitted["patient_id"]
            == transferred["patient_id"]
            == updated["patient_id"]
            == discharged["patient_id"]
        )

        assert (
            admitted["admission_id"]
            == transferred["admission_id"]
            == discharged["admission_id"]
        )

        assert updated["admission_id"] is None

        admission = await connection.fetchrow(
            """
            SELECT *
            FROM admissions
            WHERE admission_id = $1;
            """,
            admitted["admission_id"],
        )

        assert admission["status"] == "discharged"

        locations = await connection.fetch(
            """
            SELECT *
            FROM admission_locations
            WHERE admission_id = $1
            ORDER BY start_at;
            """,
            admitted["admission_id"],
        )

        assert len(locations) == 2

        assert locations[0]["end_at"] == (
            locations[1]["start_at"]
        )

        assert locations[1]["end_at"] == (
            discharge.data.admission.discharged_at
        )

        patient = await connection.fetchrow(
            """
            SELECT *
            FROM patients
            WHERE patient_id = $1;
            """,
            admitted["patient_id"],
        )

        assert patient["display_name"] == (
            "Updated Patient"
        )

        expected_types = [
            (admitted, "ADT^A01"),
            (transferred, "ADT^A02"),
            (updated, "ADT^A08"),
            (discharged, "ADT^A03"),
        ]

        for result, message_type in expected_types:

            records = await find_outbox_by_event(
                connection,
                result["adt_event_id"],
            )

            assert len(records) == 1
            assert records[0]["message_type"] == message_type

        original = await find_outbox_by_event(
            connection,
            admitted["adt_event_id"],
        )

        snapshot = read_snapshot(original[0])

        assert snapshot["patient"]["display_name"] == (
            event.data.patient.name
        )

        assert snapshot["location"]["bed_code"] == (
            event.data.location.bed_code
        )

        assert snapshot["location"]["end_at"] is None

    db_test(scenario)


# ---------------------------------------------------------
# Idempotency
# ---------------------------------------------------------

def test_duplicate_event_does_not_create_records(
    event_payload,
):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        first = await process_event(
            connection,
            event,
        )

        second = await process_event(
            connection,
            event,
        )

        assert first["status"] == "accepted"
        assert second["status"] == "duplicate"

        assert first["adt_event_id"] == (
            second["adt_event_id"]
        )

        assert first["patient_id"] == (
            second["patient_id"]
        )

        assert first["admission_id"] == (
            second["admission_id"]
        )

        assert await get_event_count(
            connection,
            event,
        ) == 1

        outbox = await find_outbox_by_event(
            connection,
            first["adt_event_id"],
        )

        assert len(outbox) == 1

        locations = await connection.fetchval(
            """
            SELECT COUNT(*)
            FROM admission_locations
            WHERE admission_id = $1;
            """,
            first["admission_id"],
        )

        assert locations == 1

    db_test(scenario)


def test_event_id_payload_conflict(event_payload):

    async def scenario(connection):

        event1 = AdmissionEvent.model_validate(
            event_payload
        )

        await process_event(
            connection,
            event1,
        )

        changed = deepcopy(event_payload)

        changed["data"]["location"]["bed_code"] = (
            "DIFFERENT-BED"
        )

        event2 = AdmissionEvent.model_validate(
            changed
        )

        with pytest.raises(ADTEventConflictError):

            await process_event(
                connection,
                event2,
            )

        assert await get_event_count(
            connection,
            event1,
        ) == 1

    db_test(scenario)


def test_unprocessed_duplicate_rejected(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        await register_adt_event(
            connection,
            event,
        )

        with pytest.raises(ADTEventStateError):

            await process_event(
                connection,
                event,
            )

    db_test(scenario)


# ---------------------------------------------------------
# Business rule failures
# ---------------------------------------------------------

def test_existing_visit_with_new_event_id(
    event_payload,
):

    async def scenario(connection):

        first = AdmissionEvent.model_validate(
            event_payload
        )

        await process_event(
            connection,
            first,
        )

        modified = deepcopy(event_payload)
        modified["event_id"] = uuid4().hex

        second = AdmissionEvent.model_validate(
            modified
        )

        with pytest.raises(AdmissionConflictError):

            await process_event(
                connection,
                second,
            )

        assert await get_event_count(
            connection,
            second,
        ) == 0

    db_test(scenario)


def test_unknown_patient_transfer(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        transfer = make_transfer(event)

        with pytest.raises(PatientNotFoundError):

            await process_event(
                connection,
                transfer,
            )

        assert await get_event_count(
            connection,
            transfer,
        ) == 0

    db_test(scenario)


# ---------------------------------------------------------
# Demographic event ordering
# ---------------------------------------------------------

def test_stale_demographic_update_rejected(
    event_payload,
):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        admitted = await process_event(
            connection,
            event,
        )

        newer = make_patient_update(
            event,
            "Newer Patient Name",
            occurred_at="2026-12-04T12:00:00+07:00",
        )

        await process_event(
            connection,
            newer,
        )

        older = make_patient_update(
            event,
            "Older Patient Name",
            occurred_at="2026-12-04T10:00:00+07:00",
        )

        with pytest.raises(EventTimeConflictError):

            await process_event(
                connection,
                older,
            )

        name = await connection.fetchval(
            """
            SELECT display_name
            FROM patients
            WHERE patient_id = $1;
            """,
            admitted["patient_id"],
        )

        assert name == "Newer Patient Name"

        assert await get_event_count(
            connection,
            older,
        ) == 0

    db_test(scenario)


def test_equal_timestamp_demographic_conflict(
    event_payload,
):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        await process_event(
            connection,
            event,
        )

        first = make_patient_update(
            event,
            "First Name Update",
        )

        await process_event(
            connection,
            first,
        )

        second = make_patient_update(
            event,
            "Second Name Update",
        )

        with pytest.raises(EventTimeConflictError):

            await process_event(
                connection,
                second,
            )

        assert await get_event_count(
            connection,
            second,
        ) == 0

    db_test(scenario)


# ---------------------------------------------------------
# Complete transaction rollback
# ---------------------------------------------------------

def test_occupied_bed_rolls_back_new_patient(
    event_payload,
):

    async def scenario(connection):

        first = AdmissionEvent.model_validate(
            event_payload
        )

        await process_event(
            connection,
            first,
        )

        modified = deepcopy(event_payload)

        modified["event_id"] = uuid4().hex

        modified["data"]["patient"]["mrn"] = (
            f"TEST-MRN-{uuid4().hex}"
        )

        modified["data"]["admission"]["visit_number"] = (
            f"TEST-VISIT-{uuid4().hex}"
        )

        second = AdmissionEvent.model_validate(
            modified
        )

        before = await connection.fetchval(
            "SELECT COUNT(*) FROM patients;"
        )

        with pytest.raises(LocationConflictError):

            await process_event(
                connection,
                second,
            )

        after = await connection.fetchval(
            "SELECT COUNT(*) FROM patients;"
        )

        assert before == after

        identifiers = await connection.fetchval(
            """
            SELECT COUNT(*)
            FROM patient_identifiers
            WHERE identifier_value = $1
              AND assigning_authority = 'CIS_TEST'
              AND identifier_type = 'PI';
            """,
            second.data.patient.mrn,
        )

        assert identifiers == 0

        assert await get_event_count(
            connection,
            second,
        ) == 0

    db_test(scenario)


def test_outbox_failure_rolls_back_everything(
    event_payload,
    monkeypatch,
):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        tables = [
            "adt_events",
            "patients",
            "patient_identifiers",
            "admissions",
            "admission_locations",
            "integration_outbox",
        ]

        before = {}

        for table in tables:

            before[table] = await connection.fetchval(
                f"SELECT COUNT(*) FROM {table};"
            )

        async def failing_outbox(*args, **kwargs):

            raise RuntimeError(
                "Simulated outbox failure"
            )

        monkeypatch.setattr(
            "app.services.adt_service.enqueue_adt_message",
            failing_outbox,
        )

        with pytest.raises(
            RuntimeError,
            match="Simulated outbox failure",
        ):

            await process_event(
                connection,
                event,
            )

        for table in tables:

            after = await connection.fetchval(
                f"SELECT COUNT(*) FROM {table};"
            )

            assert before[table] == after

        assert await get_event_count(
            connection,
            event,
        ) == 0

    db_test(scenario)


def test_failure_after_outbox_insertion_rolls_back(
    event_payload,
    monkeypatch,
):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        tables = [
            "adt_events",
            "patients",
            "patient_identifiers",
            "admissions",
            "admission_locations",
            "integration_outbox",
        ]

        before = {}

        for table in tables:

            before[table] = await connection.fetchval(
                f"SELECT COUNT(*) FROM {table};"
            )

        async def failing_mark_processed(
            *args,
            **kwargs,
        ):

            raise RuntimeError(
                "Simulated finalization failure"
            )

        monkeypatch.setattr(
            "app.services.adt_service.mark_adt_event_processed",
            failing_mark_processed,
        )

        with pytest.raises(
            RuntimeError,
            match="Simulated finalization failure",
        ):

            await process_event(
                connection,
                event,
            )

        for table in tables:

            after = await connection.fetchval(
                f"SELECT COUNT(*) FROM {table};"
            )

            assert before[table] == after

    db_test(scenario)
