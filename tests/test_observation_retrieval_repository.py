from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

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
            match_conflict
        )

        VALUES (
            $1, 1, $2, $3, $4,
            $5, $6, $7, $8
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