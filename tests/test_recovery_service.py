
import pytest

from uuid import uuid4

from app.repositories.outbox_repository import (
    find_outbox_by_id,
    find_next_eligible_outbox,
    find_stale_delivery_claims,
)

from app.outbound.delivery_service import (
    DeliveryOwnershipError,
    record_delivery_ack,
)

from app.outbound.recovery_service import (
    RecoverySafetyError,
    apply_interrupted_delivery_recovery,
    inspect_interrupted_deliveries,
    recover_interrupted_delivery,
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

from tests.test_delivery_service import (
    make_parsed_ack,
)


# ---------------------------------------------------------
# Shared test helpers
# ---------------------------------------------------------

async def age_claim(connection, claimed):

    # Test-only simulation of an old delivery claim.

    await connection.execute(
        """
        UPDATE integration_outbox

        SET claimed_at =
            statement_timestamp()
            - INTERVAL '5 minutes'

        WHERE outbox_id = $1

          AND claim_token = $2;
        """,
        claimed["outbox_id"],
        claimed["claim_token"],
    )


async def create_stale_claim(
    connection,
    event_payload,
):

    await create_admission(
        connection,
        event_payload,
    )

    claimed = await claim_next(
        connection
    )

    await age_claim(
        connection,
        claimed,
    )

    return claimed


async def recover(
    connection,
    claimed,
    confirmed=True,
):

    async with connection.transaction():

        return await apply_interrupted_delivery_recovery(
            connection,
            stale_claim=claimed,
            worker_confirmed_stopped=confirmed,
            stale_after_seconds=120,
        )


# ---------------------------------------------------------
# Empty queue
# ---------------------------------------------------------

def test_empty_queue_has_no_stale_claims():

    async def scenario(connection):

        claims = await find_stale_delivery_claims(
            connection
        )

        assert claims == []

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Recent claims are not stale
# ---------------------------------------------------------

def test_recent_claim_not_detected(
    event_payload,
):

    async def scenario(connection):

        await create_admission(
            connection,
            event_payload,
        )

        await claim_next(connection)

        claims = await find_stale_delivery_claims(
            connection
        )

        assert claims == []

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Stale claim detection
# ---------------------------------------------------------

def test_detect_stale_claim(event_payload):

    async def scenario(connection):

        claimed = await create_stale_claim(
            connection,
            event_payload,
        )

        claims = await find_stale_delivery_claims(
            connection
        )

        assert len(claims) == 1

        stale = claims[0]

        assert stale["outbox_id"] == (
            claimed["outbox_id"]
        )

        assert stale["claim_token"] == (
            claimed["claim_token"]
        )

        assert stale["status"] == "sending"

        assert stale["claim_age_seconds"] >= 300

        # Operational metadata only.

        for field in (
            "payload",
            "event_snapshot",
            "patient_id",
            "admission_id",
        ):

            assert field not in stale

        # Detection must not modify the claim.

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
# Non-sending records are excluded
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "status",
    [
        "pending",
        "retry",
        "sent",
        "acknowledged",
        "failed",
        "needs_reconciliation",
    ],
)
def test_non_sending_status_not_detected(
    event_payload,
    status,
):

    async def scenario(connection):

        claimed = await create_stale_claim(
            connection,
            event_payload,
        )

        # Test-only status setup.

        await connection.execute(
            """
            UPDATE integration_outbox

            SET status = $2

            WHERE outbox_id = $1;
            """,
            claimed["outbox_id"],
            status,
        )

        claims = await find_stale_delivery_claims(
            connection
        )

        assert claims == []

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Confirmed interrupted delivery recovery
# ---------------------------------------------------------

def test_recover_interrupted_delivery(
    event_payload,
):

    async def scenario(connection):

        claimed = await create_stale_claim(
            connection,
            event_payload,
        )

        original = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        result = await recover(
            connection,
            claimed,
        )

        assert result["status"] == (
            "needs_reconciliation"
        )

        assert result["recovered"] is True

        assert (
            result["automatic_retry_allowed"]
            is False
        )

        stored = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        assert stored["claimed_by"] is None

        assert stored["claimed_at"] is None

        assert stored["claim_token"] is None

        assert stored["last_error"] == (
            "Delivery interrupted; "
            "gateway outcome requires reconciliation"
        )

        for field in (
            "outbox_id",
            "patient_id",
            "admission_id",
            "event_snapshot",
            "delivery_sequence",
            "message_control_id",
            "payload",
            "attempt_count",
            "last_attempt_at",
            "next_attempt_at",
            "sent_at",
            "ack_code",
            "acknowledged_at",
        ):

            assert stored[field] == (
                original[field]
            )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Worker confirmation requirement
# ---------------------------------------------------------

def test_recovery_requires_stopped_worker(
    event_payload,
):

    async def scenario(connection):

        claimed = await create_stale_claim(
            connection,
            event_payload,
        )

        with pytest.raises(
            RecoverySafetyError
        ):

            await recover(
                connection,
                claimed,
                confirmed=False,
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
# Recent claim cannot be recovered
# ---------------------------------------------------------

def test_recent_claim_cannot_be_recovered(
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

        with pytest.raises(
            DeliveryOwnershipError
        ):

            await recover(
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
# Ownership protection
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "field,value",
    [
        ("outbox_id", uuid4()),
        ("claim_token", uuid4()),
        ("claimed_by", "wrong-worker"),
        ("message_control_id", "WRONG-ID"),
    ],
)
def test_recovery_rejects_incorrect_claim(
    event_payload,
    field,
    value,
):

    async def scenario(connection):

        claimed = await create_stale_claim(
            connection,
            event_payload,
        )

        invalid_claim = {
            **claimed,
            field: value,
        }

        with pytest.raises(
            DeliveryOwnershipError
        ):

            await recover(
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

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Duplicate recovery protection
# ---------------------------------------------------------

def test_claim_cannot_be_recovered_twice(
    event_payload,
):

    async def scenario(connection):

        claimed = await create_stale_claim(
            connection,
            event_payload,
        )

        await recover(
            connection,
            claimed,
        )

        with pytest.raises(
            DeliveryOwnershipError
        ):

            await recover(
                connection,
                claimed,
            )

        stored = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        assert stored["status"] == (
            "needs_reconciliation"
        )

        assert stored["claim_token"] is None

        assert stored["attempt_count"] == 1

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Existing delivery evidence must be preserved
# ---------------------------------------------------------

def test_recovery_preserves_delivery_evidence(
    event_payload,
):

    async def scenario(connection):

        claimed = await create_stale_claim(
            connection,
            event_payload,
        )

        # Test-only simulation of existing
        # transmission evidence.

        await connection.execute(
            """
            UPDATE integration_outbox

            SET sent_at =
                statement_timestamp()
                - INTERVAL '4 minutes'

            WHERE outbox_id = $1;
            """,
            claimed["outbox_id"],
        )

        original = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        await recover(
            connection,
            claimed,
        )

        stored = await find_outbox_by_id(
            connection,
            claimed["outbox_id"],
        )

        assert stored["status"] == (
            "needs_reconciliation"
        )

        assert stored["sent_at"] == (
            original["sent_at"]
        )

        assert stored["sent_at"] is not None

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Recovered message continues blocking FIFO
# ---------------------------------------------------------

def test_recovery_does_not_advance_queue(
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

        await age_claim(
            connection,
            claimed,
        )

        await recover(
            connection,
            claimed,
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

        later = await find_outbox_by_id(
            connection,
            second["outbox_id"],
        )

        assert later["status"] == "pending"

        assert later["attempt_count"] == 0

        assert later["payload"] is None

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Recovery rollback
# ---------------------------------------------------------

def test_recovery_rollback_restores_claim(
    event_payload,
):

    async def scenario(connection):

        claimed = await create_stale_claim(
            connection,
            event_payload,
        )

        transaction = connection.transaction()

        await transaction.start()

        try:

            result = (
                await apply_interrupted_delivery_recovery(
                    connection,
                    stale_claim=claimed,
                    worker_confirmed_stopped=True,
                )
            )

            assert result["status"] == (
                "needs_reconciliation"
            )

        finally:

            await transaction.rollback()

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

        assert stored["attempt_count"] == 1

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Public recovery commit visibility
# ---------------------------------------------------------

def test_public_recovery_commit_visibility(
    event_payload,
):

    async def scenario(pool):

        claimed = await seed_and_claim(
            pool,
            event_payload,
        )

        async with pool.acquire() as connection:

            async with connection.transaction():

                await age_claim(
                    connection,
                    claimed,
                )

        detected = await inspect_interrupted_deliveries()

        assert len(detected) == 1

        async with pool.acquire() as observer:

            result = await recover_interrupted_delivery(
                detected[0],
                worker_confirmed_stopped=True,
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

            assert visible["claim_token"] is None

            assert visible["attempt_count"] == 1

        assert (
            await inspect_interrupted_deliveries()
        ) == []

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Completed delivery cannot be recovered
# ---------------------------------------------------------

def test_acknowledged_claim_cannot_be_recovered(
    event_payload,
):

    async def scenario(pool):

        claimed = await seed_and_claim(
            pool,
            event_payload,
        )

        async with pool.acquire() as connection:

            async with connection.transaction():

                await age_claim(
                    connection,
                    claimed,
                )

        stale = await inspect_interrupted_deliveries()

        assert len(stale) == 1

        ack = make_parsed_ack(claimed)

        await record_delivery_ack(
            claimed,
            ack,
        )

        # A stale inspection result must not
        # overwrite an already committed ACK.

        with pytest.raises(
            DeliveryOwnershipError
        ):

            await recover_interrupted_delivery(
                stale[0],
                worker_confirmed_stopped=True,
            )

        stored = await get_record(
            pool,
            claimed["outbox_id"],
        )

        assert stored["status"] == (
            "acknowledged"
        )

        assert stored["ack_code"] == "AA"

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Old claim cannot persist a late ACK after recovery
# ---------------------------------------------------------

def test_recovered_claim_rejects_late_ack(
    event_payload,
):

    async def scenario(pool):

        claimed = await seed_and_claim(
            pool,
            event_payload,
        )

        async with pool.acquire() as connection:

            async with connection.transaction():

                await age_claim(
                    connection,
                    claimed,
                )

        stale = await inspect_interrupted_deliveries()

        await recover_interrupted_delivery(
            stale[0],
            worker_confirmed_stopped=True,
        )

        ack = make_parsed_ack(claimed)

        with pytest.raises(
            DeliveryOwnershipError
        ):

            await record_delivery_ack(
                claimed,
                ack,
            )

        stored = await get_record(
            pool,
            claimed["outbox_id"],
        )

        assert stored["status"] == (
            "needs_reconciliation"
        )

        assert stored["ack_code"] is None

    delivery_concurrency_test(scenario)
