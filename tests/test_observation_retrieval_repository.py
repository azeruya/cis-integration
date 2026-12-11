from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
import json

from app.api.schemas.adt import AdmissionEvent

from app.repositories.observation_repository import (
    find_retrieval_admission,
    find_latest_observation_group,
)

from app.mapping.observation_mapper import (
    map_observation,
)

from tests.test_admission_service import (
    db_test,
    event_payload,
    configure_identity,
)

from tests.test_adt_service import (
    process_event,
)

from app.repositories.observation_repository import (
    find_retrieval_admission,
    find_latest_observation_group,
    find_historical_observation_groups,
)

SENDER_APPLICATION = "Mindray"
SENDER_FACILITY = "SYNTHETIC-GATEWAY"


# =========================================================
# Test helpers
# =========================================================

async def create_test_admission(
    connection,
    event_payload,
):

    event = AdmissionEvent(**event_payload)

    result = await process_event(
        connection,
        event,
    )

    return event, result


async def retrieve_latest(
    connection,
    event,
    **overrides,
):

    arguments = {
        "source_system": event.source_system,
        "facility_code": event.facility_code,
        "visit_number": (
            event.data.admission.visit_number
        ),
        "sender_application": SENDER_APPLICATION,
        "sender_facility": SENDER_FACILITY,
    }

    arguments.update(overrides)

    return await find_latest_observation_group(
        connection,
        **arguments,
    )

# =========================================================
# Strict clinical observation fixture metadata
# =========================================================

SYNTHETIC_CLINICAL_PARAMETERS = {

    "147842": (
        "MDC_ECG_HEART_RATE",
        "1.7.4",
        "264864",
        "MDC_DIM_BEAT_PER_MIN",
    ),

    "150456": (
        "MDC_PULS_OXIM_SAT_O2",
        "1.3.1",
        "262688",
        "MDC_DIM_PERCENT",
    ),

    "151578": (
        "MDC_TTHOR_RESP_RATE",
        "1.7.1",
        "264928",
        "MDC_DIM_RESP_PER_MIN",
    ),

    "150021": (
        "MDC_PRESS_BLD_NONINV_SYS",
        "1.1.9",
        "266016",
        "MDC_DIM_MMHG",
    ),

    "150022": (
        "MDC_PRESS_BLD_NONINV_DIA",
        "1.1.9",
        "266016",
        "MDC_DIM_MMHG",
    ),

    "150023": (
        "MDC_PRESS_BLD_NONINV_MEAN",
        "1.1.9",
        "266016",
        "MDC_DIM_MMHG",
    ),

    "150344": (
        "MDC_TEMP",
        "1.2.1",
        "268192",
        "MDC_DIM_DEGC",
    ),

    "150087": (
        "MDC_PRESS_BLD_VEN_CENT_MEAN",
        "1.1.1",
        "266016",
        "MDC_DIM_MMHG",
    ),
}


async def apply_strict_observation_metadata(
    connection,
    observation_id,
    *,
    observation_code,
    value,
    result_status="F",
):

    definition = (
        SYNTHETIC_CLINICAL_PARAMETERS.get(
            observation_code
        )
    )

    # Unsupported codes remain unchanged.
    # Some repository tests deliberately use them.

    if definition is None:

        return

    (
        observation_text,
        channel_path,
        unit_code,
        unit_text,
    ) = definition

    system_id, virtual_device_id, channel_id = (
        channel_path.split(".")
    )

    sub_id = (
        f"{channel_path}.{observation_code}"
    )

    if result_status == "X":

        decode_status = "invalid"

        decode_reason = (
            "invalid_result_status"
        )

        decoded_value = None

    else:

        decode_status = "decoded"

        decode_reason = None

        decoded_value = json.dumps({

            "number": str(value),

        })

    # NIBP measurements are aperiodic.

    method_text = (

        "APERIODIC"

        if observation_code in (
            "150021",
            "150022",
            "150023",
        )

        else None
    )

    method_raw = (

        "^APERIODIC"

        if method_text is not None

        else None
    )

    await connection.execute(
        """
        UPDATE observations

        SET
            observation_text = $2,

            sub_id = $3,

            units_code = $4,

            units_text = $5,

            units_coding_system = 'MDC',

            equipment_instance_id =
                '661000049B000205',

            equipment_resolution_status =
                'inherited',

            equipment_identifier_type =
                'EUI-64',

            equipment_namespace = NULL,

            equipment_device_type_hint = NULL,

            containment_system_id = $6,

            containment_virtual_device_id = $7,

            containment_channel_id = $8,

            containment_metric_id = $9,

            containment_extension_id = NULL,

            value_decode_status = $10,

            value_decode_reason = $11,

            value_decoded = $12::jsonb,

            observation_method_text = $13,

            observation_method_raw = $14

        WHERE observation_id = $1
        """,

        observation_id,

        observation_text,

        sub_id,

        unit_code,

        unit_text,

        system_id,

        virtual_device_id,

        channel_id,

        observation_code,

        decode_status,

        decode_reason,

        decoded_value,

        method_text,

        method_raw,
    )

async def seed_observation_group(
    connection,
    event,
    admission_result,
    *,
    observed_at=None,
    received_at=None,
    message_status="processed",
    direction="inbound",
    message_type="ORU^R01^ORU_R01",
    sender_application=SENDER_APPLICATION,
    sender_facility=SENDER_FACILITY,
    match_status="matched",
    match_method="patient_and_encounter",
    match_conflict=None,
    resolve_patient=True,
    resolve_admission=True,
    resolve_location=True,
    observation_code="147842",
    result_status="F",
    value=Decimal("80"),
    observation_time_override=None,
    service_identifier="182777000",
    service_text="monitoring of patient",
    service_coding_system="SCT",
    strict_metadata=True,
):

    if observed_at is None:

        observed_at = (
            event.data.admission.admitted_at
            + timedelta(hours=1)
        )

    if received_at is None:

        received_at = observed_at

    control_id = (
        "RETRIEVAL-" + uuid4().hex
    )

    message_id = await connection.fetchval(
        """
        INSERT INTO integration_messages (
            direction,
            message_type,
            message_control_id,
            sending_application,
            sending_facility,
            raw_message,
            processing_status,
            received_at,
            processed_at
        )

        VALUES (
            $1, $2, $3, $4, $5,
            $6, $7, $8, $8
        )

        RETURNING integration_message_id;
        """,
        direction,
        message_type,
        control_id,
        sender_application,
        sender_facility,
        "SYNTHETIC RETRIEVAL TEST",
        message_status,
        received_at,
    )

    location_id = None

    if resolve_location:

        location_id = await connection.fetchval(
            """
            SELECT admission_location_id
            FROM admission_locations
            WHERE admission_id = $1
              AND end_at IS NULL;
            """,
            admission_result["admission_id"],
        )

    patient_id = (
        admission_result["patient_id"]
        if resolve_patient else None
    )

    admission_id = (
        admission_result["admission_id"]
        if resolve_admission else None
    )

    group_id = await connection.fetchval(
        """
        INSERT INTO observation_groups (
            integration_message_id,
            group_index,
            group_observed_at,
            resolved_patient_id,
            resolved_admission_id,
            resolved_admission_location_id,
            match_status,
            match_method,
            match_conflict,
            observation_code,
            observation_text,
            coding_system
        )

        VALUES (
            $1, 1, $2, $3, $4,
            $5, $6, $7, $8,
            $9, $10, $11
        )

        RETURNING observation_group_id;
        """,
        message_id,
        observed_at,
        patient_id,
        admission_id,
        location_id,
        match_status,
        match_method,
        match_conflict,
        service_identifier,
        service_text,
        service_coding_system,
    )


    measurement_time = (
        observation_time_override
        if observation_time_override is not None
        else observed_at
    )

    observation_id = await connection.fetchval(
        """
        INSERT INTO observations (
            observation_group_id,
            observation_code,
            observation_text,
            coding_system,
            value_type,
            value_raw,
            value_numeric,
            units_code,
            units_text,
            result_status,
            observed_at,
            resolved_admission_location_id
        )

        VALUES (
            $1, $2,
            'MDC_ECG_HEART_RATE',
            'MDC',
            'NM',
            $3, $4,
            '264864',
            'MDC_DIM_BEAT_PER_MIN',
            $5, $6, $7
        )

        RETURNING observation_id;
        """,
        group_id,
        observation_code,
        str(value),
        value,
        result_status,
        measurement_time,
        location_id,
    )

    if strict_metadata:

        await apply_strict_observation_metadata(
            connection,
            observation_id,
            observation_code=observation_code,
            value=value,
            result_status=result_status,
        )

    return {
        "group_id": group_id,
        "message_id": message_id,
        "control_id": control_id,
        "observation_id": observation_id,
        "observed_at": observed_at,
    }


# =========================================================
# A. Admission scope
# =========================================================

def test_retrieval_admission_found(
    event_payload,
):

    async def scenario(connection):

        event, result = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        admission = await find_retrieval_admission(
            connection,
            source_system=event.source_system,
            facility_code=event.facility_code,
            visit_number=(
                event.data.admission.visit_number
            ),
        )

        assert admission is not None

        assert admission["admission_id"] == (
            result["admission_id"]
        )

        assert admission["patient_id"] == (
            result["patient_id"]
        )

    db_test(scenario)


@pytest.mark.parametrize(
    "field,value",
    [
        ("source_system", "OTHER-SOURCE"),
        ("facility_code", "OTHER-FACILITY"),
        ("visit_number", "UNKNOWN-VISIT"),
    ],
)
def test_admission_lookup_requires_correct_scope(
    event_payload,
    field,
    value,
):

    async def scenario(connection):

        event, _ = await create_test_admission(
            connection,
            event_payload,
        )

        arguments = {
            "source_system": event.source_system,
            "facility_code": event.facility_code,
            "visit_number": (
                event.data.admission.visit_number
            ),
        }

        arguments[field] = value

        result = await find_retrieval_admission(
            connection,
            **arguments,
        )

        assert result is None

    db_test(scenario)


# =========================================================
# B. Successful retrieval
# =========================================================

def test_latest_group_returned(
    event_payload,
):

    async def scenario(connection):

        event, result = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        seeded = await seed_observation_group(
            connection,
            event,
            result,
        )

        retrieved = await retrieve_latest(
            connection,
            event,
        )

        assert retrieved is not None

        assert retrieved["observation_group_id"] == (
            seeded["group_id"]
        )

        assert retrieved["message_control_id"] == (
            seeded["control_id"]
        )

        assert retrieved["group_observed_at"] == (
            seeded["observed_at"]
        )

        assert len(retrieved["observations"]) == 1

        mapped = map_observation(
            retrieved["observations"][0]
        )

        assert mapped is not None

        assert mapped.field_name == "heart_rate"

        assert mapped.value == Decimal("80")

        assert retrieved["location"] is not None

        assert retrieved["location"]["bed_code"] == (
            event.data.location.bed_code
        )

    db_test(scenario)


def test_admission_without_observations_returns_none(
    event_payload,
):

    async def scenario(connection):

        event, _ = await create_test_admission(
            connection,
            event_payload,
        )

        assert await retrieve_latest(
            connection,
            event,
        ) is None

    db_test(scenario)


def test_missing_location_does_not_invalidate_encounter(
    event_payload,
):

    async def scenario(connection):

        event, result = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        await seed_observation_group(
            connection,
            event,
            result,
            resolve_location=False,
        )

        retrieved = await retrieve_latest(
            connection,
            event,
        )

        assert retrieved is not None

        assert retrieved["location"] is None

        assert retrieved["observations"][0][
            "resolved_admission_location_id"
        ] is None

    db_test(scenario)


# =========================================================
# C. Retrieval scope
# =========================================================

@pytest.mark.parametrize(
    "field,value",
    [
        ("source_system", "OTHER-SOURCE"),
        ("facility_code", "OTHER-FACILITY"),
        ("visit_number", "UNKNOWN-VISIT"),
        ("sender_application", "OTHER-GATEWAY"),
        ("sender_facility", "OTHER-GATEWAY-FACILITY"),
    ],
)
def test_latest_retrieval_requires_correct_scope(
    event_payload,
    field,
    value,
):

    async def scenario(connection):

        event, result = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        await seed_observation_group(
            connection,
            event,
            result,
        )

        retrieved = await retrieve_latest(
            connection,
            event,
            **{field: value},
        )

        assert retrieved is None

    db_test(scenario)


# =========================================================
# D. Message and matching eligibility
# =========================================================

@pytest.mark.parametrize(
    "overrides",
    [
        {"message_status": "needs_reconciliation"},
        {"message_status": "failed"},
        {"message_status": "received"},
        {"direction": "outbound"},
        {"message_type": "ADT^A01"},
        {"match_status": "unmatched"},
        {"match_status": "ambiguous"},
        {"match_status": "conflict"},
        {"match_status": "pending"},
        {"match_method": "location_only"},
        {"match_method": "manual"},
        {"match_conflict": "synthetic_conflict"},
        {"resolve_patient": False},
        {"resolve_admission": False},
        {"observation_code": "UNSUPPORTED"},
    ],
)
def test_ineligible_groups_excluded(
    event_payload,
    overrides,
):

    async def scenario(connection):

        event, result = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        await seed_observation_group(
            connection,
            event,
            result,
            **overrides,
        )

        assert await retrieve_latest(
            connection,
            event,
        ) is None

    db_test(scenario)


# =========================================================
# E. Observation ordering
# =========================================================

def test_latest_uses_observation_time_not_receipt_time(
    event_payload,
):

    async def scenario(connection):

        event, result = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        start = event.data.admission.admitted_at

        latest = await seed_observation_group(
            connection,
            event,
            result,
            observed_at=start + timedelta(hours=2),
            received_at=start + timedelta(hours=2),
            value=Decimal("85"),
        )

        await seed_observation_group(
            connection,
            event,
            result,
            observed_at=start + timedelta(hours=1),
            received_at=start + timedelta(hours=3),
            value=Decimal("70"),
        )

        retrieved = await retrieve_latest(
            connection,
            event,
        )

        assert retrieved["observation_group_id"] == (
            latest["group_id"]
        )

        assert retrieved["observations"][0][
            "value_numeric"
        ] == Decimal("85")

    db_test(scenario)


def test_newer_integrity_conflict_is_excluded(
    event_payload,
):

    async def scenario(connection):

        event, result = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        start = event.data.admission.admitted_at

        eligible = await seed_observation_group(
            connection,
            event,
            result,
            observed_at=start + timedelta(hours=1),
        )

        await seed_observation_group(
            connection,
            event,
            result,
            observed_at=start + timedelta(hours=2),
            message_status="needs_reconciliation",
        )

        retrieved = await retrieve_latest(
            connection,
            event,
        )

        assert retrieved["observation_group_id"] == (
            eligible["group_id"]
        )

    db_test(scenario)


def test_invalid_latest_value_does_not_trigger_fallback(
    event_payload,
):

    async def scenario(connection):

        event, result = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        start = event.data.admission.admitted_at

        await seed_observation_group(
            connection,
            event,
            result,
            observed_at=start + timedelta(hours=1),
        )

        latest = await seed_observation_group(
            connection,
            event,
            result,
            observed_at=start + timedelta(hours=2),
            result_status="X",
        )

        retrieved = await retrieve_latest(
            connection,
            event,
        )

        assert retrieved["observation_group_id"] == (
            latest["group_id"]
        )

        assert map_observation(
            retrieved["observations"][0]
        ) is None

    db_test(scenario)


# =========================================================
# F. Temporal safety
# =========================================================

def test_group_before_admission_excluded(
    event_payload,
):

    async def scenario(connection):

        event, result = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        await seed_observation_group(
            connection,
            event,
            result,
            observed_at=(
                event.data.admission.admitted_at
                - timedelta(seconds=1)
            ),
        )

        assert await retrieve_latest(
            connection,
            event,
        ) is None

    db_test(scenario)


def test_observation_before_admission_excludes_group(
    event_payload,
):

    async def scenario(connection):

        event, result = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        await seed_observation_group(
            connection,
            event,
            result,
            observation_time_override=(
                event.data.admission.admitted_at
                - timedelta(seconds=1)
            ),
        )

        assert await retrieve_latest(
            connection,
            event,
        ) is None

    db_test(scenario)


@pytest.mark.parametrize(
    "offset_seconds,expected_eligible",
    [
        (-1, True),
        (0, False),
        (1, False),
    ],
)
def test_discharge_boundary_rechecked(
    event_payload,
    offset_seconds,
    expected_eligible,
):

    async def scenario(connection):

        event, result = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        discharge_time = (
            event.data.admission.admitted_at
            + timedelta(hours=2)
        )

        observed_at = (
            discharge_time
            + timedelta(seconds=offset_seconds)
        )

        await seed_observation_group(
            connection,
            event,
            result,
            observed_at=observed_at,
        )

        # Test-only state setup to simulate an admission
        # whose discharge time is recorded later.

        await connection.execute(
            """
            UPDATE admissions

            SET status = 'discharged',
                discharged_at = $2

            WHERE admission_id = $1;
            """,
            result["admission_id"],
            discharge_time,
        )

        retrieved = await retrieve_latest(
            connection,
            event,
        )

        assert (
            retrieved is not None
        ) == expected_eligible

    db_test(scenario)


# =========================================================
# OBR block classification and retrieval eligibility
# =========================================================

@pytest.mark.parametrize(
    "identifier,coding_system",
    [
        ("100001", "99MNDRY"),
        ("BOUNDED WAVEFORM", None),
        ("196616", "MDC"),
        ("100000", "99MNDRY"),
        ("UNKNOWN", "MDC"),
        ("182777000", "MDC"),
        ("182777000", None),
        (None, None),
    ],
)
def test_non_parameter_blocks_are_excluded(
    event_payload,
    identifier,
    coding_system,
):

    async def scenario(connection):

        event, result = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        start = event.data.admission.admitted_at

        eligible = await seed_observation_group(
            connection,
            event,
            result,
            observed_at=start + timedelta(hours=1),
            value=Decimal("80"),
        )

        await seed_observation_group(
            connection,
            event,
            result,
            observed_at=start + timedelta(hours=2),
            service_identifier=identifier,
            service_text=None,
            service_coding_system=coding_system,
            value=Decimal("150"),
        )

        retrieved = await retrieve_latest(
            connection,
            event,
        )

        assert retrieved is not None

        assert retrieved["observation_group_id"] == (
            eligible["group_id"]
        )

        assert retrieved["observations"][0][
            "value_numeric"
        ] == Decimal("80")

    db_test(scenario)


def test_spot_parameter_block_is_eligible(
    event_payload,
):

    async def scenario(connection):

        event, result = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        seeded = await seed_observation_group(
            connection,
            event,
            result,
            service_identifier="463890002",
            service_text=(
                "multiple physiological parameter "
                "spot-check analysis system"
            ),
            service_coding_system="SCT",
            value=Decimal("85"),
        )

        retrieved = await retrieve_latest(
            connection,
            event,
        )

        assert retrieved is not None

        assert retrieved["observation_group_id"] == (
            seeded["group_id"]
        )

    db_test(scenario)


def test_only_unknown_blocks_returns_none(
    event_payload,
):

    async def scenario(connection):

        event, result = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        await seed_observation_group(
            connection,
            event,
            result,
            service_identifier=None,
            service_text=None,
            service_coding_system=None,
        )

        retrieved = await retrieve_latest(
            connection,
            event,
        )

        assert retrieved is None

    db_test(scenario)


def test_historical_retrieval_excludes_non_parameter_blocks(
    event_payload,
):

    async def scenario(connection):

        event, result = await create_test_admission(
            connection,
            event_payload,
        )

        start = event.data.admission.admitted_at

        # 1. Valid continuous parameter block
        continuous = await seed_observation_group(
            connection,
            event,
            result,
            observed_at=start + timedelta(hours=1),
            value=Decimal("80"),
        )

        # 2. Non-parameter blocks containing a known HR code
        excluded_services = [
            ("100001", "99MNDRY"),
            ("BOUNDED WAVEFORM", None),
            ("196616", "MDC"),
            ("100000", "99MNDRY"),
            ("UNKNOWN", "MDC"),
            ("182777000", "MDC"),
            (None, None),
        ]

        for index, (
            identifier,
            coding_system,
        ) in enumerate(excluded_services):

            await seed_observation_group(
                connection,
                event,
                result,
                observed_at=(
                    start
                    + timedelta(
                        hours=2,
                        minutes=index,
                    )
                ),
                service_identifier=identifier,
                service_text=None,
                service_coding_system=coding_system,
                value=Decimal("150"),
            )

        # 3. Valid spot parameter block
        spot = await seed_observation_group(
            connection,
            event,
            result,
            observed_at=start + timedelta(hours=3),
            service_identifier="463890002",
            service_text=(
                "multiple physiological parameter "
                "spot-check analysis system"
            ),
            service_coding_system="SCT",
            value=Decimal("85"),
        )

        # 4. Retrieve historical observations
        arguments = {
            "source_system": event.source_system,
            "facility_code": event.facility_code,
            "visit_number": (
                event.data.admission.visit_number
            ),
            "sender_application": SENDER_APPLICATION,
            "sender_facility": SENDER_FACILITY,
            "start_at": start,
            "end_at_exclusive": (
                start + timedelta(hours=4)
            ),
        }

        groups = await find_historical_observation_groups(
            connection,
            **arguments,
            limit=100,
            offset=0,
        )

        # Only continuous and spot parameter blocks
        # should be returned.

        assert len(groups) == 2

        assert [
            group["observation_group_id"]
            for group in groups
        ] == [
            continuous["group_id"],
            spot["group_id"],
        ]

        assert [
            group["observations"][0]["value_numeric"]
            for group in groups
        ] == [
            Decimal("80"),
            Decimal("85"),
        ]

        # 5. Verify filtering occurs before pagination
        first_page = (
            await find_historical_observation_groups(
                connection,
                **arguments,
                limit=1,
                offset=0,
            )
        )

        second_page = (
            await find_historical_observation_groups(
                connection,
                **arguments,
                limit=1,
                offset=1,
            )
        )

        third_page = (
            await find_historical_observation_groups(
                connection,
                **arguments,
                limit=1,
                offset=2,
            )
        )

        assert len(first_page) == 1
        assert len(second_page) == 1
        assert third_page == []

        assert first_page[0]["observation_group_id"] == (
            continuous["group_id"]
        )

        assert second_page[0]["observation_group_id"] == (
            spot["group_id"]
        )

    db_test(scenario)
