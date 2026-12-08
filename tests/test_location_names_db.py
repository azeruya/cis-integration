import json

from app.outbound.adt_builder import (
    build_adt_message,
)

from app.outbound.adt_validator import (
    validate_adt_message,
)

import pytest

from pydantic import TypeAdapter

from app.api.schemas.adt import ADTEvent

from app.repositories.location_repository import (
    find_current_location,
)

from tests.test_admission_service import (
    db_test,
    event_payload,
    configure_identity,
)

from tests.test_admission_lifecycle import (
    make_transfer,
    make_discharge,
)

from tests.test_adt_service import (
    process_event,
)


LOCATION_NAMES = {
    "department_name": "Intensive Care Unit",
    "room_name": "Synthetic Room A",
    "bed_name": "Synthetic Bed A",
}


TRANSFER_NAMES = {
    "department_name": "Intensive Care Unit",
    "room_name": "Synthetic Room B",
    "bed_name": "Synthetic Bed B",
}


def build_admission_event(
    payload,
    names=None,
):

    if names is not None:

        payload["data"]["location"].update(
            names
        )

    return TypeAdapter(
        ADTEvent
    ).validate_python(payload)


def assert_location_names(
    record,
    expected,
):

    for field, value in expected.items():

        assert record[field] == value


# =========================================================
# A. Initial admission
# =========================================================

def test_admission_persists_location_names(
    event_payload,
):

    async def scenario(connection):

        event = build_admission_event(
            event_payload,
            LOCATION_NAMES,
        )

        result = await process_event(
            connection,
            event,
        )

        location = await find_current_location(
            connection,
            result["admission_id"],
        )

        assert location is not None

        assert_location_names(
            location,
            LOCATION_NAMES,
        )

        assert location["department_code"] == (
            event.data.location.department_code
        )

        assert location["room_code"] == (
            event.data.location.room_code
        )

        assert location["bed_code"] == (
            event.data.location.bed_code
        )

    db_test(scenario)


def test_legacy_admission_stores_null_names(
    event_payload,
):

    async def scenario(connection):

        event = build_admission_event(
            event_payload
        )

        result = await process_event(
            connection,
            event,
        )

        location = await find_current_location(
            connection,
            result["admission_id"],
        )

        assert location is not None

        assert_location_names(
            location,
            {
                "department_name": None,
                "room_name": None,
                "bed_name": None,
            },
        )

    db_test(scenario)


def test_admission_persists_partial_names(
    event_payload,
):

    async def scenario(connection):

        event = build_admission_event(
            event_payload,
            {
                "bed_name": "Synthetic Bed",
            },
        )

        result = await process_event(
            connection,
            event,
        )

        location = await find_current_location(
            connection,
            result["admission_id"],
        )

        assert_location_names(
            location,
            {
                "department_name": None,
                "room_name": None,
                "bed_name": "Synthetic Bed",
            },
        )

    db_test(scenario)


# =========================================================
# B. Historical location preservation
# =========================================================

def test_transfer_preserves_previous_location_names(
    event_payload,
):

    async def scenario(connection):

        admission = build_admission_event(
            event_payload,
            LOCATION_NAMES,
        )

        result = await process_event(
            connection,
            admission,
        )

        transfer = make_transfer(
            admission
        )

        transfer_payload = transfer.model_dump(
            mode="json",
            exclude_unset=True,
        )

        transfer_payload["data"]["location"].update(
            TRANSFER_NAMES
        )

        transfer = TypeAdapter(
            ADTEvent
        ).validate_python(transfer_payload)

        await process_event(
            connection,
            transfer,
        )

        locations = await connection.fetch(
            """
            SELECT *
            FROM admission_locations
            WHERE admission_id = $1
            ORDER BY start_at
            """,
            result["admission_id"],
        )

        assert len(locations) == 2

        previous_location = locations[0]

        current_location = locations[1]

        assert previous_location["end_at"] == (
            transfer.data.effective_at
        )

        assert current_location["start_at"] == (
            transfer.data.effective_at
        )

        assert current_location["end_at"] is None

        assert_location_names(
            previous_location,
            LOCATION_NAMES,
        )

        assert_location_names(
            current_location,
            TRANSFER_NAMES,
        )

    db_test(scenario)


def test_transfer_without_names_does_not_inherit_names(
    event_payload,
):

    async def scenario(connection):

        admission = build_admission_event(
            event_payload,
            LOCATION_NAMES,
        )

        result = await process_event(
            connection,
            admission,
        )

        transfer = make_transfer(
            admission
        )

        payload = transfer.model_dump(
            mode="json",
            exclude_unset=True,
        )

        for field in LOCATION_NAMES:

            payload["data"]["location"].pop(
                field,
                None,
            )

        transfer = TypeAdapter(
            ADTEvent
        ).validate_python(payload)

        await process_event(
            connection,
            transfer,
        )

        location = await find_current_location(
            connection,
            result["admission_id"],
        )

        assert_location_names(
            location,
            {
                "department_name": None,
                "room_name": None,
                "bed_name": None,
            },
        )

    db_test(scenario)


def test_discharge_preserves_location_names(
    event_payload,
):

    async def scenario(connection):

        admission = build_admission_event(
            event_payload,
            LOCATION_NAMES,
        )

        result = await process_event(
            connection,
            admission,
        )

        discharge = make_discharge(
            admission
        )

        await process_event(
            connection,
            discharge,
        )

        location = await connection.fetchrow(
            """
            SELECT *
            FROM admission_locations
            WHERE admission_id = $1
            """,
            result["admission_id"],
        )

        assert location is not None

        assert location["end_at"] == (
            discharge.data.admission.discharged_at
        )

        assert_location_names(
            location,
            LOCATION_NAMES,
        )

        assert await find_current_location(
            connection,
            result["admission_id"],
        ) is None

    db_test(scenario)


# =========================================================
# C. Event idempotency
# =========================================================

def test_named_admission_duplicate_does_not_create_location(
    event_payload,
):

    async def scenario(connection):

        event = build_admission_event(
            event_payload,
            LOCATION_NAMES,
        )

        first = await process_event(
            connection,
            event,
        )

        duplicate = await process_event(
            connection,
            event,
        )

        assert duplicate["status"] == "duplicate"

        count = await connection.fetchval(
            """
            SELECT COUNT(*)
            FROM admission_locations
            WHERE admission_id = $1
            """,
            first["admission_id"],
        )

        assert count == 1

        location = await find_current_location(
            connection,
            first["admission_id"],
        )

        assert_location_names(
            location,
            LOCATION_NAMES,
        )

    db_test(scenario)
# =========================================================
# D. Outbound event snapshots
# =========================================================

async def get_event_snapshot(
    connection,
    outbox_id,
):

    snapshot = await connection.fetchval(
        """
        SELECT event_snapshot
        FROM integration_outbox
        WHERE outbox_id = $1
        """,
        outbox_id,
    )

    assert snapshot is not None

    if isinstance(snapshot, str):

        snapshot = json.loads(snapshot)

    return snapshot


def test_admission_outbox_preserves_location_names(
    event_payload,
):

    async def scenario(connection):

        event = build_admission_event(
            event_payload,
            LOCATION_NAMES,
        )

        result = await process_event(
            connection,
            event,
        )

        snapshot = await get_event_snapshot(
            connection,
            result["outbox_id"],
        )

        assert snapshot["snapshot_version"] == 1

        assert_location_names(
            snapshot["location"],
            LOCATION_NAMES,
        )

        assert snapshot["previous_location"] is None

    db_test(scenario)


def test_transfer_snapshot_preserves_both_locations(
    event_payload,
):

    async def scenario(connection):

        admission = build_admission_event(
            event_payload,
            LOCATION_NAMES,
        )

        admission_result = await process_event(
            connection,
            admission,
        )

        original_snapshot = await get_event_snapshot(
            connection,
            admission_result["outbox_id"],
        )

        transfer = make_transfer(admission)

        payload = transfer.model_dump(
            mode="json",
            exclude_unset=True,
        )

        payload["data"]["location"].update(
            TRANSFER_NAMES
        )

        transfer = TypeAdapter(
            ADTEvent
        ).validate_python(payload)

        transfer_result = await process_event(
            connection,
            transfer,
        )

        snapshot = await get_event_snapshot(
            connection,
            transfer_result["outbox_id"],
        )

        assert_location_names(
            snapshot["previous_location"],
            LOCATION_NAMES,
        )

        assert_location_names(
            snapshot["location"],
            TRANSFER_NAMES,
        )

        assert snapshot["previous_location"][
            "end_at"
        ] is not None

        assert snapshot["location"]["end_at"] is None

        # The original admission snapshot must not
        # be rewritten after a subsequent transfer.

        original_after_transfer = (
            await get_event_snapshot(
                connection,
                admission_result["outbox_id"],
            )
        )

        assert original_after_transfer == (
            original_snapshot
        )

        assert original_after_transfer[
            "location"
        ]["end_at"] is None

    db_test(scenario)


def test_discharge_snapshot_preserves_location_names(
    event_payload,
):

    async def scenario(connection):

        admission = build_admission_event(
            event_payload,
            LOCATION_NAMES,
        )

        await process_event(
            connection,
            admission,
        )

        discharge = make_discharge(admission)

        result = await process_event(
            connection,
            discharge,
        )

        snapshot = await get_event_snapshot(
            connection,
            result["outbox_id"],
        )

        assert_location_names(
            snapshot["location"],
            LOCATION_NAMES,
        )

        assert snapshot["location"]["end_at"] is not None

        assert snapshot["admission"]["status"] == (
            "discharged"
        )

    db_test(scenario)


def test_legacy_event_snapshot_has_null_names(
    event_payload,
):

    async def scenario(connection):

        event = build_admission_event(
            event_payload
        )

        result = await process_event(
            connection,
            event,
        )

        snapshot = await get_event_snapshot(
            connection,
            result["outbox_id"],
        )

        for field in LOCATION_NAMES:

            assert snapshot["location"][field] is None

    db_test(scenario)

def test_location_names_do_not_change_hl7_payload(
    event_payload,
):

    async def scenario(connection):

        event = build_admission_event(
            event_payload,
            LOCATION_NAMES,
        )

        result = await process_event(
            connection,
            event,
        )

        snapshot = await get_event_snapshot(
            connection,
            result["outbox_id"],
        )

        # Construct the equivalent legacy snapshot
        # without any of the optional name fields.

        legacy_snapshot = json.loads(
            json.dumps(snapshot)
        )

        for field in LOCATION_NAMES:

            legacy_snapshot["location"].pop(
                field,
                None,
            )

        control_id = "LOCATION-COMPATIBILITY-001"

        # Use the same timestamp to ensure that
        # generated messages can be compared exactly.

        timestamp = event.occurred_at

        named_payload = build_adt_message(
            snapshot=snapshot,
            message_control_id=control_id,
            message_timestamp=timestamp,
        )

        legacy_payload = build_adt_message(
            snapshot=legacy_snapshot,
            message_control_id=control_id,
            message_timestamp=timestamp,
        )

        assert named_payload == legacy_payload

        validation = validate_adt_message(
            payload=named_payload,
            snapshot=snapshot,
            expected_control_id=control_id,
        )

        assert validation["valid"] is True

        pv1 = next(
            segment
            for segment in named_payload.split("\r")
            if segment.startswith("PV1|")
        )

        location_field = pv1.split("|")[3]

        for value in LOCATION_NAMES.values():

            assert value not in location_field

    db_test(scenario)