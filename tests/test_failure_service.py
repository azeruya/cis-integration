
import asyncio

from datetime import timedelta
from uuid import uuid4

import pytest

from app.outbound.failure_service import (
    record_transport_failure,
)

from app.outbound.retry_policy import (
    RetryPolicy,
)

from app.outbound.tcp_client import (
    TCPConnectionError,
    TCPAckTimeoutError,
    TCPAckProtocolError,
    TCPDeliveryUncertainError,
)

from app.outbound.ack_parser import (
    ACKCorrelationError,
)

from app.outbound.delivery_service import (
    DeliveryOwnershipError,
)

from app.outbound.outbox_service import (
    claim_next_outbox_message,
)

from tests.test_admission_service import (
    event_payload,
    configure_identity,
)

from tests.test_outbox_delivery_concurrency import (
    delivery_concurrency_test,
    seed_two_events,
    get_record,
)

from tests.test_delivery_transition_concurrency import (
    seed_and_claim,
)


TEST_POLICY = RetryPolicy(
    max_attempts=5,
    initial_delay_seconds=5,
    backoff_multiplier=2,
    max_delay_seconds=60,
    jitter_ratio=0,
)


# ---------------------------------------------------------
# Confirmed pre-transmission failure
# ---------------------------------------------------------

def test_connection_failure_schedules_retry(
    event_payload,
):

    async def scenario(pool):

        claimed = await seed_and_claim(
            pool,
            event_payload,
        )

        async with pool.acquire() as observer:

            before = await observer.fetchval(
                "SELECT clock_timestamp();"
            )

        result = await record_transport_failure(
            claimed,
            TCPConnectionError(
                "Synthetic connection failure"
            ),
            policy=TEST_POLICY,
        )

        async with pool.acquire() as observer:

            after = await observer.fetchval(
                "SELECT clock_timestamp();"
            )

        assert result["status"] == "retry"

        assert (
            result["failure_category"]
            == "safe_retry"
        )

        assert (
            result["failure_reason"]
            == "CONNECTION_FAILED"
        )

        assert result["retry_scheduled"] is True

        assert (
            result["propagate_exception"]
            is False
        )

        assert (
            before + timedelta(seconds=5)
            <= result["next_attempt_at"]
            <= after + timedelta(seconds=5)
        )

        stored = await get_record(
            pool,
            claimed["outbox_id"],
        )

        assert stored["status"] == "retry"

        assert stored["attempt_count"] == 1

        assert stored["claim_token"] is None

        assert stored["payload"] == (
            claimed["payload"]
        )

        assert stored["message_control_id"] == (
            claimed["message_control_id"]
        )

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Exhausted retry policy
# ---------------------------------------------------------

def test_connection_failure_exhausts_attempt_limit(
    event_payload,
):

    async def scenario(pool):

        claimed = await seed_and_claim(
            pool,
            event_payload,
        )

        policy = RetryPolicy(
            max_attempts=1,
            jitter_ratio=0,
        )

        result = await record_transport_failure(
            claimed,
            TCPConnectionError("Refused"),
            policy=policy,
        )

        assert result["status"] == "failed"

        assert (
            result["retry_limit_exhausted"]
            is True
        )

        assert result["retry_scheduled"] is False

        stored = await get_record(
            pool,
            claimed["outbox_id"],
        )

        assert stored["status"] == "failed"

        assert stored["attempt_count"] == 1

        assert stored["claim_token"] is None

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Uncertain delivery failures
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "exception_type,expected_reason,propagate",
    [
        (
            TCPAckTimeoutError,
            "ACK_TIMEOUT",
            False,
        ),
        (
            TCPAckProtocolError,
            "ACK_PROTOCOL_ERROR",
            False,
        ),
        (
            TCPDeliveryUncertainError,
            "CONNECTION_LOST",
            False,
        ),
        (
            ACKCorrelationError,
            "ACK_PROTOCOL_ERROR",
            False,
        ),
        (
            asyncio.CancelledError,
            "DELIVERY_CANCELLED",
            True,
        ),
        (
            RuntimeError,
            "UNKNOWN_DELIVERY_OUTCOME",
            True,
        ),
        (
            ConnectionResetError,
            "UNKNOWN_DELIVERY_OUTCOME",
            True,
        ),
        (
            TimeoutError,
            "UNKNOWN_DELIVERY_OUTCOME",
            True,
        ),
    ],
)
def test_uncertain_transport_failure(
    event_payload,
    exception_type,
    expected_reason,
    propagate,
):

    async def scenario(pool):

        claimed = await seed_and_claim(
            pool,
            event_payload,
        )

        result = await record_transport_failure(
            claimed,
            exception_type(
                "Synthetic transport failure"
            ),
            policy=TEST_POLICY,
        )

        assert result["status"] == (
            "needs_reconciliation"
        )

        assert (
            result["failure_category"]
            == "uncertain"
        )

        assert (
            result["failure_reason"]
            == expected_reason
        )

        assert (
            result["propagate_exception"]
            is propagate
        )

        stored = await get_record(
            pool,
            claimed["outbox_id"],
        )

        assert stored["status"] == (
            "needs_reconciliation"
        )

        assert stored["claim_token"] is None

        assert stored["claimed_by"] is None

        assert stored["attempt_count"] == 1

        assert stored["ack_code"] is None

        assert stored["last_error"] is not None

        assert stored["payload"] == (
            claimed["payload"]
        )

        assert stored["message_control_id"] == (
            claimed["message_control_id"]
        )

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# FIFO safety
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "exception_type",
    [
        TCPConnectionError,
        TCPAckTimeoutError,
    ],
)
def test_transport_failure_blocks_later_messages(
    event_payload,
    exception_type,
):

    async def scenario(pool):

        first, second = await seed_two_events(
            pool,
            event_payload,
        )

        claimed = await claim_next_outbox_message(
            worker_id="worker-A",
        )

        assert claimed["outbox_id"] == (
            first["outbox_id"]
        )

        policy = RetryPolicy(
            initial_delay_seconds=60,
            max_delay_seconds=60,
            jitter_ratio=0,
        )

        await record_transport_failure(
            claimed,
            exception_type("Test failure"),
            policy=policy,
        )

        next_claim = (
            await claim_next_outbox_message(
                worker_id="worker-B",
            )
        )

        assert next_claim is None

        later = await get_record(
            pool,
            second["outbox_id"],
        )

        assert later["status"] == "pending"

        assert later["attempt_count"] == 0

        assert later["payload"] is None

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Stale ownership
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "exception_type",
    [
        TCPConnectionError,
        TCPAckTimeoutError,
    ],
)
def test_transport_failure_rejects_stale_claim(
    event_payload,
    exception_type,
):

    async def scenario(pool):

        claimed = await seed_and_claim(
            pool,
            event_payload,
        )

        invalid_claim = {
            **claimed,
            "claim_token": uuid4(),
        }

        with pytest.raises(
            DeliveryOwnershipError
        ):

            await record_transport_failure(
                invalid_claim,
                exception_type("Test failure"),
                policy=TEST_POLICY,
            )

        stored = await get_record(
            pool,
            claimed["outbox_id"],
        )

        assert stored["status"] == "sending"

        assert stored["claim_token"] == (
            claimed["claim_token"]
        )

        assert stored["attempt_count"] == 1

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Duplicate outcome protection
# ---------------------------------------------------------

def test_transport_failure_cannot_complete_twice(
    event_payload,
):

    async def scenario(pool):

        claimed = await seed_and_claim(
            pool,
            event_payload,
        )

        first = await record_transport_failure(
            claimed,
            TCPConnectionError("Refused"),
            policy=TEST_POLICY,
        )

        with pytest.raises(
            DeliveryOwnershipError
        ):

            await record_transport_failure(
                claimed,
                TCPAckTimeoutError("Timeout"),
                policy=TEST_POLICY,
            )

        stored = await get_record(
            pool,
            claimed["outbox_id"],
        )

        assert stored["status"] == "retry"

        assert stored["next_attempt_at"] == (
            first["next_attempt_at"]
        )

        assert stored["attempt_count"] == 1

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Exception information privacy
# ---------------------------------------------------------

def test_raw_exception_message_not_persisted(
    event_payload,
):

    async def scenario(pool):

        claimed = await seed_and_claim(
            pool,
            event_payload,
        )

        sensitive_text = (
            "Synthetic confidential patient details"
        )

        result = await record_transport_failure(
            claimed,
            TCPAckProtocolError(
                sensitive_text
            ),
        )

        stored = await get_record(
            pool,
            claimed["outbox_id"],
        )

        assert sensitive_text not in (
            stored["last_error"]
        )

        assert sensitive_text not in str(
            result
        )

        for field in (
            "payload",
            "event_snapshot",
            "patient_id",
            "claim_token",
        ):

            assert field not in result

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Invalid policy
# ---------------------------------------------------------

def test_invalid_policy_rejected():

    async def scenario():

        with pytest.raises(ValueError):

            await record_transport_failure(
                claimed={},
                error=TCPConnectionError(
                    "Test"
                ),
                policy=None,
            )

    asyncio.run(scenario())
