
import json

import pytest

from app.observations.value_interpreter import (
    DEFAULT_DELIMITERS,
    valid_delimiters,
    interpret_observation_value,
    prepare_decoded_observation,
)


def make_observation(
    value_type,
    value,
    status="R",
):

    return {
        "value_type": value_type,
        "value": value,
        "status": status,
    }


# =========================================================
# Numeric and text serialization
# =========================================================

@pytest.mark.parametrize(
    "value,expected",
    [
        ("80", "80"),
        ("36.80", "36.80"),
        ("0.075", "0.075"),
        ("0", "0"),
        ("0.000001", "0.000001"),
    ],
)
def test_prepare_numeric(value, expected):

    result = prepare_decoded_observation(
        make_observation("NM", value)
    )

    assert result[
        "value_decode_status"
    ] == "decoded"

    assert result[
        "value_decode_reason"
    ] is None

    assert json.loads(
        result["value_decoded"]
    ) == {
        "number": expected,
    }


@pytest.mark.parametrize(
    "value",
    [
        "Noradrenaline",
        "NaCl 0.9%",
        "  Original text  ",
        "Obat sintetik",
    ],
)
def test_prepare_text(value):

    result = prepare_decoded_observation(
        make_observation("ST", value)
    )

    assert result[
        "value_decode_status"
    ] == "decoded"

    assert json.loads(
        result["value_decoded"]
    ) == {
        "text": value,
    }


# =========================================================
# Coded value serialization
# =========================================================

@pytest.mark.parametrize(
    "value_type",
    ["CNE", "CWE"],
)
def test_prepare_coded_value(value_type):

    result = prepare_decoded_observation(
        make_observation(
            value_type,
            "CODE01^Synthetic code^99MNDRY",
        )
    )

    assert result[
        "value_decode_status"
    ] == "decoded"

    payload = json.loads(
        result["value_decoded"]
    )

    assert payload["identifier"] == "CODE01"

    assert payload["text"] == "Synthetic code"

    assert payload["coding_system"] == "99MNDRY"

    assert payload[
        "alternate_identifier"
    ] is None


# =========================================================
# Structured numeric serialization
# =========================================================

def test_prepare_structured_numeric():

    result = prepare_decoded_observation(
        make_observation(
            "SN",
            "^1^:^2.50",
        )
    )

    assert result[
        "value_decode_status"
    ] == "decoded"

    assert json.loads(
        result["value_decoded"]
    ) == {
        "comparator": None,
        "first_number": "1",
        "separator": ":",
        "second_number": "2.50",
    }


# =========================================================
# Non-decodable observations
# =========================================================

@pytest.mark.parametrize(
    "value_type,value,status,expected,reason",
    [
        (
            "NM", "", "R",
            "missing", "empty_value",
        ),
        (
            "NM", "NaN", "R",
            "invalid", "invalid_value_format",
        ),
        (
            "NM", "80", "X",
            "invalid", "invalid_result_status",
        ),
        (
            "", "", "X",
            "invalid", "invalid_result_status",
        ),
        (
            "NA", "120^125^130", "R",
            "unsupported", "unsupported_value_type",
        ),
        (
            "ST", r"Drug\F\Name", "R",
            "unsupported",
            "escaped_value_not_supported",
        ),
        (
            "NM", "80~85", "R",
            "unsupported",
            "repeated_value_not_supported",
        ),
        (
            "ST", "Drug&Name", "R",
            "unsupported",
            "subcomponent_value_not_supported",
        ),
        (
            "ST", "Drug|Name", "R",
            "invalid",
            "unexpected_field_separator",
        ),
    ],
)
def test_prepare_non_decodable_value(
    value_type,
    value,
    status,
    expected,
    reason,
):

    result = prepare_decoded_observation(
        make_observation(
            value_type,
            value,
            status,
        )
    )

    assert result[
        "value_decode_status"
    ] == expected

    assert result[
        "value_decode_reason"
    ] == reason

    assert result["value_decoded"] is None


# =========================================================
# Delimiter validation
# =========================================================

def test_default_delimiters():

    assert valid_delimiters(
        DEFAULT_DELIMITERS
    )


@pytest.mark.parametrize(
    "delimiters",
    [
        {},
        [],
        {"component": "^"},
        {
            **DEFAULT_DELIMITERS,
            "field": "^",
        },
        {
            **DEFAULT_DELIMITERS,
            "component": "^^",
        },
        {
            **DEFAULT_DELIMITERS,
            "component": "A",
        },
        {
            **DEFAULT_DELIMITERS,
            "escape": "\n",
        },
    ],
)
def test_invalid_delimiters(delimiters):

    assert not valid_delimiters(
        delimiters
    )

    result = prepare_decoded_observation(
        make_observation("NM", "80"),
        delimiters,
    )

    assert result[
        "value_decode_status"
    ] == "invalid"

    assert result[
        "value_decode_reason"
    ] == "invalid_delimiters"


# =========================================================
# Custom message delimiters
# =========================================================

def test_custom_component_separator():

    delimiters = {
        **DEFAULT_DELIMITERS,
        "component": "$",
    }

    result = prepare_decoded_observation(
        make_observation(
            "SN",
            "$1$:$2",
        ),
        delimiters,
    )

    assert result[
        "value_decode_status"
    ] == "decoded"

    payload = json.loads(
        result["value_decoded"]
    )

    assert payload["first_number"] == "1"

    assert payload["second_number"] == "2"


def test_custom_coded_separator():

    delimiters = {
        **DEFAULT_DELIMITERS,
        "component": "$",
    }

    result = prepare_decoded_observation(
        make_observation(
            "CNE",
            "CODE01$Description$99MNDRY",
        ),
        delimiters,
    )

    assert result[
        "value_decode_status"
    ] == "decoded"

    assert json.loads(
        result["value_decoded"]
    )["identifier"] == "CODE01"


def test_custom_repetition_separator():

    delimiters = {
        **DEFAULT_DELIMITERS,
        "repetition": "%",
    }

    result = interpret_observation_value(
        make_observation("NM", "80%85"),
        delimiters,
    )

    assert result.status == "unsupported"

    assert result.reason == (
        "repeated_value_not_supported"
    )


def test_original_observation_is_not_modified():

    observation = make_observation(
        "SN",
        "^1^:^2",
    )

    original = observation.copy()

    prepare_decoded_observation(
        observation
    )

    assert observation == original
