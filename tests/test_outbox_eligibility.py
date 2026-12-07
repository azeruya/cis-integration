
import os

from uuid import uuid4
from copy import deepcopy

import pytest

from app.api.schemas.adt import (
    AdmissionEvent,
)

from app.repositories.outbox_repository import (
    find_outbox_by_id,
    find_outbox_queue_head,
    find_next_eligible_outbox,
)

from tests.test_admission_service import (
    db_test,
    event_payload,
    configure_identity,
)

from tests.test_admission_lifecycle import (
    make_transfer,
)

from tests.test_adt_service import (
    process_event,
)


# ---------------------------------------------------------
# Database safety
# ---------------------------------------------------------

def delivery_db_test(scenario):

    test_database = "cis_db_delivery_regression"

    if os.getenv("CIS_RUN_DB_TESTS") != "1":

        pytest.skip(
            "Database tests are disabled"
        )

    if os.getenv("DB_NAME") != test_database:

        pytest.fail(
            f"Delivery tests require {test_database}"
        )

    async def guarded_scenario(connection):

        actual_database = await connection.fetchval(
            "SELECT current_database();"
        )

        assert actual_database == test_database

        server_address = await connection.fetchval(
            "SELECT host(inet_server_addr());"
        )

        assert server_address in {
            None,
            "127.0.0.1",
            "::1",
        }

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

            assert count == 0, (
                f"Test table {table} must be empty"
            )

        await scenario(connection)

    db_test(guarded_scenario)


# ---------------------------------------------------------
# Synthetic ADT helpers
# ---------------------------------------------------------

async def create_admission(
    connection,
    payload,
):

    event = AdmissionEvent(**payload)

    result = await process_event(
        connection,
        event,
    )

    record = await find_outbox_by_id(
        connection,
        result["outbox_id"],
    )

    return event, record


async def create_two_events(
    connection,
    event_payload,
):

    admission, first = (
        await create_admission(
            connection,
            event_payload,
        )
    )

    transfer = make_transfer(
        admission
    )

    result = await process_event(
        connection,
        transfer,
    )

    second = await find_outbox_by_id(
        connection,
        result["outbox_id"],
    )

    return first, second


async def set_status(
    connection,
    outbox_id,
    status,
):

    # Test-only state setup.
    # Production transitions will be
    # implemented in Phase 8.5.

    await connection.execute(
        """
        UPDATE integration_outbox

        SET status = $2

        WHERE outbox_id = $1;
        """,
        outbox_id,
        status,
    )


# ---------------------------------------------------------
# Empty queue
# ---------------------------------------------------------

def test_empty_queue():

    async def scenario(connection):

        head = await find_outbox_queue_head(
            connection
        )

        candidate = (
            await find_next_eligible_outbox(
                connection
            )
        )

        assert head is None
        assert candidate is None

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Pending queue head
# ---------------------------------------------------------

def test_pending_message_is_eligible(
    event_payload,
):

    async def scenario(connection):

        event, record = await create_admission(
            connection,
            event_payload,
        )

        candidate = (
            await find_next_eligible_outbox(
                connection
            )
        )

        assert candidate is not None

        assert candidate["outbox_id"] == (
            record["outbox_id"]
        )

        assert candidate["status"] == (
            "pending"
        )

    delivery_db_test(scenario)


def test_select_earliest_unresolved_message(
    event_payload,
):

    async def scenario(connection):

        first, second = await create_two_events(
            connection,
            event_payload,
        )

        candidate = (
            await find_next_eligible_outbox(
                connection
            )
        )

        assert candidate["outbox_id"] == (
            first["outbox_id"]
        )

        assert (
            candidate["delivery_sequence"]
            < second["delivery_sequence"]
        )

    delivery_db_test(scenario)


def test_acknowledged_message_is_skipped(
    event_payload,
):

    async def scenario(connection):

        first, second = await create_two_events(
            connection,
            event_payload,
        )

        await set_status(
            connection,
            first["outbox_id"],
            "acknowledged",
        )

        candidate = (
            await find_next_eligible_outbox(
                connection
            )
        )

        assert candidate["outbox_id"] == (
            second["outbox_id"]
        )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Blocking statuses
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "status",
    [
        "sending",
        "sent",
        "failed",
        "needs_reconciliation",
    ],
)
def test_unresolved_status_blocks_queue(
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

        head = await find_outbox_queue_head(
            connection
        )

        candidate = (
            await find_next_eligible_outbox(
                connection
            )
        )

        assert head["outbox_id"] == (
            first["outbox_id"]
        )

        assert head["status"] == status

        assert candidate is None

        unchanged = await find_outbox_by_id(
            connection,
            second["outbox_id"],
        )

        assert unchanged["status"] == (
            "pending"
        )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Scheduled delivery time
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "status",
    ["pending", "retry"],
)
def test_future_delivery_time_blocks_queue(
    event_payload,
    status,
):

    async def scenario(connection):

        first, second = await create_two_events(
            connection,
            event_payload,
        )

        await connection.execute(
            """
            UPDATE integration_outbox

            SET status = $2,

                next_attempt_at =
                    statement_timestamp()
                    + INTERVAL '1 hour'

            WHERE outbox_id = $1;
            """,
            first["outbox_id"],
            status,
        )

        candidate = (
            await find_next_eligible_outbox(
                connection
            )
        )

        assert candidate is None

    delivery_db_test(scenario)


def test_due_retry_is_eligible(
    event_payload,
):

    async def scenario(connection):

        first, second = await create_two_events(
            connection,
            event_payload,
        )

        await connection.execute(
            """
            UPDATE integration_outbox

            SET status = 'retry',

                next_attempt_at =
                    statement_timestamp()
                    - INTERVAL '1 minute'

            WHERE outbox_id = $1;
            """,
            first["outbox_id"],
        )

        candidate = (
            await find_next_eligible_outbox(
                connection
            )
        )

        assert candidate["outbox_id"] == (
            first["outbox_id"]
        )

        assert candidate["status"] == (
            "retry"
        )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Claim metadata protection
# ---------------------------------------------------------

def test_existing_claim_blocks_selection(
    event_payload,
):

    async def scenario(connection):

        first, second = await create_two_events(
            connection,
            event_payload,
        )

        await connection.execute(
            """
            UPDATE integration_outbox

            SET claimed_by = 'test-worker',

                claimed_at =
                    statement_timestamp(),

                claim_token = $2

            WHERE outbox_id = $1;
            """,
            first["outbox_id"],
            uuid4(),
        )

        candidate = (
            await find_next_eligible_outbox(
                connection
            )
        )

        assert candidate is None

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Cross-patient ordering
# ---------------------------------------------------------

def test_cross_patient_fifo(
    event_payload,
):

    async def scenario(connection):

        event_a, first = await create_admission(
            connection,
            event_payload,
        )

        second_payload = deepcopy(
            event_payload
        )

        suffix = uuid4().hex

        second_payload["event_id"] = (
            "TEST-EVT-" + suffix
        )

        second_payload["data"]["patient"]["mrn"] = (
            "TEST-MRN-" + suffix
        )

        second_payload["data"]["admission"][
            "visit_number"
        ] = "TEST-VISIT-" + suffix

        second_payload["data"]["location"][
            "bed_code"
        ] = "TEST-BED-" + suffix

        event_b, second = await create_admission(
            connection,
            second_payload,
        )

        assert first["patient_id"] != (
            second["patient_id"]
        )

        candidate = (
            await find_next_eligible_outbox(
                connection
            )
        )

        assert candidate["outbox_id"] == (
            first["outbox_id"]
        )

        # Even a different patient's message
        # cannot bypass an unresolved head.

        await set_status(
            connection,
            first["outbox_id"],
            "needs_reconciliation",
        )

        assert (
            await find_next_eligible_outbox(
                connection
            )
        ) is None

        await set_status(
            connection,
            first["outbox_id"],
            "acknowledged",
        )

        candidate = (
            await find_next_eligible_outbox(
                connection
            )
        )

        assert candidate["outbox_id"] == (
            second["outbox_id"]
        )

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Destination isolation
# ---------------------------------------------------------

def test_destination_isolation(
    event_payload,
):

    async def scenario(connection):

        await create_admission(
            connection,
            event_payload,
        )

        head = await find_outbox_queue_head(
            connection,
            destination_system="OTHER_SYSTEM",
        )

        candidate = (
            await find_next_eligible_outbox(
                connection,
                destination_system="OTHER_SYSTEM",
            )
        )

        assert head is None
        assert candidate is None

    delivery_db_test(scenario)


# ---------------------------------------------------------
# Selection is read-only
# ---------------------------------------------------------

def test_selection_does_not_claim_message(
    event_payload,
):

    async def scenario(connection):

        event, record = await create_admission(
            connection,
            event_payload,
        )

        first = (
            await find_next_eligible_outbox(
                connection
            )
        )

        second = (
            await find_next_eligible_outbox(
                connection
            )
        )

        assert first["outbox_id"] == (
            second["outbox_id"]
        )

        unchanged = await find_outbox_by_id(
            connection,
            record["outbox_id"],
        )

        assert unchanged["status"] == (
            "pending"
        )

        assert unchanged["attempt_count"] == 0

        assert unchanged["claimed_by"] is None

        assert unchanged["claim_token"] is None

        assert unchanged["payload"] is None

    delivery_db_test(scenario)
