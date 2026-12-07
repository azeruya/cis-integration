
import os
import math

from app.outbound.retry_policy import (
    RetryPolicy,
)


# ---------------------------------------------------------
# Environment parsing helpers
# ---------------------------------------------------------

def read_int(
    environment,
    name,
    default,
):

    raw = environment.get(name)

    if raw is None:

        return default

    try:

        return int(raw)

    except (TypeError, ValueError):

        raise ValueError(
            f"{name} must be an integer"
        ) from None


def read_float(
    environment,
    name,
    default,
):

    raw = environment.get(name)

    if raw is None:

        return default

    try:

        value = float(raw)

    except (TypeError, ValueError):

        raise ValueError(
            f"{name} must be a number"
        ) from None

    if not math.isfinite(value):

        raise ValueError(
            f"{name} must be finite"
        )

    return value


# ---------------------------------------------------------
# Load retry configuration
# ---------------------------------------------------------

def load_retry_policy(environment=None):

    if environment is None:

        environment = os.environ

    return RetryPolicy(

        max_attempts=read_int(
            environment,
            "OUTBOUND_MAX_ATTEMPTS",
            5,
        ),

        initial_delay_seconds=read_float(
            environment,
            "OUTBOUND_INITIAL_RETRY_DELAY",
            5.0,
        ),

        backoff_multiplier=read_float(
            environment,
            "OUTBOUND_BACKOFF_MULTIPLIER",
            2.0,
        ),

        max_delay_seconds=read_float(
            environment,
            "OUTBOUND_MAX_RETRY_DELAY",
            60.0,
        ),

        jitter_ratio=read_float(
            environment,
            "OUTBOUND_RETRY_JITTER",
            0.2,
        ),

    )


# ---------------------------------------------------------
# Load worker polling interval
# ---------------------------------------------------------

def load_poll_interval(environment=None):

    if environment is None:

        environment = os.environ

    interval = read_float(
        environment,
        "OUTBOUND_POLL_INTERVAL",
        1.0,
    )

    if not 0.1 <= interval <= 60:

        raise ValueError(
            "OUTBOUND_POLL_INTERVAL must be "
            "between 0.1 and 60 seconds"
        )

    return interval

# ---------------------------------------------------------
# Interrupted delivery detection configuration
# ---------------------------------------------------------

def load_stale_claim_timeout(environment=None):

    if environment is None:
        environment = os.environ

    timeout = read_float(
        environment,
        "OUTBOUND_STALE_CLAIM_TIMEOUT",
        120.0,
    )

    if not 30 <= timeout <= 86400:

        raise ValueError(
            "OUTBOUND_STALE_CLAIM_TIMEOUT must be "
            "between 30 and 86400 seconds"
        )

    return timeout