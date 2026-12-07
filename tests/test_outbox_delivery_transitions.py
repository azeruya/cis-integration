
import asyncio

from uuid import uuid4

import pytest

from app.repositories.outbox_repository import (
    find_outbox_by_id,
    find_next_eligible_outbox,
    complete_claimed_outbox,
)

from app.outbound.outbox_service import (
    prepare_and_claim_next_outbox,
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


# ---------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------

async def claim_next(
    connection,
    worker_id="worker-A",
):

    async with connection.transaction():

        return await prepare_and_claim_next_outbox(
            connection,
            worker_id=worker_id,
        )


async def complete(
    connection,
    claimed,
    **overrides,
):

    arguments = {
        "outbox_id": claimed["outbox_id"],
        "worker_id": claimed["claimed_by"],
        "claim_token": claimed["claim_token"],
        "expected_control_id": (
            claimed["message_control_id"]
        ),
    }

    arguments.update(overrides)

    return await complete_claimed_outbox(
        connection,
        **arguments,
    )


# ---------------------------------------------------------
# Test ACK-based completion
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "ack_code,expected_status",
    [
        ("AA", "acknowledged"),
        ("AE", "needs_reconciliation"),
        ("AR", "failed"),
    ],
)
def test_complete_ack_outcomes(
    event_payload,
    ack_code,
    expected_status,
):

    async def scenario(connection):

        await create_admission(
            connection,
            event_payload,
        )

        claimed = await claim_next(
            connection
        )

        updated = await complete(
            connection,
            claimed,
            ack_code=ack_code,
        )

        assert updated is not None

        assert updated["status"] == (
            expected_status
        )

        assert updated["ack_code"] == (
            ack_code
        )

        assert updated["ack_message"] is not None

        assert updated["sent_at"] is not None

        if ack_code == "AA":

            assert (
                updated["acknowledged_at"]
                is not None
            )

            assert updated["last_error"] is None

        else:

            assert (
                updated["acknowledged_at"]
                is None
            )

            assert updated["last_error"] is not None

        # Claim metadata must be cleared.

        assert updated["claimed_by"] is None

        assert updated["claimed_at"] is None

        assert updated["claim_token"] is None

        # Delivery identity must remain unchanged.

        assert updated["attempt_count"] == 1

        for field in (
            "outbox_id",
            "patient_id",
            "admission_id",
            "delivery_sequence",
            "message_control_id",
            "payload",
        ):

            assert updated[field] == (
                claimed[field]
            )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Uncertain delivery outcomes
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "reason",
    [
        "ACK_TIMEOUT",
        "ACK_PROTOCOL_ERROR",
        "CONNECTION_LOST",
        "DELIVERY_CANCELLED",
        "UNKNOWN_DELIVERY_OUTCOME",
    ],
)
def test_uncertain_delivery(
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

        updated = await complete(
            connection,
            claimed,
            uncertainty_reason=reason,
        )

        assert updated is not None

        assert updated["status"] == (
            "needs_reconciliation"
        )

        assert updated["ack_code"] is None

        assert updated["ack_message"] is None

        assert updated["acknowledged_at"] is None

        assert updated["sent_at"] is None

        assert updated["last_error"] is not None

        assert updated["claimed_by"] is None

        assert updated["claimed_at"] is None

        assert updated["claim_token"] is None

        assert updated["attempt_count"] == 1

        assert updated["payload"] == (
            claimed["payload"]
        )

        assert updated["message_control_id"] == (
            claimed["message_control_id"]
        )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Ownership protection
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "field,value",
    [
        ("worker_id", "wrong-worker"),
        ("claim_token", uuid4()),
        ("expected_control_id", "WRONG-ID"),
        ("outbox_id", uuid4()),
    ],
)
def test_reject_incorrect_delivery_ownership(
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

        result = await complete(
            connection,
            claimed,
            ack_code="AA",
            **{field: value},
        )

        assert result is None

        stored = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        assert stored["status"] == "sending"

        assert stored["claim_token"] == (
            claimed["claim_token"]
        )

        assert stored["claimed_by"] == (
            claimed["claimed_by"]
        )

        assert stored["ack_code"] is None

        assert stored["attempt_count"] == 1

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Duplicate completion protection
# ---------------------------------------------------------

def test_cannot_complete_claim_twice(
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

        first = await complete(
            connection,
            claimed,
            ack_code="AA",
        )

        assert first is not None

        second = await complete(
            connection,
            claimed,
            ack_code="AR",
        )

        assert second is None

        stored = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        assert stored["status"] == (
            "acknowledged"
        )

        assert stored["ack_code"] == "AA"

        assert stored["acknowledged_at"] == (
            first["acknowledged_at"]
        )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Invalid delivery arguments
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"ack_code": "XX"},
        {"uncertainty_reason": "INVALID"},
        {
            "ack_code": "AA",
            "uncertainty_reason": "ACK_TIMEOUT",
        },
        {
            "ack_code": "AA",
            "claim_token": None,
        },
        {
            "ack_code": "AA",
            "worker_id": "",
        },
        {
            "ack_code": "AA",
            "expected_control_id": "",
        },
    ],
)
def test_invalid_delivery_arguments(
    event_payload,
    arguments,
):

    async def scenario(connection):

        await create_admission(
            connection,
            event_payload,
        )

        claimed = await claim_next(
            connection
        )

        with pytest.raises(ValueError):

            await complete(
                connection,
                claimed,
                **arguments,
            )

        stored = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        assert stored["status"] == "sending"

        assert stored["claim_token"] == (
            claimed["claim_token"]
        )

        assert stored["ack_code"] is None

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Successful completion advances FIFO queue
# ---------------------------------------------------------

def test_positive_ack_advances_queue(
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

        await complete(
            connection,
            claimed,
            ack_code="AA",
        )

        candidate = (
            await find_next_eligible_outbox(
                connection
            )
        )

        assert candidate is not None

        assert candidate["outbox_id"] == (
            second["outbox_id"]
        )

        next_claim = await claim_next(
            connection,
            worker_id="worker-B",
        )

        assert next_claim["outbox_id"] == (
            second["outbox_id"]
        )

        assert next_claim["message_type"] == (
            "ADT^A02"
        )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Failed or uncertain completion blocks FIFO
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "outcome",
    [
        {"ack_code": "AE"},
        {"ack_code": "AR"},
        {"uncertainty_reason": "ACK_TIMEOUT"},
    ],
)
def test_unsuccessful_delivery_blocks_queue(
    event_payload,
    outcome,
):

    async def scenario(connection):

        first, second = await create_two_events(
            connection,
            event_payload,
        )

        claimed = await claim_next(
            connection
        )

        updated = await complete(
            connection,
            claimed,
            **outcome,
        )

        assert updated is not None

        assert updated["status"] in (
            "failed",
            "needs_reconciliation",
        )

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

        unchanged = await find_outbox_by_id(
            connection,
            second["outbox_id"],
        )

        assert unchanged["status"] == "pending"

        assert unchanged["attempt_count"] == 0

        assert unchanged["payload"] is None

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Completion rollback restores claim
# ---------------------------------------------------------

def test_completion_rollback_restores_claim(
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

        transaction = connection.transaction()

        await transaction.start()

        try:

            updated = await complete(
                connection,
                claimed,
                ack_code="AA",
            )

            assert updated["status"] == (
                "acknowledged"
            )

            assert updated["claim_token"] is None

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

        assert restored["ack_code"] is None

        assert restored["ack_message"] is None

        assert restored["acknowledged_at"] is None

        assert restored["sent_at"] is None

        assert restored["attempt_count"] == 1

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Transaction requirement
# ---------------------------------------------------------

def test_completion_requires_transaction():

    class ConnectionWithoutTransaction:

        def is_in_transaction(self):

            return False

    async def scenario():

        with pytest.raises(
            RuntimeError,
            match="transaction",
        ):

            await complete_claimed_outbox(
                ConnectionWithoutTransaction(),
                outbox_id=uuid4(),
                worker_id="worker-A",
                claim_token=uuid4(),
                expected_control_id="TEST001",
                ack_code="AA",
            )

    asyncio.run(scenario())
