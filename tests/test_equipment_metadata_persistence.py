
from uuid import uuid4

import pytest

from app.integration.parser import (
    parse_hl7_message,
)

from app.integration.message_repository import (
    save_incoming_message,
)

from app.integration.observation_repository import (
    save_observation_group_and_results,
)

from tests.test_admission_service import db_test

from tests.test_equipment_resolver import (
    build_obx,
    EQUIPMENT_A,
    EQUIPMENT_B,
)


# =========================================================
# Synthetic message helpers
# =========================================================

def build_message(obx_segments):

    return "\r".join([
        (
            "MSH|^~\\&|Mindray|HOSPITAL01"
            "|CIS|HOSPITAL01|20261209090000+0700"
            "||ORU^R01^ORU_R01"
            f"|EQUIPMENT-{uuid4().hex}|T|2.6"
        ),

        "PID|||TEST001^^^HOSPITAL01^PI||Synthetic^Patient",

        "PV1||I|ICU^ROOM01^BED01",

        (
            "OBR|1|||182777000^monitoring of patient"
            "^SCT|||20261209090000+0700"
        ),

        *obx_segments,

    ]) + "\r"


def build_equipment_definition(
    set_id,
    system_id,
    equipment_id,
    device_hint="BIG_DIPPER",
):

    return build_obx(
        set_id,
        f"{system_id}.0.0.0",
        "69965^MDC_DEV_MON_PHYSIO_MULTI_PARAM_MDS^MDC",
        equipment_id=(
            f"{equipment_id}^{device_hint}"
            f"^{equipment_id}^EUI-64"
        ),
    )


def build_temperature(
    set_id,
    system_id,
    channel_id,
    value="36.8",
):

    return build_obx(
        set_id,
        f"{system_id}.2.{channel_id}.150344",
        "150344^MDC_TEMP^MDC",
        value=value,
        value_type="NM",
    )


# =========================================================
# Persistence helper
# =========================================================

async def persist_and_fetch(
    connection,
    raw_message,
):

    assert await connection.fetchval(
        "SELECT current_database()"
    ) == "cis_db_extended_test"

    parsed = parse_hl7_message(
        raw_message
    )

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

    assert result["group_count"] == 1

    return await connection.fetch(
        """
        SELECT
            obx_set_id,
            sub_id,
            equipment_instance_id,
            equipment_identifier_raw,
            equipment_resolution_status,
            equipment_identifier_type,
            equipment_namespace,
            equipment_device_type_hint,
            containment_system_id,
            containment_virtual_device_id,
            containment_channel_id,
            containment_metric_id,
            containment_extension_id

        FROM observations

        WHERE observation_group_id = $1

        ORDER BY observation_id
        """,
        result["observation_group_id"],
    )


# =========================================================
# Equipment resolution persistence
# =========================================================

def test_persist_explicit_and_inherited_equipment():

    async def scenario(connection):

        message = build_message([
            build_equipment_definition(
                1,
                "1",
                EQUIPMENT_A,
            ),

            build_temperature(
                2,
                "1",
                "1",
            ),

            build_temperature(
                3,
                "1",
                "2",
                "37.1",
            ),
        ])

        rows = await persist_and_fetch(
            connection,
            message,
        )

        assert len(rows) == 3

        assert [
            row["equipment_resolution_status"]
            for row in rows
        ] == [
            "explicit",
            "inherited",
            "inherited",
        ]

        for row in rows:

            assert row[
                "equipment_instance_id"
            ] == EQUIPMENT_A

            assert row[
                "equipment_identifier_type"
            ] == "EUI-64"

            assert row[
                "equipment_namespace"
            ] is None

            assert row[
                "equipment_device_type_hint"
            ] == "BIG_DIPPER"

        assert rows[0][
            "equipment_identifier_raw"
        ] is not None

        assert rows[1][
            "equipment_identifier_raw"
        ] is None

        assert rows[2][
            "equipment_identifier_raw"
        ] is None

        assert rows[1][
            "containment_channel_id"
        ] == "1"

        assert rows[2][
            "containment_channel_id"
        ] == "2"

        assert rows[1][
            "containment_metric_id"
        ] == "150344"

        assert rows[2][
            "containment_metric_id"
        ] == "150344"

    db_test(scenario)


def test_persist_separate_equipment_systems():

    async def scenario(connection):

        message = build_message([
            build_equipment_definition(
                1,
                "1",
                EQUIPMENT_A,
            ),

            build_temperature(2, "1", "1"),

            build_equipment_definition(
                3,
                "4",
                EQUIPMENT_B,
            ),

            build_temperature(4, "4", "1"),
        ])

        rows = await persist_and_fetch(
            connection,
            message,
        )

        assert [
            row["equipment_instance_id"]
            for row in rows
        ] == [
            EQUIPMENT_A,
            EQUIPMENT_A,
            EQUIPMENT_B,
            EQUIPMENT_B,
        ]

        assert [
            row["containment_system_id"]
            for row in rows
        ] == [
            "1",
            "1",
            "4",
            "4",
        ]

    db_test(scenario)


def test_persist_missing_equipment_identity():

    async def scenario(connection):

        message = build_message([
            build_equipment_definition(
                1,
                "1",
                EQUIPMENT_A,
            ),

            build_temperature(2, "4", "1"),
        ])

        rows = await persist_and_fetch(
            connection,
            message,
        )

        observation = rows[1]

        assert observation[
            "equipment_resolution_status"
        ] == "missing"

        assert observation[
            "equipment_instance_id"
        ] is None

        assert observation[
            "equipment_identifier_type"
        ] is None

        assert observation[
            "equipment_device_type_hint"
        ] is None

        assert observation[
            "containment_system_id"
        ] == "4"

        assert observation[
            "containment_channel_id"
        ] == "1"

    db_test(scenario)


def test_persist_conflicting_equipment_identity():

    async def scenario(connection):

        message = build_message([
            build_equipment_definition(
                1,
                "1",
                EQUIPMENT_A,
            ),

            build_temperature(2, "1", "1"),

            build_equipment_definition(
                3,
                "1",
                EQUIPMENT_B,
            ),

            build_temperature(4, "1", "2"),
        ])

        rows = await persist_and_fetch(
            connection,
            message,
        )

        assert len(rows) == 4

        for row in rows:

            assert row[
                "equipment_resolution_status"
            ] == "conflict"

            assert row[
                "equipment_instance_id"
            ] is None

            assert row[
                "equipment_identifier_type"
            ] is None

            assert row[
                "equipment_namespace"
            ] is None

            assert row[
                "containment_system_id"
            ] == "1"

        # Original supplied identifiers remain preserved.

        assert rows[0][
            "equipment_identifier_raw"
        ] is not None

        assert rows[2][
            "equipment_identifier_raw"
        ] is not None

    db_test(scenario)


def test_persist_custom_mindray_identity():

    async def scenario(connection):

        message = build_message([
            build_obx(
                1,
                "1.0.0.0",
                "69965^MDC_DEV_MON_PHYSIO_MULTI_PARAM_MDS^MDC",
                equipment_id=(
                    "S5E4B32X^Spectrum"
                    "^mindray.com^DNS"
                ),
            ),

            build_temperature(2, "1", "1"),
        ])

        rows = await persist_and_fetch(
            connection,
            message,
        )

        for row in rows:

            assert row[
                "equipment_instance_id"
            ] == "S5E4B32X"

            assert row[
                "equipment_identifier_type"
            ] == "DNS"

            assert row[
                "equipment_namespace"
            ] == "mindray.com"

            assert row[
                "equipment_device_type_hint"
            ] == "Spectrum"

    db_test(scenario)


def test_persist_invalid_containment():

    async def scenario(connection):

        message = build_message([
            build_equipment_definition(
                1,
                "1",
                EQUIPMENT_A,
            ),

            build_obx(
                2,
                "INVALID",
                "150344^MDC_TEMP^MDC",
                value="36.8",
                value_type="NM",
            ),
        ])

        rows = await persist_and_fetch(
            connection,
            message,
        )

        observation = rows[1]

        assert observation[
            "sub_id"
        ] == "INVALID"

        assert observation[
            "equipment_resolution_status"
        ] == "invalid_containment"

        assert observation[
            "equipment_instance_id"
        ] is None

        for field in (
            "containment_system_id",
            "containment_virtual_device_id",
            "containment_channel_id",
            "containment_metric_id",
            "containment_extension_id",
        ):

            assert observation[field] is None

    db_test(scenario)


def test_persist_waveform_extension_component():

    async def scenario(connection):

        message = build_message([
            build_equipment_definition(
                1,
                "1",
                EQUIPMENT_A,
            ),

            build_obx(
                2,
                "1.6.1.131329.2",
                "68320^MDC_ATTR_SAMPLE_RATE^MDC",
                value="250",
                value_type="NM",
            ),
        ])

        rows = await persist_and_fetch(
            connection,
            message,
        )

        observation = rows[1]

        assert observation[
            "containment_system_id"
        ] == "1"

        assert observation[
            "containment_virtual_device_id"
        ] == "6"

        assert observation[
            "containment_channel_id"
        ] == "1"

        assert observation[
            "containment_metric_id"
        ] == "131329"

        assert observation[
            "containment_extension_id"
        ] == "2"

    db_test(scenario)
