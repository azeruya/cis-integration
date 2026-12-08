from copy import deepcopy
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from app.mapping.observation_mapper import (
    OBSERVATION_DEFINITIONS,
    SUPPORTED_FIELDS,
)

from app.services.observation_service import (
    aggregate_observation_group,
    serialize_location,
)


# =========================================================
# Synthetic values
# =========================================================

SYNTHETIC_VALUES = {
    "heart_rate": Decimal("80"),
    "spo2": Decimal("98"),
    "respiratory_rate": Decimal("18"),
    "systolic_bp": Decimal("120"),
    "diastolic_bp": Decimal("78"),
    "mean_arterial_pressure": Decimal("92"),
    "temperature": Decimal("36.8"),
    "cvp": Decimal("8"),
}


# =========================================================
# Fixtures
# =========================================================

@pytest.fixture
def observation_group():

    observed_at = datetime.fromisoformat(
        "2026-12-07T09:00:00+07:00"
    )

    location_id = uuid4()

    observations = []

    for index, definition in enumerate(
        OBSERVATION_DEFINITIONS,
        start=1,
    ):

        value = SYNTHETIC_VALUES[
            definition.field_name
        ]

        observations.append({

            "observation_id": index,

            "observation_code": (
                definition.observation_code
            ),

            "observation_text": (
                definition.observation_text
            ),

            "coding_system": (
                definition.coding_system
            ),

            "units_code": (
                definition.units_code
            ),

            "units_text": (
                definition.units_text
            ),

            "value_type": "NM",

            "value_raw": str(value),

            "value_numeric": value,

            "result_status": "F",

            "observed_at": observed_at,

            "equipment_instance_id": (
                "SYNTHETIC-MONITOR-001"
            ),

            "sub_id": None,

            "abnormal_flags": None,

            "resolved_admission_location_id": (
                location_id
            ),
        })

    return {
        "observation_group_id": uuid4(),

        "visit_number": "SYNTHETIC-VISIT-001",

        "group_observed_at": observed_at,

        "message_received_at": (
            observed_at + timedelta(seconds=2)
        ),

        "location": {
            "admission_location_id": location_id,
            "facility_code": "HOSPITAL01",
            "department_code": "ICU",
            "department_name": "Intensive Care Unit",
            "room_code": "24",
            "room_name": "Synthetic Room",
            "bed_code": "340",
            "bed_name": "Synthetic Bed",
        },

        "observations": observations,
    }


def find_measurement(group, field_name):

    definition = next(
        item
        for item in OBSERVATION_DEFINITIONS
        if item.field_name == field_name
    )

    return next(
        record
        for record in group["observations"]
        if record["observation_code"]
        == definition.observation_code
    )


# =========================================================
# A. Complete and partial records
# =========================================================

def test_complete_icu_observation(
    observation_group,
):

    result = aggregate_observation_group(
        observation_group
    )

    assert result["record_status"] == "complete"

    assert result["vital_signs"] == (
        SYNTHETIC_VALUES
    )

    assert result["summary"] == {
        "supported_parameters": 8,
        "available": 8,
        "missing": 0,
        "invalid": 0,
        "ambiguous": 0,
    }


def test_partial_basic_observation(
    observation_group,
):

    observation_group["observations"] = (
        observation_group["observations"][:3]
    )

    result = aggregate_observation_group(
        observation_group
    )

    assert result["record_status"] == "partial"

    assert result["summary"]["available"] == 3

    assert result["summary"]["missing"] == 5

    assert result["vital_signs"][
        "heart_rate"
    ] == Decimal("80")

    assert result["vital_signs"]["cvp"] is None


def test_empty_observation_group(
    observation_group,
):

    observation_group["observations"] = []

    result = aggregate_observation_group(
        observation_group
    )

    assert result["record_status"] == (
        "unavailable"
    )

    assert result["summary"]["missing"] == 8

    assert all(
        value is None
        for value in result[
            "vital_signs"
        ].values()
    )


@pytest.mark.parametrize(
    "field",
    SUPPORTED_FIELDS,
)
def test_missing_parameter_returns_null(
    observation_group,
    field,
):

    record = find_measurement(
        observation_group,
        field,
    )

    observation_group["observations"].remove(
        record
    )

    result = aggregate_observation_group(
        observation_group
    )

    assert result["vital_signs"][field] is None

    assert result["measurements"][field][
        "status"
    ] == "missing"

    assert result["measurements"][field][
        "candidate_count"
    ] == 0


# =========================================================
# B. Invalid measurements
# =========================================================

@pytest.mark.parametrize(
    "field,value",
    [
        ("value_numeric", None),
        ("value_numeric", Decimal("NaN")),
        ("value_numeric", Decimal("Infinity")),
        ("value_type", "ST"),
        ("result_status", "X"),
        ("result_status", "P"),
        ("units_code", "UNKNOWN"),
        ("observed_at", None),
    ],
)
def test_invalid_measurement_returns_null(
    observation_group,
    field,
    value,
):

    record = find_measurement(
        observation_group,
        "heart_rate",
    )

    record[field] = value

    result = aggregate_observation_group(
        observation_group
    )

    assert result["vital_signs"][
        "heart_rate"
    ] is None

    assert result["measurements"][
        "heart_rate"
    ]["status"] == "invalid"

    assert result["summary"]["invalid"] == 1

    assert result["summary"]["available"] == 7


def test_all_invalid_measurements(
    observation_group,
):

    for record in observation_group[
        "observations"
    ]:

        record["result_status"] = "X"

    result = aggregate_observation_group(
        observation_group
    )

    assert result["record_status"] == (
        "unavailable"
    )

    assert result["summary"]["invalid"] == 8

    assert result["summary"]["available"] == 0


# =========================================================
# C. Ambiguous measurements
# =========================================================

@pytest.mark.parametrize(
    "field",
    SUPPORTED_FIELDS,
)
def test_repeated_parameter_is_ambiguous(
    observation_group,
    field,
):

    original = find_measurement(
        observation_group,
        field,
    )

    duplicate = deepcopy(original)

    duplicate["observation_id"] = 100

    duplicate["value_numeric"] = Decimal("99")

    observation_group["observations"].append(
        duplicate
    )

    result = aggregate_observation_group(
        observation_group
    )

    assert result["vital_signs"][field] is None

    assert result["measurements"][field][
        "status"
    ] == "ambiguous"

    assert result["measurements"][field][
        "candidate_count"
    ] == 2

    assert result["summary"]["ambiguous"] == 1


def test_multiple_temperature_channels(
    observation_group,
):

    first = find_measurement(
        observation_group,
        "temperature",
    )

    first["sub_id"] = "T1"

    second = deepcopy(first)

    second["observation_id"] = 100

    second["sub_id"] = "T2"

    second["value_numeric"] = Decimal("38.2")

    observation_group["observations"].append(
        second
    )

    result = aggregate_observation_group(
        observation_group
    )

    assert result["vital_signs"][
        "temperature"
    ] is None

    assert result["measurements"][
        "temperature"
    ]["status"] == "ambiguous"


def test_valid_and_invalid_candidates_are_ambiguous(
    observation_group,
):

    original = find_measurement(
        observation_group,
        "heart_rate",
    )

    duplicate = deepcopy(original)

    duplicate["observation_id"] = 100

    duplicate["result_status"] = "X"

    observation_group["observations"].append(
        duplicate
    )

    result = aggregate_observation_group(
        observation_group
    )

    assert result["measurements"][
        "heart_rate"
    ]["status"] == "ambiguous"

    assert result["vital_signs"][
        "heart_rate"
    ] is None


def test_identical_values_are_still_ambiguous(
    observation_group,
):

    original = find_measurement(
        observation_group,
        "heart_rate",
    )

    duplicate = deepcopy(original)

    duplicate["observation_id"] = 100

    observation_group["observations"].append(
        duplicate
    )

    result = aggregate_observation_group(
        observation_group
    )

    assert result["measurements"][
        "heart_rate"
    ]["status"] == "ambiguous"


# =========================================================
# D. Unsupported and structural observations
# =========================================================

def test_unknown_parameter_ignored(
    observation_group,
):

    record = deepcopy(
        observation_group["observations"][0]
    )

    record["observation_id"] = 100

    record["observation_code"] = "UNKNOWN"

    observation_group["observations"].append(
        record
    )

    result = aggregate_observation_group(
        observation_group
    )

    assert result["record_status"] == "complete"

    assert result["summary"]["available"] == 8


def test_structural_obx_does_not_create_ambiguity(
    observation_group,
):

    record = deepcopy(
        observation_group["observations"][0]
    )

    record["observation_id"] = 100

    record["result_status"] = "X"

    record["value_type"] = None

    record["value_raw"] = None

    record["value_numeric"] = None

    record["observed_at"] = None

    observation_group["observations"].append(
        record
    )

    result = aggregate_observation_group(
        observation_group
    )

    assert result["record_status"] == "complete"

    assert result["vital_signs"][
        "heart_rate"
    ] == Decimal("80")


# =========================================================
# E. Numeric value preservation
# =========================================================

@pytest.mark.parametrize(
    "value",
    [
        Decimal("0"),
        Decimal("-2"),
        Decimal("80.50"),
    ],
)
def test_numeric_value_preserved(
    observation_group,
    value,
):

    record = find_measurement(
        observation_group,
        "cvp",
    )

    record["value_numeric"] = value

    result = aggregate_observation_group(
        observation_group
    )

    assert result["vital_signs"]["cvp"] == value


def test_missing_map_not_calculated(
    observation_group,
):

    record = find_measurement(
        observation_group,
        "mean_arterial_pressure",
    )

    observation_group["observations"].remove(
        record
    )

    result = aggregate_observation_group(
        observation_group
    )

    assert result["vital_signs"][
        "systolic_bp"
    ] == Decimal("120")

    assert result["vital_signs"][
        "diastolic_bp"
    ] == Decimal("78")

    assert result["vital_signs"][
        "mean_arterial_pressure"
    ] is None


# =========================================================
# F. Metadata and timestamps
# =========================================================

def test_individual_timestamp_preserved(
    observation_group,
):

    record = find_measurement(
        observation_group,
        "systolic_bp",
    )

    measurement_time = (
        observation_group["group_observed_at"]
        - timedelta(minutes=5)
    )

    record["observed_at"] = measurement_time

    result = aggregate_observation_group(
        observation_group
    )

    assert result["observed_at"] == (
        observation_group["group_observed_at"]
    )

    assert result["measurements"][
        "systolic_bp"
    ]["observed_at"] == measurement_time


def test_measurement_provenance_preserved(
    observation_group,
):

    record = find_measurement(
        observation_group,
        "heart_rate",
    )

    record["sub_id"] = "ECG-1"

    record["abnormal_flags"] = "H"

    result = aggregate_observation_group(
        observation_group
    )

    metadata = result["measurements"][
        "heart_rate"
    ]

    assert metadata["status"] == "available"

    assert metadata["measurement_source"] == "ECG"

    assert metadata["equipment_instance_id"] == (
        "SYNTHETIC-MONITOR-001"
    )

    assert metadata["sub_id"] == "ECG-1"

    assert metadata["abnormal_flags"] == "H"


def test_individual_location_not_inferred(
    observation_group,
):

    record = find_measurement(
        observation_group,
        "heart_rate",
    )

    record[
        "resolved_admission_location_id"
    ] = None

    result = aggregate_observation_group(
        observation_group
    )

    assert result["location_status"] == "resolved"

    assert result["measurements"][
        "heart_rate"
    ]["resolved_admission_location_id"] is None


def test_units_included_for_missing_parameters(
    observation_group,
):

    observation_group["observations"] = []

    result = aggregate_observation_group(
        observation_group
    )

    for definition in OBSERVATION_DEFINITIONS:

        assert result["units"][
            definition.field_name
        ] == definition.display_unit


# =========================================================
# G. Historical location
# =========================================================

def test_location_metadata_preserved(
    observation_group,
):

    result = aggregate_observation_group(
        observation_group
    )

    assert result["location_status"] == "resolved"

    assert result["location"]["bed_name"] == (
        "Synthetic Bed"
    )

    assert result["location"]["room_name"] == (
        "Synthetic Room"
    )

    assert result["location"][
        "admission_location_id"
    ] == str(
        observation_group["location"][
            "admission_location_id"
        ]
    )


def test_unresolved_group_location(
    observation_group,
):

    observation_group["location"] = None

    result = aggregate_observation_group(
        observation_group
    )

    assert result["location"] is None

    assert result["location_status"] == "unresolved"

    assert result["record_status"] == "complete"


def test_serialize_missing_location():

    assert serialize_location(None) is None


# =========================================================
# H. Response consistency
# =========================================================

def test_all_supported_fields_always_present(
    observation_group,
):

    observation_group["observations"] = []

    result = aggregate_observation_group(
        observation_group
    )

    assert set(
        result["vital_signs"]
    ) == set(SUPPORTED_FIELDS)

    assert set(
        result["measurements"]
    ) == set(SUPPORTED_FIELDS)

    assert set(
        result["units"]
    ) == set(SUPPORTED_FIELDS)


def test_summary_counts_are_consistent(
    observation_group,
):

    missing = find_measurement(
        observation_group,
        "cvp",
    )

    observation_group["observations"].remove(
        missing
    )

    invalid = find_measurement(
        observation_group,
        "spo2",
    )

    invalid["units_code"] = "INVALID"

    duplicate = deepcopy(
        find_measurement(
            observation_group,
            "temperature",
        )
    )

    duplicate["observation_id"] = 100

    observation_group["observations"].append(
        duplicate
    )

    result = aggregate_observation_group(
        observation_group
    )

    assert result["summary"] == {
        "supported_parameters": 8,
        "available": 5,
        "missing": 1,
        "invalid": 1,
        "ambiguous": 1,
    }


def test_aggregation_does_not_mutate_input(
    observation_group,
):

    original = deepcopy(
        observation_group
    )

    aggregate_observation_group(
        observation_group
    )

    assert observation_group == original

# =========================================================
# I. Mindray compatibility
# =========================================================

def test_unconfirmed_monitor_values_available(
    observation_group,
):

    for record in observation_group["observations"]:

        record["result_status"] = "R"

    result = aggregate_observation_group(
        observation_group
    )

    assert result["record_status"] == "complete"

    assert result["summary"]["available"] == 8

    for metadata in result["measurements"].values():

        assert metadata["result_status"] == "R"

        assert metadata["confirmed_by_user"] is False


def test_confirmed_measurement_metadata(
    observation_group,
):

    result = aggregate_observation_group(
        observation_group
    )

    metadata = result["measurements"]["heart_rate"]

    assert metadata["result_status"] == "F"

    assert metadata["confirmed_by_user"] is True


@pytest.mark.parametrize(
    "flags",
    [
        "DEMO",
        "INV",
        "DEMO~INV",
    ],
)
def test_flagged_measurement_unavailable(
    observation_group,
    flags,
):

    record = find_measurement(
        observation_group,
        "heart_rate",
    )

    record["abnormal_flags"] = flags

    result = aggregate_observation_group(
        observation_group
    )

    assert result["vital_signs"]["heart_rate"] is None

    assert result["measurements"]["heart_rate"][
        "status"
    ] == "invalid"


def test_missing_measurement_confirmation_unknown(
    observation_group,
):

    observation_group["observations"] = []

    result = aggregate_observation_group(
        observation_group
    )

    metadata = result["measurements"]["heart_rate"]

    assert metadata["result_status"] is None

    assert metadata["confirmed_by_user"] is None