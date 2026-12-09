import pytest

from scripts.send_test_oru import (
    build_oru_message,
    SYNTHETIC_PARAMETER_CODES,
)


def build_message(**overrides):

    arguments = {
        "control_id": "VALUE-TEST-001",
        "observation_time": "20261208090000+0700",
        "bed": "TEST-BED01",
        "profile": "icu",
        "result_status": "R",
    }

    arguments.update(overrides)

    return build_oru_message(**arguments)


def extract_values(payload):

    values = {}

    for segment in payload.split("\r"):

        if not segment.startswith("OBX|"):

            continue

        fields = segment.split("|")

        code = fields[3].split("^")[0]

        values[code] = fields[5]

    return values


def test_default_measurement_values_preserved():

    values = extract_values(
        build_message()
    )

    assert values["147842"] == "80"

    assert values["150456"] == "98"

    assert values["150344"] == "36.8"

    assert len(values) == 8


@pytest.mark.parametrize(
    "field,code",
    SYNTHETIC_PARAMETER_CODES.items(),
)
def test_measurement_override(field, code):

    values = extract_values(
        build_message(
            measurement_values={
                field: "87.5"
            }
        )
    )

    assert values[code] == "87.5"


def test_multiple_measurement_overrides():

    values = extract_values(
        build_message(
            measurement_values={
                "heart_rate": 85,
                "spo2": 97,
                "temperature": "37.2",
            }
        )
    )

    assert values["147842"] == "85"

    assert values["150456"] == "97"

    assert values["150344"] == "37.2"

    assert values["150021"] == "120"


def test_zero_measurement_preserved():

    values = extract_values(
        build_message(
            measurement_values={
                "cvp": 0
            }
        )
    )

    assert values["150087"] == "0"


def test_negative_measurement_preserved():

    values = extract_values(
        build_message(
            measurement_values={
                "cvp": "-2"
            }
        )
    )

    assert values["150087"] == "-2"


@pytest.mark.parametrize(
    "value",
    [
        "",
        "abc",
        "NaN",
        "Infinity",
        "-Infinity",
        True,
        None,
        "80|INVALID",
        "80^INVALID",
        "80\nINVALID",
        "1e999999",
    ],
)
def test_invalid_measurement_override(value):

    with pytest.raises(ValueError):

        build_message(
            measurement_values={
                "heart_rate": value
            }
        )


def test_unknown_measurement_field_rejected():

    with pytest.raises(ValueError):

        build_message(
            measurement_values={
                "unknown": 80
            }
        )


def test_basic_profile_rejects_icu_only_override():

    with pytest.raises(
        ValueError,
        match="not available",
    ):

        build_message(
            profile="basic",
            measurement_values={
                "cvp": 8
            }
        )


def test_basic_profile_accepts_heart_rate_override():

    values = extract_values(
        build_message(
            profile="basic",
            measurement_values={
                "heart_rate": 85
            }
        )
    )

    assert len(values) == 3

    assert values["147842"] == "85"


def test_invalid_status_still_has_empty_value():

    values = extract_values(
        build_message(
            result_status="X",
            measurement_values={
                "heart_rate": 85
            }
        )
    )

    assert all(
        value == ""
        for value in values.values()
    )