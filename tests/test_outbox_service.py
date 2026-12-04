
import json

from uuid import uuid4

import asyncpg
import pytest

from app.api.schemas.adt import (
    AdmissionEvent,
    PatientUpdateEvent,
)

from app.services.patient_service import (
    apply_patient_update,
)

from app.services.admission_service import (
    transfer_admission,
    process_discharge,
)

from app.repositories.adt_event_repository import (
    register_adt_event,
    mark_adt_event_processing,
)

from app.repositories.outbox_repository import (
    find_outbox_by_event,
    find_outbox_by_id,
)

from app.services.outbox_service import (
    build_event_snapshot,
    enqueue_adt_message,
)

from tests.test_admission_service import (
    configure_identity,
    event_payload,
    db_test,
    create_test_admission,
)

from tests.test_admission_lifecycle import (
    make_transfer,
    make_discharge,
)


# ---------------------------------------------------------
# Helpers
# ---------------------------------------------------------

async def register_event(connection, event):

    result = await register_adt_event(
        connection,
        event,
    )

    assert result["status"] == "new"

    adt_event_id = result["adt_event_id"]

    await mark_adt_event_processing(
        connection,
        adt_event_id,
    )

    return adt_event_id


def read_snapshot(outbox):

    snapshot = outbox["event_snapshot"]

    if isinstance(snapshot, str):
        return json.loads(snapshot)

    return snapshot


async def prepare_admission(connection, event_payload):

    event = AdmissionEvent.model_validate(
        event_payload
    )

    adt_event_id = await register_event(
        connection,
        event,
    )

    patient, result = await create_test_admission(
        connection,
        event,
    )

    return event, adt_event_id, patient, result


# ---------------------------------------------------------
# ADMISSION snapshot
# ---------------------------------------------------------

def test_enqueue_admission(event_payload):

    async def scenario(connection):

        event, event_id, patient, result = (
            await prepare_admission(
                connection,
                event_payload,
            )
        )

        outbox = await enqueue_adt_message(
            connection,
            adt_event_id=event_id,
            event=event,
            patient=patient,
            admission=result["admission"],
            location=result["location"],
        )

        assert outbox["status"] == "pending"
        assert outbox["destination_system"] == "MINDRAY"
        assert outbox["message_type"] == "ADT^A01"
        assert outbox["attempt_count"] == 0
        assert outbox["payload"] is None
        assert outbox["message_control_id"]

        assert outbox["adt_event_id"] == event_id

        assert outbox["admission_id"] == (
            result["admission"]["admission_id"]
        )

        snapshot = read_snapshot(outbox)

        assert snapshot["snapshot_version"] == 1
        assert snapshot["patient"]["identifier_value"] == (
            event.data.patient.mrn
        )

        assert snapshot["admission"]["status"] == "active"

        assert snapshot["location"]["bed_code"] == (
            event.data.location.bed_code
        )

        assert snapshot["previous_location"] is None

    db_test(scenario)


# ---------------------------------------------------------
# TRANSFER snapshot and historical preservation
# ---------------------------------------------------------

def test_enqueue_transfer_preserves_original_snapshot(
    event_payload,
):

    async def scenario(connection):

        event, event_id, patient, initial = (
            await prepare_admission(
                connection,
                event_payload,
            )
        )

        first = await enqueue_adt_message(
            connection,
            adt_event_id=event_id,
            event=event,
            patient=patient,
            admission=initial["admission"],
            location=initial["location"],
        )

        transfer = make_transfer(event)

        transfer_id = await register_event(
            connection,
            transfer,
        )

        result = await transfer_admission(
            connection,
            patient["patient_id"],
            transfer,
        )

        second = await enqueue_adt_message(
            connection,
            adt_event_id=transfer_id,
            event=transfer,
            patient=patient,
            admission=result["admission"],
            location=result["location"],
            previous_location=result["previous_location"],
        )

        assert second["message_type"] == "ADT^A02"

        snapshot = read_snapshot(second)

        assert snapshot["location"]["bed_code"] == (
            transfer.data.location.bed_code
        )

        assert snapshot["previous_location"]["bed_code"] == (
            event.data.location.bed_code
        )

        assert snapshot["previous_location"]["end_at"] is not None

        # Retrieve the original admission snapshot
        # after the patient has moved.

        stored_first = await find_outbox_by_id(
            connection,
            first["outbox_id"],
        )

        original_snapshot = read_snapshot(stored_first)

        assert original_snapshot == read_snapshot(first)

        assert original_snapshot["location"]["bed_code"] == (
            event.data.location.bed_code
        )

        assert original_snapshot["location"]["end_at"] is None

        assert first["message_control_id"] != (
            second["message_control_id"]
        )

    db_test(scenario)


# ---------------------------------------------------------
# DISCHARGE snapshot
# ---------------------------------------------------------

def test_enqueue_discharge(event_payload):

    async def scenario(connection):

        event, _, patient, _ = (
            await prepare_admission(
                connection,
                event_payload,
            )
        )

        discharge = make_discharge(event)

        discharge_id = await register_event(
            connection,
            discharge,
        )

        result = await process_discharge(
            connection,
            patient["patient_id"],
            discharge,
        )

        outbox = await enqueue_adt_message(
            connection,
            adt_event_id=discharge_id,
            event=discharge,
            patient=patient,
            admission=result["admission"],
            location=result["location"],
        )

        assert outbox["message_type"] == "ADT^A03"

        snapshot = read_snapshot(outbox)

        assert snapshot["admission"]["status"] == (
            "discharged"
        )

        assert (
            snapshot["admission"]["discharged_at"]
            == snapshot["location"]["end_at"]
        )

        assert snapshot["location"]["bed_code"] == (
            event.data.location.bed_code
        )

    db_test(scenario)


# ---------------------------------------------------------
# PATIENT_UPDATE snapshot
# ---------------------------------------------------------

def test_enqueue_patient_update(event_payload):

    async def scenario(connection):

        event, _, patient, _ = (
            await prepare_admission(
                connection,
                event_payload,
            )
        )

        update = PatientUpdateEvent.model_validate({
            "event_id": f"TEST-EVT-{uuid4().hex}",
            "event_type": "PATIENT_UPDATE",
            "occurred_at": "2026-12-04T11:00:00+07:00",
            "source_system": event.source_system,
            "facility_code": event.facility_code,
            "data": {
                "patient": {
                    "mrn": event.data.patient.mrn,
                    "name": "Updated Patient Name",
                },
            },
        })

        update_id = await register_event(
            connection,
            update,
        )

        updated = await apply_patient_update(
            connection,
            update.data.patient,
        )

        outbox = await enqueue_adt_message(
            connection,
            adt_event_id=update_id,
            event=update,
            patient=updated,
        )

        assert outbox["message_type"] == "ADT^A08"
        assert outbox["admission_id"] is None

        snapshot = read_snapshot(outbox)

        assert snapshot["patient"]["display_name"] == (
            "Updated Patient Name"
        )

        assert snapshot["patient"]["patient_id"] == (
            str(patient["patient_id"])
        )

        assert snapshot["admission"] is None
        assert snapshot["location"] is None

    db_test(scenario)


# ---------------------------------------------------------
# Duplicate outbox prevention
# ---------------------------------------------------------

def test_duplicate_outbox_rejected(event_payload):

    async def scenario(connection):

        event, event_id, patient, result = (
            await prepare_admission(
                connection,
                event_payload,
            )
        )

        arguments = {
            "adt_event_id": event_id,
            "event": event,
            "patient": patient,
            "admission": result["admission"],
            "location": result["location"],
        }

        first = await enqueue_adt_message(
            connection,
            **arguments,
        )

        # Use a nested transaction so the expected
        # unique violation does not abort the outer
        # test transaction.

        with pytest.raises(asyncpg.UniqueViolationError):

            async with connection.transaction():

                await enqueue_adt_message(
                    connection,
                    **arguments,
                )

        records = await find_outbox_by_event(
            connection,
            event_id,
        )

        assert len(records) == 1

        assert records[0]["outbox_id"] == (
            first["outbox_id"]
        )

    db_test(scenario)


# ---------------------------------------------------------
# Snapshot validation
# ---------------------------------------------------------

def test_admission_snapshot_requires_location(
    event_payload,
):

    async def scenario(connection):

        event, _, patient, result = (
            await prepare_admission(
                connection,
                event_payload,
            )
        )

        with pytest.raises(ValueError):

            build_event_snapshot(
                event=event,
                patient=patient,
                admission=result["admission"],
                location=None,
            )

    db_test(scenario)


def test_transfer_snapshot_requires_previous_location(
    event_payload,
):

    async def scenario(connection):

        event, _, patient, _ = (
            await prepare_admission(
                connection,
                event_payload,
            )
        )

        transfer = make_transfer(event)

        result = await transfer_admission(
            connection,
            patient["patient_id"],
            transfer,
        )

        with pytest.raises(ValueError):

            build_event_snapshot(
                event=transfer,
                patient=patient,
                admission=result["admission"],
                location=result["location"],
                previous_location=None,
            )

    db_test(scenario)


# ---------------------------------------------------------
# Transaction rollback
# ---------------------------------------------------------

def test_outbox_transaction_rollback(event_payload):

    async def scenario(connection):

        event, event_id, patient, result = (
            await prepare_admission(
                connection,
                event_payload,
            )
        )

        class SimulatedFailure(Exception):
            pass

        with pytest.raises(SimulatedFailure):

            async with connection.transaction():

                outbox = await enqueue_adt_message(
                    connection,
                    adt_event_id=event_id,
                    event=event,
                    patient=patient,
                    admission=result["admission"],
                    location=result["location"],
                )

                assert outbox["outbox_id"] is not None

                raise SimulatedFailure(
                    "Simulated processing failure"
                )

        records = await find_outbox_by_event(
            connection,
            event_id,
        )

        assert records == []

    db_test(scenario)
