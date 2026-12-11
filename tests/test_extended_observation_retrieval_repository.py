
import json

from decimal import Decimal
from datetime import timedelta

from tests.test_admission_service import (
    db_test,
    event_payload,
    configure_identity,
)

from tests.test_observation_retrieval_repository import (
    create_test_admission,
    seed_observation_group,
    retrieve_latest,
)


# =========================================================
# Extended observation fixture
# =========================================================

async def populate_extended_metadata(
    connection,
    observation_id,
):

    await connection.execute(
        """
        UPDATE observations

        SET
            sub_id = '1.7.4.147842',

            units_coding_system = 'MDC',

            equipment_instance_id =
                '661000049B000205',

            equipment_resolution_status =
                'inherited',

            equipment_identifier_type =
                'EUI-64',

            equipment_device_type_hint =
                'BIG_DIPPER',

            containment_system_id = '1',

            containment_virtual_device_id = '7',

            containment_channel_id = '4',

            containment_metric_id = '147842',

            value_decode_status = 'decoded',

            value_decoded = $2::jsonb

        WHERE observation_id = $1
        """,
        observation_id,
        json.dumps({
            "number": "80",
        }),
    )


# =========================================================
# Database metadata retrieval
# =========================================================

def test_retrieve_extended_metadata(
    event_payload,
):

    async def scenario(connection):

        assert await connection.fetchval(
            "SELECT current_database()"
        ) == "cis_db_extended_test"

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

        await populate_extended_metadata(
            connection,
            seeded["observation_id"],
        )

        group = await retrieve_latest(
            connection,
            event,
        )

        assert group is not None

        # Group metadata.

        assert group["service_identifier"] == (
            "182777000"
        )

        assert group["service_coding_system"] == (
            "SCT"
        )

        assert group["service_text"] == (
            "monitoring of patient"
        )

        assert group["admitted_at"] == (
            event.data.admission.admitted_at
        )

        assert group["discharged_at"] is None

        assert group[
            "group_observation_end_at"
        ] is None

        # Original observation values.

        observation = group["observations"][0]

        assert observation["observation_code"] == (
            "147842"
        )

        assert observation["value_numeric"] == (
            Decimal("80")
        )

        # Units.

        assert observation[
            "units_coding_system"
        ] == "MDC"

        # Equipment.

        assert observation[
            "equipment_instance_id"
        ] == "661000049B000205"

        assert observation[
            "equipment_resolution_status"
        ] == "inherited"

        assert observation[
            "equipment_identifier_type"
        ] == "EUI-64"

        assert observation[
            "equipment_device_type_hint"
        ] == "BIG_DIPPER"

        # Containment.

        assert observation[
            "containment_system_id"
        ] == "1"

        assert observation[
            "containment_virtual_device_id"
        ] == "7"

        assert observation[
            "containment_channel_id"
        ] == "4"

        assert observation[
            "containment_metric_id"
        ] == "147842"

        # Decoded representation.

        assert observation[
            "value_decode_status"
        ] == "decoded"

        payload = observation[
            "value_decoded"
        ]

        if isinstance(payload, str):

            payload = json.loads(payload)

        assert payload == {
            "number": "80",
        }

    db_test(scenario)


# =========================================================
# Respiratory-rate candidate selection
# =========================================================

def test_thoracic_rr_code_is_retrievable(
    event_payload,
):

    async def scenario(connection):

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
            observation_code="151578",
            value=Decimal("20"),
        )

        # The shared seed helper originally uses
        # HR text and units for all observation codes.
        # Correct those for this respiratory fixture.

        await connection.execute(
            """
            UPDATE observations

            SET
                observation_text =
                    'MDC_TTHOR_RESP_RATE',

                sub_id = '1.7.1.151578',

                units_code = '264928',

                units_text =
                    'MDC_DIM_RESP_PER_MIN',

                units_coding_system = 'MDC'

            WHERE observation_id = $1
            """,
            seeded["observation_id"],
        )

        group = await retrieve_latest(
            connection,
            event,
        )

        assert group is not None

        assert group["observation_group_id"] == (
            seeded["group_id"]
        )

        assert group["observations"][0][
            "observation_code"
        ] == "151578"

    db_test(scenario)


def test_legacy_rr_alone_is_not_a_basic_candidate(
    event_payload,
):

    async def scenario(connection):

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
            observation_code="151562",
            value=Decimal("20"),
        )

        group = await retrieve_latest(
            connection,
            event,
        )

        assert group is None

    db_test(scenario)


# =========================================================
# Legacy observation metadata
# =========================================================

def test_legacy_metadata_remains_nullable(
    event_payload,
):

    async def scenario(connection):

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

        group = await retrieve_latest(
            connection,
            event,
        )

        assert group is not None

        observation = group[
            "observations"
        ][0]

        assert observation[
            "value_decode_status"
        ] is None

        assert observation[
            "value_decoded"
        ] is None

        assert observation[
            "equipment_resolution_status"
        ] is None

    db_test(scenario)


# =========================================================
# Structural node versus invalid clinical observation
# =========================================================

async def insert_empty_obx(
    connection,
    group_id,
    *,
    code,
    text,
    sub_id,
):

    await connection.execute(
        """
        INSERT INTO observations (
            observation_group_id,
            observation_code,
            observation_text,
            coding_system,
            sub_id,
            result_status
        )

        VALUES (
            $1, $2, $3,
            'MDC',
            $4,
            'X'
        )
        """,
        group_id,
        code,
        text,
        sub_id,
    )


def test_structural_obx_without_timestamp_allowed(
    event_payload,
):

    async def scenario(connection):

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

        await insert_empty_obx(
            connection,
            seeded["group_id"],
            code="69965",
            text="MDC_DEV_MON_PHYSIO_MULTI_PARAM_MDS",
            sub_id="1.0.0.0",
        )

        group = await retrieve_latest(
            connection,
            event,
        )

        assert group is not None

        assert len(
            group["observations"]
        ) == 2

    db_test(scenario)


def test_invalid_clinical_obx_without_timestamp_excluded(
    event_payload,
):

    async def scenario(connection):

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

        await insert_empty_obx(
            connection,
            seeded["group_id"],
            code="147842",
            text="MDC_ECG_HEART_RATE",
            sub_id="1.7.4.147842",
        )

        group = await retrieve_latest(
            connection,
            event,
        )

        assert group is None

    db_test(scenario)


def test_clinical_code_cannot_use_structural_exemption(
    event_payload,
):

    async def scenario(connection):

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

        await insert_empty_obx(
            connection,
            seeded["group_id"],
            code="147842",
            text="MDC_ECG_HEART_RATE",
            sub_id="1.7.4.0",
        )

        group = await retrieve_latest(
            connection,
            event,
        )

        assert group is None

    db_test(scenario)
