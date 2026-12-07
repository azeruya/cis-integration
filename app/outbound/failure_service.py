
from app.outbound.failure_classifier import (
    classify_transport_failure,
)

from app.outbound.delivery_service import (
    record_safe_delivery_failure,
    record_uncertain_delivery,
)

from app.outbound.retry_policy import (
    RetryPolicy,
    DEFAULT_RETRY_POLICY,
)


# ---------------------------------------------------------
# Public transport failure handling service
# ---------------------------------------------------------

async def record_transport_failure(
    claimed,
    error,
    policy=DEFAULT_RETRY_POLICY,
    random_source=None,
):

    """
    Classify a transport failure and persist the
    corresponding delivery outcome.

    Only call this for failures arising from
    the current claimed delivery's network exchange.

    Database persistence failures must not be
    passed to this function as transport failures.

    Returns the committed outcome and classification.

    The caller remains responsible for propagating
    cancellation and unexpected exceptions when
    classification.propagate is True.
    """

    if not isinstance(policy, RetryPolicy):

        raise ValueError(
            "Valid retry policy is required"
        )

    failure = classify_transport_failure(
        error
    )

    # -----------------------------------------------------
    # Confirmed safe failure
    # -----------------------------------------------------

    if failure.safe_to_retry:

        result = await record_safe_delivery_failure(
            claimed,
            reason=failure.reason,
            policy=policy,
            random_source=random_source,
        )

    # -----------------------------------------------------
    # Uncertain delivery
    # -----------------------------------------------------

    else:

        result = await record_uncertain_delivery(
            claimed,
            reason=failure.reason,
        )

    # -----------------------------------------------------
    # Return safe operational metadata
    # -----------------------------------------------------

    return {
        **result,

        "failure_category": failure.category,

        "failure_reason": failure.reason,

        "propagate_exception": (
            failure.propagate
        ),
    }
