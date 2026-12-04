
from uuid import uuid4

import pytest

from app.api.schemas.adt import (
    AdmissionEvent,
    TransferEvent,
    DischargeEvent,
)

from app.services.patient_service import (
    resolve_or_create_patient,
)

from app.services.admission_service import (
    create_initial_admission,
    transfer_admission,
    process_discharge,
    LocationConflictError,
    AdmissionStateError,
    AdmissionConflictError,
    EventTimeConflictError,
)

from app.repositories.location_repository import (
    find_current_location,
)

from tests.test_admission_service import (
    configure_identity,
    event_payload,
    db_test,
    create_test_admission,
)


# ---------------------------------------------------------
# Event construction helpers
# ---------------------------------------------------------

def make_transfer(
    admission_event,
    bed_code=None,
    effective_at="2026-12-04T10:00:00+07:00",
):

    return TransferEvent.model_validate({
        "event_id": f"TEST-EVT-{uuid4().hex}",
        "event_type": "TRANSFER",
        "occurred_at": effective_at,
        "source_system": admission_event.source_system,
        "facility_code": admission_event.facility_code,
        "data": {
            "patient": {
                "mrn": admission_event.data.patient.mrn,
            },
            "admission": {
                "visit_number": (
                    admission_event.data.admission.visit_number
                ),
            },
            "location": {
                "department_code": (
                    admission_event.data.location.department_code
                ),
                "room_code": (
                    admission_event.data.location.room_code
                ),
                "bed_code": (
                    bed_code or f"TEST-BED-{uuid4().hex}"
                ),
            },
            "effective_at": effective_at,
        },
    })


def make_discharge(
    admission_event,
    discharged_at="2026-12-04T15:00:00+07:00",
):

    return DischargeEvent.model_validate({
        "event_id": f"TEST-EVT-{uuid4().hex}",
        "event_type": "DISCHARGE",
        "occurred_at": discharged_at,
        "source_system": admission_event.source_system,
        "facility_code": admission_event.facility_code,
        "data": {
            "patient": {
                "mrn": admission_event.data.patient.mrn,
            },
            "admission": {
                "visit_number": (
                    admission_event.data.admission.visit_number
                ),
                "discharged_at": discharged_at,
            },
        },
    })


# ---------------------------------------------------------
# Transfer tests
# ---------------------------------------------------------

def test_successful_transfer(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        patient, initial = await create_test_admission(
            connection,
            event,
        )

        transfer = make_transfer(event)

        result = await transfer_admission(
            connection,
            patient["patient_id"],
            transfer,
        )

        previous = result["previous_location"]
        current = result["location"]

        assert previous["admission_location_id"] == (
            initial["location"]["admission_location_id"]
        )

        assert previous["end_at"] == (
            transfer.data.effective_at
        )

        assert current["start_at"] == (
            transfer.data.effective_at
        )

        assert current["end_at"] is None

        assert current["bed_code"] == (
            transfer.data.location.bed_code
        )

        assert current["admission_id"] == (
            initial["admission"]["admission_id"]
        )

        assert result["admission"]["status"] == "active"

        count = await connection.fetchval(
            """
            SELECT COUNT(*)
            FROM admission_locations
            WHERE admission_id = $1;
            """,
            current["admission_id"],
        )

        assert count == 2

        stored_current = await find_current_location(
            connection,
            current["admission_id"],
        )

        assert stored_current["admission_location_id"] == (
            current["admission_location_id"]
        )

    db_test(scenario)


def test_transfer_to_occupied_bed(event_payload):

    async def scenario(connection):

        event1 = AdmissionEvent.model_validate(
            event_payload
        )

        patient1, initial = await create_test_admission(
            connection,
            event1,
        )

        # Create another patient occupying another bed.
        event_payload["event_id"] = uuid4().hex

        event_payload["data"]["patient"]["mrn"] = (
            f"TEST-MRN-{uuid4().hex}"
        )

        event_payload["data"]["admission"]["visit_number"] = (
            f"TEST-VISIT-{uuid4().hex}"
        )

        occupied_bed = f"TEST-BED-{uuid4().hex}"

        event_payload["data"]["location"]["bed_code"] = (
            occupied_bed
        )

        event2 = AdmissionEvent.model_validate(
            event_payload
        )

        await create_test_admission(
            connection,
            event2,
        )

        transfer = make_transfer(
            event1,
            bed_code=occupied_bed,
        )

        with pytest.raises(LocationConflictError):

            await transfer_admission(
                connection,
                patient1["patient_id"],
                transfer,
            )

        # Verify that the previous bed remains assigned.
        current = await find_current_location(
            connection,
            initial["admission"]["admission_id"],
        )

        assert current["admission_location_id"] == (
            initial["location"]["admission_location_id"]
        )

        assert current["end_at"] is None

    db_test(scenario)


def test_transfer_to_same_location(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        patient, _ = await create_test_admission(
            connection,
            event,
        )

        transfer = make_transfer(
            event,
            bed_code=event.data.location.bed_code,
        )

        with pytest.raises(LocationConflictError):

            await transfer_admission(
                connection,
                patient["patient_id"],
                transfer,
            )

    db_test(scenario)


def test_transfer_before_admission(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        patient, _ = await create_test_admission(
            connection,
            event,
        )

        transfer = make_transfer(
            event,
            effective_at="2026-12-04T07:00:00+07:00",
        )

        with pytest.raises(EventTimeConflictError):

            await transfer_admission(
                connection,
                patient["patient_id"],
                transfer,
            )

    db_test(scenario)


def test_out_of_order_transfer(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        patient, _ = await create_test_admission(
            connection,
            event,
        )

        first_transfer = make_transfer(
            event,
            effective_at="2026-12-04T12:00:00+07:00",
        )

        await transfer_admission(
            connection,
            patient["patient_id"],
            first_transfer,
        )

        late_transfer = make_transfer(
            event,
            effective_at="2026-12-04T10:00:00+07:00",
        )

        with pytest.raises(EventTimeConflictError):

            await transfer_admission(
                connection,
                patient["patient_id"],
                late_transfer,
            )

    db_test(scenario)


# ---------------------------------------------------------
# Discharge tests
# ---------------------------------------------------------

def test_successful_discharge(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        patient, initial = await create_test_admission(
            connection,
            event,
        )

        discharge = make_discharge(event)

        result = await process_discharge(
            connection,
            patient["patient_id"],
            discharge,
        )

        admission = result["admission"]
        location = result["location"]

        assert admission["status"] == "discharged"

        assert admission["discharged_at"] == (
            discharge.data.admission.discharged_at
        )

        assert location["end_at"] == (
            discharge.data.admission.discharged_at
        )

        assert location["admission_location_id"] == (
            initial["location"]["admission_location_id"]
        )

        current = await find_current_location(
            connection,
            admission["admission_id"],
        )

        assert current is None

    db_test(scenario)


def test_discharge_before_admission(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        patient, _ = await create_test_admission(
            connection,
            event,
        )

        discharge = make_discharge(
            event,
            discharged_at="2026-12-04T07:00:00+07:00",
        )

        with pytest.raises(EventTimeConflictError):

            await process_discharge(
                connection,
                patient["patient_id"],
                discharge,
            )

    db_test(scenario)


def test_discharge_after_transfer(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        patient, _ = await create_test_admission(
            connection,
            event,
        )

        transfer = make_transfer(event)

        transferred = await transfer_admission(
            connection,
            patient["patient_id"],
            transfer,
        )

        discharge = make_discharge(event)

        result = await process_discharge(
            connection,
            patient["patient_id"],
            discharge,
        )

        assert result["location"]["admission_location_id"] == (
            transferred["location"]["admission_location_id"]
        )

        rows = await connection.fetch(
            """
            SELECT start_at, end_at
            FROM admission_locations
            WHERE admission_id = $1
            ORDER BY start_at;
            """,
            result["admission"]["admission_id"],
        )

        assert len(rows) == 2

        assert rows[0]["end_at"] == rows[1]["start_at"]

        assert rows[1]["end_at"] == (
            discharge.data.admission.discharged_at
        )

    db_test(scenario)


def test_transfer_after_discharge(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        patient, _ = await create_test_admission(
            connection,
            event,
        )

        await process_discharge(
            connection,
            patient["patient_id"],
            make_discharge(event),
        )

        transfer = make_transfer(
            event,
            effective_at="2026-12-04T16:00:00+07:00",
        )

        with pytest.raises(AdmissionStateError):

            await transfer_admission(
                connection,
                patient["patient_id"],
                transfer,
            )

    db_test(scenario)


def test_duplicate_discharge_operation(event_payload):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        patient, _ = await create_test_admission(
            connection,
            event,
        )

        discharge = make_discharge(event)

        await process_discharge(
            connection,
            patient["patient_id"],
            discharge,
        )

        with pytest.raises(AdmissionStateError):

            await process_discharge(
                connection,
                patient["patient_id"],
                make_discharge(event),
            )

    db_test(scenario)


def test_reuse_bed_after_discharge(event_payload):

    async def scenario(connection):

        event1 = AdmissionEvent.model_validate(
            event_payload
        )

        patient1, initial = await create_test_admission(
            connection,
            event1,
        )

        await process_discharge(
            connection,
            patient1["patient_id"],
            make_discharge(event1),
        )

        # Admit another patient to the same bed
        # exactly when the first patient leaves.

        event_payload["event_id"] = uuid4().hex

        event_payload["occurred_at"] = (
            "2026-12-04T15:00:00+07:00"
        )

        event_payload["data"]["patient"]["mrn"] = (
            f"TEST-MRN-{uuid4().hex}"
        )

        event_payload["data"]["admission"] = {
            "visit_number": f"TEST-VISIT-{uuid4().hex}",
            "admitted_at": "2026-12-04T15:00:00+07:00",
        }

        event2 = AdmissionEvent.model_validate(
            event_payload
        )

        patient2, second = await create_test_admission(
            connection,
            event2,
        )

        assert patient1["patient_id"] != patient2["patient_id"]

        assert second["location"]["bed_code"] == (
            initial["location"]["bed_code"]
        )

        assert second["admission"]["status"] == "active"

    db_test(scenario)


def test_transfer_wrong_patient(event_payload):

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

            await transfer_admission(
                connection,
                patient2["patient_id"],
                make_transfer(event),
            )

    db_test(scenario)
