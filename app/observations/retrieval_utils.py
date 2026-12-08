from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


# =========================================================
# Retrieval limits
# =========================================================

DEFAULT_HISTORY_LIMIT = 100

MAX_HISTORY_LIMIT = 500

MAX_HISTORY_DAYS = 31

MAX_HISTORY_OFFSET = 100_000

DEFAULT_HOSPITAL_TIMEZONE = "Asia/Jakarta"


# =========================================================
# Exceptions
# =========================================================

class ObservationQueryValidationError(ValueError):
    pass


# =========================================================
# Date-range result
# =========================================================

@dataclass(frozen=True)
class ObservationDateRange:

    start_date: date

    end_date: date

    timezone: str

    start_at: datetime

    end_at_exclusive: datetime


# =========================================================
# Date-range validation
# =========================================================

def build_observation_date_range(
    start_date,
    end_date,
    timezone_name=DEFAULT_HOSPITAL_TIMEZONE,
):

    if (
        type(start_date) is not date
        or type(end_date) is not date
    ):

        raise ObservationQueryValidationError(
            "Start and end dates must be calendar dates"
        )

    if end_date < start_date:

        raise ObservationQueryValidationError(
            "End date must not precede start date"
        )

    number_of_days = (
        end_date - start_date
    ).days + 1

    if number_of_days > MAX_HISTORY_DAYS:

        raise ObservationQueryValidationError(
            f"Date range must not exceed "
            f"{MAX_HISTORY_DAYS} days"
        )

    try:

        hospital_timezone = ZoneInfo(
            timezone_name
        )

    except (
        ZoneInfoNotFoundError,
        TypeError,
        ValueError,
    ) as exc:

        raise ObservationQueryValidationError(
            "Invalid hospital timezone"
        ) from exc

    try:

        exclusive_end_date = (
            end_date + timedelta(days=1)
        )

    except OverflowError as exc:

        raise ObservationQueryValidationError(
            "End date exceeds supported range"
        ) from exc

    start_at = datetime.combine(
        start_date,
        time.min,
        tzinfo=hospital_timezone,
    )

    end_at_exclusive = datetime.combine(
        exclusive_end_date,
        time.min,
        tzinfo=hospital_timezone,
    )

    return ObservationDateRange(
        start_date=start_date,
        end_date=end_date,
        timezone=timezone_name,
        start_at=start_at,
        end_at_exclusive=end_at_exclusive,
    )


# =========================================================
# Pagination validation
# =========================================================

def validate_history_pagination(
    limit,
    offset,
):

    if (
        type(limit) is not int
        or not 1 <= limit <= MAX_HISTORY_LIMIT
    ):

        raise ObservationQueryValidationError(
            f"Limit must be between 1 and "
            f"{MAX_HISTORY_LIMIT}"
        )

    if (
        type(offset) is not int
        or not 0 <= offset <= MAX_HISTORY_OFFSET
    ):

        raise ObservationQueryValidationError(
            f"Offset must be between 0 and "
            f"{MAX_HISTORY_OFFSET}"
        )