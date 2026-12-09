
from pathlib import Path

import pytest

from app.integration.parser import (
    parse_hl7_message,
)


FIXTURE_DIRECTORY = (

    Path(__file__).resolve().parent

    / "fixtures"

    / "mindray"
)

EQUIPMENT_ID = "661000049B000205"


# =========================================================
# Load human-readable HL7 fixture
# =========================================================

def load_fixture(filename):

    path = FIXTURE_DIRECTORY / filename

    content = path.read_text(
        encoding="utf-8"
    )

    segments = content.splitlines()

    assert segments

    assert all(
        segment
        for segment in segments
    )

    return "\r".join(segments) + "\r"


def parse_fixture(filename):

    parsed = parse_hl7_message(
        load_fixture(filename)
    )

    assert parsed is not None

    return parsed


def get_observations(filename):

    parsed = parse_fixture(filename)

    assert len(
        parsed["observation_groups"]
    ) == 1

    return parsed[
        "observation_groups"
    ][0]["observations"]


def observation_code(observation):

    return observation[
        "observation_id_components"
    ]["identifier"]


def get_metrics(observations):

    return [

        observation

        for observation in observations

        if not observation[
            "sub_id"
        ].endswith(".0")
    ]


# =========================================================
# Basic parsing and observation counts
# =========================================================

@pytest.mark.parametrize(

    "filename,expected_count",

    [

        (
            "continuous_single_probe.hl7",
            4,
        ),

        (
            "continuous_dual_probe.hl7",
            6,
        ),

        (
            "continuous_extended_metrics.hl7",
            9,
        ),

        (
            "invalid_metric.hl7",
            4,
        ),

        (
            "missing_equipment.hl7",
            4,
        ),
    ],
)
def test_fixture_observation_count(
    filename,
    expected_count,
):

    observations = get_observations(
        filename
    )

    assert len(observations) == (
        expected_count
    )


# =========================================================
# Structural containment
# =========================================================

def test_device_root_is_structural():

    observations = get_observations(
        "continuous_single_probe.hl7"
    )

    root = observations[0]

    assert observation_code(root) == (
        "69965"
    )

    assert root["sub_id"] == "1.0.0.0"

    assert root["status"] == "X"

    assert not root["value_type"]

    assert not root["value"]

    assert not root["timestamp"]


def test_temperature_hierarchy():

    observations = get_observations(
        "continuous_single_probe.hl7"
    )

    assert [

        observation["sub_id"]

        for observation in observations

    ] == [

        "1.0.0.0",

        "1.2.0.0",

        "1.2.1.0",

        "1.2.1.150344",
    ]


# =========================================================
# Equipment identity inheritance
# =========================================================

@pytest.mark.parametrize(

    "filename",

    [

        "continuous_single_probe.hl7",

        "continuous_dual_probe.hl7",

        "continuous_extended_metrics.hl7",

        "invalid_metric.hl7",
    ],
)
def test_equipment_inherited_from_structural_root(
    filename,
):

    observations = get_observations(
        filename
    )

    root = observations[0]

    assert root[
        "equipment_resolution_status"
    ] == "explicit"

    assert root[
        "resolved_equipment_instance_id"
    ] == EQUIPMENT_ID

    for observation in observations[1:]:

        assert observation[
            "equipment_resolution_status"
        ] == "inherited"

        assert observation[
            "resolved_equipment_instance_id"
        ] == EQUIPMENT_ID


# =========================================================
# Temperature measurements
# =========================================================

def test_single_fahrenheit_measurement():

    observations = get_observations(
        "continuous_single_probe.hl7"
    )

    metrics = get_metrics(
        observations
    )

    assert len(metrics) == 1

    temperature = metrics[0]

    assert observation_code(
        temperature
    ) == "150344"

    assert temperature["value"] == "98.6"

    assert temperature[
        "unit_components"
    ]["identifier"] == "266560"

    assert temperature[
        "unit_components"
    ]["coding_system"] == "MDC"

    assert temperature["status"] == "R"


def test_dual_temperature_probe_identity():

    observations = get_observations(
        "continuous_dual_probe.hl7"
    )

    metrics = get_metrics(
        observations
    )

    assert len(metrics) == 2

    assert [

        observation_code(observation)

        for observation in metrics

    ] == [

        "150344",

        "150344",
    ]

    assert [

        observation["sub_id"]

        for observation in metrics

    ] == [

        "1.2.1.150344",

        "1.2.2.150344",
    ]


# =========================================================
# Extended metrics
# =========================================================

def test_supported_and_unsupported_metrics_preserved():

    observations = get_observations(
        "continuous_extended_metrics.hl7"
    )

    metrics = get_metrics(
        observations
    )

    assert {

        observation_code(observation)

        for observation in metrics

    } == {

        "150456",

        "149530",

        "150488",

        "151578",
    }


# =========================================================
# Invalid observation versus structural observation
# =========================================================

def test_invalid_metric_retains_clinical_identity():

    observations = get_observations(
        "invalid_metric.hl7"
    )

    metrics = get_metrics(
        observations
    )

    assert len(metrics) == 1

    measurement = metrics[0]

    assert observation_code(
        measurement
    ) == "150456"

    assert measurement[
        "sub_id"
    ] == "1.3.1.150456"

    assert measurement["status"] == "X"

    assert not measurement["value"]

    assert not measurement["value_type"]

    assert measurement["timestamp"]


# =========================================================
# Missing equipment identity
# =========================================================

def test_missing_equipment_is_not_invented():

    observations = get_observations(
        "missing_equipment.hl7"
    )

    for observation in observations:

        assert observation[
            "equipment_resolution_status"
        ] == "missing"

        assert observation[
            "resolved_equipment_instance_id"
        ] is None


# =========================================================
# Synthetic fixture processing mode
# =========================================================

@pytest.mark.parametrize(

    "filename",

    [

        "continuous_single_probe.hl7",

        "continuous_dual_probe.hl7",

        "continuous_extended_metrics.hl7",

        "invalid_metric.hl7",

        "missing_equipment.hl7",
    ],
)
def test_fixture_uses_test_processing_mode(
    filename,
):

    message = load_fixture(filename)

    msh = message.split("\r")[0].split("|")

    assert msh[10] == "T"

    assert msh[8] == "ORU^R01^ORU_R01"

    assert msh[11] == "2.6"
