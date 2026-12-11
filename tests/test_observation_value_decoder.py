
from decimal import Decimal

import pytest

from app.observations.value_decoder import (
    CodedValue,
    decode_observation_value,
)


# =========================================================
# Numerical values
# =========================================================

@pytest.mark.parametrize(
    "raw_value,expected",
    [
        ("80", Decimal("80")),
        ("36.8", Decimal("36.8")),
        ("0.075", Decimal("0.075")),
        ("0", Decimal("0")),
        ("-5", Decimal("-5")),
        ("+12.5", Decimal("12.5")),
        (".5", Decimal("0.5")),
        ("12.", Decimal("12")),
        ("0005", Decimal("5")),
        ("0.000001", Decimal("0.000001")),
    ],
)
def test_valid_numeric_values(
    raw_value,
    expected,
):

    result = decode_observation_value(
        "NM",
        raw_value,
    )

    assert result.status == "decoded"

    assert result.value == expected

    assert isinstance(result.value, Decimal)

    assert result.raw_value == raw_value


@pytest.mark.parametrize(
    "raw_value",
    [
        "NaN",
        "Infinity",
        "-Infinity",
        "abc",
        "120/80",
        "1,000",
        "1.2.3",
        "12 mg",
        " 80",
        "80 ",
        "1e3",
        "--5",
        ".",
        " ",
        "１２３",
    ],
)
def test_invalid_numeric_values(raw_value):

    result = decode_observation_value(
        "NM",
        raw_value,
    )

    assert result.status == "invalid"

    assert result.value is None

    assert result.raw_value == raw_value


# =========================================================
# Text values
# =========================================================

@pytest.mark.parametrize(
    "raw_value",
    [
        "Noradrenaline",
        "Dopamine",
        "NaCl 0.9%",
        "5 mg/mL",
        "Synthetic drug name",
        "  Original text  ",
    ],
)
def test_valid_text_values(raw_value):

    result = decode_observation_value(
        "ST",
        raw_value,
    )

    assert result.status == "decoded"

    assert result.value == raw_value


@pytest.mark.parametrize(
    "raw_value",
    [
        " ",
        "\n",
        "\x00",
        "Drug\rName",
        "Drug\x7fName",
        "Drug^Name",
    ],
)
def test_invalid_text_values(raw_value):

    result = decode_observation_value(
        "ST",
        raw_value,
    )

    assert result.status == "invalid"

    assert result.value is None


# =========================================================
# Coded values
# =========================================================

def test_decode_cne():

    result = decode_observation_value(
        "CNE",
        "MODE01^Synthetic mode^99MNDRY",
    )

    assert result.status == "decoded"

    assert isinstance(result.value, CodedValue)

    assert result.value.identifier == "MODE01"

    assert result.value.text == "Synthetic mode"

    assert result.value.coding_system == "99MNDRY"


def test_decode_cne_without_description():

    result = decode_observation_value(
        "CNE",
        "MODE01^^99MNDRY",
    )

    assert result.status == "decoded"

    assert result.value.identifier == "MODE01"

    assert result.value.text is None


def test_decode_alternate_coding():

    result = decode_observation_value(
        "CNE",
        (
            "MODE01^Primary description^99MNDRY"
            "^ALT01^Alternate description^MDC"
        ),
    )

    assert result.status == "decoded"

    assert result.value.alternate_identifier == (
        "ALT01"
    )

    assert result.value.alternate_text == (
        "Alternate description"
    )

    assert (
        result.value.alternate_coding_system
        == "MDC"
    )


def test_decode_coding_versions_and_original_text():

    result = decode_observation_value(
        "CNE",
        (
            "CODE01^Description^99MNDRY"
            "^^^"
            "^1.0"
            "^"
            "^Original description"
        ),
    )

    assert result.status == "decoded"

    assert result.value.coding_system_version == (
        "1.0"
    )

    assert result.value.original_text == (
        "Original description"
    )


@pytest.mark.parametrize(
    "raw_value",
    [
        "MODE01",
        "MODE01^Description",
        "^Description^99MNDRY",
        "^Description",
        "MODE01^Description^",
        " MODE01^Description^99MNDRY",
        "MODE01^Description^99MNDRY ",
        "MODE01^Description^99MNDRY^ALT01",
        "MODE01^Description^99MNDRY^^^MDC",
        "^^^^^^^^^EXTRA",
    ],
)
def test_invalid_cne(raw_value):

    result = decode_observation_value(
        "CNE",
        raw_value,
    )

    assert result.status == "invalid"

    assert result.value is None


# =========================================================
# CWE preparation for future alarm integration
# =========================================================

def test_decode_cwe_alarm():

    result = decode_observation_value(
        "CWE",
        (
            "196652"
            "^MDC_EVT_HI_VAL_GT_LIM"
            "^MDC"
        ),
    )

    assert result.status == "decoded"

    assert result.value.identifier == "196652"

    assert result.value.coding_system == "MDC"


def test_decode_cwe_uncoded_text():

    result = decode_observation_value(
        "CWE",
        "^Uncoded observation",
    )

    assert result.status == "decoded"

    assert result.value.identifier is None

    assert result.value.text == (
        "Uncoded observation"
    )

    assert result.value.coding_system is None


def test_cne_rejects_uncoded_text():

    result = decode_observation_value(
        "CNE",
        "^Uncoded observation",
    )

    assert result.status == "invalid"


# =========================================================
# Missing, invalid and unsupported representations
# =========================================================

@pytest.mark.parametrize(
    "value_type,raw_value",
    [
        ("NM", None),
        ("NM", ""),
        ("ST", None),
        ("CNE", ""),
    ],
)
def test_missing_values(
    value_type,
    raw_value,
):

    result = decode_observation_value(
        value_type,
        raw_value,
    )

    assert result.status == "missing"

    assert result.value is None


@pytest.mark.parametrize(
    "value_type,raw_value",
    [
        ("NM", "80"),
        ("NM", ""),
        ("ST", "Synthetic drug"),
        ("CNE", "CODE01^Description^99MNDRY"),
    ],
)
def test_invalid_result_status(
    value_type,
    raw_value,
):

    result = decode_observation_value(
        value_type,
        raw_value,
        result_status="X",
    )

    assert result.status == "invalid"

    assert result.reason == (
        "invalid_result_status"
    )

    assert result.value is None


@pytest.mark.parametrize(
    "value_type",
    [
        "NA",
        "UNKNOWN",
        "nm",
    ],
)
def test_unsupported_value_types(value_type):

    result = decode_observation_value(
        value_type,
        "123",
    )

    assert result.status == "unsupported"

    assert result.value is None


@pytest.mark.parametrize(
    "value_type",
    [
        None,
        "",
    ],
)
def test_missing_value_type(value_type):

    result = decode_observation_value(
        value_type,
        "80",
    )

    assert result.status == "invalid"

    assert result.reason == "missing_value_type"


@pytest.mark.parametrize(
    "raw_value",
    [
        80,
        Decimal("80"),
        [],
        {},
    ],
)
def test_invalid_raw_representation(raw_value):

    result = decode_observation_value(
        "NM",
        raw_value,
    )

    assert result.status == "invalid"


def test_unsupported_repeated_value():

    result = decode_observation_value(
        "NM",
        "80~85",
    )

    assert result.status == "unsupported"

    assert result.reason == (
        "repeated_value_not_supported"
    )


def test_unsupported_escaped_value():

    result = decode_observation_value(
        "ST",
        r"Drug\F\Name",
    )

    assert result.status == "unsupported"

    assert result.raw_value == r"Drug\F\Name"

    assert result.reason == (
        "escaped_value_not_supported"
    )


def test_custom_component_separator():

    result = decode_observation_value(
        "CNE",
        "MODE01$Synthetic mode$99MNDRY",
        component_separator="$",
    )

    assert result.status == "decoded"

    assert result.value.identifier == "MODE01"

    assert result.value.coding_system == "99MNDRY"


def test_custom_repetition_separator():

    result = decode_observation_value(
        "NM",
        "80%85",
        repetition_separator="%",
    )

    assert result.status == "unsupported"


def test_conflicting_delimiters():

    result = decode_observation_value(
        "NM",
        "80",
        component_separator="^",
        repetition_separator="^",
    )

    assert result.status == "invalid"

    assert result.reason == "invalid_delimiters"


def test_zero_is_not_missing():

    result = decode_observation_value(
        "NM",
        "0",
    )

    assert result.status == "decoded"

    assert result.value == Decimal("0")
