
from unittest.mock import AsyncMock

import pytest

from app.outbound.worker import (
    OutboundADTWorker,
)

from app.outbound.retry_policy import (
    RetryPolicy,
)

from app.outbound.ack_parser import (
    ADTAcknowledgement,
)

from app.outbound.tcp_client import (
    TCPConnectionError,
    TCPAckTimeoutError,
    TCPAckProtocolError,
)

from app.outbound.delivery_service import (
    record_safe_delivery_failure,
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
    seed_admission,
    seed_two_events,
    get_record,
)


# ---------------------------------------------------------
# Deterministic retry configuration
# ---------------------------------------------------------

TEST_POLICY = RetryPolicy(
    max_attempts=5,
    initial_delay_seconds=5,
    backoff_multiplier=2,
    max_delay_seconds=60,
    jitter_ratio=0,
)


# ---------------------------------------------------------
# Simulated network client
# ---------------------------------------------------------

class SimulatedClient:

    def __init__(
        self,
        ack_code="AA",
        error=None,
    ):

        self.ack_code = ack_code

        self.error = error

        self.send_message = AsyncMock(
            side_effect=self._send
        )


    async def _send(
        self,
        payload,
        expected_control_id,
        expected_event_code,
    ):

        if self.error is not None:

            raise self.error

        return ADTAcknowledgement(
            ack_code=self.ack_code,
            message_control_id=expected_control_id,
            ack_message_control_id="MOCK-ACK",
            trigger_event=expected_event_code,
        )


# ---------------------------------------------------------
# Empty queue
# ---------------------------------------------------------

def test_worker_empty_database():

    async def scenario(pool):

        client = SimulatedClient()

        worker = OutboundADTWorker(
            client=client,
            worker_id="worker-A",
        )

        result = await worker.process_once()

        assert result["outcome"] == "idle"

        assert result["processed"] is False

        client.send_message.assert_not_awaited()

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Actual database ACK transitions
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "ack_code,expected_status",
    [
        ("AA", "acknowledged"),
        ("AE", "needs_reconciliation"),
        ("AR", "failed"),
    ],
)
def test_worker_persists_ack_outcome(
    event_payload,
    ack_code,
    expected_status,
):

    async def scenario(pool):

        event, seeded = await seed_admission(
            pool,
            event_payload,
        )

        client = SimulatedClient(
            ack_code=ack_code,
        )

        worker = OutboundADTWorker(
            client=client,
            worker_id="worker-A",
        )

        result = await worker.process_once()

        assert result["processed"] is True

        assert result["status"] == (
            expected_status
        )

        stored = await get_record(
            pool,
            seeded["outbox_id"],
        )

        assert stored["status"] == (
            expected_status
        )

        assert stored["ack_code"] == ack_code

        assert stored["attempt_count"] == 1

        assert stored["claim_token"] is None

        assert stored["payload"].startswith(
            "MSH|"
        )

        client.send_message.assert_awaited_once()

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Actual database failure transitions
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "error_type,expected_status",
    [
        (
            TCPConnectionError,
            "retry",
        ),
        (
            TCPAckTimeoutError,
            "needs_reconciliation",
        ),
        (
            TCPAckProtocolError,
            "needs_reconciliation",
        ),
    ],
)
def test_worker_persists_transport_failure(
    event_payload,
    error_type,
    expected_status,
):

    async def scenario(pool):

        event, seeded = await seed_admission(
            pool,
            event_payload,
        )

        client = SimulatedClient(
            error=error_type(
                "Synthetic failure"
            ),
        )

        worker = OutboundADTWorker(
            client=client,
            worker_id="worker-A",
            retry_policy=TEST_POLICY,
        )

        result = await worker.process_once()

        assert result["status"] == (
            expected_status
        )

        stored = await get_record(
            pool,
            seeded["outbox_id"],
        )

        assert stored["status"] == (
            expected_status
        )

        assert stored["attempt_count"] == 1

        assert stored["claim_token"] is None

        assert stored["payload"] is not None

        assert stored["last_error"] is not None

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Process successive FIFO messages
# ---------------------------------------------------------

def test_worker_processes_messages_in_order(
    event_payload,
):

    async def scenario(pool):

        first, second = await seed_two_events(
            pool,
            event_payload,
        )

        client = SimulatedClient()

        worker = OutboundADTWorker(
            client=client,
            worker_id="worker-A",
        )

        first_result = await worker.process_once()

        assert first_result["outbox_id"] == (
            first["outbox_id"]
        )

        assert first_result["status"] == (
            "acknowledged"
        )

        second_result = await worker.process_once()

        assert second_result["outbox_id"] == (
            second["outbox_id"]
        )

        assert second_result["status"] == (
            "acknowledged"
        )

        idle = await worker.process_once()

        assert idle["outcome"] == "idle"

        assert (
            client.send_message.await_count
            == 2
        )

        calls = client.send_message.await_args_list

        assert calls[0].kwargs[
            "expected_event_code"
        ] == "A01"

        assert calls[1].kwargs[
            "expected_event_code"
        ] == "A02"

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Unresolved head blocks further transmission
# ---------------------------------------------------------

def test_worker_cannot_bypass_failed_head(
    event_payload,
):

    async def scenario(pool):

        first, second = await seed_two_events(
            pool,
            event_payload,
        )

        client = SimulatedClient(
            ack_code="AR",
        )

        worker = OutboundADTWorker(
            client=client,
            worker_id="worker-A",
        )

        result = await worker.process_once()

        assert result["status"] == "failed"

        idle = await worker.process_once()

        assert idle["outcome"] == "idle"

        later = await get_record(
            pool,
            second["outbox_id"],
        )

        assert later["status"] == "pending"

        assert later["attempt_count"] == 0

        client.send_message.assert_awaited_once()

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Successful retry with identical payload
# ---------------------------------------------------------

def test_worker_retry_preserves_message(
    event_payload,
):

    async def scenario(pool):

        event, seeded = await seed_admission(
            pool,
            event_payload,
        )

        client = SimulatedClient(
            error=TCPConnectionError(
                "Refused"
            ),
        )

        worker = OutboundADTWorker(
            client=client,
            worker_id="worker-A",
            retry_policy=TEST_POLICY,
        )

        failed = await worker.process_once()

        assert failed["status"] == "retry"

        original = await get_record(
            pool,
            seeded["outbox_id"],
        )

        # Test-only scheduling adjustment.
        async with pool.acquire() as connection:

            async with connection.transaction():

                await connection.execute(
                    """
                    UPDATE integration_outbox
                    SET next_attempt_at =
                        statement_timestamp()
                        - INTERVAL '1 second'
                    WHERE outbox_id = $1;
                    """,
                    seeded["outbox_id"],
                )

        # Simulate the gateway becoming available.
        client.error = None

        result = await worker.process_once()

        assert result["status"] == (
            "acknowledged"
        )

        stored = await get_record(
            pool,
            seeded["outbox_id"],
        )

        assert stored["attempt_count"] == 2

        assert stored["payload"] == (
            original["payload"]
        )

        assert stored["message_control_id"] == (
            original["message_control_id"]
        )

        calls = client.send_message.await_args_list

        assert len(calls) == 2

        assert calls[0].kwargs == calls[1].kwargs

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Reduced runtime retry limit
# ---------------------------------------------------------

def test_worker_enforces_reduced_attempt_limit(
    event_payload,
):

    async def scenario(pool):

        event, seeded = await seed_admission(
            pool,
            event_payload,
        )

        first_claim = (
            await claim_next_outbox_message(
                worker_id="old-worker",
            )
        )

        await record_safe_delivery_failure(
            first_claim,
            policy=TEST_POLICY,
        )

        # Previously scheduled retry becomes due.
        async with pool.acquire() as connection:

            async with connection.transaction():

                await connection.execute(
                    """
                    UPDATE integration_outbox
                    SET next_attempt_at =
                        statement_timestamp()
                        - INTERVAL '1 second'
                    WHERE outbox_id = $1;
                    """,
                    seeded["outbox_id"],
                )

        # New worker has a reduced limit.
        client = SimulatedClient()

        worker = OutboundADTWorker(
            client=client,
            worker_id="new-worker",
            retry_policy=RetryPolicy(
                max_attempts=1,
            ),
        )

        result = await worker.process_once()

        assert result["status"] == "failed"

        assert result["outcome"] == (
            "attempt_limit_exceeded"
        )

        stored = await get_record(
            pool,
            seeded["outbox_id"],
        )

        assert stored["attempt_count"] == 2

        assert stored["claim_token"] is None

        assert "Transmission prevented" in (
            stored["last_error"]
        )

        assert stored["payload"] == (
            first_claim["payload"]
        )

        client.send_message.assert_not_awaited()

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Attempt-limit reason cannot be misused
# ---------------------------------------------------------

def test_attempt_limit_reason_requires_exceeded_limit(
    event_payload,
):

    async def scenario(pool):

        event, seeded = await seed_admission(
            pool,
            event_payload,
        )

        claimed = await claim_next_outbox_message(
            worker_id="worker-A",
        )

        with pytest.raises(
            ValueError,
            match="attempt limit has not been exceeded",
        ):

            await record_safe_delivery_failure(
                claimed,
                reason="ATTEMPT_LIMIT_CHANGED",
                policy=TEST_POLICY,
            )

        stored = await get_record(
            pool,
            seeded["outbox_id"],
        )

        assert stored["status"] == "sending"

        assert stored["claim_token"] == (
            claimed["claim_token"]
        )

    delivery_concurrency_test(scenario)
