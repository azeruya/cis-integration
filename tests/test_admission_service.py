
import asyncio
import os

from uuid import uuid4

import pytest

from app.api.schemas.adt import AdmissionEvent

from app.database.connection import (
    connect_to_db,
    close_db_connection,
    get_db_pool,
)

from app.services.patient_service import (
    resolve_or_create_patient,
)

from app.services.admission_service import (
    create_initial_admission,
    resolve_admission,
    AdmissionNotFoundError,
    AdmissionConflictError,
    LocationConflictError,
)

from app.repositories.location_repository import (
    find_current_location,
)


@pytest.fixture(autouse=True)
def configure_identity(monkeypatch):

    monkeypatch.setattr(
        "app.services.patient_service.SIMRS_ASSIGNING_AUTHORITY",
        "CIS_TEST",
    )

    monkeypatch.setattr(
        "app.services.patient_service.SIMRS_IDENTIFIER_TYPE",
        "PI",
    )


@pytest.fixture
def event_payload():

    test_id = uuid4().hex

    return {
        "event_id": f"TEST-EVT-{test_id}",
        "event_type": "ADMISSION",
        "occurred_at": "2026-12-04T08:00:00+07:00",
        "source_system": "CIS_TEST",
        "facility_code": "TEST_HOSPITAL",
        "data": {
            "patient": {
                "mrn": f"TEST-MRN-{test_id}",
                "name": "Test Patient",
                "dob": "1980-05-20",
                "sex": "M",
            },
            "admission": {
                "visit_number": f"TEST-VISIT-{test_id}",
                "admitted_at": "2026-12-04T08:00:00+07:00",
            },
            "location": {
                "department_code": "ICU",
                "room_code": "ICU01",
                "bed_code": f"TEST-BED-{test_id}",
            },
        },
    }


def db_test(test_function):

    if os.getenv("CIS_RUN_DB_TESTS") != "1":
        pytest.skip(
            "Set CIS_RUN_DB_TESTS=1 to run database tests"
        )

    async def run():

        await connect_to_db()

        try:
            pool = await get_db_pool()

            async with pool.acquire() as connection:

                transaction = connection.transaction()

                await transaction.start()

                try:
                    await test_function(connection)

                finally:
                    await transaction.rollback()

        finally:
            await close_db_connection()

    asyncio.run(run())


async def create_test_admission(
    connection,
    event,
):

    patient = await resolve_or_create_patient(
        connection,
        event.data.patient,
    )

    result = await create_initial_admission(
        connection,
        patient["patient_id"],
        event,
    )

    return patient, result


# ---------------------------------------------------------
# Admission creation
# ---------------------------------------------------------

def test_create_initial_admission(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        patient, result = await create_test_admission(
            connection,
            event,
        )

        admission = result["admission"]

        assert admission["patient_id"] == patient["patient_id"]
        assert admission["status"] == "active"
        assert admission["discharged_at"] is None

        assert (
            admission["external_visit_id"]
            == event.data.admission.visit_number
        )

        assert (
            admission["facility_code"]
            == event.facility_code
        )

        assert (
            admission["admitted_at"]
            == event.data.admission.admitted_at
        )

    db_test(scenario)


def test_create_initial_location(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        _, result = await create_test_admission(
            connection,
            event,
        )

        admission = result["admission"]
        location = result["location"]

        assert (
            location["admission_id"]
            == admission["admission_id"]
        )

        assert location["end_at"] is None

        assert (
            location["start_at"]
            == event.data.admission.admitted_at
        )

        assert (
            location["bed_code"]
            == event.data.location.bed_code
        )

        assert location["device_id"] is None

        current = await find_current_location(
            connection,
            admission["admission_id"],
        )

        assert (
            current["admission_location_id"]
            == location["admission_location_id"]
        )

    db_test(scenario)


def test_existing_patient_new_admission(event_payload):

    async def scenario(connection):

        event1 = AdmissionEvent.model_validate(
            event_payload
        )

        patient1, first = await create_test_admission(
            connection,
            event1,
        )

        # Close the first encounter to simulate a
        # subsequent readmission.

        admission_id = first["admission"]["admission_id"]

        await connection.execute(
            """
            UPDATE admission_locations
            SET end_at = start_at + INTERVAL '1 day'
            WHERE admission_id = $1;
            """,
            admission_id,
        )

        await connection.execute(
            """
            UPDATE admissions
            SET
                status = 'discharged',
                discharged_at = admitted_at
                    + INTERVAL '1 day'
            WHERE admission_id = $1;
            """,
            admission_id,
        )

        event_payload["event_id"] = uuid4().hex

        event_payload["occurred_at"] = (
            "2026-12-06T08:00:00+07:00"
        )

        event_payload["data"]["admission"] = {
            "visit_number": f"TEST-VISIT-{uuid4().hex}",
            "admitted_at": "2026-12-06T08:00:00+07:00",
        }

        event2 = AdmissionEvent.model_validate(
            event_payload
        )

        patient2, second = await create_test_admission(
            connection,
            event2,
        )

        assert (
            patient1["patient_id"]
            == patient2["patient_id"]
        )

        assert (
            first["admission"]["admission_id"]
            != second["admission"]["admission_id"]
        )

        assert patient2["created"] is False

    db_test(scenario)


# ---------------------------------------------------------
# Admission conflicts
# ---------------------------------------------------------

def test_existing_visit_conflict(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        patient, _ = await create_test_admission(
            connection,
            event,
        )

        event_payload["event_id"] = uuid4().hex

        second_event = AdmissionEvent.model_validate(
            event_payload
        )

        with pytest.raises(AdmissionConflictError):

            await create_initial_admission(
                connection,
                patient["patient_id"],
                second_event,
            )

    db_test(scenario)


def test_visit_belongs_to_another_patient(event_payload):

    async def scenario(connection):

        first_event = AdmissionEvent.model_validate(
            event_payload
        )

        await create_test_admission(
            connection,
            first_event,
        )

        event_payload["event_id"] = uuid4().hex

        event_payload["data"]["patient"]["mrn"] = (
            f"TEST-MRN-{uuid4().hex}"
        )

        second_event = AdmissionEvent.model_validate(
            event_payload
        )

        patient2 = await resolve_or_create_patient(
            connection,
            second_event.data.patient,
        )

        with pytest.raises(AdmissionConflictError):

            await create_initial_admission(
                connection,
                patient2["patient_id"],
                second_event,
            )

    db_test(scenario)


def test_occupied_bed_conflict(event_payload):

    async def scenario(connection):

        first_event = AdmissionEvent.model_validate(
            event_payload
        )

        await create_test_admission(
            connection,
            first_event,
        )

        # Another patient, another visit, same bed.

        event_payload["event_id"] = uuid4().hex

        event_payload["data"]["patient"]["mrn"] = (
            f"TEST-MRN-{uuid4().hex}"
        )

        event_payload["data"]["admission"]["visit_number"] = (
            f"TEST-VISIT-{uuid4().hex}"
        )

        second_event = AdmissionEvent.model_validate(
            event_payload
        )

        patient2 = await resolve_or_create_patient(
            connection,
            second_event.data.patient,
        )

        with pytest.raises(LocationConflictError):

            await create_initial_admission(
                connection,
                patient2["patient_id"],
                second_event,
            )

    db_test(scenario)


# ---------------------------------------------------------
# Admission resolution
# ---------------------------------------------------------

def test_resolve_existing_admission(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        patient, result = await create_test_admission(
            connection,
            event,
        )

        resolved = await resolve_admission(
            connection,
            patient_id=patient["patient_id"],
            source_system=event.source_system,
            facility_code=event.facility_code,
            visit_number=event.data.admission.visit_number,
        )

        assert (
            resolved["admission_id"]
            == result["admission"]["admission_id"]
        )

    db_test(scenario)


def test_resolve_unknown_admission(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        patient = await resolve_or_create_patient(
            connection,
            event.data.patient,
        )

        with pytest.raises(AdmissionNotFoundError):

            await resolve_admission(
                connection,
                patient_id=patient["patient_id"],
                source_system=event.source_system,
                facility_code=event.facility_code,
                visit_number="UNKNOWN-VISIT",
            )

    db_test(scenario)


def test_resolve_admission_wrong_patient(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        await create_test_admission(
            connection,
            event,
        )

        another_patient = event.data.patient.model_copy(
            update={
                "mrn": f"TEST-MRN-{uuid4().hex}",
            }
        )

        patient2 = await resolve_or_create_patient(
            connection,
            another_patient,
        )

        with pytest.raises(AdmissionConflictError):

            await resolve_admission(
                connection,
                patient_id=patient2["patient_id"],
                source_system=event.source_system,
                facility_code=event.facility_code,
                visit_number=event.data.admission.visit_number,
            )

    db_test(scenario)
