
import asyncio
import os

from copy import deepcopy
from uuid import uuid4

import pytest

from app.api.schemas.adt import AdmissionEvent

from app.database.connection import (
    connect_to_db,
    close_db_connection,
    get_db_pool,
)

from app.services.adt_service import (
    process_adt_event,
    handle_adt_event,
    ADTEventConflictError,
)

from app.services.admission_service import (
    AdmissionConflictError,
    LocationConflictError,
)

from tests.test_admission_service import (
    configure_identity,
    event_payload,
)


# ---------------------------------------------------------
# Dedicated database safety
# ---------------------------------------------------------

TEST_DATABASE = "cis_db_concurrency"


def concurrency_db_test(test_function):

    if os.getenv("CIS_RUN_DB_TESTS") != "1":
        pytest.skip(
            "Set CIS_RUN_DB_TESTS=1 to run database tests"
        )

    if os.getenv("DB_NAME") != TEST_DATABASE:
        pytest.fail(
            "Concurrency tests require the dedicated "
            f"{TEST_DATABASE} database"
        )

    async def run():

        await connect_to_db()

        try:

            pool = await get_db_pool()

            # Verify the actual connected database,
            # not just the environment variable.
            async with pool.acquire() as connection:

                database_name = await connection.fetchval(
                    "SELECT current_database();"
                )

                if database_name != TEST_DATABASE:
                    pytest.fail(
                        "Connected to an unsafe test database"
                    )

            await test_function(pool)

        finally:

            await close_db_connection()

    asyncio.run(run())


# ---------------------------------------------------------
# Concurrent transaction helpers
# ---------------------------------------------------------

async def run_concurrent_events(
    pool,
    event1,
    event2,
):
    """
    Execute two events using separate PostgreSQL
    connections and independent transactions.
    """

    async with pool.acquire() as connection1:
        async with pool.acquire() as connection2:

            pid1 = await connection1.fetchval(
                "SELECT pg_backend_pid();"
            )

            pid2 = await connection2.fetchval(
                "SELECT pg_backend_pid();"
            )

            assert pid1 != pid2

            start = asyncio.Event()

            async def execute(connection, event):

                await start.wait()

                async with connection.transaction(
                    isolation="read_committed",
                ):

                    return await process_adt_event(
                        connection,
                        event,
                    )

            task1 = asyncio.create_task(
                execute(connection1, event1)
            )

            task2 = asyncio.create_task(
                execute(connection2, event2)
            )

            start.set()

            return await asyncio.wait_for(
                asyncio.gather(
                    task1,
                    task2,
                    return_exceptions=True,
                ),
                timeout=30,
            )


def assert_one_success_one_failure(
    results,
    expected_exception,
):

    successes = [
        result
        for result in results
        if isinstance(result, dict)
    ]

    failures = [
        result
        for result in results
        if isinstance(result, BaseException)
    ]

    assert len(successes) == 1, results
    assert len(failures) == 1, results

    assert successes[0]["status"] == "accepted"

    assert isinstance(
        failures[0],
        expected_exception,
    ), results

    return successes[0]


async def count_event_records(
    connection,
    event,
):

    return await connection.fetchval(
        """
        SELECT COUNT(*)
        FROM adt_events
        WHERE source_system = $1
          AND facility_code = $2
          AND event_id = $3;
        """,
        event.source_system,
        event.facility_code,
        event.event_id,
    )


async def count_outbox_records(
    connection,
    adt_event_id,
):

    return await connection.fetchval(
        """
        SELECT COUNT(*)
        FROM integration_outbox
        WHERE adt_event_id = $1;
        """,
        adt_event_id,
    )


# ---------------------------------------------------------
# Test 1: Concurrent identical events
# ---------------------------------------------------------

def test_concurrent_identical_events(event_payload):

    async def scenario(pool):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        results = await run_concurrent_events(
            pool,
            event,
            event,
        )

        assert all(
            isinstance(result, dict)
            for result in results
        ), results

        statuses = sorted(
            result["status"]
            for result in results
        )

        assert statuses == [
            "accepted",
            "duplicate",
        ]

        first, second = results

        assert first["adt_event_id"] == (
            second["adt_event_id"]
        )

        assert first["patient_id"] == (
            second["patient_id"]
        )

        assert first["admission_id"] == (
            second["admission_id"]
        )

        async with pool.acquire() as connection:

            assert await count_event_records(
                connection,
                event,
            ) == 1

            assert await count_outbox_records(
                connection,
                first["adt_event_id"],
            ) == 1

            locations = await connection.fetchval(
                """
                SELECT COUNT(*)
                FROM admission_locations
                WHERE admission_id = $1;
                """,
                first["admission_id"],
            )

            assert locations == 1

    concurrency_db_test(scenario)


# ---------------------------------------------------------
# Test 2: Concurrent conflicting event payloads
# ---------------------------------------------------------

def test_concurrent_event_payload_conflict(
    event_payload,
):

    async def scenario(pool):

        first = AdmissionEvent.model_validate(
            event_payload
        )

        modified = deepcopy(event_payload)

        modified["data"]["location"]["bed_code"] = (
            f"TEST-BED-{uuid4().hex}"
        )

        second = AdmissionEvent.model_validate(
            modified
        )

        results = await run_concurrent_events(
            pool,
            first,
            second,
        )

        accepted = assert_one_success_one_failure(
            results,
            ADTEventConflictError,
        )

        async with pool.acquire() as connection:

            assert await count_event_records(
                connection,
                first,
            ) == 1

            assert await count_outbox_records(
                connection,
                accepted["adt_event_id"],
            ) == 1

            stored_bed = await connection.fetchval(
                """
                SELECT
                    payload #>> '{data,location,bed_code}'
                FROM adt_events
                WHERE adt_event_id = $1;
                """,
                accepted["adt_event_id"],
            )

            winning_event = (
                first
                if isinstance(results[0], dict)
                else second
            )

            assert stored_bed == (
                winning_event.data.location.bed_code
            )

    concurrency_db_test(scenario)


# ---------------------------------------------------------
# Test 3: Same patient and visit, different event IDs
# ---------------------------------------------------------

def test_concurrent_same_patient_and_visit(
    event_payload,
):

    async def scenario(pool):

        first = AdmissionEvent.model_validate(
            event_payload
        )

        modified = deepcopy(event_payload)

        modified["event_id"] = (
            f"TEST-EVT-{uuid4().hex}"
        )

        second = AdmissionEvent.model_validate(
            modified
        )

        results = await run_concurrent_events(
            pool,
            first,
            second,
        )

        accepted = assert_one_success_one_failure(
            results,
            AdmissionConflictError,
        )

        async with pool.acquire() as connection:

            identifiers = await connection.fetchval(
                """
                SELECT COUNT(*)
                FROM patient_identifiers
                WHERE identifier_value = $1
                  AND assigning_authority = 'CIS_TEST'
                  AND identifier_type = 'PI';
                """,
                first.data.patient.mrn,
            )

            assert identifiers == 1

            admissions = await connection.fetchval(
                """
                SELECT COUNT(*)
                FROM admissions
                WHERE source_system = $1
                  AND facility_code = $2
                  AND external_visit_id = $3;
                """,
                first.source_system,
                first.facility_code,
                first.data.admission.visit_number,
            )

            assert admissions == 1

            first_count = await count_event_records(
                connection,
                first,
            )

            second_count = await count_event_records(
                connection,
                second,
            )

            assert first_count + second_count == 1

            assert await count_outbox_records(
                connection,
                accepted["adt_event_id"],
            ) == 1

    concurrency_db_test(scenario)


# ---------------------------------------------------------
# Test 4: Two patients competing for the same bed
# ---------------------------------------------------------

def test_concurrent_bed_assignment(event_payload):

    async def scenario(pool):

        first = AdmissionEvent.model_validate(
            event_payload
        )

        modified = deepcopy(event_payload)

        modified["event_id"] = (
            f"TEST-EVT-{uuid4().hex}"
        )

        modified["data"]["patient"]["mrn"] = (
            f"TEST-MRN-{uuid4().hex}"
        )

        modified["data"]["admission"]["visit_number"] = (
            f"TEST-VISIT-{uuid4().hex}"
        )

        second = AdmissionEvent.model_validate(
            modified
        )

        results = await run_concurrent_events(
            pool,
            first,
            second,
        )

        accepted = assert_one_success_one_failure(
            results,
            LocationConflictError,
        )

        rejected_event = (
            second
            if isinstance(results[0], dict)
            else first
        )

        async with pool.acquire() as connection:

            occupants = await connection.fetchval(
                """
                SELECT COUNT(*)
                FROM admission_locations
                WHERE facility_code = $1
                  AND department_code = $2
                  AND bed_code = $3
                  AND end_at IS NULL;
                """,
                first.facility_code,
                first.data.location.department_code,
                first.data.location.bed_code,
            )

            assert occupants == 1

            # The rejected patient's creation must
            # have been rolled back.
            rejected_identifiers = (
                await connection.fetchval(
                    """
                    SELECT COUNT(*)
                    FROM patient_identifiers
                    WHERE identifier_value = $1
                      AND assigning_authority = 'CIS_TEST'
                      AND identifier_type = 'PI';
                    """,
                    rejected_event.data.patient.mrn,
                )
            )

            assert rejected_identifiers == 0

            rejected_admissions = (
                await connection.fetchval(
                    """
                    SELECT COUNT(*)
                    FROM admissions
                    WHERE source_system = $1
                      AND facility_code = $2
                      AND external_visit_id = $3;
                    """,
                    rejected_event.source_system,
                    rejected_event.facility_code,
                    rejected_event.data.admission.visit_number,
                )
            )

            assert rejected_admissions == 0

            assert await count_event_records(
                connection,
                rejected_event,
            ) == 0

            assert await count_outbox_records(
                connection,
                accepted["adt_event_id"],
            ) == 1

    concurrency_db_test(scenario)


# ---------------------------------------------------------
# Test 5: Public service transaction commit
# ---------------------------------------------------------

def test_public_service_commits_transaction(
    event_payload,
):

    async def scenario(pool):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        # Hold an independent reader connection while
        # the public service uses another connection.
        async with pool.acquire() as reader:

            assert await count_event_records(
                reader,
                event,
            ) == 0

            result = await asyncio.wait_for(
                handle_adt_event(event),
                timeout=30,
            )

            assert result["status"] == "accepted"
            assert result["persisted"] is True

            # Records must be visible from this
            # independent database connection.
            record = await reader.fetchrow(
                """
                SELECT
                    processing_status,
                    patient_id,
                    admission_id
                FROM adt_events
                WHERE adt_event_id = $1;
                """,
                result["adt_event_id"],
            )

            assert record is not None

            assert record["processing_status"] == (
                "processed"
            )

            assert record["patient_id"] == (
                result["patient_id"]
            )

            assert record["admission_id"] == (
                result["admission_id"]
            )

            assert await count_outbox_records(
                reader,
                result["adt_event_id"],
            ) == 1

            location = await reader.fetchrow(
                """
                SELECT *
                FROM admission_locations
                WHERE admission_id = $1
                  AND end_at IS NULL;
                """,
                result["admission_id"],
            )

            assert location is not None

            assert location["bed_code"] == (
                event.data.location.bed_code
            )

    concurrency_db_test(scenario)


# ---------------------------------------------------------
# Test 6: Public service rollback
# ---------------------------------------------------------

def test_public_service_rolls_back_on_failure(
    event_payload,
    monkeypatch,
):

    async def scenario(pool):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        async def failing_outbox(*args, **kwargs):

            raise RuntimeError(
                "Simulated outbox failure"
            )

        monkeypatch.setattr(
            "app.services.adt_service.enqueue_adt_message",
            failing_outbox,
        )

        tables = [
            "adt_events",
            "patients",
            "patient_identifiers",
            "admissions",
            "admission_locations",
            "integration_outbox",
        ]

        async with pool.acquire() as reader:

            before = {}

            for table in tables:

                before[table] = await reader.fetchval(
                    f"SELECT COUNT(*) FROM {table};"
                )

            with pytest.raises(
                RuntimeError,
                match="Simulated outbox failure",
            ):

                await asyncio.wait_for(
                    handle_adt_event(event),
                    timeout=30,
                )

            for table in tables:

                after = await reader.fetchval(
                    f"SELECT COUNT(*) FROM {table};"
                )

                assert before[table] == after

            assert await count_event_records(
                reader,
                event,
            ) == 0

    concurrency_db_test(scenario)
