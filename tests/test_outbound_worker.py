
import asyncio

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.outbound import worker as worker_module

from app.outbound.worker import (
    OutboundADTWorker,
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
    ADTAcknowledgement,
)


# ---------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------

@pytest.fixture
def claimed_message():

    return {
        "outbox_id": uuid4(),
        "claim_token": uuid4(),
        "claimed_by": "worker-A",
        "message_type": "ADT^A01",
        "message_control_id": "TEST001",
        "destination_system": "MINDRAY",
        "payload": "SYNTHETIC-HL7",
        "status": "sending",
        "attempt_count": 1,
    }


@pytest.fixture
def client():

    class FakeClient:

        def __init__(self):

            self.send_message = AsyncMock()

    return FakeClient()


@pytest.fixture
def services(monkeypatch):

    claim = AsyncMock()

    ack = AsyncMock()

    failure = AsyncMock()

    safe_failure = AsyncMock()

    monkeypatch.setattr(
        worker_module,
        "claim_next_outbox_message",
        claim,
    )

    monkeypatch.setattr(
        worker_module,
        "record_delivery_ack",
        ack,
    )

    monkeypatch.setattr(
        worker_module,
        "record_transport_failure",
        failure,
    )

    monkeypatch.setattr(
        worker_module,
        "record_safe_delivery_failure",
        safe_failure,
    )

    return {
        "claim": claim,
        "ack": ack,
        "failure": failure,
        "safe_failure": safe_failure,
    }


def make_ack(code="AA"):

    return ADTAcknowledgement(
        ack_code=code,
        message_control_id="TEST001",
        ack_message_control_id="ACK001",
        trigger_event="A01",
    )


def run_worker(client, **kwargs):

    async def scenario():

        worker = OutboundADTWorker(
            client=client,
            worker_id="worker-A",
            **kwargs,
        )

        return await worker.process_once()

    return asyncio.run(scenario())


# ---------------------------------------------------------
# Empty queue
# ---------------------------------------------------------

def test_idle_worker_does_not_transmit(
    client,
    services,
):

    services["claim"].return_value = None

    result = run_worker(client)

    assert result == {
        "processed": False,
        "outcome": "idle",
    }

    client.send_message.assert_not_awaited()

    services["ack"].assert_not_awaited()

    services["failure"].assert_not_awaited()


# ---------------------------------------------------------
# ACK outcomes
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "ack_code,status",
    [
        ("AA", "acknowledged"),
        ("AE", "needs_reconciliation"),
        ("AR", "failed"),
    ],
)
def test_worker_records_ack(
    client,
    services,
    claimed_message,
    ack_code,
    status,
):

    ack = make_ack(ack_code)

    services["claim"].return_value = (
        claimed_message
    )

    client.send_message.return_value = ack

    services["ack"].return_value = {
        "status": status,
        "ack_code": ack_code,
    }

    result = run_worker(client)

    assert result["processed"] is True

    assert result["outcome"] == "ack_received"

    assert result["status"] == status

    services["claim"].assert_awaited_once_with(
        worker_id="worker-A",
        sending_application="CIS",
        processing_id="T",
    )

    client.send_message.assert_awaited_once_with(
        payload=claimed_message["payload"],
        expected_control_id="TEST001",
        expected_event_code="A01",
    )

    services["ack"].assert_awaited_once_with(
        claimed_message,
        ack,
    )

    services["failure"].assert_not_awaited()


# ---------------------------------------------------------
# Transport failures
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "error_type,status",
    [
        (TCPConnectionError, "retry"),
        (TCPConnectionError, "failed"),
        (
            TCPAckTimeoutError,
            "needs_reconciliation",
        ),
        (
            TCPAckProtocolError,
            "needs_reconciliation",
        ),
        (
            TCPDeliveryUncertainError,
            "needs_reconciliation",
        ),
    ],
)
def test_worker_handles_transport_failure(
    client,
    services,
    claimed_message,
    error_type,
    status,
):

    policy = RetryPolicy(
        jitter_ratio=0,
    )

    error = error_type("Test failure")

    services["claim"].return_value = (
        claimed_message
    )

    client.send_message.side_effect = error

    services["failure"].return_value = {
        "status": status,
        "propagate_exception": False,
    }

    result = run_worker(
        client,
        retry_policy=policy,
    )

    assert result["processed"] is True

    assert result["outcome"] == (
        "transport_failure"
    )

    assert result["status"] == status

    services["failure"].assert_awaited_once_with(
        claimed_message,
        error,
        policy=policy,
    )

    services["ack"].assert_not_awaited()


# ---------------------------------------------------------
# Unexpected transport error
# ---------------------------------------------------------

def test_unexpected_error_is_propagated(
    client,
    services,
    claimed_message,
):

    error = RuntimeError(
        "Unexpected transport error"
    )

    services["claim"].return_value = (
        claimed_message
    )

    client.send_message.side_effect = error

    services["failure"].return_value = {
        "status": "needs_reconciliation",
        "propagate_exception": True,
    }

    with pytest.raises(
        RuntimeError,
        match="Unexpected transport error",
    ):

        run_worker(client)

    services["failure"].assert_awaited_once()

    services["ack"].assert_not_awaited()


# ---------------------------------------------------------
# Cancellation
# ---------------------------------------------------------

def test_worker_propagates_cancellation(
    client,
    services,
    claimed_message,
):

    services["claim"].return_value = (
        claimed_message
    )

    client.send_message.side_effect = (
        asyncio.CancelledError()
    )

    services["failure"].return_value = {
        "status": "needs_reconciliation",
        "propagate_exception": True,
    }

    with pytest.raises(
        asyncio.CancelledError
    ):

        run_worker(client)

    services["failure"].assert_awaited_once()

    services["ack"].assert_not_awaited()


def test_cancellation_survives_persistence_failure(
    client,
    services,
    claimed_message,
):

    services["claim"].return_value = (
        claimed_message
    )

    client.send_message.side_effect = (
        asyncio.CancelledError()
    )

    services["failure"].side_effect = (
        RuntimeError("Database unavailable")
    )

    with pytest.raises(
        asyncio.CancelledError
    ):

        run_worker(client)

    services["failure"].assert_awaited_once()


# ---------------------------------------------------------
# ACK correlation at persistence boundary
# ---------------------------------------------------------

def test_ack_correlation_failure(
    client,
    services,
    claimed_message,
):

    services["claim"].return_value = (
        claimed_message
    )

    client.send_message.return_value = (
        make_ack()
    )

    error = ACKCorrelationError(
        "Incorrect acknowledgement"
    )

    services["ack"].side_effect = error

    services["failure"].return_value = {
        "status": "needs_reconciliation",
        "propagate_exception": False,
    }

    result = run_worker(client)

    assert result["status"] == (
        "needs_reconciliation"
    )

    assert result["outcome"] == (
        "transport_failure"
    )

    services["failure"].assert_awaited_once()


# ---------------------------------------------------------
# Database failure isolation
# ---------------------------------------------------------

def test_claim_database_failure_does_not_send(
    client,
    services,
):

    services["claim"].side_effect = (
        RuntimeError("Claim database failure")
    )

    with pytest.raises(
        RuntimeError,
        match="Claim database failure",
    ):

        run_worker(client)

    client.send_message.assert_not_awaited()

    services["failure"].assert_not_awaited()


def test_ack_database_failure_does_not_retry(
    client,
    services,
    claimed_message,
):

    services["claim"].return_value = (
        claimed_message
    )

    client.send_message.return_value = (
        make_ack()
    )

    services["ack"].side_effect = (
        RuntimeError("ACK database failure")
    )

    with pytest.raises(
        RuntimeError,
        match="ACK database failure",
    ):

        run_worker(client)

    client.send_message.assert_awaited_once()

    services["failure"].assert_not_awaited()

    services["safe_failure"].assert_not_awaited()


def test_failure_persistence_error_is_propagated(
    client,
    services,
    claimed_message,
):

    services["claim"].return_value = (
        claimed_message
    )

    client.send_message.side_effect = (
        TCPConnectionError("Refused")
    )

    services["failure"].side_effect = (
        RuntimeError("Failure persistence error")
    )

    with pytest.raises(
        RuntimeError,
        match="Failure persistence error",
    ):

        run_worker(client)

    client.send_message.assert_awaited_once()

    services["failure"].assert_awaited_once()

    services["ack"].assert_not_awaited()


# ---------------------------------------------------------
# Runtime attempt limit
# ---------------------------------------------------------

def test_attempt_limit_prevents_transmission(
    client,
    services,
    claimed_message,
):

    claimed_message["attempt_count"] = 4

    policy = RetryPolicy(
        max_attempts=3,
    )

    services["claim"].return_value = (
        claimed_message
    )

    services["safe_failure"].return_value = {
        "status": "failed",
        "retry_limit_exhausted": True,
    }

    result = run_worker(
        client,
        retry_policy=policy,
    )

    assert result["processed"] is True

    assert result["status"] == "failed"

    assert result["outcome"] == (
        "attempt_limit_exceeded"
    )

    client.send_message.assert_not_awaited()

    services[
        "safe_failure"
    ].assert_awaited_once_with(
        claimed_message,
        reason="ATTEMPT_LIMIT_CHANGED",
        policy=policy,
    )


def test_final_allowed_attempt_can_transmit(
    client,
    services,
    claimed_message,
):

    claimed_message["attempt_count"] = 3

    services["claim"].return_value = (
        claimed_message
    )

    client.send_message.return_value = (
        make_ack()
    )

    services["ack"].return_value = {
        "status": "acknowledged",
    }

    result = run_worker(
        client,
        retry_policy=RetryPolicy(
            max_attempts=3,
        ),
    )

    assert result["status"] == (
        "acknowledged"
    )

    client.send_message.assert_awaited_once()

    services[
        "safe_failure"
    ].assert_not_awaited()


# ---------------------------------------------------------
# Configuration forwarding
# ---------------------------------------------------------

def test_custom_message_configuration(
    client,
    services,
):

    services["claim"].return_value = None

    run_worker(
        client,
        sending_application="TEST-CIS",
        processing_id="D",
    )

    services["claim"].assert_awaited_once_with(
        worker_id="worker-A",
        sending_application="TEST-CIS",
        processing_id="D",
    )


# ---------------------------------------------------------
# Constructor validation
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "overrides",
    [
        {"worker_id": ""},
        {"worker_id": "   "},
        {"worker_id": None},
        {"worker_id": "x" * 129},
        {"retry_policy": None},
        {"sending_application": ""},
        {"processing_id": "INVALID"},
        {"client": None},
    ],
)
def test_invalid_worker_configuration(
    client,
    overrides,
):

    async def scenario():

        arguments = {
            "client": client,
            "worker_id": "worker-A",
        }

        arguments.update(overrides)

        with pytest.raises(ValueError):

            OutboundADTWorker(
                **arguments
            )

    asyncio.run(scenario())


# ---------------------------------------------------------
# Same-worker operation serialization
# ---------------------------------------------------------

def test_worker_serializes_processing_cycles(
    client,
    services,
):

    async def scenario():

        entered = asyncio.Event()

        release = asyncio.Event()

        call_count = 0

        async def claim(**kwargs):

            nonlocal call_count

            call_count += 1

            if call_count == 1:

                entered.set()

                await release.wait()

            return None

        services["claim"].side_effect = claim

        worker = OutboundADTWorker(
            client=client,
            worker_id="worker-A",
        )

        first = asyncio.create_task(
            worker.process_once()
        )

        second = None

        try:

            await entered.wait()

            second = asyncio.create_task(
                worker.process_once()
            )

            await asyncio.sleep(0)

            assert call_count == 1

            release.set()

            results = await asyncio.gather(
                first,
                second,
            )

            assert call_count == 2

            assert all(
                result["outcome"] == "idle"
                for result in results
            )

        finally:

            release.set()

            tasks = [
                task
                for task in (first, second)
                if task is not None
            ]

            await asyncio.gather(
                *tasks,
                return_exceptions=True,
            )

    asyncio.run(
        asyncio.wait_for(
            scenario(),
            timeout=5,
        )
    )
