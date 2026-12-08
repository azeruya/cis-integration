from datetime import timedelta
from decimal import Decimal

import pytest

from app.services.observation_service import (
    retrieve_latest_observation,
    ObservationAdmissionNotFoundError,
    ObservationNotFoundError,
)

from tests.test_admission_service import (
    db_test,
    event_payload,
    configure_identity,
)

from tests.test_observation_retrieval_repository import (
    create_test_admission,
    seed_observation_group,
    SENDER_APPLICATION,
    SENDER_FACILITY,
)


# =========================================================
# Service helper
# =========================================================

async def retrieve_record(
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

    return await retrieve_latest_observation(
        connection,
        **arguments,
    )


# =========================================================
# A. Successful retrieval
# =========================================================

def test_service_returns_aggregated_observation(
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
        )

        result = await retrieve_record(
            connection,
            event,
        )

        assert result["record_status"] == "partial"

        assert result["vital_signs"][
            "heart_rate"
        ] == Decimal("80")

        assert result["summary"]["available"] == 1

        assert result["summary"]["missing"] == 7

    db_test(scenario)


# =========================================================
# B. Admission and observation availability
# =========================================================

def test_service_unknown_admission(
    event_payload,
):

    async def scenario(connection):

        event, _ = await create_test_admission(
            connection,
            event_payload,
        )

        with pytest.raises(
            ObservationAdmissionNotFoundError
        ):

            await retrieve_record(
                connection,
                event,
                visit_number="UNKNOWN-VISIT",
            )

    db_test(scenario)


def test_service_admission_without_observations(
    event_payload,
):

    async def scenario(connection):

        event, _ = await create_test_admission(
            connection,
            event_payload,
        )

        with pytest.raises(
            ObservationNotFoundError
        ):

            await retrieve_record(
                connection,
                event,
            )

    db_test(scenario)


def test_service_cancelled_admission_not_returned(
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
        )

        await connection.execute(
            """
            UPDATE admissions
            SET status = 'cancelled'
            WHERE admission_id = $1;
            """,
            admission["admission_id"],
        )

        with pytest.raises(
            ObservationAdmissionNotFoundError
        ):

            await retrieve_record(
                connection,
                event,
            )

    db_test(scenario)


# =========================================================
# C. Authorization scope
# =========================================================

@pytest.mark.parametrize(
    "field,value",
    [
        ("source_system", "OTHER-SOURCE"),
        ("facility_code", "OTHER-FACILITY"),
    ],
)
def test_service_rejects_wrong_admission_scope(
    event_payload,
    field,
    value,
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
        )

        with pytest.raises(
            ObservationAdmissionNotFoundError
        ):

            await retrieve_record(
                connection,
                event,
                **{field: value},
            )

    db_test(scenario)


@pytest.mark.parametrize(
    "field,value",
    [
        ("sender_application", "OTHER-GATEWAY"),
        ("sender_facility", "OTHER-FACILITY"),
    ],
)
def test_service_rejects_wrong_sender_scope(
    event_payload,
    field,
    value,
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
        )

        with pytest.raises(
            ObservationNotFoundError
        ):

            await retrieve_record(
                connection,
                event,
                **{field: value},
            )

    db_test(scenario)


# =========================================================
# D. Message integrity
# =========================================================

def test_service_excludes_integrity_conflict(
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
            message_status="needs_reconciliation",
        )

        with pytest.raises(
            ObservationNotFoundError
        ):

            await retrieve_record(
                connection,
                event,
            )

    db_test(scenario)


# =========================================================
# E. Latest observation semantics
# =========================================================

def test_invalid_latest_record_does_not_return_old_value(
    event_payload,
):

    async def scenario(connection):

        event, admission = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        start = event.data.admission.admitted_at

        await seed_observation_group(
            connection,
            event,
            admission,
            observed_at=start + timedelta(hours=1),
            value=Decimal("80"),
        )

        latest = await seed_observation_group(
            connection,
            event,
            admission,
            observed_at=start + timedelta(hours=2),
            result_status="X",
        )

        result = await retrieve_record(
            connection,
            event,
        )

        assert result["observation_group_id"] == (
            str(latest["group_id"])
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

    db_test(scenario)


def test_service_detects_ambiguous_measurements(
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

        await connection.execute(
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
                sub_id
            )
            VALUES (
                $1,
                '147842',
                'MDC_ECG_HEART_RATE',
                'MDC',
                'NM',
                '85',
                85,
                '264864',
                'MDC_DIM_BEAT_PER_MIN',
                'F',
                $2,
                'SECOND-CHANNEL'
            );
            """,
            seeded["group_id"],
            seeded["observed_at"],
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
        ]["status"] == "ambiguous"

        assert result["summary"]["ambiguous"] == 1

    db_test(scenario)

def test_service_returns_unconfirmed_mindray_value(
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
            result_status="R",
        )

        result = await retrieve_record(
            connection,
            event,
        )

        assert result["vital_signs"][
            "heart_rate"
        ] == Decimal("80")

        metadata = result["measurements"][
            "heart_rate"
        ]

        assert metadata["status"] == "available"

        assert metadata["result_status"] == "R"

        assert metadata["confirmed_by_user"] is False

    db_test(scenario)


@pytest.mark.parametrize(
    "flags",
    [
        "DEMO",
        "INV",
        "DEMO~INV",
    ],
)
def test_service_excludes_flagged_measurement(
    event_payload,
    flags,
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
            result_status="R",
        )

        await connection.execute(
            """
            UPDATE observations
            SET abnormal_flags = $2
            WHERE observation_id = $1;
            """,
            seeded["observation_id"],
            flags,
        )

        result = await retrieve_record(
            connection,
            event,
        )

        assert result["vital_signs"][
            "heart_rate"
        ] is None

        assert result["measurements"]["heart_rate"][
            "status"
        ] == "invalid"

    db_test(scenario)