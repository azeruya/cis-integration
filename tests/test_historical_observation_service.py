from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.services.observation_service import (
    retrieve_historical_observations,
    ObservationAdmissionNotFoundError,
)

from app.observations.retrieval_utils import (
    ObservationQueryValidationError,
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

from tests.test_observation_retrieval_repository import (
    apply_strict_observation_metadata,
)


# =========================================================
# Helpers
# =========================================================

async def retrieve_history(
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

        "start_date": date(2026, 12, 4),

        "end_date": date(2026, 12, 4),

        "timezone_name": "Asia/Jakarta",

        "limit": 100,

        "offset": 0,
    }

    arguments.update(overrides)

    return await retrieve_historical_observations(
        connection,
        **arguments,
    )


async def seed_history(
    connection,
    event,
    admission,
    count=5,
):

    start = event.data.admission.admitted_at

    seeded = []

    for index in range(count):

        record = await seed_observation_group(
            connection,
            event,
            admission,
            observed_at=(
                start + timedelta(hours=index + 1)
            ),
            value=Decimal(80 + index),
            result_status="R",
        )

        seeded.append(record)

    return seeded


# =========================================================
# A. Historical retrieval
# =========================================================

def test_history_returns_chronological_records(
    event_payload,
):

    async def scenario(connection):

        event, admission = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        seeded = await seed_history(
            connection,
            event,
            admission,
        )

        result = await retrieve_history(
            connection,
            event,
        )

        records = result["records"]

        assert len(records) == 5

        assert [
            record["observation_group_id"]
            for record in records
        ] == [
            str(item["group_id"])
            for item in seeded
        ]

        assert [
            record["vital_signs"]["heart_rate"]
            for record in records
        ] == [
            Decimal("80"),
            Decimal("81"),
            Decimal("82"),
            Decimal("83"),
            Decimal("84"),
        ]

        assert result["pagination"]["has_more"] is False

    db_test(scenario)


def test_history_preserves_unconfirmed_metadata(
    event_payload,
):

    async def scenario(connection):

        event, admission = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        await seed_history(
            connection,
            event,
            admission,
            count=1,
        )

        result = await retrieve_history(
            connection,
            event,
        )

        metadata = result["records"][0][
            "measurements"
        ]["heart_rate"]

        assert metadata["result_status"] == "R"

        assert metadata["confirmed_by_user"] is False

    db_test(scenario)


def test_empty_history_returns_empty_list(
    event_payload,
):

    async def scenario(connection):

        event, _ = await create_test_admission(
            connection,
            event_payload,
        )

        result = await retrieve_history(
            connection,
            event,
        )

        assert result["records"] == []

        assert result["pagination"] == {
            "limit": 100,
            "offset": 0,
            "returned": 0,
            "has_more": False,
            "next_offset": None,
            "offset_limit_reached": False,
        }

    db_test(scenario)


# =========================================================
# B. Pagination
# =========================================================

def test_history_pagination(
    event_payload,
):

    async def scenario(connection):

        event, admission = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        await seed_history(
            connection,
            event,
            admission,
        )

        first = await retrieve_history(
            connection,
            event,
            limit=2,
            offset=0,
        )

        second = await retrieve_history(
            connection,
            event,
            limit=2,
            offset=2,
        )

        third = await retrieve_history(
            connection,
            event,
            limit=2,
            offset=4,
        )

        assert len(first["records"]) == 2

        assert len(second["records"]) == 2

        assert len(third["records"]) == 1

        assert first["pagination"]["has_more"] is True

        assert first["pagination"]["next_offset"] == 2

        assert second["pagination"]["next_offset"] == 4

        assert third["pagination"]["has_more"] is False

        assert third["pagination"]["next_offset"] is None

        all_records = (
            first["records"]
            + second["records"]
            + third["records"]
        )

        identifiers = [
            record["observation_group_id"]
            for record in all_records
        ]

        assert len(set(identifiers)) == 5

    db_test(scenario)


def test_offset_beyond_available_records(
    event_payload,
):

    async def scenario(connection):

        event, admission = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        await seed_history(
            connection,
            event,
            admission,
            count=2,
        )

        result = await retrieve_history(
            connection,
            event,
            offset=10,
        )

        assert result["records"] == []

        assert result["pagination"]["has_more"] is False

    db_test(scenario)


def test_exact_page_size_has_no_more(
    event_payload,
):

    async def scenario(connection):

        event, admission = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        await seed_history(
            connection,
            event,
            admission,
            count=2,
        )

        result = await retrieve_history(
            connection,
            event,
            limit=2,
        )

        assert len(result["records"]) == 2

        assert result["pagination"]["has_more"] is False

    db_test(scenario)


# =========================================================
# C. Date-range filtering
# =========================================================

def test_history_excludes_other_calendar_dates(
    event_payload,
):

    async def scenario(connection):

        event, admission = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        await seed_history(
            connection,
            event,
            admission,
        )

        result = await retrieve_history(
            connection,
            event,
            start_date=date(2026, 12, 5),
            end_date=date(2026, 12, 5),
        )

        assert result["records"] == []

    db_test(scenario)


def test_end_date_includes_fractional_seconds(
    event_payload,
):

    async def scenario(connection):

        event, admission = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        midnight = (
            event.data.admission.admitted_at
            .replace(
                hour=0,
                minute=0,
                second=0,
                microsecond=0,
            )
            + timedelta(days=1)
        )

        included = await seed_observation_group(
            connection,
            event,
            admission,
            observed_at=(
                midnight - timedelta(microseconds=1)
            ),
        )

        await seed_observation_group(
            connection,
            event,
            admission,
            observed_at=midnight,
        )

        result = await retrieve_history(
            connection,
            event,
        )

        assert len(result["records"]) == 1

        assert result["records"][0][
            "observation_group_id"
        ] == str(included["group_id"])

    db_test(scenario)


def test_history_includes_start_midnight(
    event_payload,
):

    async def scenario(connection):

        event, admission = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        midnight = (
            event.data.admission.admitted_at
            .replace(
                hour=0,
                minute=0,
                second=0,
                microsecond=0,
            )
            + timedelta(days=1)
        )

        await seed_observation_group(
            connection,
            event,
            admission,
            observed_at=(
                midnight - timedelta(microseconds=1)
            ),
        )

        included = await seed_observation_group(
            connection,
            event,
            admission,
            observed_at=midnight,
        )

        result = await retrieve_history(
            connection,
            event,
            start_date=date(2026, 12, 5),
            end_date=date(2026, 12, 5),
        )

        assert len(result["records"]) == 1

        assert result["records"][0][
            "observation_group_id"
        ] == str(included["group_id"])

    db_test(scenario)


# =========================================================
# D. Clinical eligibility
# =========================================================

@pytest.mark.parametrize(
    "overrides",
    [
        {"message_status": "needs_reconciliation"},
        {"match_status": "unmatched"},
        {"match_status": "conflict"},
        {"match_method": "location_only"},
        {"resolve_patient": False},
        {"resolve_admission": False},
        {"observation_code": "UNSUPPORTED"},
    ],
)
def test_history_excludes_ineligible_groups(
    event_payload,
    overrides,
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
            **overrides,
        )

        result = await retrieve_history(
            connection,
            event,
        )

        assert result["records"] == []

    db_test(scenario)


def test_history_excludes_demo_measurement(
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
            result_status="R",
        )

        await connection.execute(
            """
            UPDATE observations

            SET abnormal_flags = 'DEMO'

            WHERE observation_id = $1;
            """,
            seeded["observation_id"],
        )

        result = await retrieve_history(
            connection,
            event,
        )

        record = result["records"][0]

        assert record["vital_signs"][
            "heart_rate"
        ] is None

        assert record["record_status"] == (
            "unavailable"
        )

        assert record["measurements"][
            "heart_rate"
        ]["status"] == "invalid"

    db_test(scenario)


# =========================================================
# E. Authorization scope
# =========================================================

@pytest.mark.parametrize(
    "field,value",
    [
        ("visit_number", "UNKNOWN-VISIT"),
        ("facility_code", "OTHER-FACILITY"),
        ("source_system", "OTHER-SOURCE"),
    ],
)
def test_history_requires_authorized_admission(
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

        await seed_history(
            connection,
            event,
            admission,
            count=1,
        )

        with pytest.raises(
            ObservationAdmissionNotFoundError
        ):

            await retrieve_history(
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
def test_history_requires_authorized_sender(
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

        await seed_history(
            connection,
            event,
            admission,
            count=1,
        )

        result = await retrieve_history(
            connection,
            event,
            **{field: value},
        )

        assert result["records"] == []

    db_test(scenario)


# =========================================================
# F. Invalid request handling
# =========================================================

@pytest.mark.parametrize(
    "overrides",
    [
        {"limit": 0},
        {"limit": 501},
        {"offset": -1},
        {"start_date": date(2026, 12, 5)},
        {"end_date": date(2027, 2, 1)},
    ],
)
def test_invalid_history_request_rejected(
    event_payload,
    overrides,
):

    async def scenario(connection):

        event, _ = await create_test_admission(
            connection,
            event_payload,
        )

        with pytest.raises(
            ObservationQueryValidationError
        ):

            await retrieve_history(
                connection,
                event,
                **overrides,
            )

    db_test(scenario)


# =========================================================
# G. Group integrity and deterministic pagination
# =========================================================

def test_pagination_never_splits_observation_group(
    event_payload,
):

    async def scenario(connection):

        event, admission = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        seeded = await seed_history(
            connection,
            event,
            admission,
            count=2,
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
                observed_at
            )
            VALUES (
                $1,
                '150456',
                'MDC_PULS_OXIM_SAT_O2',
                'MDC',
                'NM',
                '98',
                98,
                '262688',
                'MDC_DIM_PERCENT',
                'R',
                $2
            )

            RETURNING observation_id;
            """,
            seeded[0]["group_id"],
            seeded[0]["observed_at"],
        )

        await apply_strict_observation_metadata(
            connection,
            observation_id,
            observation_code="150456",
            value=Decimal("98"),
            result_status="R",
        )

        result = await retrieve_history(
            connection,
            event,
            limit=1,
        )

        assert len(result["records"]) == 1

        record = result["records"][0]

        assert record["summary"]["available"] == 2

        assert record["vital_signs"][
            "heart_rate"
        ] == Decimal("80")

        assert record["vital_signs"][
            "spo2"
        ] == Decimal("98")

        assert result["pagination"]["has_more"] is True

    db_test(scenario)


def test_equal_timestamps_have_stable_page_order(
    event_payload,
):

    async def scenario(connection):

        event, admission = (
            await create_test_admission(
                connection,
                event_payload,
            )
        )

        observed_at = (
            event.data.admission.admitted_at
            + timedelta(hours=1)
        )

        for _ in range(3):

            await seed_observation_group(
                connection,
                event,
                admission,
                observed_at=observed_at,
                received_at=observed_at,
            )

        full = await retrieve_history(
            connection,
            event,
        )

        paginated = []

        for offset in range(3):

            result = await retrieve_history(
                connection,
                event,
                limit=1,
                offset=offset,
            )

            paginated.extend(
                result["records"]
            )

        assert paginated == full["records"]

    db_test(scenario)


def test_history_orders_delayed_messages_by_observation_time(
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

        later = await seed_observation_group(
            connection,
            event,
            admission,
            observed_at=start + timedelta(hours=2),
            received_at=start + timedelta(hours=2),
        )

        earlier = await seed_observation_group(
            connection,
            event,
            admission,
            observed_at=start + timedelta(hours=1),
            received_at=start + timedelta(hours=3),
        )

        result = await retrieve_history(
            connection,
            event,
        )

        assert [
            record["observation_group_id"]
            for record in result["records"]
        ] == [
            str(earlier["group_id"]),
            str(later["group_id"]),
        ]

    db_test(scenario)