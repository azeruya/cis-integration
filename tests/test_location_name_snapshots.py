from copy import deepcopy
from datetime import datetime
from uuid import uuid4

import pytest

from app.services.outbox_service import (
    build_location_snapshot,
    build_event_snapshot,
)

from app.api.schemas.adt import AdmissionEvent


LOCATION_NAMES = {
    "department_name": "Intensive Care Unit",
    "room_name": "Synthetic Room",
    "bed_name": "Synthetic Bed",
}


@pytest.fixture
def canonical_location():

    return {
        "admission_location_id": uuid4(),
        "admission_id": uuid4(),
        "facility_code": "HOSPITAL01",
        "department_code": "ICU",
        "room_code": "24",
        "bed_code": "340",
        "start_at": datetime.fromisoformat(
            "2026-12-04T08:00:00+07:00"
        ),
        "end_at": None,
    }


@pytest.fixture
def admission_context(canonical_location):

    patient_id = uuid4()

    patient = {
        "patient_id": patient_id,
        "identifier_value": "SYNTHETIC-MRN-001",
        "assigning_authority": "HOSPITAL01",
        "identifier_type": "PI",
        "display_name": "Synthetic Patient",
        "date_of_birth": "2000-01-15",
        "administrative_sex": "M",
    }

    admission = {
        "admission_id": (
            canonical_location["admission_id"]
        ),
        "patient_id": patient_id,
        "external_visit_id": "SYNTHETIC-VISIT-001",
        "status": "active",
        "admitted_at": canonical_location["start_at"],
        "discharged_at": None,
        "source_system": "SIMRS",
        "facility_code": "HOSPITAL01",
    }

    payload = {
        "event_id": "SNAPSHOT-LOCATION-001",
        "event_type": "ADMISSION",
        "occurred_at": (
            "2026-12-04T08:00:00+07:00"
        ),
        "source_system": "SIMRS",
        "facility_code": "HOSPITAL01",
        "data": {
            "patient": {
                "mrn": "SYNTHETIC-MRN-001",
                "name": "Synthetic Patient",
                "dob": "2000-01-15",
                "sex": "M",
            },
            "admission": {
                "visit_number": (
                    "SYNTHETIC-VISIT-001"
                ),
                "admitted_at": (
                    "2026-12-04T08:00:00+07:00"
                ),
            },
            "location": {
                "department_code": "ICU",
                "room_code": "24",
                "bed_code": "340",
            },
        },
    }

    return {
        "patient": patient,
        "admission": admission,
        "location": canonical_location,
        "payload": payload,
    }


# =========================================================
# A. Location snapshot serialization
# =========================================================

def test_missing_location_returns_none():

    assert build_location_snapshot(None) is None


def test_legacy_location_without_names(
    canonical_location,
):

    snapshot = build_location_snapshot(
        canonical_location
    )

    for field in LOCATION_NAMES:

        assert snapshot[field] is None


def test_snapshot_preserves_all_location_names(
    canonical_location,
):

    canonical_location.update(LOCATION_NAMES)

    snapshot = build_location_snapshot(
        canonical_location
    )

    for field, value in LOCATION_NAMES.items():

        assert snapshot[field] == value


@pytest.mark.parametrize(
    "field",
    [
        "department_name",
        "room_name",
        "bed_name",
    ],
)
def test_snapshot_preserves_individual_name(
    canonical_location,
    field,
):

    canonical_location[field] = LOCATION_NAMES[field]

    snapshot = build_location_snapshot(
        canonical_location
    )

    assert snapshot[field] == LOCATION_NAMES[field]

    for other_field in LOCATION_NAMES:

        if other_field != field:

            assert snapshot[other_field] is None


def test_snapshot_preserves_canonical_identity(
    canonical_location,
):

    canonical_location.update(LOCATION_NAMES)

    snapshot = build_location_snapshot(
        canonical_location
    )

    for field in (
        "facility_code",
        "department_code",
        "room_code",
        "bed_code",
    ):

        assert snapshot[field] == (
            canonical_location[field]
        )

    assert snapshot["admission_id"] == str(
        canonical_location["admission_id"]
    )

    assert snapshot["start_at"] == (
        canonical_location["start_at"].isoformat()
    )


def test_location_snapshot_is_independent(
    canonical_location,
):

    canonical_location.update(LOCATION_NAMES)

    snapshot = build_location_snapshot(
        canonical_location
    )

    canonical_location["bed_name"] = (
        "Changed Bed Name"
    )

    assert snapshot["bed_name"] == (
        LOCATION_NAMES["bed_name"]
    )


# =========================================================
# B. Full ADT event snapshots
# =========================================================

@pytest.mark.parametrize(
    "include_names",
    [False, True],
)
def test_admission_snapshot_compatibility(
    admission_context,
    include_names,
):

    context = admission_context

    if include_names:

        context["payload"]["data"]["location"].update(
            LOCATION_NAMES
        )

        context["location"].update(
            LOCATION_NAMES
        )

    event = AdmissionEvent(
        **context["payload"]
    )

    snapshot = build_event_snapshot(
        event=event,
        patient=context["patient"],
        admission=context["admission"],
        location=context["location"],
    )

    assert snapshot["snapshot_version"] == 1

    assert snapshot["previous_location"] is None

    for field, value in LOCATION_NAMES.items():

        expected = value if include_names else None

        assert snapshot["location"][field] == expected


@pytest.mark.parametrize(
    "field",
    [
        "department_name",
        "room_name",
        "bed_name",
    ],
)
def test_mismatched_location_name_rejected(
    admission_context,
    field,
):

    context = admission_context

    context["payload"]["data"]["location"].update(
        LOCATION_NAMES
    )

    context["location"].update(
        LOCATION_NAMES
    )

    context["location"][field] = "Incorrect Name"

    event = AdmissionEvent(
        **context["payload"]
    )

    with pytest.raises(
        ValueError,
        match="Location name snapshot does not match",
    ):

        build_event_snapshot(
            event=event,
            patient=context["patient"],
            admission=context["admission"],
            location=context["location"],
        )


@pytest.mark.parametrize(
    "field",
    [
        "department_name",
        "room_name",
        "bed_name",
    ],
)
def test_missing_persisted_name_rejected(
    admission_context,
    field,
):

    context = admission_context

    context["payload"]["data"]["location"][field] = (
        LOCATION_NAMES[field]
    )

    event = AdmissionEvent(
        **context["payload"]
    )

    with pytest.raises(
        ValueError,
        match="Location name snapshot does not match",
    ):

        build_event_snapshot(
            event=event,
            patient=context["patient"],
            admission=context["admission"],
            location=context["location"],
        )


def test_snapshot_does_not_modify_original_location(
    canonical_location,
):

    canonical_location.update(LOCATION_NAMES)

    original = deepcopy(canonical_location)

    build_location_snapshot(canonical_location)

    assert canonical_location == original