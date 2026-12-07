import asyncpg
import pytest

from app.outbound import (
    reconciliation_service as service,
)

from app.outbound.adt_validator import (
    ADTValidationError,
)

from app.repositories.reconciliation_repository import (
    find_reconciliation_history,
)

from app.repositories.outbox_repository import (
    find_outbox_queue_head,
    find_next_eligible_outbox,
    claim_prepared_outbox,
    complete_claimed_outbox,
)

from tests.test_reconciliation_service_db import (
    run_db_test,
    seed_outbox,
    get_outbox_record,
    make_reconciliation_arguments,
    assert_no_audit,
)


# =========================================================
# A. Audit insertion failure
# =========================================================

def test_audit_insert_failure_preserves_delivery(
    monkeypatch,
):

    async def scenario(connection):

        original = await seed_outbox(connection)

        # Test-only trigger:
        # deliberately reject audit insertion.

        await connection.execute(
            """
            CREATE FUNCTION test_reject_recon_audit()
            RETURNS TRIGGER
            LANGUAGE plpgsql
            AS $$
            BEGIN
                RAISE EXCEPTION
                    'Synthetic audit insertion failure';
            END;
            $$;

            CREATE TRIGGER test_reject_recon_audit
            BEFORE INSERT
            ON outbox_reconciliation_audit
            FOR EACH ROW
            EXECUTE FUNCTION test_reject_recon_audit();
            """
        )

        with pytest.raises(
            asyncpg.PostgresError,
            match="Synthetic audit insertion failure",
        ):

            await service.confirm_delivery_applied(
                **make_reconciliation_arguments(
                    original
                )
            )

        updated = await get_outbox_record(
            connection,
            original["outbox_id"],
        )

        assert updated == original

        await assert_no_audit(
            connection,
            original["outbox_id"],
        )

        head = await find_outbox_queue_head(
            connection
        )

        assert head["outbox_id"] == (
            original["outbox_id"]
        )

        assert head["status"] == (
            "needs_reconciliation"
        )

        assert await find_next_eligible_outbox(
            connection
        ) is None

    run_db_test(monkeypatch, scenario)


# =========================================================
# B. Delivery status update failure
# =========================================================

@pytest.mark.parametrize(
    "decision_function,resulting_status",
    [
        ("confirm_delivery_applied", "resolved"),
        ("authorize_delivery_retry", "retry"),
    ],
)
def test_status_update_failure_rolls_back_audit(
    monkeypatch,
    decision_function,
    resulting_status,
):

    async def scenario(connection):

        original = await seed_outbox(connection)

        # Test-only trigger:
        # reject the status transition after the
        # reconciliation audit has been inserted.

        await connection.execute(
            """
            CREATE FUNCTION test_reject_recon_update()
            RETURNS TRIGGER
            LANGUAGE plpgsql
            AS $$
            BEGIN

                IF NEW.status IN ('resolved', 'retry')
                   AND OLD.status IN (
                       'needs_reconciliation',
                       'failed'
                   )
                THEN

                    RAISE EXCEPTION
                        'Synthetic status update failure';

                END IF;

                RETURN NEW;

            END;
            $$;

            CREATE TRIGGER test_reject_recon_update
            BEFORE UPDATE
            ON integration_outbox
            FOR EACH ROW
            EXECUTE FUNCTION test_reject_recon_update();
            """
        )

        function = getattr(
            service,
            decision_function,
        )

        with pytest.raises(
            asyncpg.PostgresError,
            match="Synthetic status update failure",
        ):

            await function(
                **make_reconciliation_arguments(
                    original
                )
            )

        updated = await get_outbox_record(
            connection,
            original["outbox_id"],
        )

        assert updated == original

        assert updated["status"] != resulting_status

        # The audit INSERT occurred before the UPDATE.
        # It must nevertheless be rolled back.

        await assert_no_audit(
            connection,
            original["outbox_id"],
        )

        assert await find_next_eligible_outbox(
            connection
        ) is None

    run_db_test(monkeypatch, scenario)


# =========================================================
# C. Invalid original HL7 payload
# =========================================================

def test_invalid_stored_payload_blocks_retry(
    monkeypatch,
):

    async def scenario(connection):

        original = await seed_outbox(connection)

        # Test-only corruption of the stored HL7.

        await connection.execute(
            """
            UPDATE integration_outbox
            SET payload = $2
            WHERE outbox_id = $1
            """,
            original["outbox_id"],
            "INVALID-HL7-PAYLOAD",
        )

        corrupted = await get_outbox_record(
            connection,
            original["outbox_id"],
        )

        # Use the fingerprint of the corrupted payload
        # so the request passes the fingerprint check.
        # The HL7 validator itself must reject it.

        arguments = make_reconciliation_arguments(
            corrupted
        )

        with pytest.raises(ADTValidationError):

            await service.authorize_delivery_retry(
                **arguments
            )

        updated = await get_outbox_record(
            connection,
            original["outbox_id"],
        )

        assert updated == corrupted

        assert updated["status"] == (
            "needs_reconciliation"
        )

        await assert_no_audit(
            connection,
            original["outbox_id"],
        )

    run_db_test(monkeypatch, scenario)


# =========================================================
# D. Repeated reconciliation cycles
# =========================================================

def test_multiple_reconciliation_cycles_preserve_history(
    monkeypatch,
):

    async def scenario(connection):

        original = await seed_outbox(connection)

        # ---------------------------------------------
        # First reconciliation:
        # authorize a controlled retransmission.
        # ---------------------------------------------

        first_result = (
            await service.authorize_delivery_retry(
                **make_reconciliation_arguments(
                    original
                )
            )
        )

        assert first_result["status"] == "retry"

        history = await find_reconciliation_history(
            connection,
            original["outbox_id"],
        )

        assert len(history) == 1

        assert history[0]["decision"] == (
            "authorize_retry"
        )

        first_audit_id = history[0][
            "reconciliation_id"
        ]

        # ---------------------------------------------
        # Simulate the worker claiming the authorized
        # retry using the actual repository operation.
        # ---------------------------------------------

        claimed = await claim_prepared_outbox(
            connection,
            outbox_id=original["outbox_id"],
            worker_id="synthetic-recon-worker",
        )

        assert claimed is not None

        assert claimed["status"] == "sending"

        assert claimed["attempt_count"] == 2

        assert claimed["payload"] == (
            original["payload"]
        )

        assert claimed["message_control_id"] == (
            original["message_control_id"]
        )

        # ---------------------------------------------
        # Simulate another acknowledgement timeout.
        # ---------------------------------------------

        completed = await complete_claimed_outbox(
            connection,
            outbox_id=claimed["outbox_id"],
            worker_id="synthetic-recon-worker",
            claim_token=claimed["claim_token"],
            expected_control_id=(
                claimed["message_control_id"]
            ),
            uncertainty_reason="ACK_TIMEOUT",
        )

        assert completed is not None

        assert completed["status"] == (
            "needs_reconciliation"
        )

        second_failure = await get_outbox_record(
            connection,
            original["outbox_id"],
        )

        assert second_failure["attempt_count"] == 2

        assert second_failure["claim_token"] is None

        # ---------------------------------------------
        # Second reconciliation:
        # simulate verified gateway application.
        # ---------------------------------------------

        arguments = make_reconciliation_arguments(
            second_failure
        )

        arguments["reason"] = (
            "Synthetic second reconciliation"
        )

        arguments["evidence_reference"] = (
            "SYNTHETIC-SECOND-EVIDENCE"
        )

        result = await service.confirm_delivery_applied(
            **arguments
        )

        assert result["status"] == "resolved"

        assert result["attempt_count"] == 2

        history = await find_reconciliation_history(
            connection,
            original["outbox_id"],
        )

        assert len(history) == 2

        # Do not depend on timestamp ordering:
        # NOW() can return the same value within
        # our outer rollback transaction.

        history_by_decision = {
            entry["decision"]: entry
            for entry in history
        }

        first_audit = history_by_decision[
            "authorize_retry"
        ]

        second_audit = history_by_decision[
            "confirm_applied"
        ]

        assert first_audit["reconciliation_id"] == (
            first_audit_id
        )

        assert first_audit["attempt_count"] == 1

        assert second_audit["attempt_count"] == 2

        assert second_audit["resulting_status"] == (
            "resolved"
        )

        assert first_audit["payload_fingerprint"] == (
            second_audit["payload_fingerprint"]
        )

        final_record = await get_outbox_record(
            connection,
            original["outbox_id"],
        )

        assert final_record["payload"] == (
            original["payload"]
        )

        assert final_record["message_control_id"] == (
            original["message_control_id"]
        )

        assert final_record["ack_code"] is None

        assert final_record["acknowledged_at"] is None

        assert await find_outbox_queue_head(
            connection
        ) is None

    run_db_test(monkeypatch, scenario)


# =========================================================
# E. Actual claim operation after manual resolution
# =========================================================

def test_worker_claim_can_pass_resolved_delivery(
    monkeypatch,
):

    async def scenario(connection):

        first = await seed_outbox(connection)

        second = await seed_outbox(
            connection,
            status="pending",
            attempt_count=0,
        )

        # The next delivery must not be claimable while
        # the first delivery is unresolved.

        blocked = await claim_prepared_outbox(
            connection,
            outbox_id=second["outbox_id"],
            worker_id="synthetic-recon-worker",
        )

        assert blocked is None

        # Resolve the earlier delivery.

        await service.confirm_delivery_applied(
            **make_reconciliation_arguments(first)
        )

        # Now the second delivery must be claimable.

        claimed = await claim_prepared_outbox(
            connection,
            outbox_id=second["outbox_id"],
            worker_id="synthetic-recon-worker",
        )

        assert claimed is not None

        assert claimed["outbox_id"] == (
            second["outbox_id"]
        )

        assert claimed["status"] == "sending"

        assert claimed["attempt_count"] == 1

        assert claimed["claim_token"] is not None

        first_after = await get_outbox_record(
            connection,
            first["outbox_id"],
        )

        assert first_after["status"] == "resolved"

        assert first_after["attempt_count"] == 1

        assert first_after["ack_code"] is None

        # No reconciliation audit should have been
        # created for the second delivery.

        await assert_no_audit(
            connection,
            second["outbox_id"],
        )

    run_db_test(monkeypatch, scenario)