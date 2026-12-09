
from decimal import Decimal

import pytest

from scripts.send_test_oru import (
    build_oru_message,
    SYNTHETIC_CONTAINMENT_PATHS,
    SYNTHETIC_EQUIPMENT_ID,
)

from app.integration.parser import (
    parse_hl7_message,
)

from app.observations.value_interpreter import (
    interpret_observation_value,
)

from app.mapping.observation_source_mapper import (
    resolve_observation_source,
)


def make_message(
    profile="icu",
    result_status="F",
    **overrides,
):

    return build_oru_message(

        control_id="STRICT-TEST-001",

        observation_time="20261209090000+0700",

        bed="BED01",

        profile=profile,

        result_status=result_status,

        **overrides,
    )


def get_obx_fields(message):

    return [

        segment.split("|")

        for segment in message.split("\r")

        if segment.startswith("OBX|")
    ]


# =========================================================
# Synthetic observation profiles
# =========================================================

@pytest.mark.parametrize(
    "profile,expected_count",
    [
        ("basic", 3),
        ("icu", 8),
    ],
)
def test_observation_profiles(
    profile,
    expected_count,
):

    message = make_message(
        profile=profile
    )

    observations = get_obx_fields(message)

    assert len(observations) == (
        expected_count
    )


def test_updated_respiratory_rate_code():

    observations = get_obx_fields(
        make_message()
    )

    codes = {

        observation[3].split("^")[0]

        for observation in observations
    }

    assert "151578" in codes

    assert "151562" not in codes


# =========================================================
# Containment paths
# =========================================================

def test_all_observations_have_containment():

    observations = get_obx_fields(
        make_message()
    )

    for observation in observations:

        code = observation[3].split("^")[0]

        assert observation[4] == (
            SYNTHETIC_CONTAINMENT_PATHS[code]
        )


def test_all_icu_sources_are_recognized():

    observations = get_obx_fields(
        make_message()
    )

    for observation in observations:

        code, _, system = (
            observation[3].split("^")
        )

        source = resolve_observation_source(
            system,
            code,
            observation[4],
        )

        assert source is not None


# =========================================================
# Units
# =========================================================

def test_all_unit_coding_systems_are_mdc():

    observations = get_obx_fields(
        make_message()
    )

    for observation in observations:

        unit = observation[6].split("^")

        assert len(unit) == 3

        assert unit[2] == "MDC"


# =========================================================
# Equipment identity
# =========================================================

def test_first_obx_contains_equipment_identity():

    observations = get_obx_fields(
        make_message()
    )

    expected = (

        f"{SYNTHETIC_EQUIPMENT_ID}"

        f"^^{SYNTHETIC_EQUIPMENT_ID}"

        "^EUI-64"
    )

    assert observations[0][18] == expected


def test_equipment_id_not_repeated():

    observations = get_obx_fields(
        make_message()
    )

    for observation in observations[1:]:

        assert (

            len(observation) <= 18

            or observation[18] == ""

        )


def test_parser_resolves_equipment_inheritance():

    parsed = parse_hl7_message(
        make_message()
    )

    observations = parsed[
        "observation_groups"
    ][0]["observations"]

    assert observations[0][
        "equipment_resolution_status"
    ] == "explicit"

    for observation in observations:

        assert observation[
            "resolved_equipment_instance_id"
        ] == SYNTHETIC_EQUIPMENT_ID

    for observation in observations[1:]:

        assert observation[
            "equipment_resolution_status"
        ] == "inherited"


# =========================================================
# Observation method
# =========================================================

def test_nibp_is_aperiodic():

    observations = get_obx_fields(
        make_message()
    )

    for observation in observations:

        code = observation[3].split("^")[0]

        if code in (
            "150021",
            "150022",
            "150023",
        ):

            assert observation[17] == (
                "^APERIODIC"
            )


# =========================================================
# Value decoding
# =========================================================

@pytest.mark.parametrize(
    "status",
    ["F", "R"],
)
def test_all_valid_observations_decode(status):

    parsed = parse_hl7_message(
        make_message(
            result_status=status
        )
    )

    observations = parsed[
        "observation_groups"
    ][0]["observations"]

    delimiters = parsed[
        "metadata"
    ]["delimiters"]

    for observation in observations:

        decoded = interpret_observation_value(
            observation,
            delimiters,
        )

        assert decoded.status == "decoded"

        assert isinstance(
            decoded.value,
            Decimal,
        )


def test_invalid_observation_wire_format():

    observations = get_obx_fields(
        make_message(
            result_status="X"
        )
    )

    for observation in observations:

        assert observation[2] == ""

        assert observation[5] == ""

        assert observation[11] == "X"

        # Clinical identity remains present.

        assert observation[3]

        assert observation[4]


def test_invalid_observations_remain_invalid():

    parsed = parse_hl7_message(
        make_message(
            result_status="X"
        )
    )

    observations = parsed[
        "observation_groups"
    ][0]["observations"]

    delimiters = parsed[
        "metadata"
    ]["delimiters"]

    assert len(observations) == 8

    for observation in observations:

        decoded = interpret_observation_value(
            observation,
            delimiters,
        )

        assert decoded.status == "invalid"

        assert decoded.reason == (
            "invalid_result_status"
        )


# =========================================================
# Measurement overrides
# =========================================================

def test_respiratory_rate_override():

    message = make_message(

        measurement_values={
            "respiratory_rate": "24",
        },
    )

    observations = get_obx_fields(message)

    respiration = next(

        observation

        for observation in observations

        if observation[3].startswith(
            "151578^"
        )
    )

    assert respiration[5] == "24"
