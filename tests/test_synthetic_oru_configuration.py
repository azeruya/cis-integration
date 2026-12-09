import pytest

from scripts.send_test_oru import (
    build_oru_message,
)


def build_message(**overrides):

    arguments = {
        "control_id": "CONFIG-TEST-001",
        "observation_time": (
            "20261208090000+0700"
        ),
        "bed": "TEST-BED01",
        "mrn": "TEST-MRN-001",
        "visit_number": "TEST-REG-001",
        "profile": "icu",
        "result_status": "R",
    }

    arguments.update(overrides)

    return build_oru_message(**arguments)


def extract_segment(payload, name):

    return next(
        segment.split("|")

        for segment in payload.split("\r")

        if segment.startswith(name + "|")
    )


def test_default_configuration_preserved():

    payload = build_message()

    msh = extract_segment(payload, "MSH")
    pid = extract_segment(payload, "PID")
    pv1 = extract_segment(payload, "PV1")

    assert msh[2] == "Mindray"

    assert msh[3] == "HOSPITAL01"

    assert msh[5] == "HOSPITAL01"

    assert pid[3] == (
        "TEST-MRN-001^^^HOSPITAL01^PI"
    )

    assert pv1[3] == (
        "ICU^ICU01^TEST-BED01^HOSPITAL01"
    )


def test_custom_uat_configuration():

    payload = build_message(
        sender_application="Mindray",
        sender_facility="SYNTHETIC-UAT-GATEWAY",
        receiving_facility="1371010",
        assigning_authority="1371010",
        identifier_type="PI",
        facility_code="1371010",
        department_code="ICU",
        room_code="UAT-ROOM01",
    )

    msh = extract_segment(payload, "MSH")
    pid = extract_segment(payload, "PID")
    pv1 = extract_segment(payload, "PV1")

    assert msh[2] == "Mindray"

    assert msh[3] == (
        "SYNTHETIC-UAT-GATEWAY"
    )

    assert msh[5] == "1371010"

    assert pid[3] == (
        "TEST-MRN-001^^^1371010^PI"
    )

    assert pv1[3] == (
        "ICU^UAT-ROOM01^TEST-BED01^1371010"
    )

    assert pv1[19] == "TEST-REG-001"


@pytest.mark.parametrize(
    "field",
    [
        "sender_application",
        "sender_facility",
        "receiving_facility",
        "assigning_authority",
        "identifier_type",
        "facility_code",
        "department_code",
        "room_code",
    ],
)
@pytest.mark.parametrize(
    "value",
    [
        "",
        "INVALID|CODE",
        "INVALID^CODE",
        "INVALID~CODE",
        "INVALID\nCODE",
    ],
)
def test_invalid_configuration_rejected(
    field,
    value,
):

    with pytest.raises(
        ValueError,
        match="Invalid synthetic identifier",
    ):

        build_message(
            **{field: value}
        )


def test_custom_configuration_preserves_icu_profile():

    payload = build_message(
        facility_code="1371010",
        assigning_authority="1371010",
    )

    observations = [
        segment
        for segment in payload.split("\r")
        if segment.startswith("OBX|")
    ]

    assert len(observations) == 8

    for segment in observations:

        fields = segment.split("|")

        assert fields[11] == "R"