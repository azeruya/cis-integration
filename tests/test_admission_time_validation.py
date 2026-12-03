from datetime import datetime, timezone

import pytest

from app.integration.patient_matching import (
    admission_time_conflict,
)


ADMITTED_AT = datetime(
    2026, 12, 3, 9, 0, tzinfo=timezone.utc
)

DISCHARGED_AT = datetime(
    2026, 12, 3, 13, 0, tzinfo=timezone.utc
)

ADMISSION = {
    "status": "matched",
    "admitted_at": ADMITTED_AT,
    "discharged_at": DISCHARGED_AT,
}


@pytest.mark.parametrize(
    "hour, expected",
    [
        (8, "observation_before_admission"),
        (9, None),
        (11, None),
        (13, "observation_at_or_after_discharge"),
        (14, "observation_at_or_after_discharge"),
    ],
)
def test_admission_time(hour, expected):

    observed_at = datetime(
        2026, 12, 3, hour, 0, tzinfo=timezone.utc
    )

    assert admission_time_conflict(
        ADMISSION,
        observed_at,
    ) == expected


def test_missing_observation_timestamp():
    assert admission_time_conflict(
        ADMISSION,
        None,
    ) == "missing_observation_timestamp"


def test_active_admission():

    admission = {
        **ADMISSION,
        "discharged_at": None,
    }

    observed_at = datetime(
        2026, 12, 3, 15, 0, tzinfo=timezone.utc
    )

    assert admission_time_conflict(
        admission,
        observed_at,
    ) is None