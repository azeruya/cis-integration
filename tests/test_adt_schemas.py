
from copy import deepcopy

import pytest
from pydantic import TypeAdapter, ValidationError

from app.api.schemas.adt import ADTEvent


adapter = TypeAdapter(ADTEvent)


@pytest.fixture
def admission_payload():
    return {
        "event_id": "SIMRS-TEST-001",
        "event_type": "ADMISSION",
        "occurred_at": "2026-12-04T08:00:00+07:00",
        "source_system": "SIMRS",
        "facility_code": "HOSPITAL01",
        "data": {
            "patient": {
                "mrn": "000123",
                "name": "Test Patient",
                "dob": "1980-05-20",
                "sex": "M",
            },
            "admission": {
                "visit_number": "REG001",
                "admitted_at": "2026-12-04T08:00:00+07:00",
            },
            "location": {
                "department_code": "ICU",
                "room_code": "ICU01",
                "bed_code": "BED03",
            },
        },
    }


def test_valid_admission(admission_payload):
    event = adapter.validate_python(admission_payload)

    assert event.event_type == "ADMISSION"
    assert event.data.patient.mrn == "000123"
    assert event.data.admission.visit_number == "REG001"


def test_missing_mrn(admission_payload):
    del admission_payload["data"]["patient"]["mrn"]

    with pytest.raises(ValidationError):
        adapter.validate_python(admission_payload)


def test_empty_mrn(admission_payload):
    admission_payload["data"]["patient"]["mrn"] = " "

    with pytest.raises(ValidationError):
        adapter.validate_python(admission_payload)


def test_missing_visit_number(admission_payload):
    del admission_payload["data"]["admission"]["visit_number"]

    with pytest.raises(ValidationError):
        adapter.validate_python(admission_payload)


def test_unknown_event_type(admission_payload):
    admission_payload["event_type"] = "UNKNOWN"

    with pytest.raises(ValidationError):
        adapter.validate_python(admission_payload)


def test_missing_timezone(admission_payload):
    admission_payload["occurred_at"] = "2026-12-04T08:00:00"

    with pytest.raises(ValidationError):
        adapter.validate_python(admission_payload)


def test_admitted_at_missing_timezone(admission_payload):
    admission_payload["data"]["admission"]["admitted_at"] = (
        "2026-12-04T08:00:00"
    )

    with pytest.raises(ValidationError):
        adapter.validate_python(admission_payload)


def test_invalid_dob(admission_payload):
    admission_payload["data"]["patient"]["dob"] = "invalid-date"

    with pytest.raises(ValidationError):
        adapter.validate_python(admission_payload)


def test_unexpected_field(admission_payload):
    admission_payload["unexpected"] = True

    with pytest.raises(ValidationError):
        adapter.validate_python(admission_payload)


def test_valid_transfer(admission_payload):
    payload = deepcopy(admission_payload)
    payload["event_type"] = "TRANSFER"

    payload["data"] = {
        "patient": {"mrn": "000123"},
        "admission": {"visit_number": "REG001"},
        "location": {
            "department_code": "ICU",
            "bed_code": "BED05",
        },
        "effective_at": "2026-12-04T10:00:00+07:00",
    }

    event = adapter.validate_python(payload)

    assert event.event_type == "TRANSFER"
    assert event.data.location.bed_code == "BED05"


def test_valid_discharge(admission_payload):
    payload = deepcopy(admission_payload)
    payload["event_type"] = "DISCHARGE"

    payload["data"] = {
        "patient": {"mrn": "000123"},
        "admission": {
            "visit_number": "REG001",
            "discharged_at": "2026-12-04T15:00:00+07:00",
        },
    }

    event = adapter.validate_python(payload)

    assert event.event_type == "DISCHARGE"


def test_valid_patient_update(admission_payload):
    payload = deepcopy(admission_payload)
    payload["event_type"] = "PATIENT_UPDATE"

    payload["data"] = {
        "patient": {
            "mrn": "000123",
            "name": "Updated Patient",
        },
    }

    event = adapter.validate_python(payload)

    assert event.event_type == "PATIENT_UPDATE"
    assert event.data.patient.name == "Updated Patient"


def test_empty_patient_update(admission_payload):
    payload = deepcopy(admission_payload)
    payload["event_type"] = "PATIENT_UPDATE"

    payload["data"] = {
        "patient": {"mrn": "000123"},
    }

    with pytest.raises(ValidationError):
        adapter.validate_python(payload)
