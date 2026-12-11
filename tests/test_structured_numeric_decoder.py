
from decimal import Decimal

import pytest

from app.observations.value_decoder import (
    StructuredNumericValue,
    decode_structured_numeric,
    decode_observation_value,
)


# =========================================================
# Valid structured numeric ratios
# =========================================================

@pytest.mark.parametrize(
    "raw_value,first,second,display",
    [
        (
            "^1^:^2",
            "1", "2", "1:2",
        ),
        (
            "^1^:^1.5",
            "1", "1.5", "1:1.5",
        ),
        (
            "^2^:^1",
            "2", "1", "2:1",
        ),
        (
            "^0.5^:^2",
            "0.5", "2", "0.5:2",
        ),
        (
            "^1.25^:^2.50",
            "1.25", "2.50", "1.25:2.50",
        ),
        (
            "^0.075^:^0.125",
            "0.075", "0.125", "0.075:0.125",
        ),
    ],
)
def test_decode_valid_ratios(
    raw_value,
    first,
    second,
    display,
):

    result = decode_observation_value(
        "SN",
        raw_value,
    )

    assert result.status == "decoded"

    assert isinstance(
        result.value,
        StructuredNumericValue,
    )

    assert result.value.comparator is None

    assert result.value.first_number == (
        Decimal(first)
    )

    assert result.value.separator == ":"

    assert result.value.second_number == (
        Decimal(second)
    )

    assert result.value.display_value == display

    assert result.raw_value == raw_value


# =========================================================
# Malformed ratio representations
# =========================================================

@pytest.mark.parametrize(
    "raw_value",
    [
        "1:2",
        "1^:^2",
        "^1^:",
        "^1^:^",
        "^^:^2",
        "^abc^:^2",
        "^1^:^abc",
        "^NaN^:^2",
        "^1^:^Infinity",
        "^1e2^:^2",
        "^ 1^:^2",
        "^1^:^2 ",
        "^1^:^2^EXTRA",
        "^^^^",
    ],
)
def test_invalid_structured_numeric(raw_value):

    result = decode_observation_value(
        "SN",
        raw_value,
    )

    assert result.status == "invalid"

    assert result.value is None

    assert result.raw_value == raw_value


# =========================================================
# Unsupported structured numeric forms
# =========================================================

@pytest.mark.parametrize(
    "raw_value",
    [
        ">^1^:^2",
        "<^1^:^2",
        "=^1^:^2",
        "^1^-^2",
        "^1^/^2",
        "^1^+^2",
    ],
)
def test_unsupported_structured_numeric_forms(
    raw_value,
):

    result = decode_observation_value(
        "SN",
        raw_value,
    )

    assert result.status == "unsupported"

    assert result.reason == (
        "unsupported_structured_numeric_form"
    )

    assert result.value is None

    assert result.raw_value == raw_value


# =========================================================
# Missing and invalid observations
# =========================================================

@pytest.mark.parametrize(
    "raw_value",
    [
        None,
        "",
    ],
)
def test_missing_structured_numeric(raw_value):

    result = decode_observation_value(
        "SN",
        raw_value,
    )

    assert result.status == "missing"

    assert result.value is None


def test_invalid_result_status():

    result = decode_observation_value(
        "SN",
        "^1^:^2",
        result_status="X",
    )

    assert result.status == "invalid"

    assert result.reason == (
        "invalid_result_status"
    )

    assert result.value is None


@pytest.mark.parametrize(
    "status",
    ["F", "R"],
)
def test_valid_result_status(status):

    result = decode_observation_value(
        "SN",
        "^1^:^2",
        result_status=status,
    )

    assert result.status == "decoded"


# =========================================================
# Delimiter handling
# =========================================================

def test_custom_component_separator():

    result = decode_observation_value(
        "SN",
        "$1$:$2",
        component_separator="$",
    )

    assert result.status == "decoded"

    assert result.value.display_value == "1:2"


def test_repeated_structured_numeric():

    raw_value = "^1^:^2~^2^:^1"

    result = decode_observation_value(
        "SN",
        raw_value,
    )

    assert result.status == "unsupported"

    assert result.reason == (
        "repeated_value_not_supported"
    )

    assert result.raw_value == raw_value


def test_escaped_structured_numeric():

    result = decode_observation_value(
        "SN",
        r"^1^\S\^2",
    )

    assert result.status == "unsupported"

    assert result.reason == (
        "escaped_value_not_supported"
    )


# =========================================================
# Representation versus clinical validation
# =========================================================

@pytest.mark.parametrize(
    "raw_value,expected_display",
    [
        ("^0^:^2", "0:2"),
        ("^1^:^0", "1:0"),
        ("^-1^:^2", "-1:2"),
    ],
)
def test_decode_without_clinical_assumptions(
    raw_value,
    expected_display,
):

    result = decode_observation_value(
        "SN",
        raw_value,
    )

    # These values can be represented as numbers.
    # They are not necessarily valid clinical ratios.

    assert result.status == "decoded"

    assert (
        result.value.display_value
        == expected_display
    )


def test_ratio_is_not_converted_to_decimal():

    result = decode_observation_value(
        "SN",
        "^1^:^2",
    )

    assert isinstance(
        result.value,
        StructuredNumericValue,
    )

    assert not isinstance(
        result.value,
        Decimal,
    )


# =========================================================
# Direct decoder validation
# =========================================================

@pytest.mark.parametrize(
    "raw_value",
    [
        None,
        123,
        [],
        {},
    ],
)
def test_invalid_direct_decoder_input(raw_value):

    assert decode_structured_numeric(
        raw_value
    ) is None


@pytest.mark.parametrize(
    "separator",
    [
        None,
        "",
        "^^",
        ":",
    ],
)
def test_invalid_component_separator(separator):

    assert decode_structured_numeric(
        "^1^:^2",
        component_separator=separator,
    ) is None


def test_decode_ratio_from_parsed_hl7():

    from app.integration.parser import (
        parse_hl7_message,
    )

    message = "\r".join([
        (
            "MSH|^~\\&|Mindray|HOSPITAL01"
            "|CIS|HOSPITAL01|20261209090000+0700"
            "||ORU^R01^ORU_R01|RATIO001|T|2.6"
        ),

        "PID|||TEST001^^^HOSPITAL01^PI||Synthetic^Patient",

        "PV1||I|ICU^ROOM01^BED01",

        (
            "OBR|1|||182777000^monitoring of patient"
            "^SCT|||20261209090000+0700"
        ),

        (
            "OBX|1|SN|151832^MDC_RATIO_IE^MDC"
            "|1.14.1.151832"
            "|^1^:^2"
            "|262656^MDC_DIM_DIMLESS^MDC"
            "|||||R|||20261209090000+0700"
        ),

    ]) + "\r"

    parsed = parse_hl7_message(message)

    assert parsed is not None

    observation = parsed[
        "observation_groups"
    ][0]["observations"][0]

    assert observation["value_type"] == "SN"

    assert observation["value"] == "^1^:^2"

    assert observation[
        "observation_id_components"
    ]["identifier"] == "151832"

    result = decode_observation_value(
        observation["value_type"],
        observation["value"],
        result_status=observation["status"],
    )

    assert result.status == "decoded"

    assert result.value.first_number == (
        Decimal("1")
    )

    assert result.value.second_number == (
        Decimal("2")
    )

    assert result.value.display_value == "1:2"
