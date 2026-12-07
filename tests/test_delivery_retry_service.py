
import asyncio

from datetime import timedelta
from uuid import uuid4

import pytest

from app.outbound.retry_policy import (
    RetryPolicy,
)

from app.outbound.delivery_service import (
    DeliveryOwnershipError,
    apply_safe_delivery_failure,
    record_safe_delivery_failure,
)

from app.repositories.outbox_repository import (
    find_outbox_by_id,
    find_next_eligible_outbox,
)

from tests.test_admission_service import (
    event_payload,
    configure_identity,
)

from tests.test_outbox_eligibility import (
    delivery_db_test,
    create_admission,
    create_two_events,
)

from tests.test_outbox_delivery_transitions import (
    claim_next,
)

from tests.test_outbox_delivery_concurrency import (
    delivery_concurrency_test,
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
# Shared helper
# ---------------------------------------------------------

async def schedule_retry(
    connection,
    claimed,
    policy=TEST_POLICY,
    reason="CONNECTION_FAILED",
):

    async with connection.transaction():

        return await apply_safe_delivery_failure(
            connection,
            claimed=claimed,
            reason=reason,
            policy=policy,
        )


# ---------------------------------------------------------
# First retry scheduling
# ---------------------------------------------------------

def test_schedule_first_retry(event_payload):

    async def scenario(connection):

        await create_admission(
            connection,
            event_payload,
        )

        claimed = await claim_next(
            connection
        )

        before = await connection.fetchval(
            "SELECT clock_timestamp();"
        )

        result = await schedule_retry(
            connection,
            claimed,
        )

        after = await connection.fetchval(
            "SELECT clock_timestamp();"
        )

        assert result["status"] == "retry"

        assert result["retry_scheduled"] is True

        assert (
            result["retry_limit_exhausted"]
            is False
        )

        assert (
            before + timedelta(seconds=5)
            <= result["next_attempt_at"]
            <= after + timedelta(seconds=5)
        )

        stored = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        assert stored["attempt_count"] == 1

        assert stored["claimed_by"] is None

        assert stored["claimed_at"] is None

        assert stored["claim_token"] is None

        assert stored["ack_code"] is None

        assert stored["sent_at"] is None

        assert stored["acknowledged_at"] is None

        assert stored["last_error"] is not None

        assert stored["payload"] == (
            claimed["payload"]
        )

        assert stored["message_control_id"] == (
            claimed["message_control_id"]
        )

        assert stored["delivery_sequence"] == (
            claimed["delivery_sequence"]
        )

        assert stored["last_attempt_at"] == (
            claimed["last_attempt_at"]
        )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Exponential backoff integration
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "attempt_count,expected_delay",
    [
        (1, 5),
        (2, 10),
        (3, 20),
        (4, 40),
    ],
)
def test_retry_delay_uses_database_attempt_count(
    event_payload,
    attempt_count,
    expected_delay,
):

    async def scenario(connection):

        await create_admission(
            connection,
            event_payload,
        )

        claimed = await claim_next(
            connection
        )

        # Test-only setup representing the
        # current claimed delivery attempt.

        await connection.execute(
            """
            UPDATE integration_outbox

            SET attempt_count = $2

            WHERE outbox_id = $1;
            """,
            claimed["outbox_id"],
            attempt_count,
        )

        before = await connection.fetchval(
            "SELECT clock_timestamp();"
        )

        result = await schedule_retry(
            connection,
            claimed,
        )

        after = await connection.fetchval(
            "SELECT clock_timestamp();"
        )

        delay = timedelta(
            seconds=expected_delay
        )

        assert result["status"] == "retry"

        assert result["attempt_count"] == (
            attempt_count
        )

        assert (
            before + delay
            <= result["next_attempt_at"]
            <= after + delay
        )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Retry limit exhaustion
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "attempt_count",
    [5, 6],
)
def test_retry_limit_exhaustion(
    event_payload,
    attempt_count,
):

    async def scenario(connection):

        first, second = await create_two_events(
            connection,
            event_payload,
        )

        claimed = await claim_next(
            connection
        )

        await connection.execute(
            """
            UPDATE integration_outbox

            SET attempt_count = $2

            WHERE outbox_id = $1;
            """,
            claimed["outbox_id"],
            attempt_count,
        )

        original = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        result = await schedule_retry(
            connection,
            claimed,
        )

        assert result["status"] == "failed"

        assert result["retry_scheduled"] is False

        assert (
            result["retry_limit_exhausted"]
            is True
        )

        assert result["attempt_count"] == (
            attempt_count
        )

        assert "maximum delivery attempts" in (
            result["last_error"]
        )

        assert result["next_attempt_at"] == (
            original["next_attempt_at"]
        )

        stored = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        assert stored["claim_token"] is None

        assert stored["claimed_by"] is None

        assert stored["payload"] == (
            claimed["payload"]
        )

        # Exhaustion must not unblock later ADT.

        candidate = (
            await find_next_eligible_outbox(
                connection
            )
        )

        assert candidate is None

        later = await find_outbox_by_id(
            connection,
            second["outbox_id"],
        )

        assert later["status"] == "pending"

        assert later["attempt_count"] == 0

    delivery_db_test(scenario)


def test_single_attempt_policy(event_payload):

    async def scenario(connection):

        await create_admission(
            connection,
            event_payload,
        )

        claimed = await claim_next(
            connection
        )

        policy = RetryPolicy(
            max_attempts=1,
            jitter_ratio=0,
        )

        result = await schedule_retry(
            connection,
            claimed,
            policy=policy,
        )

        assert result["status"] == "failed"

        assert result["attempt_count"] == 1

        assert (
            result["retry_limit_exhausted"]
            is True
        )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# FIFO blocking during scheduled retry
# ---------------------------------------------------------

def test_scheduled_retry_blocks_queue(
    event_payload,
):

    async def scenario(connection):

        first, second = await create_two_events(
            connection,
            event_payload,
        )

        claimed = await claim_next(
            connection
        )

        policy = RetryPolicy(
            initial_delay_seconds=60,
            max_delay_seconds=60,
            jitter_ratio=0,
        )

        result = await schedule_retry(
            connection,
            claimed,
            policy=policy,
        )

        assert result["status"] == "retry"

        assert (
            await find_next_eligible_outbox(
                connection
            )
        ) is None

        assert (
            await claim_next(
                connection,
                worker_id="worker-B",
            )
        ) is None

        later = await find_outbox_by_id(
            connection,
            second["outbox_id"],
        )

        assert later["status"] == "pending"

        assert later["attempt_count"] == 0

        assert later["payload"] is None

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Retry becomes eligible
# ---------------------------------------------------------

def test_due_retry_gets_new_claim(event_payload):

    async def scenario(connection):

        await create_admission(
            connection,
            event_payload,
        )

        first_claim = await claim_next(
            connection,
            worker_id="worker-A",
        )

        await schedule_retry(
            connection,
            first_claim,
        )

        # Test-only adjustment of retry time.
        # Avoid real waiting in the test suite.

        await connection.execute(
            """
            UPDATE integration_outbox

            SET next_attempt_at =
                statement_timestamp()
                - INTERVAL '1 second'

            WHERE outbox_id = $1;
            """,
            first_claim["outbox_id"],
        )

        second_claim = await claim_next(
            connection,
            worker_id="worker-B",
        )

        assert second_claim is not None

        assert second_claim["status"] == "sending"

        assert second_claim["attempt_count"] == 2

        assert second_claim["claimed_by"] == (
            "worker-B"
        )

        assert second_claim["claim_token"] != (
            first_claim["claim_token"]
        )

        assert second_claim["payload"] == (
            first_claim["payload"]
        )

        assert second_claim["message_control_id"] == (
            first_claim["message_control_id"]
        )

        assert second_claim["payload_status"] == (
            "existing"
        )

        assert second_claim["delivery_sequence"] == (
            first_claim["delivery_sequence"]
        )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Stale ownership protection
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "field,value",
    [
        ("claimed_by", "wrong-worker"),
        ("claim_token", uuid4()),
        ("message_control_id", "WRONG-ID"),
        ("payload", "WRONG-PAYLOAD"),
    ],
)
def test_invalid_retry_ownership(
    event_payload,
    field,
    value,
):

    async def scenario(connection):

        await create_admission(
            connection,
            event_payload,
        )

        claimed = await claim_next(
            connection
        )

        invalid_claim = {
            **claimed,
            field: value,
        }

        with pytest.raises(
            DeliveryOwnershipError
        ):

            await schedule_retry(
                connection,
                invalid_claim,
            )

        stored = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        assert stored["status"] == "sending"

        assert stored["claim_token"] == (
            claimed["claim_token"]
        )

        assert stored["attempt_count"] == 1

    delivery_db_test(scenario)


def test_duplicate_retry_transition_rejected(
    event_payload,
):

    async def scenario(connection):

        await create_admission(
            connection,
            event_payload,
        )

        claimed = await claim_next(
            connection
        )

        first = await schedule_retry(
            connection,
            claimed,
        )

        with pytest.raises(
            DeliveryOwnershipError
        ):

            await schedule_retry(
                connection,
                claimed,
            )

        stored = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        assert stored["status"] == "retry"

        assert stored["next_attempt_at"] == (
            first["next_attempt_at"]
        )

        assert stored["attempt_count"] == 1

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Uncertain failures cannot authorize retry
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "reason",
    [
        "ACK_TIMEOUT",
        "ACK_PROTOCOL_ERROR",
        "CONNECTION_LOST",
        "DELIVERY_CANCELLED",
        "INVALID",
    ],
)
def test_unsafe_retry_reason_rejected(
    event_payload,
    reason,
):

    async def scenario(connection):

        await create_admission(
            connection,
            event_payload,
        )

        claimed = await claim_next(
            connection
        )

        with pytest.raises(
            ValueError,
            match="Unsupported safe retry reason",
        ):

            await schedule_retry(
                connection,
                claimed,
                reason=reason,
            )

        stored = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        assert stored["status"] == "sending"

        assert stored["claim_token"] == (
            claimed["claim_token"]
        )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Existing receipt evidence blocks automatic retry
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "field,expression",
    [
        ("sent_at", "statement_timestamp()"),
        ("acknowledged_at", "statement_timestamp()"),
        ("ack_code", "'AA'"),
    ],
)
def test_existing_delivery_evidence_blocks_retry(
    event_payload,
    field,
    expression,
):

    async def scenario(connection):

        await create_admission(
            connection,
            event_payload,
        )

        claimed = await claim_next(
            connection
        )

        # Test-only simulation of inconsistent
        # delivery evidence on an active claim.

        await connection.execute(
            f"""
            UPDATE integration_outbox

            SET {field} = {expression}

            WHERE outbox_id = $1;
            """,
            claimed["outbox_id"],
        )

        with pytest.raises(
            RuntimeError,
            match="delivery evidence",
        ):

            await schedule_retry(
                connection,
                claimed,
            )

        stored = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        assert stored["status"] == "sending"

        assert stored["claim_token"] == (
            claimed["claim_token"]
        )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Retry rollback
# ---------------------------------------------------------

def test_retry_transition_rollback(
    event_payload,
):

    async def scenario(connection):

        await create_admission(
            connection,
            event_payload,
        )

        claimed = await claim_next(
            connection
        )

        original = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        transaction = connection.transaction()

        await transaction.start()

        try:

            result = (
                await apply_safe_delivery_failure(
                    connection,
                    claimed,
                    policy=TEST_POLICY,
                )
            )

            assert result["status"] == "retry"

        finally:

            await transaction.rollback()

        restored = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        assert restored["status"] == "sending"

        assert restored["claim_token"] == (
            claimed["claim_token"]
        )

        assert restored["claimed_by"] == (
            claimed["claimed_by"]
        )

        assert restored["next_attempt_at"] == (
            original["next_attempt_at"]
        )

        assert restored["last_error"] == (
            original["last_error"]
        )

        assert restored["attempt_count"] == 1

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Invalid retry configuration
# ---------------------------------------------------------

def test_invalid_retry_policy(event_payload):

    async def scenario(connection):

        await create_admission(
            connection,
            event_payload,
        )

        claimed = await claim_next(
            connection
        )

        with pytest.raises(ValueError):

            await schedule_retry(
                connection,
                claimed,
                policy=None,
            )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Transaction requirement
# ---------------------------------------------------------

def test_retry_requires_transaction():

    class ConnectionWithoutTransaction:

        def is_in_transaction(self):

            return False

    async def scenario():

        with pytest.raises(
            RuntimeError,
            match="transaction",
        ):

            await apply_safe_delivery_failure(
                ConnectionWithoutTransaction(),
                claimed={},
            )

    asyncio.run(scenario())


# ---------------------------------------------------------
# Public service commit visibility
# ---------------------------------------------------------

def test_public_retry_commit_visibility(
    event_payload,
):

    async def scenario(pool):

        claimed = await seed_and_claim(
            pool,
            event_payload,
        )

        async with pool.acquire() as observer:

            result = (
                await record_safe_delivery_failure(
                    claimed,
                    policy=TEST_POLICY,
                )
            )

            assert result["status"] == "retry"

            visible = await find_outbox_by_id(
                observer,
                claimed["outbox_id"],
            )

            assert visible["status"] == "retry"

            assert visible["next_attempt_at"] == (
                result["next_attempt_at"]
            )

            assert visible["claim_token"] is None

            assert visible["claimed_by"] is None

            assert visible["attempt_count"] == 1

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Concurrent retry transition protection
# ---------------------------------------------------------

def test_concurrent_retry_only_once(
    event_payload,
):

    async def scenario(pool):

        claimed = await seed_and_claim(
            pool,
            event_payload,
        )

        start = asyncio.Event()

        async def retry():

            await start.wait()

            try:

                return (
                    await record_safe_delivery_failure(
                        claimed,
                        policy=TEST_POLICY,
                    )
                )

            except DeliveryOwnershipError:

                return None

        tasks = [
            asyncio.create_task(retry()),
            asyncio.create_task(retry()),
        ]

        start.set()

        results = await asyncio.gather(
            *tasks
        )

        successful = [
            item
            for item in results
            if item is not None
        ]

        assert len(successful) == 1

        stored = await get_record(
            pool,
            claimed["outbox_id"],
        )

        assert stored["status"] == "retry"

        assert stored["attempt_count"] == 1

        assert stored["claim_token"] is None

        assert stored["next_attempt_at"] == (
            successful[0]["next_attempt_at"]
        )

    delivery_concurrency_test(scenario)
