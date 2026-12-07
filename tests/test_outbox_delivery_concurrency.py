
import asyncio
import os

from copy import deepcopy
from uuid import uuid4

import pytest

from app.database.connection import (
    connect_to_db,
    get_db_pool,
    close_db_connection,
)

from app.api.schemas.adt import (
    AdmissionEvent,
)

from app.repositories.outbox_repository import (
    find_outbox_by_id,
    find_outbox_queue_head,
    find_next_eligible_outbox,
    lock_next_eligible_outbox,
)

from app.outbound.outbox_service import (
    prepare_and_claim_next_outbox,
    claim_next_outbox_message,
)

from app.services.adt_service import (
    process_adt_event,
)

from tests.test_admission_service import (
    event_payload,
    configure_identity,
)

from tests.test_admission_lifecycle import (
    make_transfer,
    make_discharge,
)

TEST_DATABASE = "cis_db_delivery_regression"


# ---------------------------------------------------------
# Database safety
# ---------------------------------------------------------

async def verify_test_database(connection):

    actual_database = await connection.fetchval(
        "SELECT current_database();"
    )

    if actual_database != TEST_DATABASE:

        raise RuntimeError(
            "Unsafe database for delivery tests: "
            f"{actual_database}"
        )

    server_address = await connection.fetchval(
        "SELECT host(inet_server_addr());"
    )

    if server_address not in {
        None,
        "127.0.0.1",
        "::1",
    }:

        raise RuntimeError(
            "Delivery tests require local PostgreSQL"
        )


async def verify_empty_database(connection):

    await verify_test_database(connection)

    for table in (
        "integration_outbox",
        "adt_events",
        "admission_locations",
        "admissions",
        "patient_identifiers",
        "patients",
        "outbox_reconciliation_audit",
    ):

        count = await connection.fetchval(
            f"SELECT COUNT(*) FROM {table};"
        )

        if count != 0:

            raise RuntimeError(
                f"Test table {table} is not empty"
            )


async def cleanup_test_records(connection):

    await verify_test_database(connection)

    audit_count = await connection.fetchval(
        """
        SELECT COUNT(*)
        FROM outbox_reconciliation_audit;
        """
    )

    if audit_count != 0:

        raise RuntimeError(
            "Cleanup refused: reconciliation audit "
            "records exist"
        )

    # The database was verified to contain no
    # patient or ADT records before the test.
    #
    # Only records created by this test scenario
    # should be present here.

    async with connection.transaction():

        await connection.execute(
            "DELETE FROM integration_outbox;"
        )

        await connection.execute(
            "DELETE FROM adt_events;"
        )

        await connection.execute(
            "DELETE FROM admission_locations;"
        )

        await connection.execute(
            "DELETE FROM admissions;"
        )

        await connection.execute(
            "DELETE FROM patient_identifiers;"
        )

        await connection.execute(
            "DELETE FROM patients;"
        )

    await verify_empty_database(connection)


# ---------------------------------------------------------
# Real concurrency test runner
# ---------------------------------------------------------

def delivery_concurrency_test(scenario):

    if os.getenv("CIS_RUN_DB_TESTS") != "1":

        pytest.skip(
            "Database tests are disabled"
        )

    if os.getenv("DB_NAME") != TEST_DATABASE:

        pytest.fail(
            "Concurrency tests require "
            f"{TEST_DATABASE}"
        )

    async def runner():

        await connect_to_db()

        try:

            pool = await get_db_pool()

            async with pool.acquire() as connection:

                await verify_empty_database(
                    connection
                )

            try:

                await asyncio.wait_for(
                    scenario(pool),
                    timeout=30,
                )

            finally:

                async with pool.acquire() as connection:

                    await cleanup_test_records(
                        connection
                    )

        finally:

            await close_db_connection()

    asyncio.run(runner())


# ---------------------------------------------------------
# Synthetic event helpers
# ---------------------------------------------------------

def make_second_patient_payload(
    original_payload,
):

    payload = deepcopy(original_payload)

    suffix = uuid4().hex

    payload["event_id"] = (
        "TEST-EVT-" + suffix
    )

    payload["data"]["patient"]["mrn"] = (
        "TEST-MRN-" + suffix
    )

    payload["data"]["admission"][
        "visit_number"
    ] = "TEST-VISIT-" + suffix

    payload["data"]["location"][
        "bed_code"
    ] = "TEST-BED-" + suffix

    return payload


async def commit_event(pool, event):

    async with pool.acquire() as connection:

        async with connection.transaction(
            isolation="read_committed",
        ):

            result = await process_adt_event(
                connection,
                event,
            )

    return result


async def seed_admission(
    pool,
    payload,
):

    event = AdmissionEvent(**payload)

    result = await commit_event(
        pool,
        event,
    )

    return event, result


async def seed_two_events(
    pool,
    payload,
):

    admission, first = await seed_admission(
        pool,
        payload,
    )

    transfer = make_transfer(
        admission
    )

    second = await commit_event(
        pool,
        transfer,
    )

    return first, second


async def get_record(
    pool,
    outbox_id,
):

    async with pool.acquire() as connection:

        return await find_outbox_by_id(
            connection,
            outbox_id,
        )


# ---------------------------------------------------------
# Test 1: Two workers compete for one message
# ---------------------------------------------------------

def test_concurrent_workers_claim_only_once(
    event_payload,
):

    async def scenario(pool):

        event, result = await seed_admission(
            pool,
            event_payload,
        )

        start_signal = asyncio.Event()

        async def worker(worker_id):

            await start_signal.wait()

            return await claim_next_outbox_message(
                worker_id=worker_id,
            )

        tasks = [
            asyncio.create_task(
                worker("worker-A")
            ),
            asyncio.create_task(
                worker("worker-B")
            ),
        ]

        start_signal.set()

        results = await asyncio.gather(
            *tasks
        )

        successful_claims = [
            result
            for result in results
            if result is not None
        ]

        assert len(successful_claims) == 1

        claimed = successful_claims[0]

        assert claimed["status"] == "sending"

        assert claimed["attempt_count"] == 1

        assert claimed["claim_token"] is not None

        stored = await get_record(
            pool,
            claimed["outbox_id"],
        )

        assert stored["claimed_by"] == (
            claimed["claimed_by"]
        )

        assert stored["claim_token"] == (
            claimed["claim_token"]
        )

        assert stored["attempt_count"] == 1

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Test 2: A locked head cannot be bypassed
# ---------------------------------------------------------

def test_locked_head_blocks_other_worker(
    event_payload,
):

    async def scenario(pool):

        first, second = await seed_two_events(
            pool,
            event_payload,
        )

        async with pool.acquire() as connection_a:

            async with connection_a.transaction(
                isolation="read_committed",
            ):

                locked = await lock_next_eligible_outbox(
                    connection_a
                )

                assert locked["outbox_id"] == (
                    first["outbox_id"]
                )

                # Worker B uses another connection.
                # Worker A still holds the row lock.

                competing_claim = await asyncio.wait_for(
                    claim_next_outbox_message(
                        worker_id="worker-B",
                    ),
                    timeout=3,
                )

                assert competing_claim is None

                # Worker A's transaction can still
                # claim the correct queue head.

                claimed = (
                    await prepare_and_claim_next_outbox(
                        connection_a,
                        worker_id="worker-A",
                    )
                )

                assert claimed["outbox_id"] == (
                    first["outbox_id"]
                )

        later_record = await get_record(
            pool,
            second["outbox_id"],
        )

        assert later_record["status"] == (
            "pending"
        )

        assert later_record["attempt_count"] == 0

        assert later_record["payload"] is None

        assert later_record["claim_token"] is None

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Test 3: Public claim is committed and visible
# ---------------------------------------------------------

def test_public_claim_commit_visibility(
    event_payload,
):

    async def scenario(pool):

        first, second = await seed_two_events(
            pool,
            event_payload,
        )

        # Hold this connection so the public claim
        # service must acquire a different one.

        async with pool.acquire() as observer:

            claimed = await claim_next_outbox_message(
                worker_id="worker-A",
            )

            assert claimed["outbox_id"] == (
                first["outbox_id"]
            )

            visible = await find_outbox_by_id(
                observer,
                first["outbox_id"],
            )

            assert visible["status"] == (
                "sending"
            )

            assert visible["claim_token"] == (
                claimed["claim_token"]
            )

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
# Test 4: Row-lock rollback allows another claim
# ---------------------------------------------------------

def test_lock_rollback_allows_another_worker(
    event_payload,
):

    async def scenario(pool):

        event, result = await seed_admission(
            pool,
            event_payload,
        )

        async with pool.acquire() as connection_a:

            transaction = connection_a.transaction(
                isolation="read_committed",
            )

            await transaction.start()

            try:

                locked = await lock_next_eligible_outbox(
                    connection_a
                )

                assert locked["outbox_id"] == (
                    result["outbox_id"]
                )

                blocked = await claim_next_outbox_message(
                    worker_id="worker-B",
                )

                assert blocked is None

            finally:

                await transaction.rollback()

            claimed = await claim_next_outbox_message(
                worker_id="worker-B",
            )

            assert claimed is not None

            assert claimed["outbox_id"] == (
                result["outbox_id"]
            )

            assert claimed["claimed_by"] == (
                "worker-B"
            )

            assert claimed["attempt_count"] == 1

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Test 5: Uncommitted preparation and claim rollback
# ---------------------------------------------------------

def test_uncommitted_claim_rolls_back_completely(
    event_payload,
):

    async def scenario(pool):

        event, result = await seed_admission(
            pool,
            event_payload,
        )

        async with pool.acquire() as connection_a:

            transaction = connection_a.transaction(
                isolation="read_committed",
            )

            await transaction.start()

            try:

                first_claim = (
                    await prepare_and_claim_next_outbox(
                        connection_a,
                        worker_id="worker-A",
                    )
                )

                assert first_claim["status"] == (
                    "sending"
                )

                assert first_claim["payload"] is not None

                # Another connection must not see
                # uncommitted payload or claim data.

                visible = await get_record(
                    pool,
                    result["outbox_id"],
                )

                assert visible["status"] == (
                    "pending"
                )

                assert visible["payload"] is None

                assert visible["claim_token"] is None

                assert visible["attempt_count"] == 0

                blocked = await claim_next_outbox_message(
                    worker_id="worker-B",
                )

                assert blocked is None

            finally:

                await transaction.rollback()

            restored = await get_record(
                pool,
                result["outbox_id"],
            )

            assert restored["status"] == (
                "pending"
            )

            assert restored["payload"] is None

            assert restored["claim_token"] is None

            assert restored["attempt_count"] == 0

            second_claim = await claim_next_outbox_message(
                worker_id="worker-B",
            )

            assert second_claim is not None

            assert second_claim["claimed_by"] == (
                "worker-B"
            )

            assert second_claim["attempt_count"] == 1

            assert second_claim["payload_status"] == (
                "generated"
            )

            assert (
                second_claim["claim_token"]
                != first_claim["claim_token"]
            )

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Observe real PostgreSQL lock contention
# ---------------------------------------------------------

async def wait_for_advisory_lock_wait(
    connection,
    backend_pid,
):

    async def poll():

        while True:

            waiting = await connection.fetchval(
                """
                SELECT EXISTS (

                    SELECT 1

                    FROM pg_locks

                    WHERE pid = $1

                      AND locktype = 'advisory'

                      AND granted = FALSE

                );
                """,
                backend_pid,
            )

            if waiting:
                return

            await asyncio.sleep(0.02)

    await asyncio.wait_for(
        poll(),
        timeout=5,
    )


# ---------------------------------------------------------
# Test 6: Later enqueue cannot overtake first transaction
# ---------------------------------------------------------

def test_destination_enqueue_serialization(
    event_payload,
):

    async def scenario(pool):

        event_a = AdmissionEvent(
            **event_payload
        )

        event_b = AdmissionEvent(
            **make_second_patient_payload(
                event_payload
            )
        )

        async with pool.acquire() as connection_a:

            async with pool.acquire() as connection_b:

                async with pool.acquire() as observer:

                    backend_b = (
                        await connection_b.fetchval(
                            "SELECT pg_backend_pid();"
                        )
                    )

                    transaction_a = (
                        connection_a.transaction(
                            isolation="read_committed",
                        )
                    )

                    await transaction_a.start()

                    task_b = None

                    try:

                        result_a = await process_adt_event(
                            connection_a,
                            event_a,
                        )

                        outbox_a = await find_outbox_by_id(
                            connection_a,
                            result_a["outbox_id"],
                        )

                        async def enqueue_b():

                            async with connection_b.transaction(
                                isolation="read_committed",
                            ):

                                return await process_adt_event(
                                    connection_b,
                                    event_b,
                                )

                        task_b = asyncio.create_task(
                            enqueue_b()
                        )

                        # Verify that B is genuinely
                        # waiting for an advisory lock.

                        await wait_for_advisory_lock_wait(
                            observer,
                            backend_b,
                        )

                        assert not task_b.done()

                        visible_count = (
                            await observer.fetchval(
                                """
                                SELECT COUNT(*)
                                FROM integration_outbox;
                                """
                            )
                        )

                        # Neither outbox is committed.

                        assert visible_count == 0

                        await transaction_a.commit()

                    finally:

                        if connection_a.is_in_transaction():

                            if (
                                task_b is not None
                                and not task_b.done()
                            ):

                                task_b.cancel()

                                await asyncio.gather(
                                    task_b,
                                    return_exceptions=True,
                                )

                            await transaction_a.rollback()

                    try:

                        result_b = await asyncio.wait_for(
                            task_b,
                            timeout=5,
                        )

                    finally:

                        if not task_b.done():

                            task_b.cancel()

                            await asyncio.gather(
                                task_b,
                                return_exceptions=True,
                            )

                    outbox_b = await find_outbox_by_id(
                        observer,
                        result_b["outbox_id"],
                    )

                    assert (
                        outbox_a["delivery_sequence"]
                        < outbox_b["delivery_sequence"]
                    )

                    assert (
                        outbox_a["patient_id"]
                        != outbox_b["patient_id"]
                    )

                    head = await find_outbox_queue_head(
                        observer
                    )

                    assert head["outbox_id"] == (
                        outbox_a["outbox_id"]
                    )

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Test 7: Enqueue rollback releases destination lock
# ---------------------------------------------------------

def test_enqueue_rollback_releases_waiting_transaction(
    event_payload,
):

    async def scenario(pool):

        event_a = AdmissionEvent(
            **event_payload
        )

        event_b = AdmissionEvent(
            **make_second_patient_payload(
                event_payload
            )
        )

        async with pool.acquire() as connection_a:

            async with pool.acquire() as connection_b:

                async with pool.acquire() as observer:

                    backend_b = (
                        await connection_b.fetchval(
                            "SELECT pg_backend_pid();"
                        )
                    )

                    transaction_a = (
                        connection_a.transaction(
                            isolation="read_committed",
                        )
                    )

                    await transaction_a.start()

                    task_b = None

                    try:

                        result_a = await process_adt_event(
                            connection_a,
                            event_a,
                        )

                        async def enqueue_b():

                            async with connection_b.transaction(
                                isolation="read_committed",
                            ):

                                return await process_adt_event(
                                    connection_b,
                                    event_b,
                                )

                        task_b = asyncio.create_task(
                            enqueue_b()
                        )

                        await wait_for_advisory_lock_wait(
                            observer,
                            backend_b,
                        )

                        assert not task_b.done()

                        await transaction_a.rollback()

                        result_b = await asyncio.wait_for(
                            task_b,
                            timeout=5,
                        )

                        missing = await find_outbox_by_id(
                            observer,
                            result_a["outbox_id"],
                        )

                        assert missing is None

                        committed = await find_outbox_by_id(
                            observer,
                            result_b["outbox_id"],
                        )

                        assert committed is not None

                        assert committed["status"] == (
                            "pending"
                        )

                        head = await find_outbox_queue_head(
                            observer
                        )

                        assert head["outbox_id"] == (
                            result_b["outbox_id"]
                        )

                    finally:

                        if (
                            task_b is not None
                            and not task_b.done()
                        ):

                            task_b.cancel()

                            await asyncio.gather(
                                task_b,
                                return_exceptions=True,
                            )

                        if connection_a.is_in_transaction():

                            await transaction_a.rollback()

    delivery_concurrency_test(scenario)


# ---------------------------------------------------------
# Test 8: Cross-patient bed reuse preserves delivery order
# ---------------------------------------------------------

def test_bed_reuse_preserves_destination_order(
    event_payload,
):

    async def scenario(pool):

        admission_a, first = await seed_admission(
            pool,
            event_payload,
        )

        discharge_a = make_discharge(
            admission_a,
            discharged_at=(
                "2026-12-04T15:00:00+07:00"
            ),
        )

        discharged = await commit_event(
            pool,
            discharge_a,
        )

        # Create another patient using the same
        # department, room and bed after discharge.

        payload_b = make_second_patient_payload(
            event_payload
        )

        payload_b["occurred_at"] = (
            "2026-12-04T16:00:00+07:00"
        )

        payload_b["data"]["admission"][
            "admitted_at"
        ] = "2026-12-04T16:00:00+07:00"

        payload_b["data"]["location"] = deepcopy(
            event_payload["data"]["location"]
        )

        admission_b = AdmissionEvent(
            **payload_b
        )

        admitted_b = await commit_event(
            pool,
            admission_b,
        )

        # Test-only simulation that Patient A's
        # admission has already been acknowledged.

        async with pool.acquire() as connection:

            async with connection.transaction():

                await connection.execute(
                    """
                    UPDATE integration_outbox

                    SET status = 'acknowledged',

                        ack_code = 'AA',

                        acknowledged_at =
                            statement_timestamp()

                    WHERE outbox_id = $1;
                    """,
                    first["outbox_id"],
                )

        claimed = await claim_next_outbox_message(
            worker_id="worker-A",
        )

        # Patient A's discharge must come before
        # Patient B's admission.

        assert claimed["outbox_id"] == (
            discharged["outbox_id"]
        )

        assert claimed["message_type"] == (
            "ADT^A03"
        )

        blocked = await claim_next_outbox_message(
            worker_id="worker-B",
        )

        assert blocked is None

        later = await get_record(
            pool,
            admitted_b["outbox_id"],
        )

        assert later["message_type"] == (
            "ADT^A01"
        )

        assert later["status"] == (
            "pending"
        )

        assert later["attempt_count"] == 0

        assert later["payload"] is None

        assert (
            claimed["delivery_sequence"]
            < later["delivery_sequence"]
        )

        assert (
            claimed["patient_id"]
            != later["patient_id"]
        )

    delivery_concurrency_test(scenario)
