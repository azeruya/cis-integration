import asyncio
import logging

from unittest.mock import AsyncMock

import pytest

from app.outbound import worker_runtime

from app.outbound.worker_runtime import (
    run_worker_loop,
    wait_for_next_poll,
    report_queue_state,
    report_processing_result,
)


# ---------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------

EMPTY_QUEUE = {
    "head_status": "empty",
    "head_sequence": None,
    "head_message_type": None,
    "stale_claim_count": 0,
}


class FakeWorker:

    def __init__(self):

        self.process_once = AsyncMock()


@pytest.fixture
def inspection(monkeypatch):

    mock = AsyncMock(
        return_value=EMPTY_QUEUE
    )

    monkeypatch.setattr(
        worker_runtime,
        "inspect_queue",
        mock,
    )

    return mock


def run_scenario(scenario):

    return asyncio.run(
        asyncio.wait_for(
            scenario(),
            timeout=5,
        )
    )


# ---------------------------------------------------------
# Startup inspection
# ---------------------------------------------------------

def test_worker_inspects_queue_on_startup(
    inspection,
):

    async def scenario():

        stop = asyncio.Event()

        worker = FakeWorker()

        async def process():

            inspection.assert_awaited_once()

            stop.set()

            return {
                "processed": False,
                "outcome": "idle",
            }

        worker.process_once.side_effect = process

        await run_worker_loop(
            worker,
            stop,
        )

        worker.process_once.assert_awaited_once()

    run_scenario(scenario)


# ---------------------------------------------------------
# Stop before processing
# ---------------------------------------------------------

def test_preexisting_shutdown_prevents_processing(
    inspection,
):

    async def scenario():

        stop = asyncio.Event()

        stop.set()

        worker = FakeWorker()

        await run_worker_loop(
            worker,
            stop,
        )

        worker.process_once.assert_not_awaited()

        inspection.assert_not_awaited()

    run_scenario(scenario)


def test_shutdown_during_inspection(
    inspection,
):

    async def scenario():

        stop = asyncio.Event()

        worker = FakeWorker()

        async def inspect(**kwargs):

            stop.set()

            return EMPTY_QUEUE

        inspection.side_effect = inspect

        await run_worker_loop(
            worker,
            stop,
        )

        worker.process_once.assert_not_awaited()

    run_scenario(scenario)


# ---------------------------------------------------------
# Drain successful messages without polling delay
# ---------------------------------------------------------

def test_acknowledged_messages_continue_immediately(
    inspection,
    monkeypatch,
):

    polling = AsyncMock()

    monkeypatch.setattr(
        worker_runtime,
        "wait_for_next_poll",
        polling,
    )

    async def scenario():

        stop = asyncio.Event()

        worker = FakeWorker()

        calls = 0

        async def process():

            nonlocal calls

            calls += 1

            if calls == 3:
                stop.set()

            return {
                "processed": True,
                "status": "acknowledged",
                "outcome": "ack_received",
            }

        worker.process_once.side_effect = process

        await run_worker_loop(
            worker,
            stop,
        )

        assert calls == 3

        polling.assert_not_awaited()

    run_scenario(scenario)


# ---------------------------------------------------------
# Polling delay for non-successful outcomes
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "result",
    [
        {
            "processed": False,
            "outcome": "idle",
        },
        {
            "processed": True,
            "status": "retry",
        },
        {
            "processed": True,
            "status": "failed",
        },
        {
            "processed": True,
            "status": "needs_reconciliation",
        },
    ],
)
def test_non_successful_cycle_waits(
    inspection,
    monkeypatch,
    result,
):

    async def scenario():

        stop = asyncio.Event()

        worker = FakeWorker()

        worker.process_once.return_value = result

        async def polling(event, interval):

            assert interval == 2

            event.set()

        wait = AsyncMock(
            side_effect=polling
        )

        monkeypatch.setattr(
            worker_runtime,
            "wait_for_next_poll",
            wait,
        )

        await run_worker_loop(
            worker,
            stop,
            poll_interval=2,
        )

        worker.process_once.assert_awaited_once()

        wait.assert_awaited_once_with(
            stop,
            2,
        )

    run_scenario(scenario)


# ---------------------------------------------------------
# Graceful shutdown during active processing
# ---------------------------------------------------------

def test_shutdown_finishes_active_cycle(
    inspection,
):

    async def scenario():

        stop = asyncio.Event()

        entered = asyncio.Event()

        release = asyncio.Event()

        finished = asyncio.Event()

        worker = FakeWorker()

        async def process():

            entered.set()

            await release.wait()

            finished.set()

            return {
                "processed": True,
                "status": "acknowledged",
            }

        worker.process_once.side_effect = process

        task = asyncio.create_task(
            run_worker_loop(
                worker,
                stop,
            )
        )

        try:

            await entered.wait()

            stop.set()

            await asyncio.sleep(0)

            assert not task.done()

            release.set()

            await task

            assert finished.is_set()

            worker.process_once.assert_awaited_once()

        finally:

            release.set()

            await asyncio.gather(
                task,
                return_exceptions=True,
            )

    run_scenario(scenario)


# ---------------------------------------------------------
# Interruptible idle wait
# ---------------------------------------------------------

def test_polling_wait_interruptible():

    async def scenario():

        stop = asyncio.Event()

        task = asyncio.create_task(
            wait_for_next_poll(
                stop,
                interval=60,
            )
        )

        await asyncio.sleep(0)

        stop.set()

        await asyncio.wait_for(
            task,
            timeout=1,
        )

    run_scenario(scenario)


def test_polling_timeout_returns_normally():

    async def scenario():

        stop = asyncio.Event()

        await wait_for_next_poll(
            stop,
            interval=0.01,
        )

        assert not stop.is_set()

    run_scenario(scenario)


# ---------------------------------------------------------
# Periodic monitoring
# ---------------------------------------------------------

def test_periodic_queue_inspection(
    inspection,
):

    async def scenario():

        stop = asyncio.Event()

        worker = FakeWorker()

        async def process():

            if inspection.await_count >= 2:

                stop.set()

            return {
                "processed": False,
                "outcome": "idle",
            }

        worker.process_once.side_effect = process

        await run_worker_loop(
            worker,
            stop,
            poll_interval=0.1,
            monitor_interval=0.1,
        )

        assert inspection.await_count == 2

    run_scenario(scenario)


# ---------------------------------------------------------
# Unexpected errors must stop the worker
# ---------------------------------------------------------

def test_unexpected_worker_failure_propagates(
    inspection,
):

    async def scenario():

        worker = FakeWorker()

        worker.process_once.side_effect = (
            RuntimeError("Unexpected failure")
        )

        with pytest.raises(
            RuntimeError,
            match="Unexpected failure",
        ):

            await run_worker_loop(
                worker,
                asyncio.Event(),
            )

        worker.process_once.assert_awaited_once()

    run_scenario(scenario)


def test_inspection_failure_prevents_transmission(
    inspection,
):

    async def scenario():

        inspection.side_effect = (
            RuntimeError("Database unavailable")
        )

        worker = FakeWorker()

        with pytest.raises(RuntimeError):

            await run_worker_loop(
                worker,
                asyncio.Event(),
            )

        worker.process_once.assert_not_awaited()

    run_scenario(scenario)


# ---------------------------------------------------------
# Runtime interval validation
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "overrides",
    [
        {"poll_interval": 0},
        {"poll_interval": 61},
        {"poll_interval": float("nan")},
        {"monitor_interval": 0},
        {"monitor_interval": 301},
        {"stale_after_seconds": 29},
        {"stale_after_seconds": 86401},
    ],
)
def test_invalid_runtime_configuration(overrides):

    async def scenario():

        with pytest.raises(ValueError):

            await run_worker_loop(
                FakeWorker(),
                asyncio.Event(),
                **overrides,
            )

    run_scenario(scenario)


# ---------------------------------------------------------
# Safe operational logging
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "status",
    [
        "failed",
        "needs_reconciliation",
        "sent",
    ],
)
def test_blocked_queue_warning(
    caplog,
    status,
):

    with caplog.at_level(logging.WARNING):

        report_queue_state({
            "head_status": status,
            "head_sequence": 1,
            "head_message_type": "ADT^A01",
            "stale_claim_count": 0,
        })

    assert "Queue blocked" in caplog.text

    assert status in caplog.text


def test_stale_claim_warning(caplog):

    with caplog.at_level(logging.WARNING):

        report_queue_state({
            "head_status": "sending",
            "head_sequence": 1,
            "head_message_type": "ADT^A01",
            "stale_claim_count": 1,
        })

    assert (
        "operator investigation required"
        in caplog.text
    )


def test_raw_payload_not_logged(caplog):

    sensitive = "Synthetic confidential data"

    with caplog.at_level(logging.INFO):

        report_processing_result({
            "processed": True,
            "status": "acknowledged",
            "delivery_sequence": 1,
            "message_type": "ADT^A01",
            "attempt_count": 1,
            "outcome": "ack_received",
            "payload": sensitive,
            "ack_message": sensitive,
        })

    assert "acknowledged" in caplog.text

    assert sensitive not in caplog.text


def test_idle_result_not_logged(caplog):

    with caplog.at_level(logging.INFO):

        report_processing_result({
            "processed": False,
            "outcome": "idle",
        })

    assert caplog.text == ""