
import json

from decimal import Decimal

import pytest
import asyncpg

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
)

from tests.test_equipment_metadata_persistence import (
    build_message,
)


# =========================================================
# Helpers
# =========================================================

def read_decoded_json(value):

    if isinstance(value, str):
        return json.loads(value)

    return value


async def persist_message(
    connection,
    message,
):

    assert await connection.fetchval(
        "SELECT current_database()"
    ) == "cis_db_extended_test"

    parsed = parse_hl7_message(message)

    assert parsed is not None

    saved_message = await save_incoming_message(
        connection,
        message,
        parsed["metadata"],
    )

    assert saved_message["status"] == "new"

    result = (
        await save_observation_group_and_results(
            connection,
            saved_message["message_id"],
            parsed,
        )
    )

    return await connection.fetch(
        """
        SELECT
            observation_id,
            obx_set_id,
            value_type,
            value_raw,
            value_numeric,
            value_decode_status,
            value_decode_reason,
            value_decoded

        FROM observations

        WHERE observation_group_id = $1

        ORDER BY observation_id
        """,
        result["observation_group_id"],
    )


# =========================================================
# Multiple value-type persistence
# =========================================================

def test_persist_multiple_value_types():

    async def scenario(connection):

        message = build_message([

            # NM: numerical measurement
            build_obx(
                1,
                "1.7.4.147842",
                "147842^MDC_ECG_HEART_RATE^MDC",
                value="84.5",
                value_type="NM",
            ),

            # ST: synthetic medication field
            build_obx(
                2,
                "1.99.1.999001",
                "999001^Synthetic drug^99MNDRY",
                value="Noradrenaline",
                value_type="ST",
            ),

            # CNE: synthetic enumeration
            build_obx(
                3,
                "1.99.1.999002",
                "999002^Synthetic mode^99MNDRY",
                value=(
                    "MODE01^Synthetic mode^99MNDRY"
                ),
                value_type="CNE",
            ),

            # SN: documented I:E representation
            build_obx(
                4,
                "1.14.1.151832",
                "151832^MDC_RATIO_IE^MDC",
                value="^1^:^2",
                value_type="SN",
            ),

            # NA: decoding deferred
            build_obx(
                5,
                "1.6.1.131329",
                "131329^MDC_ECG_LEAD_I^MDC",
                value="120^125^130",
                value_type="NA",
            ),

            # Invalid numeric representation
            build_obx(
                6,
                "1.7.4.147842",
                "147842^MDC_ECG_HEART_RATE^MDC",
                value="NaN",
                value_type="NM",
            ),

        ])

        rows = await persist_message(
            connection,
            message,
        )

        assert len(rows) == 6

        assert [
            row["value_decode_status"]
            for row in rows
        ] == [
            "decoded",
            "decoded",
            "decoded",
            "decoded",
            "unsupported",
            "invalid",
        ]

        # NM
        assert rows[0]["value_numeric"] == (
            Decimal("84.5")
        )

        assert read_decoded_json(
            rows[0]["value_decoded"]
        ) == {
            "number": "84.5",
        }

        # ST
        assert rows[1]["value_numeric"] is None

        assert read_decoded_json(
            rows[1]["value_decoded"]
        ) == {
            "text": "Noradrenaline",
        }

        # CNE
        coded = read_decoded_json(
            rows[2]["value_decoded"]
        )

        assert coded["identifier"] == "MODE01"

        assert coded["coding_system"] == "99MNDRY"

        # SN
        ratio = read_decoded_json(
            rows[3]["value_decoded"]
        )

        assert ratio["first_number"] == "1"

        assert ratio["second_number"] == "2"

        assert ratio["separator"] == ":"

        assert rows[3]["value_numeric"] is None

        # NA
        assert rows[4]["value_raw"] == (
            "120^125^130"
        )

        assert rows[4]["value_decoded"] is None

        assert rows[4]["value_decode_reason"] == (
            "unsupported_value_type"
        )

        # Invalid NM
        assert rows[5]["value_raw"] == "NaN"

        assert rows[5]["value_numeric"] is None

        assert rows[5]["value_decoded"] is None

        assert rows[5]["value_decode_reason"] == (
            "invalid_value_format"
        )

    db_test(scenario)


# =========================================================
# Invalid observations remain preserved
# =========================================================

def test_persist_invalid_result_status():

    async def scenario(connection):

        obx = build_obx(
            1,
            "1.7.4.147842",
            "147842^MDC_ECG_HEART_RATE^MDC",
            value="80",
            value_type="NM",
        )

        fields = obx.split("|")

        fields[11] = "X"

        message = build_message([
            "|".join(fields),
        ])

        rows = await persist_message(
            connection,
            message,
        )

        row = rows[0]

        assert row["value_raw"] == "80"

        assert row[
            "value_decode_status"
        ] == "invalid"

        assert row[
            "value_decode_reason"
        ] == "invalid_result_status"

        assert row["value_decoded"] is None

    db_test(scenario)


def test_persist_empty_observation_value():

    async def scenario(connection):

        message = build_message([

            build_obx(
                1,
                "1.7.4.147842",
                "147842^MDC_ECG_HEART_RATE^MDC",
                value="",
                value_type="NM",
            ),

        ])

        rows = await persist_message(
            connection,
            message,
        )

        assert rows[0][
            "value_decode_status"
        ] == "missing"

        assert rows[0][
            "value_decode_reason"
        ] == "empty_value"

        assert rows[0]["value_decoded"] is None

    db_test(scenario)


# =========================================================
# Database consistency constraints
# =========================================================

@pytest.mark.parametrize(
    "status,reason,payload",
    [
        ("decoded", None, None),

        ("decoded", "unexpected", '{"number":"80"}'),

        ("decoded", None, '"not an object"'),

        ("invalid", None, None),

        ("invalid", "", None),

        ("unsupported", "reason", '{"number":"80"}'),

        ("missing", None, None),

        (None, "reason", None),

        (None, None, '{"number":"80"}'),

        ("UNKNOWN", "reason", None),
    ],
)
def test_reject_inconsistent_decoding_state(
    status,
    reason,
    payload,
):

    async def scenario(connection):

        message = build_message([

            build_obx(
                1,
                "1.7.4.147842",
                "147842^MDC_ECG_HEART_RATE^MDC",
                value="80",
                value_type="NM",
            ),

        ])

        rows = await persist_message(
            connection,
            message,
        )

        observation_id = rows[0][
            "observation_id"
        ]

        # Use a nested transaction so the expected
        # constraint failure rolls back independently.

        with pytest.raises(
            asyncpg.CheckViolationError
        ):

            async with connection.transaction():

                await connection.execute(
                    """
                    UPDATE observations

                    SET
                        value_decode_status = $1,
                        value_decode_reason = $2,
                        value_decoded = $3::jsonb

                    WHERE observation_id = $4
                    """,
                    status,
                    reason,
                    payload,
                    observation_id,
                )

        # Original valid observation remains intact.

        stored_status = await connection.fetchval(
            """
            SELECT value_decode_status

            FROM observations

            WHERE observation_id = $1
            """,
            observation_id,
        )

        assert stored_status == "decoded"

    db_test(scenario)
