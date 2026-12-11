
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from app.integration.parser import parse_hl7_message

from app.integration.timestamp_utils import (
    parse_hl7_timestamp,
)

from app.integration.message_repository import (
    save_incoming_message,
)

from app.integration.observation_repository import (
    save_observation_group_and_results,
)

from tests.test_admission_service import db_test


OBSERVED_AT = "20261209090000+0700"

WAVEFORM_START = "20261209090000+0700"

WAVEFORM_END = "20261209090006+0700"

EQUIPMENT_ID = "661000049B000205"

EQUIPMENT_RAW = (
    "661000049B000205"
    "^^661000049B000205^EUI-64"
)


# =========================================================
# Synthetic message helpers
# =========================================================

def build_obx(**fields):

    parts = [""] * 19

    parts[0] = "OBX"

    for field_name, value in fields.items():

        index = int(
            field_name.replace("obx_", "")
        )

        parts[index] = value

    return "|".join(parts)


def build_metadata_message():

    control_id = f"META-{uuid4().hex}"

    first_obx = build_obx(
        obx_1="1",
        obx_2="NM",
        obx_3="150021^MDC_PRESS_BLD_NONINV_SYS^MDC",
        obx_4="1.1.1.1",
        obx_5="120",
        obx_6="266016^MDC_DIM_MMHG^MDC",
        obx_11="R",
        obx_14=OBSERVED_AT,
        obx_17="^APERIODIC",
        obx_18=EQUIPMENT_RAW,
    )

    second_obx = build_obx(
        obx_1="2",
        obx_2="NM",
        obx_3="147842^MDC_ECG_HEART_RATE^MDC",
        obx_4="1.2.1.1",
        obx_5="80",
        obx_6="264864^MDC_DIM_BEAT_PER_MIN^MDC",
        obx_11="R",
        obx_14=OBSERVED_AT,
    )

    waveform_obx = build_obx(
        obx_1="1",
        obx_2="NA",
        obx_3="131329^MDC_ECG_LEAD_I^MDC",
        obx_4="1.1.1.1",
        obx_5="120^125^130",
        obx_11="R",
        obx_14=WAVEFORM_START,
    )

    return "\r".join([
        (
            "MSH|^~\\&|Mindray|HOSPITAL01"
            "|CIS|HOSPITAL01"
            f"|{OBSERVED_AT}"
            "||ORU^R01^ORU_R01"
            f"|{control_id}|T|2.6"
        ),
        "PID|||META001^^^HOSPITAL01^PI||Synthetic^Patient",
        "PV1||I|ICU^ROOM01^BED01",

        (
            "OBR|1|||182777000^monitoring of patient^SCT"
            f"|||{OBSERVED_AT}"
        ),

        first_obx,

        second_obx,

        (
            "OBR|2|||100001^CONTINUOUS WAVEFORM^99MNDRY"
            f"|||{WAVEFORM_START}|{WAVEFORM_END}"
        ),

        waveform_obx,

    ]) + "\r"


# =========================================================
# Parser tests
# =========================================================

def test_parse_observation_end_datetime():

    parsed = parse_hl7_message(
        build_metadata_message()
    )

    assert parsed is not None

    groups = parsed["observation_groups"]

    assert len(groups) == 2

    assert groups[0]["observation_group"][
        "observation_end_datetime"
    ] == ""

    assert groups[1]["observation_group"][
        "observation_end_datetime"
    ] == WAVEFORM_END


def test_parse_unit_coding_system():

    parsed = parse_hl7_message(
        build_metadata_message()
    )

    observation = parsed[
        "observation_groups"
    ][0]["observations"][0]

    assert observation["unit_components"][
        "coding_system"
    ] == "MDC"


def test_parse_aperiodic_observation_method():

    parsed = parse_hl7_message(
        build_metadata_message()
    )

    observation = parsed[
        "observation_groups"
    ][0]["observations"][0]

    assert observation[
        "observation_method"
    ] == "^APERIODIC"

    method = observation[
        "observation_method_components"
    ]

    assert method["identifier"] == ""

    assert method["text"] == "APERIODIC"

    assert method["coding_system"] == ""


def test_parse_missing_observation_method():

    parsed = parse_hl7_message(
        build_metadata_message()
    )

    observation = parsed[
        "observation_groups"
    ][0]["observations"][1]

    assert observation["observation_method"] == ""

    assert observation[
        "observation_method_components"
    ]["text"] == ""


def test_preserve_raw_and_resolved_equipment():

    parsed = parse_hl7_message(
        build_metadata_message()
    )

    observations = parsed[
        "observation_groups"
    ][0]["observations"]

    first, second = observations

    assert first[
        "equipment_identifier"
    ] == EQUIPMENT_RAW

    assert first[
        "resolved_equipment_instance_id"
    ] == EQUIPMENT_ID

    assert second[
        "equipment_identifier"
    ] == ""

    assert second[
        "resolved_equipment_instance_id"
    ] == EQUIPMENT_ID


# =========================================================
# Database persistence test
# =========================================================

def test_persist_observation_metadata():

    async def scenario(connection):

        assert await connection.fetchval(
            "SELECT current_database()"
        ) == "cis_db_extended_test"

        raw_message = build_metadata_message()

        parsed = parse_hl7_message(raw_message)

        assert parsed is not None

        message_result = await save_incoming_message(
            connection,
            raw_message,
            parsed["metadata"],
        )

        assert message_result["status"] == "new"

        result = (
            await save_observation_group_and_results(
                connection,
                message_result["message_id"],
                parsed,
            )
        )

        assert result["group_count"] == 2

        assert result["observation_count"] == 3

        first_group_id, second_group_id = (
            result["observation_group_ids"]
        )

        groups = await connection.fetch(
            """
            SELECT
                group_index,
                group_observed_at,
                group_observation_end_at

            FROM observation_groups

            WHERE integration_message_id = $1

            ORDER BY group_index
            """,
            message_result["message_id"],
        )

        assert len(groups) == 2

        assert groups[0][
            "group_observation_end_at"
        ] is None

        assert groups[1][
            "group_observation_end_at"
        ] == parse_hl7_timestamp(WAVEFORM_END)

        assert (
            groups[1]["group_observation_end_at"]
            - groups[1]["group_observed_at"]
        ) == timedelta(seconds=6)

        observations = await connection.fetch(
            """
            SELECT
                obx_set_id,
                value_numeric,
                units_coding_system,
                observation_method_raw,
                observation_method_code,
                observation_method_text,
                observation_method_coding_system,
                equipment_identifier_raw,
                equipment_instance_id

            FROM observations

            WHERE observation_group_id = $1

            ORDER BY observation_id
            """,
            first_group_id,
        )

        assert len(observations) == 2

        first, second = observations

        assert first[
            "value_numeric"
        ] == Decimal("120")

        assert first[
            "units_coding_system"
        ] == "MDC"

        assert first[
            "observation_method_raw"
        ] == "^APERIODIC"

        assert first[
            "observation_method_code"
        ] is None

        assert first[
            "observation_method_text"
        ] == "APERIODIC"

        assert first[
            "observation_method_coding_system"
        ] is None

        assert first[
            "equipment_identifier_raw"
        ] == EQUIPMENT_RAW

        assert first[
            "equipment_instance_id"
        ] == EQUIPMENT_ID

        # Optional metadata remains NULL when absent.

        assert second[
            "value_numeric"
        ] == Decimal("80")

        assert second[
            "units_coding_system"
        ] == "MDC"

        assert second[
            "observation_method_raw"
        ] is None

        assert second[
            "observation_method_text"
        ] is None

        assert second[
            "equipment_identifier_raw"
        ] is None

        assert second[
            "equipment_instance_id"
        ] == EQUIPMENT_ID

        # Equipment identity must not be inherited
        # across separate OBR groups.

        waveform = await connection.fetchrow(
            """
            SELECT
                value_type,
                value_raw,
                value_numeric,
                equipment_instance_id,
                equipment_identifier_raw

            FROM observations

            WHERE observation_group_id = $1
            """,
            second_group_id,
        )

        assert waveform["value_type"] == "NA"

        assert waveform[
            "value_raw"
        ] == "120^125^130"

        assert waveform[
            "value_numeric"
        ] is None

        assert waveform[
            "equipment_instance_id"
        ] is None

        assert waveform[
            "equipment_identifier_raw"
        ] is None

    db_test(scenario)
