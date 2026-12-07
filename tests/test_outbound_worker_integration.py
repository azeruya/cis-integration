import asyncio
import socket

from contextlib import asynccontextmanager

import pytest

from app.outbound.worker import (
    OutboundADTWorker,
)

from app.outbound.tcp_client import (
    MindrayTCPClient,
)

from app.outbound.mock_gateway import (
    MockMindrayGateway,
    inspect_adt_message,
)

from app.outbound.retry_policy import (
    RetryPolicy,
)

from app.outbound.worker_runtime import (
    run_worker_loop,
)

from tests.test_admission_service import (
    event_payload,
    configure_identity,
)

from tests.test_admission_lifecycle import (
    make_transfer,
    make_discharge,
)

from tests.test_adt_service import (
    make_patient_update,
)

from tests.test_outbox_delivery_concurrency import (
    delivery_concurrency_test,
    seed_admission,
    seed_two_events,
    commit_event,
    get_record,
)


# ---------------------------------------------------------
# Deterministic retry policy
# ---------------------------------------------------------

TEST_POLICY = RetryPolicy(
    max_attempts=5,
    initial_delay_seconds=5,
    backoff_multiplier=2,
    max_delay_seconds=60,
    jitter_ratio=0,
)


# ---------------------------------------------------------
# Local port allocation
# ---------------------------------------------------------

def reserve_local_port():

    sock = socket.socket(
        socket.AF_INET,
        socket.SOCK_STREAM,
    )

    try:

        sock.bind(
            ("127.0.0.1", 0)
        )

        port = sock.getsockname()[1]

        return sock, port

    except BaseException:

        sock.close()

        raise


def get_available_port():

    sock, port = reserve_local_port()

    sock.close()

    return port


# ---------------------------------------------------------
# Recording mock gateway
# ---------------------------------------------------------

class RecordingGateway(MockMindrayGateway):

    def __init__(self, **kwargs):

        super().__init__(**kwargs)

        self.received_payloads = []
        self.recorded_connection_count = 0

    async def handle_connection(
        self,
        reader,
        writer,
    ):

        self.recorded_connection_count += 1

        return await super().handle_connection(
            reader,
            writer,
        )

    async def handle_message(
        self,
        payload,
        writer,
    ):

        self.received_payloads.append(
            payload
        )

        return await super().handle_message(
            payload,
            writer,
        )

# ---------------------------------------------------------
# Integration environment
# ---------------------------------------------------------

@asynccontextmanager
async def integration_environment(
    mode="accept",
    ack_timeout=2.0,
    policy=TEST_POLICY,
    port=None,
):

    if port is None:

        port = get_available_port()

    gateway = RecordingGateway(
        host="127.0.0.1",
        port=port,
        mode=mode,
    )

    client = MindrayTCPClient(
        host="127.0.0.1",
        port=port,
        connect_timeout=1,
        ack_timeout=ack_timeout,
    )

    try:

        await gateway.start()

        worker = OutboundADTWorker(
            client=client,
            worker_id="integration-worker",
            retry_policy=policy,
        )

        yield gateway, client, worker

    finally:

        try:

            await client.close()

        finally:

            await gateway.close()


# ---------------------------------------------------------
# Test-only retry scheduling adjustment
# ---------------------------------------------------------

async def make_retry_due(
    pool,
    outbox_id,
):

    async with pool.acquire() as connection:

        async with connection.transaction():

            await connection.execute(
                """
                UPDATE integration_outbox

                SET next_attempt_at =
                    statement_timestamp()
                    - INTERVAL '1 second'

                WHERE outbox_id = $1

                  AND status = 'retry';
                """,
                outbox_id,
            )

# ---------------------------------------------------------
# Test 1: Real admission delivery
# ---------------------------------------------------------

def test_real_admission_delivery(
    event_payload,
):

    async def scenario(pool):

        event, seeded = await seed_admission(
            pool,
            event_payload,
        )

        async with integration_environment() as (
            gateway,
            client,
            worker,
        ):

            result = await worker.process_once()

            assert result["processed"] is True

            assert result["outcome"] == (
                "ack_received"
            )

            assert result["status"] == (
                "acknowledged"
            )

            assert result["ack_code"] == "AA"

            stored = await get_record(
                pool,
                seeded["outbox_id"],
            )

            assert stored["status"] == (
                "acknowledged"
            )

            assert stored["attempt_count"] == 1

            assert stored["claim_token"] is None

            assert stored["claimed_by"] is None

            assert stored["sent_at"] is not None

            assert stored["acknowledged_at"] is not None

            assert len(
                gateway.received_payloads
            ) == 1

            received = gateway.received_payloads[0]

            assert received == stored["payload"]

            inspected = inspect_adt_message(
                received
            )

            assert inspected.event_code == "A01"

            assert inspected.message_control_id == (
                stored["message_control_id"]
            )

            assert inspected.patient_identifier == (
                event_payload["data"]["patient"]["mrn"]
            )

            assert inspected.visit_number == (
                event_payload["data"]["admission"][
                    "visit_number"
                ]
            )

            assert gateway.recorded_connection_count == 1

            assert client.is_connected

            # No duplicate transmission.
            idle = await worker.process_once()

            assert idle["outcome"] == "idle"

            assert len(
                gateway.received_payloads
            ) == 1

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Test 2: Full ADT lifecycle and connection reuse
# ---------------------------------------------------------

def test_real_adt_lifecycle_delivery(
    event_payload,
):

    async def scenario(pool):

        admission_event, admission = (
            await seed_admission(
                pool,
                event_payload,
            )
        )

        transfer_event = make_transfer(
            admission_event
        )

        transfer = await commit_event(
            pool,
            transfer_event,
        )

        update_event = make_patient_update(
            admission_event,
            name="Updated Synthetic Patient",
        )

        update = await commit_event(
            pool,
            update_event,
        )

        discharge_event = make_discharge(
            admission_event
        )

        discharge = await commit_event(
            pool,
            discharge_event,
        )

        expected = [
            ("A01", admission),
            ("A02", transfer),
            ("A08", update),
            ("A03", discharge),
        ]

        async with integration_environment() as (
            gateway,
            client,
            worker,
        ):

            for code, seeded in expected:

                result = await worker.process_once()

                assert result["outbox_id"] == (
                    seeded["outbox_id"]
                )

                assert result["message_type"] == (
                    f"ADT^{code}"
                )

                assert result["status"] == (
                    "acknowledged"
                )

                assert result["ack_code"] == "AA"

                stored = await get_record(
                    pool,
                    seeded["outbox_id"],
                )

                assert stored["attempt_count"] == 1

                assert stored["claim_token"] is None

                assert stored["payload"] == (
                    gateway.received_payloads[-1]
                )

            idle = await worker.process_once()

            assert idle["outcome"] == "idle"

            assert len(
                gateway.received_payloads
            ) == 4

            messages = [
                inspect_adt_message(payload)
                for payload
                in gateway.received_payloads
            ]

            assert [
                message.event_code
                for message in messages
            ] == [
                "A01",
                "A02",
                "A08",
                "A03",
            ]

            # Every logical ADT event has its
            # own message control ID.

            assert len({
                message.message_control_id
                for message in messages
            }) == 4

            # All four messages belong to the
            # same patient.

            assert len({
                message.patient_identifier
                for message in messages
            }) == 1

            # The TCP connection is reused for
            # the entire lifecycle.

            assert gateway.recorded_connection_count == 1

            assert client.is_connected

    delivery_concurrency_test(scenario)

# ---------------------------------------------------------
# Tests 3-7: Actual gateway failure modes
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "mode,expected_status,expected_ack,reason",
    [
        (
            "error",
            "needs_reconciliation",
            "AE",
            None,
        ),
        (
            "reject",
            "failed",
            "AR",
            None,
        ),
        (
            "wrong-id",
            "needs_reconciliation",
            None,
            "ACK_PROTOCOL_ERROR",
        ),
        (
            "timeout",
            "needs_reconciliation",
            None,
            "ACK_TIMEOUT",
        ),
        (
            "disconnect",
            "needs_reconciliation",
            None,
            "CONNECTION_LOST",
        ),
    ],
)
def test_real_gateway_failure_modes(
    event_payload,
    mode,
    expected_status,
    expected_ack,
    reason,
):

    async def scenario(pool):

        first, second = await seed_two_events(
            pool,
            event_payload,
        )

        async with integration_environment(
            mode=mode,
            ack_timeout=0.5,
        ) as (
            gateway,
            client,
            worker,
        ):

            result = await worker.process_once()

            assert result["processed"] is True

            assert result["outbox_id"] == (
                first["outbox_id"]
            )

            assert result["status"] == (
                expected_status
            )

            stored = await get_record(
                pool,
                first["outbox_id"],
            )

            assert stored["status"] == (
                expected_status
            )

            assert stored["ack_code"] == (
                expected_ack
            )

            assert stored["attempt_count"] == 1

            assert stored["claim_token"] is None

            assert stored["claimed_by"] is None

            assert stored["last_error"] is not None

            assert len(
                gateway.received_payloads
            ) == 1

            if reason is not None:

                assert result["failure_reason"] == (
                    reason
                )

                assert result["failure_category"] == (
                    "uncertain"
                )

                assert result["outcome"] == (
                    "transport_failure"
                )

                assert not client.is_connected

            else:

                assert result["outcome"] == (
                    "ack_received"
                )

                assert stored["sent_at"] is not None

            # Neither a negative ACK nor uncertain
            # delivery may advance the FIFO queue.

            idle = await worker.process_once()

            assert idle["outcome"] == "idle"

            assert len(
                gateway.received_payloads
            ) == 1

            later = await get_record(
                pool,
                second["outbox_id"],
            )

            assert later["status"] == "pending"

            assert later["attempt_count"] == 0

            assert later["payload"] is None

    delivery_concurrency_test(scenario)

# ---------------------------------------------------------
# Test 8: Actual connection refusal schedules retry
# ---------------------------------------------------------

def test_real_connection_refusal(
    event_payload,
):

    async def scenario(pool):

        event, seeded = await seed_admission(
            pool,
            event_payload,
        )

        # Reserve a port without listening.
        # No server is accepting connections.

        reserved, port = reserve_local_port()

        client = MindrayTCPClient(
            host="127.0.0.1",
            port=port,
            connect_timeout=1,
            ack_timeout=1,
        )

        try:

            worker = OutboundADTWorker(
                client=client,
                worker_id="refusal-worker",
                retry_policy=TEST_POLICY,
            )

            result = await worker.process_once()

            assert result["status"] == "retry"

            assert result["failure_category"] == (
                "safe_retry"
            )

            assert result["failure_reason"] == (
                "CONNECTION_FAILED"
            )

            assert result["retry_scheduled"] is True

            stored = await get_record(
                pool,
                seeded["outbox_id"],
            )

            assert stored["status"] == "retry"

            assert stored["attempt_count"] == 1

            assert stored["claim_token"] is None

            assert stored["sent_at"] is None

            assert stored["ack_code"] is None

            assert stored["payload"] is not None

            assert not client.is_connected

            # Retry is not yet due.

            idle = await worker.process_once()

            assert idle["outcome"] == "idle"

        finally:

            try:

                await client.close()

            finally:

                reserved.close()

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Test 9: Gateway becomes available after refusal
# ---------------------------------------------------------

def test_real_retry_after_gateway_recovery(
    event_payload,
):

    async def scenario(pool):

        event, seeded = await seed_admission(
            pool,
            event_payload,
        )

        reserved, port = reserve_local_port()

        client = MindrayTCPClient(
            host="127.0.0.1",
            port=port,
            connect_timeout=1,
            ack_timeout=2,
        )

        gateway = None

        try:

            worker = OutboundADTWorker(
                client=client,
                worker_id="retry-worker",
                retry_policy=TEST_POLICY,
            )

            # First attempt: gateway unavailable.

            first = await worker.process_once()

            assert first["status"] == "retry"

            original = await get_record(
                pool,
                seeded["outbox_id"],
            )

            assert original["attempt_count"] == 1

            assert original["payload"] is not None

            original_payload = original["payload"]

            original_control_id = (
                original["message_control_id"]
            )

            # Bring the gateway online.

            reserved.close()

            gateway = RecordingGateway(
                host="127.0.0.1",
                port=port,
                mode="accept",
            )

            await gateway.start()

            # Test-only adjustment: avoid waiting
            # for the scheduled retry time.

            await make_retry_due(
                pool,
                seeded["outbox_id"],
            )

            # Second attempt: real TCP transmission.

            second = await worker.process_once()

            assert second["status"] == (
                "acknowledged"
            )

            assert second["ack_code"] == "AA"

            stored = await get_record(
                pool,
                seeded["outbox_id"],
            )

            assert stored["attempt_count"] == 2

            assert stored["claim_token"] is None

            assert stored["payload"] == (
                original_payload
            )

            assert stored["message_control_id"] == (
                original_control_id
            )

            assert stored["last_error"] is None

            assert len(
                gateway.received_payloads
            ) == 1

            assert gateway.received_payloads[0] == (
                original_payload
            )

            inspected = inspect_adt_message(
                gateway.received_payloads[0]
            )

            assert inspected.message_control_id == (
                original_control_id
            )

        finally:

            reserved.close()

            try:

                await client.close()

            finally:

                if gateway is not None:

                    await gateway.close()

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Test 10: Actual connection failure exhausts attempts
# ---------------------------------------------------------

def test_real_connection_failure_exhaustion(
    event_payload,
):

    async def scenario(pool):

        event, seeded = await seed_admission(
            pool,
            event_payload,
        )

        reserved, port = reserve_local_port()

        client = MindrayTCPClient(
            host="127.0.0.1",
            port=port,
            connect_timeout=1,
            ack_timeout=1,
        )

        try:

            worker = OutboundADTWorker(
                client=client,
                worker_id="exhaustion-worker",
                retry_policy=RetryPolicy(
                    max_attempts=2,
                    jitter_ratio=0,
                ),
            )

            first = await worker.process_once()

            assert first["status"] == "retry"

            await make_retry_due(
                pool,
                seeded["outbox_id"],
            )

            second = await worker.process_once()

            assert second["status"] == "failed"

            assert (
                second["retry_limit_exhausted"]
                is True
            )

            stored = await get_record(
                pool,
                seeded["outbox_id"],
            )

            assert stored["status"] == "failed"

            assert stored["attempt_count"] == 2

            assert stored["sent_at"] is None

            assert stored["claim_token"] is None

            assert "maximum delivery attempts" in (
                stored["last_error"]
            )

            idle = await worker.process_once()

            assert idle["outcome"] == "idle"

        finally:

            try:

                await client.close()

            finally:

                reserved.close()

    delivery_concurrency_test(scenario)

# ---------------------------------------------------------
# Test 11: Gateway recovery does not retry uncertain ADT
# ---------------------------------------------------------

def test_uncertain_delivery_is_not_retransmitted(
    event_payload,
):

    async def scenario(pool):

        first, second = await seed_two_events(
            pool,
            event_payload,
        )

        async with integration_environment(
            mode="timeout",
            ack_timeout=0.3,
        ) as (
            gateway,
            client,
            worker,
        ):

            result = await worker.process_once()

            assert result["status"] == (
                "needs_reconciliation"
            )

            assert result["failure_reason"] == (
                "ACK_TIMEOUT"
            )

            assert len(
                gateway.received_payloads
            ) == 1

            # Simulate the gateway becoming healthy.

            gateway.mode = "accept"

            # Repeated worker cycles must not
            # retransmit the unresolved message
            # or send the next ADT event.

            for _ in range(3):

                idle = await worker.process_once()

                assert idle["outcome"] == "idle"

            assert len(
                gateway.received_payloads
            ) == 1

            assert gateway.recorded_connection_count == 1

            original = await get_record(
                pool,
                first["outbox_id"],
            )

            assert original["status"] == (
                "needs_reconciliation"
            )

            assert original["attempt_count"] == 1

            later = await get_record(
                pool,
                second["outbox_id"],
            )

            assert later["status"] == "pending"

            assert later["attempt_count"] == 0

    delivery_concurrency_test(scenario)

# ---------------------------------------------------------
# Gateway with controlled acknowledgement timing
# ---------------------------------------------------------

class ControlledACKGateway(RecordingGateway):

    def __init__(self, **kwargs):

        super().__init__(**kwargs)

        self.message_received = asyncio.Event()

        self.release_ack = asyncio.Event()


    async def handle_message(
        self,
        payload,
        writer,
    ):

        self.message_received.set()

        await self.release_ack.wait()

        return await super().handle_message(
            payload,
            writer,
        )


# ---------------------------------------------------------
# Test 12: Graceful shutdown during actual delivery
# ---------------------------------------------------------

def test_real_worker_graceful_shutdown(
    event_payload,
):

    async def scenario(pool):

        first, second = await seed_two_events(
            pool,
            event_payload,
        )

        port = get_available_port()

        gateway = ControlledACKGateway(
            host="127.0.0.1",
            port=port,
            mode="accept",
        )

        client = MindrayTCPClient(
            host="127.0.0.1",
            port=port,
            connect_timeout=1,
            ack_timeout=5,
        )

        stop = asyncio.Event()

        task = None

        try:

            await gateway.start()

            worker = OutboundADTWorker(
                client=client,
                worker_id="shutdown-worker",
                retry_policy=TEST_POLICY,
            )

            task = asyncio.create_task(
                run_worker_loop(
                    worker=worker,
                    stop_event=stop,
                    poll_interval=0.1,
                    monitor_interval=30,
                )
            )

            # Wait until the gateway receives ADT.

            await asyncio.wait_for(
                gateway.message_received.wait(),
                timeout=3,
            )

            stored = await get_record(
                pool,
                first["outbox_id"],
            )

            assert stored["status"] == "sending"

            assert stored["claim_token"] is not None

            # Request shutdown before ACK arrives.

            stop.set()

            await asyncio.sleep(0)

            assert not task.done()

            # Allow the gateway to return AA.

            gateway.release_ack.set()

            await asyncio.wait_for(
                task,
                timeout=5,
            )

            # Active delivery must finish.

            completed = await get_record(
                pool,
                first["outbox_id"],
            )

            assert completed["status"] == (
                "acknowledged"
            )

            assert completed["ack_code"] == "AA"

            assert completed["claim_token"] is None

            # Shutdown must prevent the next cycle.

            later = await get_record(
                pool,
                second["outbox_id"],
            )

            assert later["status"] == "pending"

            assert later["attempt_count"] == 0

            assert len(
                gateway.received_payloads
            ) == 1

        finally:

            stop.set()

            gateway.release_ack.set()

            try:

                if task is not None:

                    if not task.done():

                        task.cancel()

                    await asyncio.gather(
                        task,
                        return_exceptions=True,
                    )

            finally:

                try:

                    await client.close()

                finally:

                    await gateway.close()

    delivery_concurrency_test(scenario)

