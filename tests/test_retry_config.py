
import pytest

from app.outbound.retry_config import (
    load_retry_policy,
    load_poll_interval,
    load_stale_claim_timeout,
)

from app.outbound.retry_policy import (
    DEFAULT_RETRY_POLICY,
)

# ---------------------------------------------------------
# Default configuration
# ---------------------------------------------------------

def test_default_environment_configuration():

    policy = load_retry_policy({})

    assert policy == DEFAULT_RETRY_POLICY

    assert load_poll_interval({}) == 1.0


# ---------------------------------------------------------
# Custom configuration
# ---------------------------------------------------------

def test_custom_retry_configuration():

    environment = {
        "OUTBOUND_MAX_ATTEMPTS": "8",
        "OUTBOUND_INITIAL_RETRY_DELAY": "3.5",
        "OUTBOUND_BACKOFF_MULTIPLIER": "1.5",
        "OUTBOUND_MAX_RETRY_DELAY": "120",
        "OUTBOUND_RETRY_JITTER": "0.1",
    }

    policy = load_retry_policy(
        environment
    )

    assert policy.max_attempts == 8

    assert policy.initial_delay_seconds == 3.5

    assert policy.backoff_multiplier == 1.5

    assert policy.max_delay_seconds == 120

    assert policy.jitter_ratio == 0.1


def test_partial_environment_configuration():

    policy = load_retry_policy({
        "OUTBOUND_MAX_ATTEMPTS": "3",
    })

    assert policy.max_attempts == 3

    assert policy.initial_delay_seconds == 5

    assert policy.backoff_multiplier == 2


def test_custom_poll_interval():

    interval = load_poll_interval({
        "OUTBOUND_POLL_INTERVAL": "2.5",
    })

    assert interval == 2.5


# ---------------------------------------------------------
# Invalid environment values
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "environment",
    [
        {"OUTBOUND_MAX_ATTEMPTS": "abc"},
        {"OUTBOUND_MAX_ATTEMPTS": "2.5"},
        {"OUTBOUND_MAX_ATTEMPTS": "0"},
        {"OUTBOUND_INITIAL_RETRY_DELAY": "-1"},
        {"OUTBOUND_INITIAL_RETRY_DELAY": "abc"},
        {"OUTBOUND_INITIAL_RETRY_DELAY": "nan"},
        {"OUTBOUND_BACKOFF_MULTIPLIER": "0.5"},
        {"OUTBOUND_MAX_RETRY_DELAY": "inf"},
        {"OUTBOUND_MAX_RETRY_DELAY": "2"},
        {"OUTBOUND_RETRY_JITTER": "0.8"},
        {"OUTBOUND_RETRY_JITTER": "-0.2"},
        {"OUTBOUND_RETRY_JITTER": ""},
    ],
)
def test_invalid_environment_configuration(
    environment,
):

    with pytest.raises(ValueError):

        load_retry_policy(environment)


@pytest.mark.parametrize(
    "value",
    [
        "0",
        "-1",
        "0.01",
        "61",
        "nan",
        "inf",
        "abc",
    ],
)
def test_invalid_poll_interval(value):

    with pytest.raises(ValueError):

        load_poll_interval({
            "OUTBOUND_POLL_INTERVAL": value,
        })


# ---------------------------------------------------------
# Actual process environment
# ---------------------------------------------------------

def test_load_from_process_environment(
    monkeypatch,
):

    monkeypatch.setenv(
        "OUTBOUND_MAX_ATTEMPTS",
        "6",
    )

    monkeypatch.setenv(
        "OUTBOUND_INITIAL_RETRY_DELAY",
        "5",
    )

    monkeypatch.setenv(
        "OUTBOUND_BACKOFF_MULTIPLIER",
        "2",
    )

    monkeypatch.setenv(
        "OUTBOUND_MAX_RETRY_DELAY",
        "60",
    )

    monkeypatch.setenv(
        "OUTBOUND_RETRY_JITTER",
        "0.2",
    )

    monkeypatch.setenv(
        "OUTBOUND_POLL_INTERVAL",
        "3",
    )

    policy = load_retry_policy()

    assert policy.max_attempts == 6

    assert load_poll_interval() == 3.0


# ---------------------------------------------------------
# Interrupted delivery detection configuration
# ---------------------------------------------------------

def test_default_stale_claim_timeout():

    assert load_stale_claim_timeout({}) == 120.0


def test_custom_stale_claim_timeout():

    assert load_stale_claim_timeout({
        "OUTBOUND_STALE_CLAIM_TIMEOUT": "180",
    }) == 180.0


@pytest.mark.parametrize(
    "value",
    [
        "0",
        "-1",
        "29",
        "86401",
        "nan",
        "inf",
        "abc",
    ],
)
def test_invalid_stale_claim_timeout(value):

    with pytest.raises(ValueError):

        load_stale_claim_timeout({
            "OUTBOUND_STALE_CLAIM_TIMEOUT": value,
        })
