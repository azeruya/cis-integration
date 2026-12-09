
from datetime import timedelta
from decimal import Decimal

from app.api.schemas.observations import (
    ObservationRecord,
)

from tests.test_admission_service import (
    db_test,
    event_payload,
    configure_identity,
)

from tests.test_observation_retrieval_repository import (
    create_test_admission,
    seed_observation_group,
)

from tests.test_observation_service_db import (
    retrieve_record,
)

from tests.test_historical_observation_service import (
    retrieve_history,
)


# =========================================================
# Extended database safety
# =========================================================

async def verify_test_database(connection):

    assert await connection.fetchval(
        "SELECT current_database()"
    ) == "cis_db_extended_test"


# =========================================================
# Strict latest retrieval activation
# =========================================================

def test_latest_returns_strict_measurement_source(
    event_payload,
):

    async def scenario(connection):

        await verify_test_database(connection)

        event, admission = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        await seed_observation_group(
            connection,
            event,
            admission,
        )

        result = await retrieve_record(
            connection,
            event,
        )

        assert result["vital_signs"][
            "heart_rate"
        ] == Decimal("80")

        metadata = result[
            "measurements"
        ]["heart_rate"]

        assert metadata["status"] == (
            "available"
        )

        assert metadata[
            "measurement_source"
        ] == "ECG_HEART_RATE"

        assert metadata["sub_id"] == (
            "1.7.4.147842"
        )

        assert metadata[
            "equipment_instance_id"
        ] == "661000049B000205"

        ObservationRecord.model_validate(
            result
        )

    db_test(scenario)


# =========================================================
# New respiratory-rate identifier
# =========================================================

def test_latest_returns_thoracic_rr(
    event_payload,
):

    async def scenario(connection):

        await verify_test_database(connection)

        event, admission = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        await seed_observation_group(

            connection,

            event,

            admission,

            observation_code="151578",

            value=Decimal("20"),
        )

        result = await retrieve_record(
            connection,
            event,
        )

        assert result["vital_signs"][
            "respiratory_rate"
        ] == Decimal("20")

        metadata = result[
            "measurements"
        ]["respiratory_rate"]

        assert metadata[
            "observation_code"
        ] == "151578"

        assert metadata[
            "measurement_source"
        ] == "THORACIC_RESPIRATION"

        assert result["summary"][
            "available"
        ] == 1

        ObservationRecord.model_validate(
            result
        )

    db_test(scenario)


# =========================================================
# No fallback to legacy metadata
# =========================================================

def test_latest_rejects_legacy_observation(
    event_payload,
):

    async def scenario(connection):

        await verify_test_database(connection)

        event, admission = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        await seed_observation_group(

            connection,

            event,

            admission,

            strict_metadata=False,
        )

        result = await retrieve_record(
            connection,
            event,
        )

        assert result["record_status"] == (
            "unavailable"
        )

        assert result["vital_signs"][
            "heart_rate"
        ] is None

        assert result["measurements"][
            "heart_rate"
        ]["status"] == "invalid"

        assert result["summary"][
            "invalid"
        ] == 1

        ObservationRecord.model_validate(
            result
        )

    db_test(scenario)


# =========================================================
# Unit coding-system validation
# =========================================================

def test_latest_rejects_wrong_unit_system(
    event_payload,
):

    async def scenario(connection):

        await verify_test_database(connection)

        event, admission = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        seeded = await seed_observation_group(
            connection,
            event,
            admission,
        )

        await connection.execute(
            """
            UPDATE observations

            SET units_coding_system = '99MNDRY'

            WHERE observation_id = $1
            """,
            seeded["observation_id"],
        )

        result = await retrieve_record(
            connection,
            event,
        )

        assert result["vital_signs"][
            "heart_rate"
        ] is None

        assert result["measurements"][
            "heart_rate"
        ]["status"] == "invalid"

    db_test(scenario)


# =========================================================
# Equipment identity validation
# =========================================================

def test_latest_rejects_equipment_conflict(
    event_payload,
):

    async def scenario(connection):

        await verify_test_database(connection)

        event, admission = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        seeded = await seed_observation_group(
            connection,
            event,
            admission,
        )

        await connection.execute(
            """
            UPDATE observations

            SET equipment_resolution_status =
                'conflict'

            WHERE observation_id = $1
            """,
            seeded["observation_id"],
        )

        result = await retrieve_record(
            connection,
            event,
        )

        assert result["vital_signs"][
            "heart_rate"
        ] is None

        assert result["measurements"][
            "heart_rate"
        ]["status"] == "invalid"

    db_test(scenario)


# =========================================================
# Source-aware retrieval
# =========================================================

def test_nibp_hr_is_not_returned_as_ecg_hr(
    event_payload,
):

    async def scenario(connection):

        await verify_test_database(connection)

        event, admission = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        seeded = await seed_observation_group(
            connection,
            event,
            admission,
        )

        await connection.execute(
            """
            UPDATE observations

            SET
                sub_id = '1.1.9.147842',

                containment_virtual_device_id =
                    '1',

                containment_channel_id = '9'

            WHERE observation_id = $1
            """,
            seeded["observation_id"],
        )

        result = await retrieve_record(
            connection,
            event,
        )

        assert result["vital_signs"][
            "heart_rate"
        ] is None

        assert result["measurements"][
            "heart_rate"
        ]["status"] == "missing"

        assert result["measurements"][
            "heart_rate"
        ]["candidate_count"] == 0

    db_test(scenario)


# =========================================================
# Historical retrieval activation
# =========================================================

def test_history_uses_strict_mapping(
    event_payload,
):

    async def scenario(connection):

        await verify_test_database(connection)

        event, admission = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        start = (
            event.data.admission.admitted_at
        )

        await seed_observation_group(

            connection,

            event,

            admission,

            observed_at=(
                start + timedelta(hours=1)
            ),

            value=Decimal("80"),
        )

        await seed_observation_group(

            connection,

            event,

            admission,

            observed_at=(
                start + timedelta(hours=2)
            ),

            value=Decimal("85"),

            strict_metadata=False,
        )

        await seed_observation_group(

            connection,

            event,

            admission,

            observed_at=(
                start + timedelta(hours=3)
            ),

            observation_code="151578",

            value=Decimal("20"),
        )

        result = await retrieve_history(
            connection,
            event,
        )

        records = result["records"]

        assert len(records) == 3

        # First record: valid ECG HR.

        assert records[0]["vital_signs"][
            "heart_rate"
        ] == Decimal("80")

        assert records[0]["measurements"][
            "heart_rate"
        ]["measurement_source"] == (
            "ECG_HEART_RATE"
        )

        # Second record: legacy observation.

        assert records[1]["vital_signs"][
            "heart_rate"
        ] is None

        assert records[1]["measurements"][
            "heart_rate"
        ]["status"] == "invalid"

        # Third record: thoracic respiration.

        assert records[2]["vital_signs"][
            "respiratory_rate"
        ] == Decimal("20")

        assert records[2]["measurements"][
            "respiratory_rate"
        ]["observation_code"] == "151578"

        # Confirm API schema compatibility.

        for record in records:

            ObservationRecord.model_validate(
                record
            )

    db_test(scenario)
