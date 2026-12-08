from datetime import date, datetime, timedelta, timezone

import pytest

from app.observations.retrieval_utils import (
    build_observation_date_range,
    validate_history_pagination,
    ObservationQueryValidationError,
)


# =========================================================
# A. Date-range conversion
# =========================================================

def test_single_calendar_day():

    result = build_observation_date_range(
        date(2026, 12, 7),
        date(2026, 12, 7),
    )

    assert result.start_at.isoformat() == (
        "2026-12-07T00:00:00+07:00"
    )

    assert result.end_at_exclusive.isoformat() == (
        "2026-12-08T00:00:00+07:00"
    )


def test_timezone_conversion_to_utc():

    result = build_observation_date_range(
        date(2026, 12, 7),
        date(2026, 12, 7),
    )

    assert result.start_at.astimezone(
        timezone.utc
    ).isoformat() == (
        "2026-12-06T17:00:00+00:00"
    )


def test_multiple_calendar_days():

    result = build_observation_date_range(
        date(2026, 12, 1),
        date(2026, 12, 7),
    )

    assert (
        result.end_at_exclusive
        - result.start_at
    ) == timedelta(days=7)


def test_year_boundary():

    result = build_observation_date_range(
        date(2026, 12, 31),
        date(2026, 12, 31),
    )

    assert result.end_at_exclusive.date() == (
        date(2027, 1, 1)
    )


def test_leap_year_boundary():

    result = build_observation_date_range(
        date(2028, 2, 29),
        date(2028, 2, 29),
    )

    assert result.end_at_exclusive.date() == (
        date(2028, 3, 1)
    )


def test_maximum_date_range_allowed():

    result = build_observation_date_range(
        date(2026, 12, 1),
        date(2026, 12, 31),
    )

    assert (
        result.end_at_exclusive
        - result.start_at
    ) == timedelta(days=31)


def test_excessive_date_range_rejected():

    with pytest.raises(
        ObservationQueryValidationError
    ):

        build_observation_date_range(
            date(2026, 12, 1),
            date(2027, 1, 1),
        )


def test_reversed_date_range_rejected():

    with pytest.raises(
        ObservationQueryValidationError
    ):

        build_observation_date_range(
            date(2026, 12, 8),
            date(2026, 12, 7),
        )


@pytest.mark.parametrize(
    "value",
    [
        None,
        "2026-12-07",
        datetime(2026, 12, 7),
        123,
    ],
)
def test_invalid_calendar_date_rejected(value):

    with pytest.raises(
        ObservationQueryValidationError
    ):

        build_observation_date_range(
            value,
            date(2026, 12, 7),
        )


def test_invalid_timezone_rejected():

    with pytest.raises(
        ObservationQueryValidationError
    ):

        build_observation_date_range(
            date(2026, 12, 7),
            date(2026, 12, 7),
            "Invalid/Timezone",
        )


def test_configurable_timezone():

    result = build_observation_date_range(
        date(2026, 12, 7),
        date(2026, 12, 7),
        "Asia/Makassar",
    )

    assert result.start_at.isoformat() == (
        "2026-12-07T00:00:00+08:00"
    )


def test_date_overflow_rejected():

    with pytest.raises(
        ObservationQueryValidationError
    ):

        build_observation_date_range(
            date.max,
            date.max,
        )


# =========================================================
# B. Pagination
# =========================================================

@pytest.mark.parametrize(
    "limit,offset",
    [
        (1, 0),
        (100, 0),
        (500, 100),
        (500, 100000),
    ],
)
def test_valid_pagination(limit, offset):

    validate_history_pagination(
        limit,
        offset,
    )


@pytest.mark.parametrize(
    "limit",
    [0, -1, 501, None, True, "100", 1.5],
)
def test_invalid_limit_rejected(limit):

    with pytest.raises(
        ObservationQueryValidationError
    ):

        validate_history_pagination(
            limit,
            0,
        )


@pytest.mark.parametrize(
    "offset",
    [-1, 100001, None, True, "0", 1.5],
)
def test_invalid_offset_rejected(offset):

    with pytest.raises(
        ObservationQueryValidationError
    ):

        validate_history_pagination(
            100,
            offset,
        )