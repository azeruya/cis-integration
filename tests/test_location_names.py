import json

from copy import deepcopy

from app.repositories.adt_event_repository import (
    normalize_event_payload,
    calculate_payload_hash,
)

import pytest

from pydantic import ValidationError, TypeAdapter

from app.api.schemas.adt import (
    ADTEvent,
    LocationDetails,
)


# =========================================================
# Fixtures
# =========================================================

@pytest.fixture
def location_payload():

    return {
        "department_code": "ICU",
        "room_code": "24",
        "bed_code": "340",
    }


@pytest.fixture
def location_names():

    return {
        "department_name": "Intensive Care Unit",
        "room_name": "TULIP 2 (ROI)",
        "bed_name": "TULIP 2 BED 787",
    }


# =========================================================
# A. Backward compatibility
# =========================================================

def test_existing_location_payload_remains_valid(
    location_payload,
):

    location = LocationDetails(
        **location_payload
    )

    assert location.department_code == "ICU"

    assert location.room_code == "24"

    assert location.bed_code == "340"

    assert location.department_name is None

    assert location.room_name is None

    assert location.bed_name is None


def test_location_accepts_missing_room_code():

    location = LocationDetails(
        department_code="ICU",
        bed_code="340",
    )

    assert location.room_code is None

    assert location.room_name is None


# =========================================================
# B. Optional location names
# =========================================================

def test_location_accepts_all_names(
    location_payload,
    location_names,
):

    location_payload.update(location_names)

    location = LocationDetails(
        **location_payload
    )

    assert location.department_name == (
        "Intensive Care Unit"
    )

    assert location.room_name == (
        "TULIP 2 (ROI)"
    )

    assert location.bed_name == (
        "TULIP 2 BED 787"
    )


@pytest.mark.parametrize(
    "field",
    [
        "department_name",
        "room_name",
        "bed_name",
    ],
)
def test_location_accepts_individual_name(
    location_payload,
    field,
):

    location_payload[field] = "Synthetic Name"

    location = LocationDetails(
        **location_payload
    )

    assert getattr(location, field) == (
        "Synthetic Name"
    )


@pytest.mark.parametrize(
    "field",
    [
        "department_name",
        "room_name",
        "bed_name",
    ],
)
def test_location_accepts_explicit_null(
    location_payload,
    field,
):

    location_payload[field] = None

    location = LocationDetails(
        **location_payload
    )

    assert getattr(location, field) is None


def test_room_name_without_room_code():

    location = LocationDetails(
        department_code="ICU",
        bed_code="340",
        room_name="Synthetic Room",
    )

    assert location.room_code is None

    assert location.room_name == (
        "Synthetic Room"
    )


# =========================================================
# C. Location name validation
# =========================================================

@pytest.mark.parametrize(
    "field",
    [
        "department_name",
        "room_name",
        "bed_name",
    ],
)
def test_location_name_whitespace_normalized(
    location_payload,
    field,
):

    location_payload[field] = (
        "  Synthetic Location  "
    )

    location = LocationDetails(
        **location_payload
    )

    assert getattr(location, field) == (
        "Synthetic Location"
    )


@pytest.mark.parametrize(
    "field",
    [
        "department_name",
        "room_name",
        "bed_name",
    ],
)
@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        "x" * 256,
        123,
        True,
        [],
        {},
    ],
)
def test_invalid_location_name_rejected(
    location_payload,
    field,
    value,
):

    location_payload[field] = value

    with pytest.raises(ValidationError):

        LocationDetails(
            **location_payload
        )


@pytest.mark.parametrize(
    "field",
    [
        "department_name",
        "room_name",
        "bed_name",
    ],
)
def test_maximum_location_name_length(
    location_payload,
    field,
):

    location_payload[field] = "x" * 255

    location = LocationDetails(
        **location_payload
    )

    assert len(
        getattr(location, field)
    ) == 255


# =========================================================
# D. Canonical location identity
# =========================================================

@pytest.mark.parametrize(
    "field",
    [
        "department_code",
        "bed_code",
    ],
)
def test_required_codes_cannot_be_replaced_by_names(
    location_payload,
    location_names,
    field,
):

    location_payload.update(location_names)

    del location_payload[field]

    with pytest.raises(ValidationError):

        LocationDetails(
            **location_payload
        )


def test_unknown_location_field_rejected(
    location_payload,
):

    location_payload["unknown_field"] = (
        "Unexpected value"
    )

    with pytest.raises(ValidationError):

        LocationDetails(
            **location_payload
        )


# =========================================================
# E. ADMISSION and TRANSFER compatibility
# =========================================================

@pytest.mark.parametrize(
    "event_type",
    ["ADMISSION", "TRANSFER"],
)
@pytest.mark.parametrize(
    "include_names",
    [False, True],
)
def test_adt_event_supports_optional_location_names(
    location_payload,
    location_names,
    event_type,
    include_names,
):

    if include_names:

        location_payload.update(
            location_names
        )

    payload = {
        "event_id": "SYNTHETIC-LOCATION-001",
        "event_type": event_type,
        "occurred_at": (
            "2026-12-04T10:00:00+07:00"
        ),
        "source_system": "SIMRS",
        "facility_code": "HOSPITAL01",
        "data": {
            "patient": {
                "mrn": "SYNTHETIC-MRN-001",
            },
            "admission": {
                "visit_number": (
                    "SYNTHETIC-VISIT-001"
                ),
            },
            "location": location_payload,
        },
    }

    if event_type == "ADMISSION":

        payload["data"]["patient"].update({
            "name": "Synthetic Patient",
            "dob": "2000-01-15",
            "sex": "M",
        })

        payload["data"]["admission"][
            "admitted_at"
        ] = "2026-12-04T10:00:00+07:00"

    else:

        payload["data"]["effective_at"] = (
            "2026-12-04T10:00:00+07:00"
        )

    event = TypeAdapter(
        ADTEvent
    ).validate_python(payload)

    assert event.event_type == event_type

    location = event.data.location

    assert location.department_code == "ICU"

    assert location.room_code == "24"

    assert location.bed_code == "340"

    for field, value in location_names.items():

        expected = (
            value if include_names else None
        )

        assert getattr(
            location,
            field,
        ) == expected

# =========================================================
# F. Event hash compatibility
# =========================================================

@pytest.fixture
def admission_payload():

    return {
        "event_id": "LOCATION-HASH-TEST-001",
        "event_type": "ADMISSION",
        "occurred_at": "2026-12-04T08:00:00+07:00",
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
                "visit_number": "SYNTHETIC-VISIT-001",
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


def get_event_hash(payload):

    event = TypeAdapter(
        ADTEvent
    ).validate_python(payload)

    normalized = normalize_event_payload(
        event
    )

    return calculate_payload_hash(
        normalized
    )


def test_omitted_location_names_not_serialized(
    admission_payload,
):

    event = TypeAdapter(
        ADTEvent
    ).validate_python(admission_payload)

    normalized = json.loads(
        normalize_event_payload(event)
    )

    location = normalized["data"]["location"]

    assert location == {
        "department_code": "ICU",
        "room_code": "24",
        "bed_code": "340",
    }


def test_legacy_payload_hash_preserved(
    admission_payload,
):

    # All values in this fixture are already in their
    # normalized representation under the old schema.

    legacy_normalized = json.dumps(
        admission_payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )

    expected_hash = calculate_payload_hash(
        legacy_normalized
    )

    assert get_event_hash(
        admission_payload
    ) == expected_hash


def test_identical_named_events_have_same_hash(
    admission_payload,
    location_names,
):

    admission_payload["data"]["location"].update(
        location_names
    )

    repeated_payload = deepcopy(
        admission_payload
    )

    assert get_event_hash(
        admission_payload
    ) == get_event_hash(
        repeated_payload
    )


@pytest.mark.parametrize(
    "field",
    [
        "department_name",
        "room_name",
        "bed_name",
    ],
)
def test_changed_location_name_changes_hash(
    admission_payload,
    location_names,
    field,
):

    admission_payload["data"]["location"].update(
        location_names
    )

    modified_payload = deepcopy(
        admission_payload
    )

    modified_payload["data"]["location"][field] = (
        "Different Location Name"
    )

    assert get_event_hash(
        admission_payload
    ) != get_event_hash(
        modified_payload
    )


def test_adding_location_names_changes_hash(
    admission_payload,
    location_names,
):

    extended_payload = deepcopy(
        admission_payload
    )

    extended_payload["data"]["location"].update(
        location_names
    )

    assert get_event_hash(
        admission_payload
    ) != get_event_hash(
        extended_payload
    )


def test_name_whitespace_normalization_preserves_hash(
    admission_payload,
):

    admission_payload["data"]["location"][
        "department_name"
    ] = "Intensive Care Unit"

    modified_payload = deepcopy(
        admission_payload
    )

    modified_payload["data"]["location"][
        "department_name"
    ] = "  Intensive Care Unit  "

    assert get_event_hash(
        admission_payload
    ) == get_event_hash(
        modified_payload
    )


@pytest.mark.parametrize(
    "field",
    [
        "department_name",
        "room_name",
        "bed_name",
    ],
)
def test_explicit_null_differs_from_omitted_name(
    admission_payload,
    field,
):

    modified_payload = deepcopy(
        admission_payload
    )

    modified_payload["data"]["location"][field] = None

    assert get_event_hash(
        admission_payload
    ) != get_event_hash(
        modified_payload
    )

@pytest.mark.parametrize(
    "field",
    [
        "department_name",
        "room_name",
        "bed_name",
    ],
)
@pytest.mark.parametrize(
    "value",
    [
        "Invalid\nName",
        "Invalid\rName",
        "Invalid\tName",
        "Invalid\x00Name",
        "Invalid\x7fName",
    ],
)
def test_location_name_control_characters_rejected(
    location_payload,
    field,
    value,
):

    location_payload[field] = value

    with pytest.raises(ValidationError):

        LocationDetails(
            **location_payload
        )