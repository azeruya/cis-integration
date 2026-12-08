from dataclasses import FrozenInstanceError
from datetime import datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from app.mapping.observation_mapper import (
    OBSERVATION_DEFINITIONS,
    OBSERVATION_REGISTRY,
    SUPPORTED_FIELDS,
    get_observation_definition,
    map_observation,
)


# =========================================================
# Expected clinical mappings
# =========================================================

EXPECTED_MAPPINGS = [

    ("147842", "264864", "MDC_DIM_BEAT_PER_MIN",
     "heart_rate", "bpm", "ECG"),

    ("150456", "262688", "MDC_DIM_PERCENT",
     "spo2", "%", "PULSE_OXIMETRY"),

    ("151562", "264928", "MDC_DIM_RESP_PER_MIN",
     "respiratory_rate", "breaths/min", "RESPIRATION"),

    ("150021", "266016", "MDC_DIM_MMHG",
     "systolic_bp", "mmHg", "NIBP"),

    ("150022", "266016", "MDC_DIM_MMHG",
     "diastolic_bp", "mmHg", "NIBP"),

    ("150023", "266016", "MDC_DIM_MMHG",
     "mean_arterial_pressure", "mmHg", "NIBP"),

    ("150344", "268192", "MDC_DIM_DEGC",
     "temperature", "Cel", "TEMPERATURE"),

    ("150087", "266016", "MDC_DIM_MMHG",
     "cvp", "mmHg", "CVP"),
]


# =========================================================
# Fixtures
# =========================================================

@pytest.fixture
def observation():

    return {

        "observation_id": 1,

        "observation_code": "147842",

        "observation_text": "MDC_ECG_HEART_RATE",

        "coding_system": "MDC",

        "value_type": "NM",

        "value_numeric": Decimal("80"),

        "value_raw": "80",

        "units_code": "264864",

        "units_text": "MDC_DIM_BEAT_PER_MIN",

        "result_status": "F",

        "observed_at": datetime.fromisoformat(
            "2026-12-07T09:00:00+07:00"
        ),

        "equipment_instance_id": None,

        "sub_id": None,

        "resolved_admission_location_id": None,
    }


# =========================================================
# A. Registry verification
# =========================================================

def test_registry_contains_eight_parameters():

    assert len(OBSERVATION_DEFINITIONS) == 8

    assert len(OBSERVATION_REGISTRY) == 8

    assert len(SUPPORTED_FIELDS) == 8


def test_registry_fields_are_unique():

    assert len(set(SUPPORTED_FIELDS)) == 8


def test_registry_is_read_only():

    with pytest.raises(TypeError):

        OBSERVATION_REGISTRY[
            ("MDC", "UNKNOWN")
        ] = None


def test_definition_is_immutable():

    definition = OBSERVATION_DEFINITIONS[0]

    with pytest.raises(FrozenInstanceError):

        definition.field_name = "modified"


# =========================================================
# B. Supported parameter mapping
# =========================================================

@pytest.mark.parametrize(
    "code,unit_code,unit_text,"
    "field,unit,source",
    EXPECTED_MAPPINGS,
)
def test_supported_observation_mapping(
    observation,
    code,
    unit_code,
    unit_text,
    field,
    unit,
    source,
):

    observation["observation_code"] = code

    observation["units_code"] = unit_code

    observation["units_text"] = unit_text

    result = map_observation(observation)

    assert result is not None

    assert result.field_name == field

    assert result.unit == unit

    assert result.measurement_source == source

    assert result.observation_code == code

    assert result.value == Decimal("80")

    assert result.observed_at == (
        observation["observed_at"]
    )


# =========================================================
# C. Unknown codes and coding systems
# =========================================================

@pytest.mark.parametrize(
    "coding_system,code",
    [
        ("MDC", "UNKNOWN"),
        ("LOINC", "147842"),
        (None, "147842"),
        ("mdc", "147842"),
        ("MDC", None),
    ],
)
def test_unknown_observation_definition(
    coding_system,
    code,
):

    assert get_observation_definition(
        coding_system,
        code,
    ) is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("observation_code", "UNKNOWN"),
        ("coding_system", "LOINC"),
        ("coding_system", None),
    ],
)
def test_unsupported_observation_excluded(
    observation,
    field,
    value,
):

    observation[field] = value

    assert map_observation(observation) is None


def test_display_text_does_not_override_code(
    observation,
):

    observation["observation_code"] = "UNKNOWN"

    observation["observation_text"] = (
        "MDC_ECG_HEART_RATE"
    )

    assert map_observation(observation) is None


# =========================================================
# D. Units validation
# =========================================================

@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "266016",
        "UNKNOWN",
    ],
)
def test_invalid_units_code_excluded(
    observation,
    value,
):

    observation["units_code"] = value

    assert map_observation(observation) is None


def test_conflicting_units_description_excluded(
    observation,
):

    observation["units_text"] = (
        "MDC_DIM_PERCENT"
    )

    assert map_observation(observation) is None


@pytest.mark.parametrize(
    "value",
    [None, ""],
)
def test_missing_units_description_allowed(
    observation,
    value,
):

    observation["units_text"] = value

    assert map_observation(observation) is not None


# =========================================================
# E. Observation type and status
# =========================================================

@pytest.mark.parametrize(
    "value",
    ["ST", "CE", "SN", "ED", None],
)
def test_non_numeric_observation_excluded(
    observation,
    value,
):

    observation["value_type"] = value

    assert map_observation(observation) is None


@pytest.mark.parametrize(
    "value",
    ["X", "P", "C", "D", "W", None, ""],
)
def test_unsupported_result_status_excluded(
    observation,
    value,
):

    observation["result_status"] = value

    assert map_observation(observation) is None


# =========================================================
# F. Numeric values
# =========================================================

@pytest.mark.parametrize(
    "value",
    [
        None,
        "80",
        80,
        80.0,
        True,
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
    ],
)
def test_invalid_numeric_value_excluded(
    observation,
    value,
):

    observation["value_numeric"] = value

    assert map_observation(observation) is None


@pytest.mark.parametrize(
    "value",
    [
        Decimal("0"),
        Decimal("-2"),
        Decimal("36.80"),
        Decimal("123.456"),
    ],
)
def test_numeric_value_preserved(
    observation,
    value,
):

    observation["value_numeric"] = value

    result = map_observation(observation)

    assert result is not None

    assert result.value == value


def test_missing_numeric_not_reconstructed_from_raw(
    observation,
):

    observation["value_numeric"] = None

    observation["value_raw"] = "80"

    assert map_observation(observation) is None


# =========================================================
# G. Timestamp validation
# =========================================================

@pytest.mark.parametrize(
    "value",
    [
        None,
        "2026-12-07T09:00:00+07:00",
        datetime(2026, 12, 7, 9, 0),
    ],
)
def test_invalid_timestamp_excluded(
    observation,
    value,
):

    observation["observed_at"] = value

    assert map_observation(observation) is None


# =========================================================
# H. Observation identity and provenance
# =========================================================

@pytest.mark.parametrize(
    "value",
    [None, 0, -1, "1", True],
)
def test_invalid_observation_id_excluded(
    observation,
    value,
):

    observation["observation_id"] = value

    assert map_observation(observation) is None


def test_measurement_provenance_preserved(
    observation,
):

    location_id = uuid4()

    observation["sub_id"] = "1.2.3"

    observation["equipment_instance_id"] = (
        "SYNTHETIC-MONITOR-001"
    )

    observation[
        "resolved_admission_location_id"
    ] = location_id

    result = map_observation(observation)

    assert result.sub_id == "1.2.3"

    assert result.equipment_instance_id == (
        "SYNTHETIC-MONITOR-001"
    )

    assert result.resolved_admission_location_id == (
        str(location_id)
    )


def test_missing_location_remains_unresolved(
    observation,
):

    result = map_observation(observation)

    assert result is not None

    assert result.resolved_admission_location_id is None


def test_mapper_does_not_mutate_input(
    observation,
):

    original = observation.copy()

    map_observation(observation)

    assert observation == original

# =========================================================
# I. Mindray result-status compatibility
# =========================================================

@pytest.mark.parametrize(
    "status,confirmed",
    [
        ("F", True),
        ("R", False),
    ],
)
def test_mindray_valid_result_status(
    observation,
    status,
    confirmed,
):

    observation["result_status"] = status

    result = map_observation(observation)

    assert result is not None

    assert result.result_status == status

    assert result.confirmed_by_user is confirmed


@pytest.mark.parametrize(
    "status",
    ["F", "R"],
)
@pytest.mark.parametrize(
    "flags",
    [
        "DEMO",
        "INV",
        "DEMO~INV",
        "INV~DEMO",
    ],
)
def test_demo_and_invalid_observations_excluded(
    observation,
    status,
    flags,
):

    observation["result_status"] = status

    observation["abnormal_flags"] = flags

    assert map_observation(observation) is None


@pytest.mark.parametrize(
    "flags",
    [
        None,
        "",
        "H",
        "L",
    ],
)
def test_non_exclusion_flags_preserved(
    observation,
    flags,
):

    observation["result_status"] = "R"

    observation["abnormal_flags"] = flags

    assert map_observation(observation) is not None