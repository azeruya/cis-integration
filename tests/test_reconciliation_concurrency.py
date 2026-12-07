import asyncio
import os

import pytest

from app.database.connection import (
    connect_to_db,
    get_db_pool,
    close_db_connection,
)

from app.outbound import (
    reconciliation_service as service,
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
    seed_outbox,
    get_outbox_record,
    make_reconciliation_arguments,
)


TEST_DATABASE = "cis_db_reconciliation_concurrency"

TEST_TABLES = (
    "patients",
    "patient_identifiers",
    "admissions",
    "admission_locations",
    "adt_events",
    "integration_outbox",
    "outbox_reconciliation_audit",
)


# =========================================================
# Database safety verification
# =========================================================

async def verify_test_database(connection):

    database = await connection.fetchval(
        "SELECT current_database()"
    )

    assert database == TEST_DATABASE

    server_address = await connection.fetchval(
        "SELECT host(inet_server_addr())"
    )

    assert server_address in {
        None,
        "127.0.0.1",
        "::1",
    }


# =========================================================
# Verify database is empty before the entire suite
# =========================================================

@pytest.fixture(scope="module", autouse=True)
def verify_empty_test_database():

    if os.environ.get("CIS_RUN_DB_TESTS") != "1":

        pytest.skip(
            "Set CIS_RUN_DB_TESTS=1 "
            "to enable database tests"
        )

    if os.environ.get("DB_NAME") != TEST_DATABASE:

        pytest.fail(
            f"Tests require DB_NAME={TEST_DATABASE}"
        )

    async def check():

        await connect_to_db()

        try:

            pool = await get_db_pool()

            async with pool.acquire() as connection:

                await verify_test_database(
                    connection
                )

                for table in TEST_TABLES:

                    count = await connection.fetchval(
                        f"SELECT COUNT(*) FROM {table}"
                    )

                    assert count == 0, (
                        f"Table {table} must be empty. "
                        "Use a fresh disposable database."
                    )

        finally:

            await close_db_connection()

    asyncio.run(check())


# =========================================================
# Committed database test runner
# =========================================================

def run_committed_test(monkeypatch, scenario):

    monkeypatch.setattr(
        service,
        "RECONCILIATION_DATABASE",
        TEST_DATABASE,
    )

    monkeypatch.setattr(
        service,
        "get_local_operator_identity",
        lambda: "os:synthetic-concurrency-admin",
    )

    monkeypatch.setenv(
        "CIS_RECONCILIATION_ENABLED",
        "true",
    )

    monkeypatch.setenv(
        "OUTBOUND_MAX_ATTEMPTS",
        "5",
    )

    monkeypatch.setenv(
        "OUTBOUND_HOST",
        "127.0.0.1",
    )

    monkeypatch.setenv(
        "OUTBOUND_PROCESSING_ID",
        "T",
    )

    monkeypatch.setenv(
        "OUTBOUND_SENDING_APPLICATION",
        "CIS",
    )

    async def runner():

        await connect_to_db()

        try:

            pool = await get_db_pool()

            async with pool.acquire() as connection:

                await verify_test_database(
                    connection
                )

                assert await find_outbox_queue_head(
                    connection
                ) is None

            await asyncio.wait_for(
                scenario(pool),
                timeout=30,
            )

            async with pool.acquire() as connection:

                assert await find_outbox_queue_head(
                    connection
                ) is None

        finally:

            await close_db_connection()

    asyncio.run(runner())

# =========================================================
# Seed committed delivery records
# =========================================================

async def seed_committed_deliveries(pool):

    async with pool.acquire() as connection:

        async with connection.transaction():

            first = await seed_outbox(
                connection,
                status="needs_reconciliation",
                attempt_count=1,
            )

            second = await seed_outbox(
                connection,
                status="pending",
                attempt_count=0,
            )

    return first, second


# =========================================================
# Run two competing administrative decisions
# =========================================================

async def race_reconciliation_decisions(
    monkeypatch,
    pool,
    original,
    first_decision,
    second_decision,
):

    arguments = make_reconciliation_arguments(
        original
    )

    first_function = getattr(
        service,
        first_decision,
    )

    second_function = getattr(
        service,
        second_decision,
    )

    original_lock_function = (
        service.lock_reconciliation_queue_head
    )

    entered_count = 0

    both_entered = asyncio.Event()

    connection_pids = set()

    async def tracked_lock(connection):

        nonlocal entered_count

        backend_pid = await connection.fetchval(
            "SELECT pg_backend_pid()"
        )

        connection_pids.add(backend_pid)

        entered_count += 1

        if entered_count == 2:

            both_entered.set()

        return await original_lock_function(
            connection
        )

    monkeypatch.setattr(
        service,
        "lock_reconciliation_queue_head",
        tracked_lock,
    )

    tasks = []

    try:

        # Hold the original queue head locked while
        # both reconciliation requests begin.

        async with pool.acquire() as blocker:

            async with blocker.transaction():

                locked_id = await blocker.fetchval(
                    """
                    SELECT outbox_id
                    FROM integration_outbox
                    WHERE outbox_id = $1
                    FOR UPDATE
                    """,
                    original["outbox_id"],
                )

                assert locked_id == original["outbox_id"]

                first_arguments = dict(arguments)

                first_arguments["evidence_reference"] = (
                    "SYNTHETIC-OPERATOR-A"
                )

                second_arguments = dict(arguments)

                second_arguments["evidence_reference"] = (
                    "SYNTHETIC-OPERATOR-B"
                )

                tasks = [
                    asyncio.create_task(
                        first_function(
                            **first_arguments
                        )
                    ),
                    asyncio.create_task(
                        second_function(
                            **second_arguments
                        )
                    ),
                ]

                await asyncio.wait_for(
                    both_entered.wait(),
                    timeout=5,
                )

                # Verify that these are independent
                # PostgreSQL backend connections.

                assert len(connection_pids) == 2

                assert all(
                    not task.done()
                    for task in tasks
                )

            # The blocker transaction has committed.
            # Both competing operations can now proceed.

        results = await asyncio.wait_for(
            asyncio.gather(
                *tasks,
                return_exceptions=True,
            ),
            timeout=10,
        )

        successful = [
            result
            for result in results
            if isinstance(result, dict)
        ]

        rejected = [
            result
            for result in results
            if isinstance(result, Exception)
        ]

        assert len(successful) == 1, results

        assert len(rejected) == 1, results

        assert isinstance(
            rejected[0],
            service.ReconciliationSafetyError,
        ), results

        return successful[0]

    finally:

        for task in tasks:

            if not task.done():

                task.cancel()

        if tasks:

            await asyncio.gather(
                *tasks,
                return_exceptions=True,
            )

        monkeypatch.setattr(
            service,
            "lock_reconciliation_queue_head",
            original_lock_function,
        )


# =========================================================
# Simulate successful delivery through actual repository
# claim and ACK completion operations
# =========================================================

async def simulate_worker_ack(pool, outbox_id):

    async with pool.acquire() as connection:

        async with connection.transaction():

            claimed = await claim_prepared_outbox(
                connection,
                outbox_id=outbox_id,
                worker_id="synthetic-concurrency-worker",
            )

            assert claimed is not None

            assert claimed["status"] == "sending"

        # Claim transaction has committed.

        async with connection.transaction():

            completed = await complete_claimed_outbox(
                connection,
                outbox_id=claimed["outbox_id"],
                worker_id="synthetic-concurrency-worker",
                claim_token=claimed["claim_token"],
                expected_control_id=(
                    claimed["message_control_id"]
                ),
                ack_code="AA",
            )

            assert completed is not None

            assert completed["status"] == (
                "acknowledged"
            )

    return claimed

# =========================================================
# Concurrent reconciliation scenarios
# =========================================================

@pytest.mark.parametrize(
    "first_decision,second_decision",
    [
        (
            "confirm_delivery_applied",
            "confirm_delivery_applied",
        ),
        (
            "authorize_delivery_retry",
            "authorize_delivery_retry",
        ),
        (
            "confirm_delivery_applied",
            "authorize_delivery_retry",
        ),
    ],
    ids=[
        "concurrent-confirm-applied",
        "concurrent-authorize-retry",
        "concurrent-conflicting-decisions",
    ],
)
def test_concurrent_reconciliation_decisions(
    monkeypatch,
    first_decision,
    second_decision,
):

    async def scenario(pool):

        first, second = (
            await seed_committed_deliveries(pool)
        )

        # ---------------------------------------------
        # Verify the successor is initially blocked.
        # ---------------------------------------------

        async with pool.acquire() as connection:

            head = await find_outbox_queue_head(
                connection
            )

            assert head["outbox_id"] == (
                first["outbox_id"]
            )

            assert await find_next_eligible_outbox(
                connection
            ) is None

        # ---------------------------------------------
        # Execute competing administrative decisions.
        # ---------------------------------------------

        result = await race_reconciliation_decisions(
            monkeypatch,
            pool,
            first,
            first_decision,
            second_decision,
        )

        winning_status = result["status"]

        assert winning_status in {
            "resolved",
            "retry",
        }

        if first_decision == second_decision:

            expected_status = (
                "resolved"
                if first_decision
                == "confirm_delivery_applied"
                else "retry"
            )

            assert winning_status == expected_status

        # ---------------------------------------------
        # Verify committed visibility through another
        # acquired database connection.
        # ---------------------------------------------

        async with pool.acquire() as connection:

            updated = await get_outbox_record(
                connection,
                first["outbox_id"],
            )

            assert updated["status"] == (
                winning_status
            )

            assert updated["attempt_count"] == 1

            assert updated["payload"] == (
                first["payload"]
            )

            assert updated["message_control_id"] == (
                first["message_control_id"]
            )

            assert updated["ack_code"] is None

            assert updated["acknowledged_at"] is None

            assert updated["claim_token"] is None

            history = await find_reconciliation_history(
                connection,
                first["outbox_id"],
            )

            # Only one administrative decision
            # must have been committed.

            assert len(history) == 1

            assert history[0][
                "reconciliation_id"
            ] == result["reconciliation_id"]

            assert history[0][
                "resulting_status"
            ] == winning_status

            assert history[0][
                "evidence_reference"
            ] in {
                "SYNTHETIC-OPERATOR-A",
                "SYNTHETIC-OPERATOR-B",
            }

            # The successor has not been modified.

            second_after = await get_outbox_record(
                connection,
                second["outbox_id"],
            )

            assert second_after == second

            eligible = (
                await find_next_eligible_outbox(
                    connection
                )
            )

            assert eligible is not None

            if winning_status == "resolved":

                assert eligible["outbox_id"] == (
                    second["outbox_id"]
                )

            else:

                assert eligible["outbox_id"] == (
                    first["outbox_id"]
                )

        # ---------------------------------------------
        # Exercise committed queue progression.
        # ---------------------------------------------

        if winning_status == "retry":

            retried = await simulate_worker_ack(
                pool,
                first["outbox_id"],
            )

            assert retried["attempt_count"] == 2

            assert retried["payload"] == (
                first["payload"]
            )

            assert retried["message_control_id"] == (
                first["message_control_id"]
            )

        # Successor can now be delivered.

        claimed_successor = (
            await simulate_worker_ack(
                pool,
                second["outbox_id"],
            )
        )

        assert claimed_successor["attempt_count"] == 1

        # ---------------------------------------------
        # Verify final committed database state.
        # ---------------------------------------------

        async with pool.acquire() as connection:

            final_first = await get_outbox_record(
                connection,
                first["outbox_id"],
            )

            final_second = await get_outbox_record(
                connection,
                second["outbox_id"],
            )

            if winning_status == "resolved":

                assert final_first["status"] == (
                    "resolved"
                )

                assert final_first["ack_code"] is None

                assert final_first[
                    "acknowledged_at"
                ] is None

            else:

                assert final_first["status"] == (
                    "acknowledged"
                )

                assert final_first["ack_code"] == "AA"

            assert final_second["status"] == (
                "acknowledged"
            )

            assert final_second["ack_code"] == "AA"

            history = await find_reconciliation_history(
                connection,
                first["outbox_id"],
            )

            assert len(history) == 1

            assert await find_outbox_queue_head(
                connection
            ) is None

            assert await find_next_eligible_outbox(
                connection
            ) is None

    run_committed_test(
        monkeypatch,
        scenario,
    )