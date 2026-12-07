
import pytest

from app.repositories.outbox_repository import (
    find_outbox_by_id,
    find_next_eligible_outbox,
    lock_next_eligible_outbox,
    claim_prepared_outbox,
)

from app.outbound.outbox_service import (
    materialize_outbox_payload,
)

from tests.test_admission_service import (
    event_payload,
    configure_identity,
)

from tests.test_outbox_eligibility import (
    delivery_db_test,
    create_admission,
    create_two_events,
    set_status,
)


# ---------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------

async def prepare_record(
    connection,
    record,
):

    return await materialize_outbox_payload(
        connection,
        outbox_id=record["outbox_id"],
    )


# ---------------------------------------------------------
# Queue head locking
# ---------------------------------------------------------

def test_lock_empty_queue():

    async def scenario(connection):

        record = await lock_next_eligible_outbox(
            connection
        )

        assert record is None

    delivery_db_test(scenario)


def test_lock_eligible_queue_head(
    event_payload,
):

    async def scenario(connection):

        first, second = await create_two_events(
            connection,
            event_payload,
        )

        locked = await lock_next_eligible_outbox(
            connection
        )

        assert locked is not None

        assert locked["outbox_id"] == (
            first["outbox_id"]
        )

        assert locked["status"] == "pending"

        assert locked["claim_token"] is None

        assert locked["attempt_count"] == 0

    delivery_db_test(scenario)


@pytest.mark.parametrize(
    "status",
    [
        "sending",
        "sent",
        "failed",
        "needs_reconciliation",
    ],
)
def test_blocked_queue_head_cannot_be_locked(
    event_payload,
    status,
):

    async def scenario(connection):

        first, second = await create_two_events(
            connection,
            event_payload,
        )

        await set_status(
            connection,
            first["outbox_id"],
            status,
        )

        locked = await lock_next_eligible_outbox(
            connection
        )

        assert locked is None

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Successful claiming
# ---------------------------------------------------------

def test_claim_prepared_message(
    event_payload,
):

    async def scenario(connection):

        event, record = await create_admission(
            connection,
            event_payload,
        )

        prepared = await prepare_record(
            connection,
            record,
        )

        claimed = await claim_prepared_outbox(
            connection,
            record["outbox_id"],
            worker_id="worker-A",
        )

        assert claimed is not None

        assert claimed["outbox_id"] == (
            record["outbox_id"]
        )

        assert claimed["status"] == "sending"

        assert claimed["claimed_by"] == (
            "worker-A"
        )

        assert claimed["claimed_at"] is not None

        assert claimed["claim_token"] is not None

        assert claimed["attempt_count"] == 1

        assert claimed["last_attempt_at"] is not None

        assert claimed["payload"] == (
            prepared["payload"]
        )

        assert claimed["message_control_id"] == (
            record["message_control_id"]
        )

        assert claimed["delivery_sequence"] == (
            record["delivery_sequence"]
        )

        assert claimed["sent_at"] is None

        assert claimed["acknowledged_at"] is None

    delivery_db_test(scenario)


def test_claim_persists_delivery_ownership(
    event_payload,
):

    async def scenario(connection):

        event, record = await create_admission(
            connection,
            event_payload,
        )

        await prepare_record(
            connection,
            record,
        )

        claimed = await claim_prepared_outbox(
            connection,
            record["outbox_id"],
            worker_id="worker-A",
        )

        stored = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert stored["status"] == "sending"

        assert stored["claimed_by"] == (
            "worker-A"
        )

        assert stored["claim_token"] == (
            claimed["claim_token"]
        )

        assert stored["attempt_count"] == 1

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Payload preparation requirement
# ---------------------------------------------------------

def test_reject_claim_without_payload(
    event_payload,
):

    async def scenario(connection):

        event, record = await create_admission(
            connection,
            event_payload,
        )

        assert record["payload"] is None

        with pytest.raises(
            RuntimeError,
            match="payload must be prepared",
        ):

            await claim_prepared_outbox(
                connection,
                record["outbox_id"],
                worker_id="worker-A",
            )

        unchanged = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert unchanged["status"] == "pending"

        assert unchanged["claim_token"] is None

        assert unchanged["attempt_count"] == 0

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Duplicate claiming protection
# ---------------------------------------------------------

def test_cannot_claim_same_message_twice(
    event_payload,
):

    async def scenario(connection):

        event, record = await create_admission(
            connection,
            event_payload,
        )

        await prepare_record(
            connection,
            record,
        )

        first_claim = (
            await claim_prepared_outbox(
                connection,
                record["outbox_id"],
                worker_id="worker-A",
            )
        )

        second_claim = (
            await claim_prepared_outbox(
                connection,
                record["outbox_id"],
                worker_id="worker-B",
            )
        )

        assert first_claim is not None

        assert second_claim is None

        unchanged = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert unchanged["claimed_by"] == (
            "worker-A"
        )

        assert unchanged["claim_token"] == (
            first_claim["claim_token"]
        )

        assert unchanged["attempt_count"] == 1

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Strict FIFO ordering
# ---------------------------------------------------------

def test_cannot_claim_later_message(
    event_payload,
):

    async def scenario(connection):

        first, second = await create_two_events(
            connection,
            event_payload,
        )

        # Prepare the later record deliberately
        # to verify that payload presence alone
        # does not make it claimable.

        await prepare_record(
            connection,
            second,
        )

        claimed = await claim_prepared_outbox(
            connection,
            second["outbox_id"],
            worker_id="worker-A",
        )

        assert claimed is None

        unchanged = await find_outbox_by_id(
            connection,
            second["outbox_id"],
        )

        assert unchanged["status"] == "pending"

        assert unchanged["attempt_count"] == 0

        assert unchanged["claim_token"] is None

    delivery_db_test(scenario)


def test_claimed_head_blocks_next_message(
    event_payload,
):

    async def scenario(connection):

        first, second = await create_two_events(
            connection,
            event_payload,
        )

        await prepare_record(
            connection,
            first,
        )

        claimed = await claim_prepared_outbox(
            connection,
            first["outbox_id"],
            worker_id="worker-A",
        )

        assert claimed is not None

        candidate = (
            await find_next_eligible_outbox(
                connection
            )
        )

        locked = await lock_next_eligible_outbox(
            connection
        )

        assert candidate is None
        assert locked is None

        unchanged = await find_outbox_by_id(
            connection,
            second["outbox_id"],
        )

        assert unchanged["status"] == "pending"

    delivery_db_test(scenario)


def test_claim_next_after_acknowledged_head(
    event_payload,
):

    async def scenario(connection):

        first, second = await create_two_events(
            connection,
            event_payload,
        )

        # Test-only state setup.
        # Actual ACK transitions are implemented
        # in Phase 8.5.

        await set_status(
            connection,
            first["outbox_id"],
            "acknowledged",
        )

        await prepare_record(
            connection,
            second,
        )

        claimed = await claim_prepared_outbox(
            connection,
            second["outbox_id"],
            worker_id="worker-A",
        )

        assert claimed is not None

        assert claimed["outbox_id"] == (
            second["outbox_id"]
        )

        assert claimed["status"] == "sending"

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Retry claiming
# ---------------------------------------------------------

def test_claim_due_retry_preserves_payload(
    event_payload,
):

    async def scenario(connection):

        event, record = await create_admission(
            connection,
            event_payload,
        )

        prepared = await prepare_record(
            connection,
            record,
        )

        # Simulate an authorized retry.
        # Actual retry policy comes later.

        await connection.execute(
            """
            UPDATE integration_outbox

            SET
                status = 'retry',

                attempt_count = 1,

                next_attempt_at =
                    statement_timestamp()
                    - INTERVAL '1 minute'

            WHERE outbox_id = $1;
            """,
            record["outbox_id"],
        )

        claimed = await claim_prepared_outbox(
            connection,
            record["outbox_id"],
            worker_id="worker-B",
        )

        assert claimed is not None

        assert claimed["status"] == "sending"

        assert claimed["attempt_count"] == 2

        assert claimed["payload"] == (
            prepared["payload"]
        )

        assert claimed["message_control_id"] == (
            record["message_control_id"]
        )

        assert claimed["claimed_by"] == (
            "worker-B"
        )

    delivery_db_test(scenario)


def test_future_retry_cannot_be_claimed(
    event_payload,
):

    async def scenario(connection):

        event, record = await create_admission(
            connection,
            event_payload,
        )

        await prepare_record(
            connection,
            record,
        )

        await connection.execute(
            """
            UPDATE integration_outbox

            SET
                status = 'retry',

                attempt_count = 1,

                next_attempt_at =
                    statement_timestamp()
                    + INTERVAL '1 hour'

            WHERE outbox_id = $1;
            """,
            record["outbox_id"],
        )

        claimed = await claim_prepared_outbox(
            connection,
            record["outbox_id"],
            worker_id="worker-A",
        )

        assert claimed is None

        unchanged = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert unchanged["status"] == "retry"

        assert unchanged["attempt_count"] == 1

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Worker identity validation
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "worker_id",
    [
        "",
        "   ",
        None,
        "x" * 129,
    ],
)
def test_invalid_worker_id(
    event_payload,
    worker_id,
):

    async def scenario(connection):

        event, record = await create_admission(
            connection,
            event_payload,
        )

        await prepare_record(
            connection,
            record,
        )

        with pytest.raises(ValueError):

            await claim_prepared_outbox(
                connection,
                record["outbox_id"],
                worker_id=worker_id,
            )

        unchanged = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert unchanged["status"] == "pending"

        assert unchanged["claim_token"] is None

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Transaction requirement
# ---------------------------------------------------------

class ConnectionWithoutTransaction:

    def is_in_transaction(self):

        return False


def test_lock_requires_transaction():

    import asyncio

    async def scenario():

        connection = (
            ConnectionWithoutTransaction()
        )

        with pytest.raises(
            RuntimeError,
            match="transaction",
        ):

            await lock_next_eligible_outbox(
                connection
            )

    asyncio.run(scenario())


def test_claim_requires_transaction():

    import asyncio

    async def scenario():

        connection = (
            ConnectionWithoutTransaction()
        )

        with pytest.raises(
            RuntimeError,
            match="transaction",
        ):

            await claim_prepared_outbox(
                connection,
                outbox_id=None,
                worker_id="worker-A",
            )

    asyncio.run(scenario())


# ---------------------------------------------------------
# Claim rollback
# ---------------------------------------------------------

def test_claim_rollback_restores_pending_state(
    event_payload,
):

    async def scenario(connection):

        event, record = await create_admission(
            connection,
            event_payload,
        )

        prepared = await prepare_record(
            connection,
            record,
        )

        transaction = connection.transaction()

        await transaction.start()

        try:

            claimed = (
                await claim_prepared_outbox(
                    connection,
                    record["outbox_id"],
                    worker_id="worker-A",
                )
            )

            assert claimed is not None

            assert claimed["status"] == "sending"

        finally:

            await transaction.rollback()

        restored = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert restored["status"] == "pending"

        assert restored["claimed_by"] is None

        assert restored["claimed_at"] is None

        assert restored["claim_token"] is None

        assert restored["attempt_count"] == 0

        assert restored["last_attempt_at"] is None

        assert restored["payload"] == (
            prepared["payload"]
        )

        candidate = (
            await find_next_eligible_outbox(
                connection
            )
        )

        assert candidate["outbox_id"] == (
            record["outbox_id"]
        )

    delivery_db_test(scenario)
