
import asyncio

from uuid import uuid4

import pytest

from app.outbound.ack_parser import (
    parse_ack,
    ACKCorrelationError,
)

from app.outbound.mock_gateway import (
    build_mock_ack,
)

from app.outbound.delivery_service import (
    DeliveryOwnershipError,
    apply_delivery_ack,
    apply_uncertain_delivery,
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


# ---------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------

def make_parsed_ack(
    claimed,
    ack_code="AA",
    control_id=None,
    event_code=None,
    message=None,
):

    if control_id is None:

        control_id = (
            claimed["message_control_id"]
        )

    if event_code is None:

        event_code = (
            claimed["message_type"]
            .split("^")[1]
        )

    payload = build_mock_ack(
        original_control_id=control_id,
        event_code=event_code,
        ack_code=ack_code,
        message=message,
    )

    return parse_ack(payload)


# ---------------------------------------------------------
# ACK outcome processing
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "ack_code,expected_status",
    [
        ("AA", "acknowledged"),
        ("AE", "needs_reconciliation"),
        ("AR", "failed"),
    ],
)
def test_apply_parsed_ack(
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

        ack = make_parsed_ack(
            claimed,
            ack_code=ack_code,
        )

        result = await apply_delivery_ack(
            connection,
            claimed,
            ack,
        )

        assert result["status"] == (
            expected_status
        )

        assert result["ack_code"] == (
            ack_code
        )

        assert result["outbox_id"] == (
            claimed["outbox_id"]
        )

        assert result["attempt_count"] == 1

        assert result["message_control_id"] == (
            claimed["message_control_id"]
        )

        stored = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        assert stored["status"] == (
            expected_status
        )

        assert stored["claim_token"] is None

        assert stored["claimed_by"] is None

        assert stored["payload"] == (
            claimed["payload"]
        )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# ACK correlation protection
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "overrides",
    [
        {"control_id": "WRONG-ID"},
        {"event_code": "A03"},
    ],
)
def test_uncorrelated_ack_cannot_complete(
    event_payload,
    overrides,
):

    async def scenario(connection):

        await create_admission(
            connection,
            event_payload,
        )

        claimed = await claim_next(
            connection
        )

        ack = make_parsed_ack(
            claimed,
            **overrides,
        )

        with pytest.raises(
            ACKCorrelationError
        ):

            async with connection.transaction():

                await apply_delivery_ack(
                    connection,
                    claimed,
                    ack,
                )

        unchanged = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        assert unchanged["status"] == (
            "sending"
        )

        assert unchanged["claim_token"] == (
            claimed["claim_token"]
        )

        assert unchanged["ack_code"] is None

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
def test_apply_uncertain_delivery(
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

        result = await apply_uncertain_delivery(
            connection,
            claimed,
            reason,
        )

        assert result["status"] == (
            "needs_reconciliation"
        )

        assert result["ack_code"] is None

        assert result["last_error"] is not None

        assert result["attempt_count"] == 1

        stored = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        assert stored["claim_token"] is None

        assert stored["claimed_by"] is None

        assert stored["payload"] == (
            claimed["payload"]
        )

        assert (
            await find_next_eligible_outbox(
                connection
            )
        ) is None

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Stale or inconsistent claim context
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "field,value",
    [
        ("claimed_by", "wrong-worker"),
        ("claim_token", uuid4()),
        ("message_control_id", "WRONG-ID"),
        ("message_type", "ADT^A03"),
        ("payload", "CORRUPTED"),
    ],
)
def test_reject_inconsistent_claim(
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

        ack = make_parsed_ack(
            claimed
        )

        invalid_claim = {
            **claimed,
            field: value,
        }

        with pytest.raises(
            DeliveryOwnershipError
        ):

            async with connection.transaction():

                await apply_delivery_ack(
                    connection,
                    invalid_claim,
                    ack,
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
# Missing outbox record
# ---------------------------------------------------------

def test_reject_unknown_outbox(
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

        invalid_claim = {
            **claimed,
            "outbox_id": uuid4(),
        }

        ack = make_parsed_ack(claimed)

        with pytest.raises(
            DeliveryOwnershipError,
            match="not found",
        ):

            await apply_delivery_ack(
                connection,
                invalid_claim,
                ack,
            )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Duplicate outcome protection
# ---------------------------------------------------------

def test_duplicate_outcome_rejected(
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

        ack = make_parsed_ack(claimed)

        first = await apply_delivery_ack(
            connection,
            claimed,
            ack,
        )

        assert first["status"] == (
            "acknowledged"
        )

        with pytest.raises(
            DeliveryOwnershipError
        ):

            await apply_delivery_ack(
                connection,
                claimed,
                ack,
            )

        stored = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        assert stored["status"] == (
            "acknowledged"
        )

        assert stored["acknowledged_at"] == (
            first["acknowledged_at"]
        )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Invalid outcome arguments
# ---------------------------------------------------------

def test_invalid_ack_object(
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

        with pytest.raises(ValueError):

            await apply_delivery_ack(
                connection,
                claimed,
                {"ack_code": "AA"},
            )

    delivery_db_test(scenario)


def test_invalid_uncertainty_reason(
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

        with pytest.raises(ValueError):

            await apply_uncertain_delivery(
                connection,
                claimed,
                "INVALID_REASON",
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
# Operational data privacy
# ---------------------------------------------------------

def test_raw_ack_message_not_persisted(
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

        raw_message = (
            "Sensitive synthetic patient details"
        )

        ack = make_parsed_ack(
            claimed,
            ack_code="AE",
            message=raw_message,
        )

        result = await apply_delivery_ack(
            connection,
            claimed,
            ack,
        )

        stored = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        assert raw_message not in (
            stored["ack_message"]
        )

        assert raw_message not in (
            stored["last_error"]
        )

        assert raw_message not in str(result)

        for field in (
            "payload",
            "event_snapshot",
            "patient_id",
            "admission_id",
            "claim_token",
        ):

            assert field not in result

    delivery_db_test(scenario)


# ---------------------------------------------------------
# FIFO progression
# ---------------------------------------------------------

def test_ack_service_advances_queue(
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

        ack = make_parsed_ack(claimed)

        await apply_delivery_ack(
            connection,
            claimed,
            ack,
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
# Transaction rollback
# ---------------------------------------------------------

def test_ack_service_rollback(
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

        ack = make_parsed_ack(claimed)

        transaction = connection.transaction()

        await transaction.start()

        try:

            result = await apply_delivery_ack(
                connection,
                claimed,
                ack,
            )

            assert result["status"] == (
                "acknowledged"
            )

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

        assert restored["ack_code"] is None

        assert restored["acknowledged_at"] is None

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Transaction requirement
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "operation",
    ["ack", "uncertain"],
)
def test_service_requires_transaction(
    operation,
):

    class ConnectionWithoutTransaction:

        def is_in_transaction(self):

            return False

    async def scenario():

        connection = (
            ConnectionWithoutTransaction()
        )

        with pytest.raises(
            RuntimeError,
            match="transaction",
        ):

            if operation == "ack":

                await apply_delivery_ack(
                    connection,
                    claimed={},
                    ack=None,
                )

            else:

                await apply_uncertain_delivery(
                    connection,
                    claimed={},
                    reason="ACK_TIMEOUT",
                )

    asyncio.run(scenario())
