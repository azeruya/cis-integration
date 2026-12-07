import asyncio
import copy
import os

from contextlib import asynccontextmanager
from uuid import uuid4

import asyncpg
import pytest

from pydantic import TypeAdapter

from app.api.schemas.adt import ADTEvent

from app.database.connection import (
    connect_to_db,
    get_db_pool,
    close_db_connection,
)

from app.services.adt_service import (
    process_adt_event,
)

from app.outbound.outbox_service import (
    materialize_outbox_payload,
)

from app.outbound import (
    reconciliation_service as service,
)

from app.repositories.reconciliation_repository import (
    calculate_payload_fingerprint,
    find_reconciliation_history,
    ReconciliationStateError,
)

from app.repositories.outbox_repository import (
    find_outbox_queue_head,
    find_next_eligible_outbox,
)


TEST_DATABASE = "cis_db_reconciliation_test"


# =========================================================
# Test database connection adapter
# =========================================================

class ReconciliationTestPool:

    def __init__(self, connection):

        self.connection = connection

    @asynccontextmanager
    async def acquire(self):

        yield self.connection


# =========================================================
# Rollback-based database test runner
# =========================================================

def run_db_test(monkeypatch, scenario):

    if os.environ.get("CIS_RUN_DB_TESTS") != "1":

        pytest.skip(
            "Set CIS_RUN_DB_TESTS=1 "
            "to enable database tests"
        )

    if os.environ.get("DB_NAME") != TEST_DATABASE:

        pytest.fail(
            f"Database tests require "
            f"DB_NAME={TEST_DATABASE}"
        )

    async def runner():

        await connect_to_db()

        try:

            pool = await get_db_pool()

            async with pool.acquire() as connection:

                database = await connection.fetchval(
                    "SELECT current_database()"
                )

                assert database == TEST_DATABASE

                server_address = (
                    await connection.fetchval(
                        """
                        SELECT host(inet_server_addr())
                        """
                    )
                )

                assert server_address in {
                    None,
                    "127.0.0.1",
                    "::1",
                }

                # Reject populated databases.

                for table in (
                    "patients",
                    "patient_identifiers",
                    "admissions",
                    "admission_locations",
                    "adt_events",
                    "integration_outbox",
                    "outbox_reconciliation_audit",
                ):

                    count = await connection.fetchval(
                        f"SELECT COUNT(*) FROM {table}"
                    )

                    assert count == 0, (
                        f"Test table {table} "
                        f"must be empty"
                    )

                transaction = connection.transaction(
                    isolation="read_committed"
                )

                await transaction.start()

                try:

                    async def test_get_db_pool():

                        return ReconciliationTestPool(
                            connection
                        )

                    monkeypatch.setattr(
                        service,
                        "get_db_pool",
                        test_get_db_pool,
                    )

                    monkeypatch.setattr(
                        service,
                        "RECONCILIATION_DATABASE",
                        TEST_DATABASE,
                    )

                    monkeypatch.setattr(
                        service,
                        "get_local_operator_identity",
                        lambda: "os:synthetic-test-admin",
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

                    await scenario(connection)

                finally:

                    await transaction.rollback()

        finally:

            await close_db_connection()

    asyncio.run(runner())


# =========================================================
# Test data helpers
# =========================================================

def make_admission_payload():

    suffix = uuid4().hex[:12]

    return {
        "event_id": f"RECON-ADT-{suffix}",
        "event_type": "ADMISSION",
        "occurred_at": (
            "2026-12-04T08:00:00+07:00"
        ),
        "source_system": "SIMRS",
        "facility_code": "HOSPITAL01",
        "data": {
            "patient": {
                "mrn": f"RECON-MRN-{suffix}",
                "name": "Synthetic Reconciliation Patient",
                "dob": "2000-01-15",
                "sex": "M",
            },
            "admission": {
                "visit_number": (
                    f"RECON-VISIT-{suffix}"
                ),
                "admitted_at": (
                    "2026-12-04T08:00:00+07:00"
                ),
            },
            "location": {
                "department_code": "ICU",
                "room_code": "ICU01",
                "bed_code": f"BED-{suffix}",
            },
        },
    }


async def get_outbox_record(connection, outbox_id):

    record = await connection.fetchrow(
        """
        SELECT *
        FROM integration_outbox
        WHERE outbox_id = $1
        """,
        outbox_id,
    )

    assert record is not None

    return dict(record)


async def seed_outbox(
    connection,
    *,
    status="needs_reconciliation",
    attempt_count=1,
):

    payload = make_admission_payload()

    event = TypeAdapter(
        ADTEvent
    ).validate_python(payload)

    result = await process_adt_event(
        connection,
        event,
    )

    outbox_id = result["outbox_id"]

    await materialize_outbox_payload(
        connection,
        outbox_id,
        sending_application="CIS",
        processing_id="T",
    )

    # Test fixture only:
    # simulate the state left by the delivery worker.

    await connection.execute(
        """
        UPDATE integration_outbox
        SET
            status = $2,
            attempt_count = $3,
            last_attempt_at = NOW(),
            last_error = 'Acknowledgement timeout'
        WHERE outbox_id = $1
        """,
        outbox_id,
        status,
        attempt_count,
    )

    return await get_outbox_record(
        connection,
        outbox_id,
    )


def make_reconciliation_arguments(record):

    return {
        "delivery_sequence": (
            record["delivery_sequence"]
        ),
        "expected_status": record["status"],
        "expected_attempt_count": (
            record["attempt_count"]
        ),
        "expected_control_id": (
            record["message_control_id"]
        ),
        "expected_payload_fingerprint": (
            calculate_payload_fingerprint(
                record["payload"]
            )
        ),
        "reason": (
            "Synthetic reconciliation test only"
        ),
        "evidence_reference": (
            "SYNTHETIC-TEST-EVIDENCE"
        ),
        "evidence_verified": True,
    }


async def assert_no_audit(connection, outbox_id):

    history = await find_reconciliation_history(
        connection,
        outbox_id,
    )

    assert history == []

# =========================================================
# A. Confirm applied
# =========================================================

def test_confirm_applied_creates_resolved_status(
    monkeypatch,
):

    async def scenario(connection):

        original = await seed_outbox(connection)

        result = await service.confirm_delivery_applied(
            **make_reconciliation_arguments(original)
        )

        assert result["status"] == "resolved"

        assert result["decision"] == "confirm_applied"

        updated = await get_outbox_record(
            connection,
            original["outbox_id"],
        )

        assert updated["status"] == "resolved"

        assert updated["ack_code"] is None

        assert updated["sent_at"] is None

        assert updated["acknowledged_at"] is None

        assert updated["attempt_count"] == 1

    run_db_test(monkeypatch, scenario)


def test_confirm_applied_preserves_delivery_identity(
    monkeypatch,
):

    async def scenario(connection):

        original = await seed_outbox(connection)

        await service.confirm_delivery_applied(
            **make_reconciliation_arguments(original)
        )

        updated = await get_outbox_record(
            connection,
            original["outbox_id"],
        )

        for field in (
            "payload",
            "event_snapshot",
            "message_control_id",
            "patient_id",
            "admission_id",
            "adt_event_id",
            "delivery_sequence",
            "attempt_count",
            "last_error",
        ):

            assert updated[field] == original[field]

    run_db_test(monkeypatch, scenario)


def test_confirm_applied_creates_audit_record(
    monkeypatch,
):

    async def scenario(connection):

        original = await seed_outbox(connection)

        result = await service.confirm_delivery_applied(
            **make_reconciliation_arguments(original)
        )

        history = await find_reconciliation_history(
            connection,
            original["outbox_id"],
        )

        assert len(history) == 1

        audit = history[0]

        assert audit["reconciliation_id"] == (
            result["reconciliation_id"]
        )

        assert audit["decision"] == "confirm_applied"

        assert audit["previous_status"] == (
            "needs_reconciliation"
        )

        assert audit["resulting_status"] == "resolved"

        assert audit["operator_identity"] == (
            "os:synthetic-test-admin"
        )

        assert audit["attempt_count"] == 1

        assert audit["message_control_id"] == (
            original["message_control_id"]
        )

        assert audit["payload_fingerprint"] == (
            calculate_payload_fingerprint(
                original["payload"]
            )
        )

        assert audit["previous_last_error"] == (
            original["last_error"]
        )

    run_db_test(monkeypatch, scenario)


# =========================================================
# B. Authorize controlled retry
# =========================================================

def test_authorize_retry_changes_status(
    monkeypatch,
):

    async def scenario(connection):

        original = await seed_outbox(connection)

        result = await service.authorize_delivery_retry(
            **make_reconciliation_arguments(original)
        )

        assert result["status"] == "retry"

        assert result["decision"] == "authorize_retry"

        updated = await get_outbox_record(
            connection,
            original["outbox_id"],
        )

        assert updated["status"] == "retry"

        assert updated["attempt_count"] == 1

        assert updated["payload"] == original["payload"]

        assert updated["message_control_id"] == (
            original["message_control_id"]
        )

        database_now = await connection.fetchval(
            "SELECT clock_timestamp()"
        )

        assert updated["next_attempt_at"] <= database_now

    run_db_test(monkeypatch, scenario)


def test_authorize_retry_creates_audit_record(
    monkeypatch,
):

    async def scenario(connection):

        original = await seed_outbox(connection)

        await service.authorize_delivery_retry(
            **make_reconciliation_arguments(original)
        )

        history = await find_reconciliation_history(
            connection,
            original["outbox_id"],
        )

        assert len(history) == 1

        assert history[0]["decision"] == (
            "authorize_retry"
        )

        assert history[0]["resulting_status"] == (
            "retry"
        )

        assert history[0]["attempt_count"] == 1

    run_db_test(monkeypatch, scenario)


def test_failed_delivery_can_be_confirmed_applied(
    monkeypatch,
):

    async def scenario(connection):

        original = await seed_outbox(
            connection,
            status="failed",
            attempt_count=5,
        )

        result = await service.confirm_delivery_applied(
            **make_reconciliation_arguments(original)
        )

        assert result["status"] == "resolved"

        assert result["attempt_count"] == 5

    run_db_test(monkeypatch, scenario)

# =========================================================
# C. Stale decision protection
# =========================================================

@pytest.mark.parametrize(
    "field,value",
    [
        ("expected_status", "failed"),
        ("expected_attempt_count", 2),
        ("expected_control_id", "wrong-control-id"),
        ("expected_payload_fingerprint", "0" * 64),
    ],
)
def test_stale_decision_rejected(
    monkeypatch,
    field,
    value,
):

    async def scenario(connection):

        original = await seed_outbox(connection)

        arguments = (
            make_reconciliation_arguments(original)
        )

        arguments[field] = value

        with pytest.raises(
            service.ReconciliationSafetyError
        ):

            await service.confirm_delivery_applied(
                **arguments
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

    run_db_test(monkeypatch, scenario)


def test_non_head_delivery_rejected(
    monkeypatch,
):

    async def scenario(connection):

        first = await seed_outbox(connection)

        second = await seed_outbox(connection)

        assert first["delivery_sequence"] < (
            second["delivery_sequence"]
        )

        with pytest.raises(
            service.ReconciliationSafetyError,
            match="current queue head",
        ):

            await service.confirm_delivery_applied(
                **make_reconciliation_arguments(second)
            )

        await assert_no_audit(
            connection,
            second["outbox_id"],
        )

    run_db_test(monkeypatch, scenario)


def test_retry_limit_exhausted(
    monkeypatch,
):

    async def scenario(connection):

        original = await seed_outbox(
            connection,
            attempt_count=5,
        )

        with pytest.raises(
            ReconciliationStateError,
            match="retry limit exhausted",
        ):

            await service.authorize_delivery_retry(
                **make_reconciliation_arguments(original)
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

    run_db_test(monkeypatch, scenario)


@pytest.mark.parametrize(
    "ack_code",
    ["AE", "AR"],
)
def test_gateway_receipt_evidence_blocks_retry(
    monkeypatch,
    ack_code,
):

    async def scenario(connection):

        original = await seed_outbox(connection)

        await connection.execute(
            """
            UPDATE integration_outbox
            SET
                ack_code = $2,
                sent_at = NOW()
            WHERE outbox_id = $1
            """,
            original["outbox_id"],
            ack_code,
        )

        original = await get_outbox_record(
            connection,
            original["outbox_id"],
        )

        with pytest.raises(
            ReconciliationStateError,
            match="gateway receipt evidence",
        ):

            await service.authorize_delivery_retry(
                **make_reconciliation_arguments(original)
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

    run_db_test(monkeypatch, scenario)


def test_duplicate_reconciliation_rejected(
    monkeypatch,
):

    async def scenario(connection):

        original = await seed_outbox(connection)

        arguments = (
            make_reconciliation_arguments(original)
        )

        await service.confirm_delivery_applied(
            **arguments
        )

        with pytest.raises(
            service.ReconciliationServiceError
        ):

            await service.confirm_delivery_applied(
                **arguments
            )

        history = await find_reconciliation_history(
            connection,
            original["outbox_id"],
        )

        assert len(history) == 1

    run_db_test(monkeypatch, scenario)

# =========================================================
# D. Immutable audit history
# =========================================================

@pytest.mark.parametrize(
    "statement",
    [
        """
        UPDATE outbox_reconciliation_audit
        SET reason = 'Modified reason'
        """,
        """
        DELETE FROM outbox_reconciliation_audit
        """,
        """
        TRUNCATE outbox_reconciliation_audit
        """,
    ],
)
def test_audit_history_is_immutable(
    monkeypatch,
    statement,
):

    async def scenario(connection):

        original = await seed_outbox(connection)

        await service.confirm_delivery_applied(
            **make_reconciliation_arguments(original)
        )

        # Use a savepoint because PostgreSQL aborts
        # the current transaction scope on SQL error.

        with pytest.raises(
            asyncpg.PostgresError,
            match="audit records are immutable",
        ):

            async with connection.transaction():

                await connection.execute(statement)

        history = await find_reconciliation_history(
            connection,
            original["outbox_id"],
        )

        assert len(history) == 1

        assert history[0]["reason"] == (
            "Synthetic reconciliation test only"
        )

    run_db_test(monkeypatch, scenario)

# =========================================================
# E. FIFO ordering after reconciliation
# =========================================================

def test_resolved_head_releases_next_delivery(
    monkeypatch,
):

    async def scenario(connection):

        first = await seed_outbox(connection)

        second = await seed_outbox(
            connection,
            status="pending",
            attempt_count=0,
        )

        head = await find_outbox_queue_head(
            connection
        )

        assert head["outbox_id"] == first["outbox_id"]

        eligible = await find_next_eligible_outbox(
            connection
        )

        assert eligible is None

        await service.confirm_delivery_applied(
            **make_reconciliation_arguments(first)
        )

        head = await find_outbox_queue_head(
            connection
        )

        assert head["outbox_id"] == second["outbox_id"]

        eligible = await find_next_eligible_outbox(
            connection
        )

        assert eligible is not None

        assert eligible["outbox_id"] == (
            second["outbox_id"]
        )

    run_db_test(monkeypatch, scenario)


def test_authorized_retry_remains_queue_head(
    monkeypatch,
):

    async def scenario(connection):

        first = await seed_outbox(connection)

        await seed_outbox(
            connection,
            status="pending",
            attempt_count=0,
        )

        await service.authorize_delivery_retry(
            **make_reconciliation_arguments(first)
        )

        head = await find_outbox_queue_head(
            connection
        )

        assert head["outbox_id"] == first["outbox_id"]

        assert head["status"] == "retry"

        eligible = await find_next_eligible_outbox(
            connection
        )

        assert eligible is not None

        assert eligible["outbox_id"] == (
            first["outbox_id"]
        )

    run_db_test(monkeypatch, scenario)


def test_resolved_only_queue_has_no_head(
    monkeypatch,
):

    async def scenario(connection):

        original = await seed_outbox(connection)

        await service.confirm_delivery_applied(
            **make_reconciliation_arguments(original)
        )

        assert await find_outbox_queue_head(
            connection
        ) is None

        assert await find_next_eligible_outbox(
            connection
        ) is None

    run_db_test(monkeypatch, scenario)

