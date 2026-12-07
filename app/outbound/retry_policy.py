
import math
import random

from dataclasses import dataclass
from datetime import datetime, timedelta


# ---------------------------------------------------------
# Retry configuration
# ---------------------------------------------------------

@dataclass(frozen=True)
class RetryPolicy:

    max_attempts: int = 5

    initial_delay_seconds: float = 5.0

    backoff_multiplier: float = 2.0

    max_delay_seconds: float = 60.0

    jitter_ratio: float = 0.2


    def __post_init__(self):

        # Reject bool because bool is a subclass
        # of int in Python.

        if (
            type(self.max_attempts) is not int
            or not 1 <= self.max_attempts <= 100
        ):

            raise ValueError(
                "max_attempts must be an integer "
                "between 1 and 100"
            )

        numeric_fields = {
            "initial_delay_seconds": (
                self.initial_delay_seconds
            ),
            "backoff_multiplier": (
                self.backoff_multiplier
            ),
            "max_delay_seconds": (
                self.max_delay_seconds
            ),
            "jitter_ratio": (
                self.jitter_ratio
            ),
        }

        for name, value in numeric_fields.items():

            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):

                raise ValueError(
                    f"{name} must be a finite number"
                )

        if self.initial_delay_seconds <= 0:

            raise ValueError(
                "Initial retry delay must be positive"
            )

        if self.backoff_multiplier < 1:

            raise ValueError(
                "Backoff multiplier must be at least 1"
            )

        if (
            self.max_delay_seconds
            < self.initial_delay_seconds
        ):

            raise ValueError(
                "Maximum retry delay cannot be "
                "less than initial delay"
            )

        if not 0 <= self.jitter_ratio <= 0.5:

            raise ValueError(
                "Jitter ratio must be between 0 and 0.5"
            )


# ---------------------------------------------------------
# Default retry policy
# ---------------------------------------------------------

DEFAULT_RETRY_POLICY = RetryPolicy()


# ---------------------------------------------------------
# Attempt count validation
# ---------------------------------------------------------

def validate_attempt_count(attempt_count):

    if (
        type(attempt_count) is not int
        or attempt_count < 1
    ):

        raise ValueError(
            "Attempt count must be a positive integer"
        )


# ---------------------------------------------------------
# Determine whether another attempt is allowed
# ---------------------------------------------------------

def can_retry(
    attempt_count,
    policy=DEFAULT_RETRY_POLICY,
):

    validate_attempt_count(attempt_count)

    return attempt_count < policy.max_attempts


# ---------------------------------------------------------
# Calculate base exponential backoff
# ---------------------------------------------------------

def calculate_base_delay(
    attempt_count,
    policy=DEFAULT_RETRY_POLICY,
):

    validate_attempt_count(attempt_count)

    if not can_retry(attempt_count, policy):

        raise ValueError(
            "Maximum delivery attempts reached"
        )

    delay = float(
        policy.initial_delay_seconds
    )

    # Apply the multiplier incrementally.
    #
    # Stop once the configured cap is reached.
    # This avoids unnecessarily large exponent values.

    for _ in range(attempt_count - 1):

        delay = min(
            delay * policy.backoff_multiplier,
            policy.max_delay_seconds,
        )

        if delay >= policy.max_delay_seconds:

            break

    return delay


# ---------------------------------------------------------
# Calculate retry delay with optional jitter
# ---------------------------------------------------------

def calculate_retry_delay(
    attempt_count,
    policy=DEFAULT_RETRY_POLICY,
    random_source=None,
):

    base_delay = calculate_base_delay(
        attempt_count,
        policy,
    )

    if policy.jitter_ratio == 0:

        return base_delay

    if random_source is None:

        random_source = random.uniform

    jitter_factor = random_source(
        -policy.jitter_ratio,
        policy.jitter_ratio,
    )

    if (
        isinstance(jitter_factor, bool)
        or not isinstance(
            jitter_factor,
            (int, float),
        )
        or not math.isfinite(jitter_factor)
        or not (
            -policy.jitter_ratio
            <= jitter_factor
            <= policy.jitter_ratio
        )
    ):

        raise ValueError(
            "Random jitter value is outside "
            "the configured range"
        )

    delay = base_delay * (
        1 + jitter_factor
    )

    return min(
        delay,
        policy.max_delay_seconds,
    )


# ---------------------------------------------------------
# Calculate the next scheduled attempt
# ---------------------------------------------------------

def calculate_next_attempt_at(
    attempt_count,
    now,
    policy=DEFAULT_RETRY_POLICY,
    random_source=None,
):

    if (
        not isinstance(now, datetime)
        or now.tzinfo is None
        or now.utcoffset() is None
    ):

        raise ValueError(
            "Current time must be a "
            "timezone-aware datetime"
        )

    delay = calculate_retry_delay(
        attempt_count,
        policy=policy,
        random_source=random_source,
    )

    return now + timedelta(
        seconds=delay
    )
