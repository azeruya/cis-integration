
import asyncio
import os

from copy import deepcopy
from uuid import uuid4

import pytest
from pydantic import TypeAdapter

from app.api.schemas.adt import ADTEvent
from app.database.connection import (
    connect_to_db,
    close_db_connection,
    get_db_pool,
)
from app.repositories.adt_event_repository import (
    normalize_event_payload,
    calculate_payload_hash,
    register_adt_event,
    mark_adt_event_processing,
    mark_adt_event_processed,
)


adapter = TypeAdapter(ADTEvent)


# ---------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------

@pytest.fixture
def admission_payload():
    test_id = uuid4().hex

    return {
        "event_id": f"TEST-EVT-{test_id}",
        "event_type": "ADMISSION",
        "occurred_at": "2026-12-04T08:00:00+07:00",
        "source_system": "CIS_TEST",
        "facility_code": "TEST_HOSPITAL",
        "data": {
            "patient": {
                "mrn": f"TEST-MRN-{test_id}",
                "name": "Test Patient",
                "dob": "1980-05-20",
                "sex": "M",
            },
            "admission": {
                "visit_number": f"TEST-VISIT-{test_id}",
                "admitted_at": "2026-12-04T08:00:00+07:00",
            },
            "location": {
                "department_code": "ICU",
                "room_code": "ICU01",
                "bed_code": "BED03",
            },
        },
    }


def db_test(test_function):
    """
    Execute a database test inside a transaction
    that is always rolled back.
    """

    if os.getenv("CIS_RUN_DB_TESTS") != "1":
        pytest.skip(
            "Set CIS_RUN_DB_TESTS=1 to run database tests"
        )

    async def run():
        await connect_to_db()

        try:
            pool = await get_db_pool()

            async with pool.acquire() as connection:
                transaction = connection.transaction()
                await transaction.start()

                try:
                    await test_function(connection)

                finally:
                    await transaction.rollback()

        finally:
            await close_db_connection()

    asyncio.run(run())


# ---------------------------------------------------------
# Pure normalization and hashing tests
# ---------------------------------------------------------

def test_identical_payload_hash(admission_payload):

    event1 = adapter.validate_python(admission_payload)
    event2 = adapter.validate_python(
        deepcopy(admission_payload)
    )

    hash1 = calculate_payload_hash(
        normalize_event_payload(event1)
    )

    hash2 = calculate_payload_hash(
        normalize_event_payload(event2)
    )

    assert hash1 == hash2


def test_different_key_order(admission_payload):

    reordered = dict(
        reversed(list(admission_payload.items()))
    )

    event1 = adapter.validate_python(admission_payload)
    event2 = adapter.validate_python(reordered)

    assert (
        normalize_event_payload(event1)
        == normalize_event_payload(event2)
    )


def test_changed_payload_hash(admission_payload):

    modified = deepcopy(admission_payload)

    modified["data"]["location"]["bed_code"] = "BED05"

    event1 = adapter.validate_python(admission_payload)
    event2 = adapter.validate_python(modified)

    hash1 = calculate_payload_hash(
        normalize_event_payload(event1)
    )

    hash2 = calculate_payload_hash(
        normalize_event_payload(event2)
    )

    assert hash1 != hash2


# ---------------------------------------------------------
# Database repository tests
# ---------------------------------------------------------

def test_register_new_event(admission_payload):

    async def scenario(connection):

        event = adapter.validate_python(admission_payload)

        result = await register_adt_event(
            connection,
            event,
        )

        assert result["status"] == "new"
        assert result["adt_event_id"] is not None

        record = await connection.fetchrow(
            """
            SELECT *
            FROM adt_events
            WHERE adt_event_id = $1;
            """,
            result["adt_event_id"],
        )

        assert record is not None
        assert record["event_id"] == event.event_id
        assert record["event_type"] == "ADMISSION"
        assert record["processing_status"] == "received"

    db_test(scenario)


def test_register_duplicate_event(admission_payload):

    async def scenario(connection):

        event = adapter.validate_python(admission_payload)

        first = await register_adt_event(
            connection,
            event,
        )

        second = await register_adt_event(
            connection,
            event,
        )

        assert first["status"] == "new"
        assert second["status"] == "duplicate"

        assert (
            first["adt_event_id"]
            == second["adt_event_id"]
        )

        count = await connection.fetchval(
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

        assert count == 1

    db_test(scenario)


def test_event_payload_conflict(admission_payload):

    async def scenario(connection):

        event1 = adapter.validate_python(admission_payload)

        modified = deepcopy(admission_payload)

        modified["data"]["location"]["bed_code"] = (
            "BED05"
        )

        event2 = adapter.validate_python(modified)

        first = await register_adt_event(
            connection,
            event1,
        )

        second = await register_adt_event(
            connection,
            event2,
        )

        assert first["status"] == "new"
        assert second["status"] == "conflict"

        assert (
            second["reason"]
            == "event_id_reused_with_different_payload"
        )

        stored_bed = await connection.fetchval(
            """
            SELECT payload #>> '{data,location,bed_code}'
            FROM adt_events
            WHERE adt_event_id = $1;
            """,
            first["adt_event_id"],
        )

        assert stored_bed == "BED03"

    db_test(scenario)


def test_same_event_id_different_facility(
    admission_payload,
):

    async def scenario(connection):

        event1 = adapter.validate_python(admission_payload)

        modified = deepcopy(admission_payload)
        modified["facility_code"] = "OTHER_HOSPITAL"

        event2 = adapter.validate_python(modified)

        first = await register_adt_event(
            connection,
            event1,
        )

        second = await register_adt_event(
            connection,
            event2,
        )

        assert first["status"] == "new"
        assert second["status"] == "new"

        assert (
            first["adt_event_id"]
            != second["adt_event_id"]
        )

    db_test(scenario)


def test_mark_event_processing(admission_payload):

    async def scenario(connection):

        event = adapter.validate_python(admission_payload)

        result = await register_adt_event(
            connection,
            event,
        )

        await mark_adt_event_processing(
            connection,
            result["adt_event_id"],
        )

        status = await connection.fetchval(
            """
            SELECT processing_status
            FROM adt_events
            WHERE adt_event_id = $1;
            """,
            result["adt_event_id"],
        )

        assert status == "processing"

    db_test(scenario)


def test_mark_event_processed(admission_payload):

    async def scenario(connection):

        event = adapter.validate_python(admission_payload)

        result = await register_adt_event(
            connection,
            event,
        )

        patient_id = await connection.fetchval(
            """
            INSERT INTO patients (display_name)
            VALUES ($1)
            RETURNING patient_id;
            """,
            event.data.patient.name,
        )

        admission_id = await connection.fetchval(
            """
            INSERT INTO admissions (
                patient_id,
                external_visit_id,
                status,
                admitted_at,
                source_system,
                facility_code
            )
            VALUES (
                $1, $2, 'active', $3, $4, $5
            )
            RETURNING admission_id;
            """,
            patient_id,
            event.data.admission.visit_number,
            event.data.admission.admitted_at,
            event.source_system,
            event.facility_code,
        )

        await mark_adt_event_processing(
            connection,
            result["adt_event_id"],
        )

        await mark_adt_event_processed(
            connection,
            result["adt_event_id"],
            patient_id,
            admission_id,
        )

        record = await connection.fetchrow(
            """
            SELECT
                processing_status,
                patient_id,
                admission_id,
                processed_at
            FROM adt_events
            WHERE adt_event_id = $1;
            """,
            result["adt_event_id"],
        )

        assert record["processing_status"] == "processed"
        assert record["patient_id"] == patient_id
        assert record["admission_id"] == admission_id
        assert record["processed_at"] is not None

        duplicate = await register_adt_event(
            connection,
            event,
        )

        assert duplicate["status"] == "duplicate"
        assert duplicate["processing_status"] == "processed"
        assert duplicate["patient_id"] == patient_id
        assert duplicate["admission_id"] == admission_id

    db_test(scenario)
