
import asyncio

import pytest

from datetime import datetime

from app.repositories.outbox_repository import (
    find_outbox_by_id,
    find_next_eligible_outbox,
)

from app.outbound import (
    outbox_service,
)

from app.outbound.outbox_service import (
    OutboxStateError,
    materialize_outbox_payload,
    prepare_and_claim_next_outbox,
)

from app.outbound.adt_validator import (
    ADTValidationError,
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


FIRST_TIMESTAMP = datetime.fromisoformat(
    "2026-12-04T16:00:00+07:00"
)

SECOND_TIMESTAMP = datetime.fromisoformat(
    "2026-12-04T17:00:00+07:00"
)


# ---------------------------------------------------------
# Shared helper
# ---------------------------------------------------------

async def claim_next(
    connection,
    worker_id="worker-A",
    message_timestamp=FIRST_TIMESTAMP,
):

    async with connection.transaction():

        return await prepare_and_claim_next_outbox(
            connection,
            worker_id=worker_id,
            message_timestamp=message_timestamp,
        )


# ---------------------------------------------------------
# Empty or blocked queue
# ---------------------------------------------------------

def test_empty_queue_returns_none():

    async def scenario(connection):

        result = await claim_next(
            connection
        )

        assert result is None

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
def test_blocked_queue_returns_none(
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

        result = await claim_next(
            connection
        )

        assert result is None

        unchanged = await find_outbox_by_id(
            connection,
            second["outbox_id"],
        )

        assert unchanged["status"] == "pending"
        assert unchanged["payload"] is None
        assert unchanged["claim_token"] is None
        assert unchanged["attempt_count"] == 0

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Generate and claim in one operation
# ---------------------------------------------------------

def test_generate_and_claim_message(
    event_payload,
):

    async def scenario(connection):

        event, record = await create_admission(
            connection,
            event_payload,
        )

        assert record["payload"] is None

        claimed = await claim_next(
            connection
        )

        assert claimed is not None

        assert claimed["outbox_id"] == (
            record["outbox_id"]
        )

        assert claimed["patient_id"] == (
            record["patient_id"]
        )

        assert claimed["delivery_sequence"] == (
            record["delivery_sequence"]
        )

        assert claimed["message_type"] == (
            "ADT^A01"
        )

        assert claimed["status"] == "sending"

        assert claimed["payload_status"] == (
            "generated"
        )

        assert claimed["validation"]["valid"] is True

        assert claimed["claimed_by"] == "worker-A"

        assert claimed["claim_token"] is not None

        assert claimed["attempt_count"] == 1

        assert claimed["payload"].startswith(
            "MSH|"
        )

        stored = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert stored["payload"] == (
            claimed["payload"]
        )

        assert stored["claim_token"] == (
            claimed["claim_token"]
        )

        assert stored["status"] == "sending"

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Reuse an existing payload
# ---------------------------------------------------------

def test_reuse_existing_payload(
    event_payload,
):

    async def scenario(connection):

        event, record = await create_admission(
            connection,
            event_payload,
        )

        prepared = await materialize_outbox_payload(
            connection,
            outbox_id=record["outbox_id"],
            message_timestamp=FIRST_TIMESTAMP,
        )

        claimed = await claim_next(
            connection,
            message_timestamp=SECOND_TIMESTAMP,
        )

        assert claimed["payload_status"] == (
            "existing"
        )

        assert claimed["payload"] == (
            prepared["payload"]
        )

        assert claimed["message_control_id"] == (
            prepared["message_control_id"]
        )

        assert claimed["attempt_count"] == 1

        assert claimed["status"] == "sending"

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Retry with immutable payload
# ---------------------------------------------------------

def test_retry_reuses_original_payload(
    event_payload,
):

    async def scenario(connection):

        event, record = await create_admission(
            connection,
            event_payload,
        )

        prepared = await materialize_outbox_payload(
            connection,
            outbox_id=record["outbox_id"],
            message_timestamp=FIRST_TIMESTAMP,
        )

        # Test-only setup of an authorized retry.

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

        claimed = await claim_next(
            connection,
            worker_id="worker-B",
            message_timestamp=SECOND_TIMESTAMP,
        )

        assert claimed["payload_status"] == (
            "existing"
        )

        assert claimed["payload"] == (
            prepared["payload"]
        )

        assert claimed["attempt_count"] == 2

        assert claimed["claimed_by"] == (
            "worker-B"
        )

        assert claimed["status"] == "sending"

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Corrupt or missing persisted payloads
# ---------------------------------------------------------

def test_invalid_existing_payload_not_claimed(
    event_payload,
):

    async def scenario(connection):

        event, record = await create_admission(
            connection,
            event_payload,
        )

        # Simulate database corruption.

        await connection.execute(
            """
            UPDATE integration_outbox

            SET payload = 'CORRUPTED HL7'

            WHERE outbox_id = $1;
            """,
            record["outbox_id"],
        )

        with pytest.raises(
            ADTValidationError
        ):

            await claim_next(
                connection
            )

        unchanged = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert unchanged["payload"] == (
            "CORRUPTED HL7"
        )

        assert unchanged["status"] == "pending"

        assert unchanged["attempt_count"] == 0

        assert unchanged["claim_token"] is None

    delivery_db_test(scenario)


def test_retry_without_payload_not_claimed(
    event_payload,
):

    async def scenario(connection):

        event, record = await create_admission(
            connection,
            event_payload,
        )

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

        with pytest.raises(
            OutboxStateError,
            match="Cannot generate",
        ):

            await claim_next(
                connection
            )

        unchanged = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert unchanged["status"] == "retry"

        assert unchanged["payload"] is None

        assert unchanged["attempt_count"] == 1

        assert unchanged["claim_token"] is None

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Strict FIFO
# ---------------------------------------------------------

def test_only_head_is_prepared_and_claimed(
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

        assert claimed["outbox_id"] == (
            first["outbox_id"]
        )

        # The next call must not bypass the
        # currently claimed message.

        another = await claim_next(
            connection,
            worker_id="worker-B",
        )

        assert another is None

        unchanged = await find_outbox_by_id(
            connection,
            second["outbox_id"],
        )

        assert unchanged["status"] == "pending"

        assert unchanged["payload"] is None

        assert unchanged["attempt_count"] == 0

    delivery_db_test(scenario)


def test_next_message_after_acknowledgement(
    event_payload,
):

    async def scenario(connection):

        first, second = await create_two_events(
            connection,
            event_payload,
        )

        first_claim = await claim_next(
            connection
        )

        assert first_claim["outbox_id"] == (
            first["outbox_id"]
        )

        # Test-only simulated acknowledgement.
        # Production transition logic comes
        # in Phase 8.5.

        await connection.execute(
            """
            UPDATE integration_outbox

            SET
                status = 'acknowledged',

                acknowledged_at =
                    statement_timestamp(),

                ack_code = 'AA',

                claimed_by = NULL,

                claimed_at = NULL,

                claim_token = NULL

            WHERE outbox_id = $1;
            """,
            first["outbox_id"],
        )

        second_claim = await claim_next(
            connection
        )

        assert second_claim["outbox_id"] == (
            second["outbox_id"]
        )

        assert second_claim["message_type"] == (
            "ADT^A02"
        )

        assert second_claim["status"] == "sending"

        assert (
            second_claim["claim_token"]
            != first_claim["claim_token"]
        )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Atomic rollback when claiming fails
# ---------------------------------------------------------

def test_claim_failure_rolls_back_payload(
    event_payload,
    monkeypatch,
):

    async def fail_claim(*args, **kwargs):

        return None

    monkeypatch.setattr(
        outbox_service,
        "claim_prepared_outbox",
        fail_claim,
    )

    async def scenario(connection):

        event, record = await create_admission(
            connection,
            event_payload,
        )

        assert record["payload"] is None

        with pytest.raises(
            OutboxStateError,
            match="could not be claimed",
        ):

            await claim_next(
                connection
            )

        restored = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert restored["payload"] is None

        assert restored["status"] == "pending"

        assert restored["attempt_count"] == 0

        assert restored["claim_token"] is None

    delivery_db_test(scenario)


def test_failure_after_claim_rolls_back_everything(
    event_payload,
    monkeypatch,
):

    original_claim = (
        outbox_service.claim_prepared_outbox
    )

    async def inconsistent_claim(*args, **kwargs):

        claimed = await original_claim(
            *args,
            **kwargs,
        )

        # Simulate an inconsistent service result
        # after the real database claim has succeeded.

        return {
            **claimed,
            "message_control_id": "WRONG-ID",
        }

    monkeypatch.setattr(
        outbox_service,
        "claim_prepared_outbox",
        inconsistent_claim,
    )

    async def scenario(connection):

        event, record = await create_admission(
            connection,
            event_payload,
        )

        with pytest.raises(
            OutboxStateError,
            match="control ID mismatch",
        ):

            await claim_next(
                connection
            )

        restored = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert restored["payload"] is None

        assert restored["status"] == "pending"

        assert restored["attempt_count"] == 0

        assert restored["claimed_by"] is None

        assert restored["claimed_at"] is None

        assert restored["claim_token"] is None

        assert restored["last_attempt_at"] is None

        candidate = (
            await find_next_eligible_outbox(
                connection
            )
        )

        assert candidate["outbox_id"] == (
            record["outbox_id"]
        )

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
def test_invalid_worker_id_rejected(
    worker_id,
):

    async def scenario(connection):

        with pytest.raises(ValueError):

            await claim_next(
                connection,
                worker_id=worker_id,
            )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Transaction requirement
# ---------------------------------------------------------

def test_service_requires_transaction():

    class ConnectionWithoutTransaction:

        def is_in_transaction(self):

            return False

    async def scenario():

        with pytest.raises(
            RuntimeError,
            match="transaction",
        ):

            await prepare_and_claim_next_outbox(
                ConnectionWithoutTransaction(),
                worker_id="worker-A",
            )

    asyncio.run(scenario())
