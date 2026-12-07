
import math

from datetime import (
    datetime,
    timedelta,
    timezone,
)

import pytest

from app.outbound.retry_policy import (
    RetryPolicy,
    DEFAULT_RETRY_POLICY,
    can_retry,
    calculate_base_delay,
    calculate_retry_delay,
    calculate_next_attempt_at,
)


# ---------------------------------------------------------
# Default configuration
# ---------------------------------------------------------

def test_default_retry_policy():

    policy = DEFAULT_RETRY_POLICY

    assert policy.max_attempts == 5

    assert policy.initial_delay_seconds == 5

    assert policy.backoff_multiplier == 2

    assert policy.max_delay_seconds == 60

    assert policy.jitter_ratio == 0.2


# ---------------------------------------------------------
# Attempt limit
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "attempt_count,expected",
    [
        (1, True),
        (2, True),
        (3, True),
        (4, True),
        (5, False),
        (6, False),
    ],
)
def test_retry_attempt_limit(
    attempt_count,
    expected,
):

    assert can_retry(
        attempt_count
    ) is expected


def test_single_attempt_disables_retries():

    policy = RetryPolicy(
        max_attempts=1,
    )

    assert can_retry(
        1,
        policy,
    ) is False


# ---------------------------------------------------------
# Invalid attempt counts
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "attempt_count",
    [
        0,
        -1,
        1.5,
        True,
        "2",
        None,
    ],
)
def test_invalid_attempt_count(
    attempt_count,
):

    with pytest.raises(ValueError):

        can_retry(attempt_count)


# ---------------------------------------------------------
# Exponential backoff
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "attempt_count,expected",
    [
        (1, 5),
        (2, 10),
        (3, 20),
        (4, 40),
    ],
)
def test_default_base_backoff(
    attempt_count,
    expected,
):

    assert calculate_base_delay(
        attempt_count
    ) == expected


def test_maximum_delay_cap():

    policy = RetryPolicy(
        max_attempts=10,
        initial_delay_seconds=5,
        max_delay_seconds=60,
    )

    assert calculate_base_delay(
        5,
        policy,
    ) == 60

    assert calculate_base_delay(
        9,
        policy,
    ) == 60


def test_constant_delay():

    policy = RetryPolicy(
        backoff_multiplier=1,
        jitter_ratio=0,
    )

    assert calculate_retry_delay(
        1,
        policy,
    ) == 5

    assert calculate_retry_delay(
        4,
        policy,
    ) == 5


def test_custom_backoff_multiplier():

    policy = RetryPolicy(
        initial_delay_seconds=4,
        backoff_multiplier=1.5,
        jitter_ratio=0,
    )

    assert calculate_retry_delay(
        3,
        policy,
    ) == 9


def test_no_delay_after_maximum_attempts():

    with pytest.raises(
        ValueError,
        match="Maximum delivery attempts",
    ):

        calculate_retry_delay(5)


# ---------------------------------------------------------
# Jitter
# ---------------------------------------------------------

def test_jitter_disabled():

    policy = RetryPolicy(
        jitter_ratio=0,
    )

    def unexpected_random_call(*args):

        pytest.fail(
            "Random source must not be called"
        )

    delay = calculate_retry_delay(
        2,
        policy,
        random_source=unexpected_random_call,
    )

    assert delay == 10


@pytest.mark.parametrize(
    "jitter,expected",
    [
        (-0.2, 8),
        (0.0, 10),
        (0.2, 12),
    ],
)
def test_deterministic_jitter(
    jitter,
    expected,
):

    delay = calculate_retry_delay(
        2,
        random_source=(
            lambda lower, upper: jitter
        ),
    )

    assert delay == pytest.approx(
        expected
    )


def test_jitter_respects_maximum_delay():

    policy = RetryPolicy(
        max_attempts=10,
        max_delay_seconds=60,
    )

    delay = calculate_retry_delay(
        5,
        policy,
        random_source=(
            lambda lower, upper: upper
        ),
    )

    assert delay == 60


def test_random_delay_within_bounds():

    for _ in range(100):

        delay = calculate_retry_delay(
            2
        )

        assert 8 <= delay <= 12


@pytest.mark.parametrize(
    "invalid_jitter",
    [
        -0.3,
        0.3,
        math.nan,
        math.inf,
        "invalid",
    ],
)
def test_invalid_jitter_source(
    invalid_jitter,
):

    with pytest.raises(ValueError):

        calculate_retry_delay(
            2,
            random_source=(
                lambda lower, upper:
                    invalid_jitter
            ),
        )


# ---------------------------------------------------------
# Retry scheduling
# ---------------------------------------------------------

def test_next_attempt_timestamp():

    now = datetime(
        2026, 12, 7,
        10, 0, 0,
        tzinfo=timezone.utc,
    )

    scheduled = calculate_next_attempt_at(
        2,
        now,
        random_source=(
            lambda lower, upper: 0
        ),
    )

    assert scheduled == (
        now + timedelta(seconds=10)
    )


def test_timezone_is_preserved():

    tz = timezone(
        timedelta(hours=7)
    )

    now = datetime(
        2026, 12, 7,
        10, 0, 0,
        tzinfo=tz,
    )

    scheduled = calculate_next_attempt_at(
        1,
        now,
        random_source=(
            lambda lower, upper: 0
        ),
    )

    assert scheduled.utcoffset() == (
        timedelta(hours=7)
    )

    assert scheduled == (
        now + timedelta(seconds=5)
    )


@pytest.mark.parametrize(
    "now",
    [
        datetime(2026, 12, 7, 10, 0),
        "2026-12-07T10:00:00+07:00",
        None,
    ],
)
def test_invalid_scheduling_timestamp(now):

    with pytest.raises(ValueError):

        calculate_next_attempt_at(
            1,
            now,
        )


# ---------------------------------------------------------
# Invalid policy configuration
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "overrides",
    [
        {"max_attempts": 0},
        {"max_attempts": 101},
        {"max_attempts": True},
        {"max_attempts": 2.5},
        {"initial_delay_seconds": 0},
        {"initial_delay_seconds": -1},
        {"initial_delay_seconds": math.nan},
        {"initial_delay_seconds": True},
        {"backoff_multiplier": 0.5},
        {"backoff_multiplier": math.inf},
        {"max_delay_seconds": 4},
        {"jitter_ratio": -0.1},
        {"jitter_ratio": 0.6},
        {"jitter_ratio": "0.2"},
    ],
)
def test_invalid_retry_policy(overrides):

    with pytest.raises(ValueError):

        RetryPolicy(**overrides)
