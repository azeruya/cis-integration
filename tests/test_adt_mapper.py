
import json

from copy import deepcopy

import pytest

from app.outbound.adt_mapper import (
    map_adt_snapshot,
    ADTMappingError,
)


@pytest.fixture
def admission_snapshot():

    return {
        "snapshot_version": 1,
        "event": {
            "event_id": "TEST-EVT-001",
            "event_type": "ADMISSION",
            "occurred_at": "2026-12-04T08:00:00+07:00",
            "source_system": "SIMRS",
            "facility_code": "HOSPITAL01",
        },
        "patient": {
            "patient_id": "patient-001",
            "identifier_value": "000123",
            "assigning_authority": "HOSPITAL01",
            "identifier_type": "PI",
            "display_name": "Test Patient",
            "date_of_birth": "2000-05-20",
            "administrative_sex": "M",
        },
        "admission": {
            "admission_id": "admission-001",
            "patient_id": "patient-001",
            "external_visit_id": "REG001",
            "status": "active",
            "admitted_at": "2026-12-04T08:00:00+07:00",
            "discharged_at": None,
            "source_system": "SIMRS",
            "facility_code": "HOSPITAL01",
        },
        "location": {
            "admission_location_id": "location-001",
            "admission_id": "admission-001",
            "facility_code": "HOSPITAL01",
            "department_code": "ICU",
            "room_code": "ICU01",
            "bed_code": "BED03",
            "start_at": "2026-12-04T08:00:00+07:00",
            "end_at": None,
        },
        "previous_location": None,
    }


def test_map_admission(admission_snapshot):

    mapped = map_adt_snapshot(
        admission_snapshot
    )

    assert mapped["event_code"] == "A01"
    assert mapped["message_type"] == "ADT^A01"

    assert mapped["occurred_at"] == (
        "20261204080000+0700"
    )

    assert mapped["patient"]["identifier_value"] == (
        "000123"
    )

    assert mapped["patient"]["date_of_birth"] == (
        "20000520"
    )

    assert mapped["admission"]["visit_number"] == (
        "REG001"
    )

    assert mapped["location"]["bed_code"] == (
        "BED03"
    )


def test_map_transfer(admission_snapshot):

    snapshot = deepcopy(admission_snapshot)

    snapshot["event"]["event_type"] = "TRANSFER"

    previous = deepcopy(snapshot["location"])

    previous["end_at"] = (
        "2026-12-04T10:00:00+07:00"
    )

    snapshot["previous_location"] = previous

    snapshot["location"]["admission_location_id"] = (
        "location-002"
    )

    snapshot["location"]["bed_code"] = "BED05"

    snapshot["location"]["start_at"] = (
        "2026-12-04T10:00:00+07:00"
    )

    snapshot["event"]["occurred_at"] = (
        "2026-12-04T10:00:00+07:00"
    )

    mapped = map_adt_snapshot(snapshot)

    assert mapped["message_type"] == "ADT^A02"

    assert mapped["previous_location"]["bed_code"] == (
        "BED03"
    )

    assert mapped["location"]["bed_code"] == "BED05"


def test_map_discharge(admission_snapshot):

    snapshot = deepcopy(admission_snapshot)

    snapshot["event"]["event_type"] = "DISCHARGE"

    discharged_at = (
        "2026-12-04T13:00:00+07:00"
    )

    snapshot["event"]["occurred_at"] = discharged_at

    snapshot["admission"]["status"] = "discharged"

    snapshot["admission"]["discharged_at"] = (
        discharged_at
    )

    snapshot["location"]["end_at"] = discharged_at

    mapped = map_adt_snapshot(snapshot)

    assert mapped["message_type"] == "ADT^A03"

    assert mapped["admission"]["discharged_at"] == (
        "20261204130000+0700"
    )


def test_map_patient_update(admission_snapshot):

    snapshot = deepcopy(admission_snapshot)

    snapshot["event"]["event_type"] = (
        "PATIENT_UPDATE"
    )

    snapshot["patient"]["display_name"] = (
        "Updated Patient"
    )

    snapshot["admission"] = None
    snapshot["location"] = None

    mapped = map_adt_snapshot(snapshot)

    assert mapped["message_type"] == "ADT^A08"

    assert mapped["patient"]["display_name"] == (
        "Updated Patient"
    )

    assert mapped["admission"] is None
    assert mapped["location"] is None


def test_map_json_snapshot(admission_snapshot):

    mapped = map_adt_snapshot(
        json.dumps(admission_snapshot)
    )

    assert mapped["event_code"] == "A01"


def test_reject_unsupported_snapshot_version(
    admission_snapshot,
):

    admission_snapshot["snapshot_version"] = 99

    with pytest.raises(ADTMappingError):

        map_adt_snapshot(admission_snapshot)


def test_reject_missing_patient_identifier(
    admission_snapshot,
):

    del admission_snapshot["patient"][
        "identifier_value"
    ]

    with pytest.raises(ADTMappingError):

        map_adt_snapshot(admission_snapshot)


def test_reject_unsupported_event_type(
    admission_snapshot,
):

    admission_snapshot["event"]["event_type"] = (
        "UNKNOWN"
    )

    with pytest.raises(ADTMappingError):

        map_adt_snapshot(admission_snapshot)


def test_reject_missing_admission(
    admission_snapshot,
):

    admission_snapshot["admission"] = None

    with pytest.raises(ADTMappingError):

        map_adt_snapshot(admission_snapshot)


def test_reject_wrong_patient_admission(
    admission_snapshot,
):

    admission_snapshot["admission"]["patient_id"] = (
        "another-patient"
    )

    with pytest.raises(ADTMappingError):

        map_adt_snapshot(admission_snapshot)


def test_reject_wrong_admission_location(
    admission_snapshot,
):

    admission_snapshot["location"]["admission_id"] = (
        "another-admission"
    )

    with pytest.raises(ADTMappingError):

        map_adt_snapshot(admission_snapshot)


def test_reject_wrong_facility(
    admission_snapshot,
):

    admission_snapshot["location"]["facility_code"] = (
        "ANOTHER_HOSPITAL"
    )

    with pytest.raises(ADTMappingError):

        map_adt_snapshot(admission_snapshot)


def test_reject_transfer_without_previous_location(
    admission_snapshot,
):

    admission_snapshot["event"]["event_type"] = (
        "TRANSFER"
    )

    with pytest.raises(ADTMappingError):

        map_adt_snapshot(admission_snapshot)


def test_reject_discharge_with_active_admission(
    admission_snapshot,
):

    admission_snapshot["event"]["event_type"] = (
        "DISCHARGE"
    )

    with pytest.raises(ADTMappingError):

        map_adt_snapshot(admission_snapshot)


def test_mapper_does_not_modify_snapshot(
    admission_snapshot,
):

    original = deepcopy(admission_snapshot)

    map_adt_snapshot(admission_snapshot)

    assert admission_snapshot == original
