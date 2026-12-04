
from datetime import date, datetime

import pytest

from app.outbound.hl7_utils import (
    escape_hl7,
    format_hl7_datetime,
    format_hl7_date,
    build_components,
    build_segment,
)


def test_escape_hl7():

    assert escape_hl7(
        "A|B^C~D&E\\F"
    ) == (
        "A\\F\\B\\S\\C\\R\\D\\T\\E\\E\\F"
    )


def test_escape_none():

    assert escape_hl7(None) == ""


@pytest.mark.parametrize(
    "value",
    [
        "Patient\rPID",
        "Patient\nPID",
        "Patient\x0b",
        "Patient\x1c",
    ],
)
def test_reject_control_characters(value):

    with pytest.raises(ValueError):

        escape_hl7(value)


def test_format_datetime_positive_offset():

    assert format_hl7_datetime(
        "2026-12-04T08:00:00+07:00"
    ) == "20261204080000+0700"


def test_format_datetime_utc():

    assert format_hl7_datetime(
        "2026-12-04T01:00:00Z"
    ) == "20261204010000+0000"


def test_reject_naive_datetime():

    with pytest.raises(ValueError):

        format_hl7_datetime(
            datetime(2026, 12, 4, 8, 0)
        )


def test_format_date():

    assert format_hl7_date(
        date(2000, 5, 20)
    ) == "20000520"


def test_format_date_string():

    assert format_hl7_date(
        "2000-05-20"
    ) == "20000520"


def test_build_identifier_components():

    result = build_components(
        "000123",
        None,
        None,
        "HOSPITAL01",
        "PI",
    )

    assert result == (
        "000123^^^HOSPITAL01^PI"
    )


def test_build_location_components():

    result = build_components(
        "ICU",
        None,
        "BED03",
        "HOSPITAL01",
    )

    assert result == (
        "ICU^^BED03^HOSPITAL01"
    )


def test_build_components_escape_values():

    result = build_components(
        "Ali & Ahmad",
        "Test^Name",
    )

    assert result == (
        "Ali \\T\\ Ahmad^Test\\S\\Name"
    )


def test_build_pid_segment():

    result = build_segment(
        "PID",
        {
            3: "000123^^^HOSPITAL01^PI",
            5: "Test Patient",
            7: "20000520",
            8: "M",
        },
    )

    assert result == (
        "PID|||000123^^^HOSPITAL01^PI"
        "||Test Patient||20000520|M"
    )

    fields = result.split("|")

    assert fields[3] == (
        "000123^^^HOSPITAL01^PI"
    )

    assert fields[5] == "Test Patient"
    assert fields[7] == "20000520"
    assert fields[8] == "M"


def test_build_pv1_field_positions():

    result = build_segment(
        "PV1",
        {
            2: "I",
            3: "ICU^ICU01^BED03^HOSPITAL01",
            19: "REG001",
            44: "20261204080000+0700",
        },
    )

    fields = result.split("|")

    assert fields[2] == "I"
    assert fields[3] == (
        "ICU^ICU01^BED03^HOSPITAL01"
    )
    assert fields[19] == "REG001"
    assert fields[44] == "20261204080000+0700"


def test_msh_requires_dedicated_builder():

    with pytest.raises(ValueError):

        build_segment(
            "MSH",
            {3: "CIS"},
        )


def test_invalid_field_position():

    with pytest.raises(ValueError):

        build_segment(
            "PID",
            {0: "INVALID"},
        )


def test_unescaped_separator_rejected():

    with pytest.raises(ValueError):

        build_segment(
            "PID",
            {5: "Patient|Name"},
        )
