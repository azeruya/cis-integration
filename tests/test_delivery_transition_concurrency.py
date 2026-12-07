import asyncio

import pytest

from app.repositories.outbox_repository import (
    find_outbox_by_id,
    find_next_eligible_outbox,
)

from app.outbound.outbox_service import (
    claim_next_outbox_message,
)

from app.outbound.delivery_service import (
    DeliveryOwnershipError,
    apply_delivery_ack,
    record_delivery_ack,
    record_uncertain_delivery,
)

from app.outbound.ack_parser import (
    ACKCorrelationError,
)

from tests.test_admission_service import (
    event_payload,
    configure_identity,
)

from tests.test_delivery_service import (
    make_parsed_ack,
)

from tests.test_outbox_delivery_concurrency import (
    delivery_concurrency_test,
    seed_admission,
    seed_two_events,
    get_record,
)


# ---------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------

async def seed_and_claim(
    pool,
    event_payload,
    worker_id="worker-A",
):

    event, result = await seed_admission(
        pool,
        event_payload,
    )

    claimed = await claim_next_outbox_message(
        worker_id=worker_id,
    )

    assert claimed is not None

    assert claimed["outbox_id"] == (
        result["outbox_id"]
    )

    return claimed


async def capture_delivery_result(operation):

    """
    Capture expected ownership rejection without
    hiding unexpected exceptions.
    """

    try:

        result = await operation

        return {
            "success": True,
            "result": result,
        }

    except DeliveryOwnershipError:

        return {
            "success": False,
            "result": None,
        }
    
# ---------------------------------------------------------
# Test 1: ACK completion commit visibility
# ---------------------------------------------------------

def test_public_ack_completion_visibility(
    event_payload,
):

    async def scenario(pool):

        claimed = await seed_and_claim(
            pool,
            event_payload,
        )

        ack = make_parsed_ack(
            claimed,
            ack_code="AA",
        )

        async with pool.acquire() as observer:

            result = await record_delivery_ack(
                claimed,
                ack,
            )

            assert result["status"] == (
                "acknowledged"
            )

            visible = await find_outbox_by_id(
                observer,
                claimed["outbox_id"],
            )

            assert visible["status"] == (
                "acknowledged"
            )

            assert visible["ack_code"] == "AA"

            assert visible["acknowledged_at"] is not None

            assert visible["sent_at"] is not None

            assert visible["claim_token"] is None

            assert visible["claimed_by"] is None

            assert visible["attempt_count"] == 1

            assert visible["payload"] == (
                claimed["payload"]
            )

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Test 2: Uncertain completion commit visibility
# ---------------------------------------------------------

def test_public_uncertain_completion_visibility(
    event_payload,
):

    async def scenario(pool):

        claimed = await seed_and_claim(
            pool,
            event_payload,
        )

        async with pool.acquire() as observer:

            result = await record_uncertain_delivery(
                claimed,
                reason="ACK_TIMEOUT",
            )

            assert result["status"] == (
                "needs_reconciliation"
            )

            visible = await find_outbox_by_id(
                observer,
                claimed["outbox_id"],
            )

            assert visible["status"] == (
                "needs_reconciliation"
            )

            assert visible["ack_code"] is None

            assert visible["last_error"] == (
                "Acknowledgement timeout"
            )

            assert visible["claim_token"] is None

            assert visible["claimed_by"] is None

            assert visible["attempt_count"] == 1

            assert visible["payload"] == (
                claimed["payload"]
            )

            candidate = (
                await find_next_eligible_outbox(
                    observer
                )
            )

            assert candidate is None

    delivery_concurrency_test(scenario)

# ---------------------------------------------------------
# Test 3: Concurrent ACK completion succeeds once
# ---------------------------------------------------------

def test_concurrent_ack_completion_only_once(
    event_payload,
):

    async def scenario(pool):

        claimed = await seed_and_claim(
            pool,
            event_payload,
        )

        ack = make_parsed_ack(
            claimed,
            ack_code="AA",
        )

        start_signal = asyncio.Event()

        async def complete():

            await start_signal.wait()

            return await capture_delivery_result(
                record_delivery_ack(
                    claimed,
                    ack,
                )
            )

        tasks = [
            asyncio.create_task(complete()),
            asyncio.create_task(complete()),
        ]

        start_signal.set()

        results = await asyncio.gather(
            *tasks
        )

        successes = [
            result
            for result in results
            if result["success"]
        ]

        failures = [
            result
            for result in results
            if not result["success"]
        ]

        assert len(successes) == 1

        assert len(failures) == 1

        stored = await get_record(
            pool,
            claimed["outbox_id"],
        )

        assert stored["status"] == (
            "acknowledged"
        )

        assert stored["ack_code"] == "AA"

        assert stored["attempt_count"] == 1

        assert stored["claim_token"] is None

        assert stored["acknowledged_at"] == (
            successes[0]["result"][
                "acknowledged_at"
            ]
        )

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Test 4: Competing ACK and uncertain completion
# ---------------------------------------------------------

def test_competing_delivery_outcomes(
    event_payload,
):

    async def scenario(pool):

        claimed = await seed_and_claim(
            pool,
            event_payload,
        )

        ack = make_parsed_ack(
            claimed,
            ack_code="AA",
        )

        start_signal = asyncio.Event()

        async def acknowledge():

            await start_signal.wait()

            return await capture_delivery_result(
                record_delivery_ack(
                    claimed,
                    ack,
                )
            )

        async def mark_uncertain():

            await start_signal.wait()

            return await capture_delivery_result(
                record_uncertain_delivery(
                    claimed,
                    reason="ACK_TIMEOUT",
                )
            )

        tasks = [
            asyncio.create_task(acknowledge()),
            asyncio.create_task(mark_uncertain()),
        ]

        start_signal.set()

        results = await asyncio.gather(
            *tasks
        )

        successes = [
            result
            for result in results
            if result["success"]
        ]

        assert len(successes) == 1

        winning_result = (
            successes[0]["result"]
        )

        stored = await get_record(
            pool,
            claimed["outbox_id"],
        )

        assert stored["status"] == (
            winning_result["status"]
        )

        assert stored["status"] in (
            "acknowledged",
            "needs_reconciliation",
        )

        assert stored["claim_token"] is None

        assert stored["attempt_count"] == 1

        if stored["status"] == "acknowledged":

            assert stored["ack_code"] == "AA"

            assert stored["last_error"] is None

            assert stored["acknowledged_at"] is not None

        else:

            assert stored["ack_code"] is None

            assert stored["last_error"] is not None

            assert stored["acknowledged_at"] is None

    delivery_concurrency_test(scenario)

# ---------------------------------------------------------
# Test 5: Uncommitted ACK cannot advance the queue
# ---------------------------------------------------------

def test_uncommitted_ack_blocks_next_claim(
    event_payload,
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

        ack = make_parsed_ack(claimed)

        async with pool.acquire() as connection_a:

            async with connection_a.transaction(
                isolation="read_committed",
            ):

                completed = await apply_delivery_ack(
                    connection_a,
                    claimed,
                    ack,
                )

                assert completed["status"] == (
                    "acknowledged"
                )

                # The acknowledgement is not yet
                # committed to the database.

                visible = await get_record(
                    pool,
                    first["outbox_id"],
                )

                assert visible["status"] == (
                    "sending"
                )

                assert visible["ack_code"] is None

                assert visible["claim_token"] == (
                    claimed["claim_token"]
                )

                # Another worker cannot bypass
                # the uncommitted completion.

                blocked = await asyncio.wait_for(
                    claim_next_outbox_message(
                        worker_id="worker-B",
                    ),
                    timeout=3,
                )

                assert blocked is None

            # Transaction A has now committed.

            next_claim = (
                await claim_next_outbox_message(
                    worker_id="worker-B",
                )
            )

            assert next_claim is not None

            assert next_claim["outbox_id"] == (
                second["outbox_id"]
            )

            assert next_claim["message_type"] == (
                "ADT^A02"
            )

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Test 6: Completion rollback restores ownership
# ---------------------------------------------------------

def test_completion_rollback_across_connections(
    event_payload,
):

    async def scenario(pool):

        claimed = await seed_and_claim(
            pool,
            event_payload,
        )

        ack = make_parsed_ack(claimed)

        async with pool.acquire() as connection_a:

            transaction = connection_a.transaction(
                isolation="read_committed",
            )

            await transaction.start()

            try:

                completed = await apply_delivery_ack(
                    connection_a,
                    claimed,
                    ack,
                )

                assert completed["status"] == (
                    "acknowledged"
                )

                visible = await get_record(
                    pool,
                    claimed["outbox_id"],
                )

                assert visible["status"] == (
                    "sending"
                )

            finally:

                await transaction.rollback()

        restored = await get_record(
            pool,
            claimed["outbox_id"],
        )

        assert restored["status"] == "sending"

        assert restored["claim_token"] == (
            claimed["claim_token"]
        )

        assert restored["claimed_by"] == (
            claimed["claimed_by"]
        )

        assert restored["ack_code"] is None

        assert restored["acknowledged_at"] is None

        assert restored["sent_at"] is None

        # The original claim is still valid.
        # Its ACK can be persisted again without
        # transmitting another HL7 message.

        result = await record_delivery_ack(
            claimed,
            ack,
        )

        assert result["status"] == (
            "acknowledged"
        )

        assert result["attempt_count"] == 1

    delivery_concurrency_test(scenario)

# ---------------------------------------------------------
# Test 7: Stale claim cannot complete a new attempt
# ---------------------------------------------------------

def test_stale_claim_token_after_retry(
    event_payload,
):

    async def scenario(pool):

        first_claim = await seed_and_claim(
            pool,
            event_payload,
            worker_id="worker-A",
        )

        # Test-only simulation of a confirmed
        # pre-transmission failure and safe retry.
        #
        # Production retry transitions will be
        # implemented in Phase 8.6.

        async with pool.acquire() as connection:

            async with connection.transaction():

                await connection.execute(
                    """
                    UPDATE integration_outbox

                    SET
                        status = 'retry',

                        next_attempt_at =
                            statement_timestamp()
                            - INTERVAL '1 minute',

                        claimed_by = NULL,

                        claimed_at = NULL,

                        claim_token = NULL

                    WHERE outbox_id = $1

                      AND claim_token = $2

                      AND status = 'sending';
                    """,
                    first_claim["outbox_id"],
                    first_claim["claim_token"],
                )

        # Deliberately reuse the SAME worker ID.
        #
        # This proves that the claim token,
        # rather than the worker ID alone,
        # protects individual attempts.

        second_claim = (
            await claim_next_outbox_message(
                worker_id="worker-A",
            )
        )

        assert second_claim is not None

        assert second_claim["outbox_id"] == (
            first_claim["outbox_id"]
        )

        assert second_claim["claimed_by"] == (
            first_claim["claimed_by"]
        )

        assert second_claim["claim_token"] != (
            first_claim["claim_token"]
        )

        assert second_claim["attempt_count"] == 2

        assert second_claim["payload"] == (
            first_claim["payload"]
        )

        assert second_claim["message_control_id"] == (
            first_claim["message_control_id"]
        )

        stale_ack = make_parsed_ack(
            first_claim
        )

        # Previous attempt must not complete
        # the newly claimed delivery.

        with pytest.raises(
            DeliveryOwnershipError
        ):

            await record_delivery_ack(
                first_claim,
                stale_ack,
            )

        with pytest.raises(
            DeliveryOwnershipError
        ):

            await record_uncertain_delivery(
                first_claim,
                reason="ACK_TIMEOUT",
            )

        unchanged = await get_record(
            pool,
            second_claim["outbox_id"],
        )

        assert unchanged["status"] == "sending"

        assert unchanged["claim_token"] == (
            second_claim["claim_token"]
        )

        assert unchanged["attempt_count"] == 2

        assert unchanged["ack_code"] is None

        # The current claim can complete normally.

        current_ack = make_parsed_ack(
            second_claim
        )

        result = await record_delivery_ack(
            second_claim,
            current_ack,
        )

        assert result["status"] == (
            "acknowledged"
        )

        assert result["attempt_count"] == 2

    delivery_concurrency_test(scenario)

# ---------------------------------------------------------
# Test 8: Invalid ACK followed by reconciliation
# ---------------------------------------------------------

def test_invalid_ack_then_reconciliation(
    event_payload,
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

        wrong_ack = make_parsed_ack(
            claimed,
            control_id="WRONG-CONTROL-ID",
        )

        with pytest.raises(
            ACKCorrelationError
        ):

            await record_delivery_ack(
                claimed,
                wrong_ack,
            )

        # Incorrect acknowledgement must not
        # modify or release the active claim.

        stored = await get_record(
            pool,
            claimed["outbox_id"],
        )

        assert stored["status"] == "sending"

        assert stored["ack_code"] is None

        assert stored["claim_token"] == (
            claimed["claim_token"]
        )

        # Record the uncertain delivery explicitly.

        result = await record_uncertain_delivery(
            claimed,
            reason="ACK_PROTOCOL_ERROR",
        )

        assert result["status"] == (
            "needs_reconciliation"
        )

        assert result["last_error"] == (
            "Invalid or uncorrelated acknowledgement"
        )

        stored = await get_record(
            pool,
            claimed["outbox_id"],
        )

        assert stored["claim_token"] is None

        assert stored["ack_code"] is None

        # Queue must remain blocked.

        blocked = await claim_next_outbox_message(
            worker_id="worker-B",
        )

        assert blocked is None

        later = await get_record(
            pool,
            second["outbox_id"],
        )

        assert later["status"] == "pending"

        assert later["attempt_count"] == 0

        assert later["payload"] is None

    delivery_concurrency_test(scenario)