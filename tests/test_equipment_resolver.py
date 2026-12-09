
import pytest

from app.integration.equipment_resolver import (
    parse_containment_path,
    parse_equipment_identity,
    resolve_equipment_identifiers,
)

from app.integration.parser import (
    parse_hl7_message,
)


EQUIPMENT_A = "661000049B000205"

EQUIPMENT_B = "F2196B04B109C902"


def make_identity(
    identifier,
    identifier_type="EUI-64",
    authority="",
    identifier_value=None,
):

    return {
        "identifier": identifier,
        "identifier_type": identifier_type,
        "assigning_authority": authority,
        "identifier_value": (
            identifier
            if identifier_value is None
            else identifier_value
        ),
    }


def make_observation(
    sub_id,
    identity=None,
):

    return {
        "sub_id": sub_id,

        "equipment_identifier": (
            "explicit"
            if identity is not None
            else ""
        ),

        "equipment_identifier_components": (
            identity or {}
        ),
    }


# =========================================================
# Containment parsing
# =========================================================

def test_parse_numeric_containment():

    result = parse_containment_path(
        "1.1.9.150021"
    )

    assert result == {
        "system_id": "1",
        "virtual_device_id": "1",
        "channel_id": "9",
        "metric_id": "150021",
        "extension_id": None,
        "channel_path": "1.1.9",
        "metric_path": "1.1.9.150021",
    }


def test_parse_structural_containment():

    result = parse_containment_path(
        "1.0.0.0"
    )

    assert result["system_id"] == "1"
    assert result["metric_id"] == "0"


def test_parse_waveform_metadata_containment():

    result = parse_containment_path(
        "1.6.1.131329.2"
    )

    assert result["extension_id"] == "2"

    assert result["metric_path"] == (
        "1.6.1.131329"
    )


def test_distinguish_temperature_channels():

    first = parse_containment_path(
        "1.2.1.150344"
    )

    second = parse_containment_path(
        "1.2.2.150344"
    )

    assert first["metric_id"] == (
        second["metric_id"]
    )

    assert first["channel_path"] != (
        second["channel_path"]
    )


@pytest.mark.parametrize(
    "sub_id",
    [
        None,
        "",
        123,
        "1",
        "1.2.3",
        "1.2.3.4.5.6",
        "1.A.3.4",
        "1.-2.3.4",
        "0.2.3.4",
        "1.2.3.4 ",
        "1..3.4",
        "1.2.3.4\n",
    ],
)
def test_invalid_containment(sub_id):

    assert parse_containment_path(
        sub_id
    ) is None


# =========================================================
# Equipment identity interpretation
# =========================================================

def test_parse_eui64():

    identity = parse_equipment_identity(
        make_identity(EQUIPMENT_A)
    )

    assert identity["identifier"] == EQUIPMENT_A

    assert identity[
        "identifier_type"
    ] == "EUI-64"


def test_normalize_eui64_case():

    identity = parse_equipment_identity(
        make_identity(EQUIPMENT_A.lower())
    )

    assert identity["identifier"] == EQUIPMENT_A


def test_parse_eui64_with_device_hint():

    identity = parse_equipment_identity(
        make_identity(
            EQUIPMENT_A,
            authority="BIG_DIPPER",
        )
    )

    assert identity[
        "device_type_hint"
    ] == "BIG_DIPPER"


def test_parse_custom_mindray_identifier():

    identity = parse_equipment_identity(
        make_identity(
            "DEVICE001",
            identifier_type="DNS",
            authority="SV300",
            identifier_value="mindray.com",
        )
    )

    assert identity == {
        "identifier": "DEVICE001",
        "identifier_type": "DNS",
        "namespace": "mindray.com",
        "device_type_hint": "SV300",
    }


@pytest.mark.parametrize(
    "components",
    [
        {},
        make_identity("INVALID"),
        make_identity(""),
        make_identity(
            EQUIPMENT_A,
            identifier_value=EQUIPMENT_B,
        ),
        make_identity(
            EQUIPMENT_A,
            identifier_value="",
        ),
        make_identity(
            EQUIPMENT_A,
            identifier_type="UNKNOWN",
        ),
        make_identity(
            "DEVICE001",
            identifier_type="DNS",
            authority="SV300",
            identifier_value="other.example",
        ),
        make_identity(
            "DEVICE001",
            identifier_type="DNS",
            authority="",
            identifier_value="mindray.com",
        ),
        {
            **make_identity(EQUIPMENT_A),
            "repetitions": [{}, {}],
        },
    ],
)
def test_invalid_equipment_identity(components):

    assert parse_equipment_identity(
        components
    ) is None


# =========================================================
# Equipment inheritance
# =========================================================

def test_inherit_equipment_within_same_system():

    observations = [
        make_observation(
            "1.0.0.0",
            make_identity(EQUIPMENT_A),
        ),
        make_observation("1.2.1.150344"),
        make_observation("1.3.1.150456"),
    ]

    result = resolve_equipment_identifiers(
        observations
    )

    assert [
        row["resolved_equipment_instance_id"]
        for row in result
    ] == [
        EQUIPMENT_A,
        EQUIPMENT_A,
        EQUIPMENT_A,
    ]

    assert [
        row["equipment_resolution_status"]
        for row in result
    ] == [
        "explicit",
        "inherited",
        "inherited",
    ]


def test_no_inheritance_between_systems():

    observations = [
        make_observation(
            "1.0.0.0",
            make_identity(EQUIPMENT_A),
        ),
        make_observation("4.3.1.157784"),
    ]

    result = resolve_equipment_identifiers(
        observations
    )

    assert result[0][
        "resolved_equipment_instance_id"
    ] == EQUIPMENT_A

    assert result[1][
        "resolved_equipment_instance_id"
    ] is None

    assert result[1][
        "equipment_resolution_status"
    ] == "missing"


def test_multiple_equipment_systems():

    observations = [
        make_observation(
            "1.0.0.0",
            make_identity(EQUIPMENT_A),
        ),
        make_observation("1.2.1.150344"),

        make_observation(
            "4.0.0.0",
            make_identity(EQUIPMENT_B),
        ),
        make_observation("4.3.1.157784"),

        make_observation("1.3.1.150456"),
    ]

    result = resolve_equipment_identifiers(
        observations
    )

    assert [
        row["resolved_equipment_instance_id"]
        for row in result
    ] == [
        EQUIPMENT_A,
        EQUIPMENT_A,
        EQUIPMENT_B,
        EQUIPMENT_B,
        EQUIPMENT_A,
    ]


def test_no_backward_inheritance():

    observations = [
        make_observation("1.2.1.150344"),
        make_observation(
            "1.0.0.0",
            make_identity(EQUIPMENT_A),
        ),
    ]

    result = resolve_equipment_identifiers(
        observations
    )

    assert result[0][
        "resolved_equipment_instance_id"
    ] is None

    assert result[1][
        "resolved_equipment_instance_id"
    ] == EQUIPMENT_A


def test_conflicting_equipment_in_same_system():

    observations = [
        make_observation(
            "1.0.0.0",
            make_identity(EQUIPMENT_A),
        ),
        make_observation("1.2.1.150344"),

        make_observation(
            "1.0.0.0",
            make_identity(EQUIPMENT_B),
        ),

        make_observation("1.3.1.150456"),
    ]

    result = resolve_equipment_identifiers(
        observations
    )

    assert all(
        row["resolved_equipment_instance_id"]
        is None
        for row in result
    )

    assert all(
        row["equipment_resolution_status"]
        == "conflict"
        for row in result
    )


def test_conflict_does_not_affect_other_system():

    observations = [
        make_observation(
            "1.0.0.0",
            make_identity(EQUIPMENT_A),
        ),

        make_observation(
            "4.0.0.0",
            make_identity(EQUIPMENT_B),
        ),

        make_observation(
            "1.0.0.0",
            make_identity(EQUIPMENT_B),
        ),

        make_observation("4.3.1.157784"),
    ]

    result = resolve_equipment_identifiers(
        observations
    )

    assert result[0][
        "resolved_equipment_instance_id"
    ] is None

    assert result[3][
        "resolved_equipment_instance_id"
    ] == EQUIPMENT_B


def test_invalid_explicit_identifier_is_not_inherited():

    observations = [
        make_observation(
            "1.0.0.0",
            make_identity(EQUIPMENT_A),
        ),

        make_observation(
            "1.2.1.150344",
            make_identity("INVALID"),
        ),

        make_observation("1.3.1.150456"),
    ]

    result = resolve_equipment_identifiers(
        observations
    )

    assert all(
        row["resolved_equipment_instance_id"]
        is None
        for row in result
    )

    assert result[1][
        "equipment_resolution_status"
    ] == "invalid_identifier"


def test_invalid_containment_is_not_inherited():

    observations = [
        make_observation(
            "1.0.0.0",
            make_identity(EQUIPMENT_A),
        ),

        make_observation("INVALID"),
    ]

    result = resolve_equipment_identifiers(
        observations
    )

    assert result[1][
        "resolved_equipment_instance_id"
    ] is None

    assert result[1][
        "equipment_resolution_status"
    ] == "invalid_containment"


def test_repeated_identical_identity_is_allowed():

    observations = [
        make_observation(
            "1.0.0.0",
            make_identity(EQUIPMENT_A),
        ),

        make_observation(
            "1.2.1.150344",
            make_identity(EQUIPMENT_A),
        ),
    ]

    result = resolve_equipment_identifiers(
        observations
    )

    assert all(
        row["resolved_equipment_instance_id"]
        == EQUIPMENT_A
        for row in result
    )


def test_same_identifier_in_different_namespaces_conflicts():

    observations = [
        make_observation(
            "1.0.0.0",
            make_identity(
                "DEVICE001",
                identifier_type="DNS",
                authority="SV300",
                identifier_value="mindray.com",
            ),
        ),

        make_observation(
            "1.0.0.0",
            make_identity(
                "DEVICE001",
                identifier_type="DNS",
                authority="Pump",
                identifier_value="mindray.com",
            ),
        ),
    ]

    result = resolve_equipment_identifiers(
        observations
    )

    assert all(
        row["equipment_resolution_status"]
        == "conflict"
        for row in result
    )


# =========================================================
# Parser integration tests
# =========================================================

def build_obx(
    set_id,
    sub_id,
    code,
    value="",
    value_type="",
    equipment_id="",
):

    fields = [""] * 19

    fields[0] = "OBX"
    fields[1] = str(set_id)
    fields[2] = value_type
    fields[3] = code
    fields[4] = sub_id
    fields[5] = value
    fields[11] = "R" if value_type else "X"

    if value_type:
        fields[14] = "20261209090000+0700"

    fields[18] = equipment_id

    return "|".join(fields)


def test_parser_resolves_multiple_equipment_systems():

    message = "\r".join([
        (
            "MSH|^~\\&|Mindray|HOSPITAL01"
            "|CIS|HOSPITAL01|20261209090000+0700"
            "||ORU^R01^ORU_R01|DEVICE001|T|2.6"
        ),

        "PID|||TEST001^^^HOSPITAL01^PI||Synthetic^Patient",

        "PV1||I|ICU^ROOM01^BED01",

        (
            "OBR|1|||182777000^monitoring of patient"
            "^SCT|||20261209090000+0700"
        ),

        build_obx(
            1,
            "1.0.0.0",
            "69965^MDC_DEV_MON_PHYSIO_MULTI_PARAM_MDS^MDC",
            equipment_id=(
                f"{EQUIPMENT_A}^BIG_DIPPER"
                f"^{EQUIPMENT_A}^EUI-64"
            ),
        ),

        build_obx(
            2,
            "1.2.1.150344",
            "150344^MDC_TEMP^MDC",
            value="36.8",
            value_type="NM",
        ),

        build_obx(
            3,
            "4.0.0.0",
            "70049^MDC_DEV_PUMP_INFUS_LVP_MDS^MDC",
            equipment_id=(
                f"{EQUIPMENT_B}^Pump"
                f"^{EQUIPMENT_B}^EUI-64"
            ),
        ),

        build_obx(
            4,
            "4.3.1.157784",
            "157784^MDC_FLOW_FLUID_PUMP^MDC",
            value="5",
            value_type="NM",
        ),

        build_obx(
            5,
            "5.3.1.157784",
            "157784^MDC_FLOW_FLUID_PUMP^MDC",
            value="10",
            value_type="NM",
        ),

    ]) + "\r"

    parsed = parse_hl7_message(message)

    assert parsed is not None

    observations = parsed[
        "observation_groups"
    ][0]["observations"]

    assert len(observations) == 5

    assert [
        row["resolved_equipment_instance_id"]
        for row in observations
    ] == [
        EQUIPMENT_A,
        EQUIPMENT_A,
        EQUIPMENT_B,
        EQUIPMENT_B,
        None,
    ]

    assert [
        row["equipment_resolution_status"]
        for row in observations
    ] == [
        "explicit",
        "inherited",
        "explicit",
        "inherited",
        "missing",
    ]

    assert observations[3][
        "containment_components"
    ]["channel_path"] == "4.3.1"

    assert observations[4][
        "containment_components"
    ]["channel_path"] == "5.3.1"
