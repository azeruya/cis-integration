
from datetime import datetime
from uuid import uuid4

import pytest

from app.api.schemas.adt import AdmissionEvent

from app.integration.patient_matching import (
    match_and_update_observation_groups,
)

from tests.test_admission_service import (
    configure_identity,
    event_payload,
    db_test,
)

from tests.test_admission_lifecycle import (
    make_transfer,
    make_discharge,
)

from tests.test_adt_service import (
    process_event,
)


# ---------------------------------------------------------
# Helpers
# ---------------------------------------------------------

async def prepare_adt_lifecycle(
    connection,
    event_payload,
):
    """
    Create the patient, admission, transfer and discharge
    exclusively through the new ADT pipeline.
    """

    admission_event = AdmissionEvent.model_validate(
        event_payload
    )

    admitted = await process_event(
        connection,
        admission_event,
    )

    transfer_event = make_transfer(
        admission_event,
        effective_at="2026-12-04T10:00:00+07:00",
    )

    transferred = await process_event(
        connection,
        transfer_event,
    )

    discharge_event = make_discharge(
        admission_event,
        discharged_at="2026-12-04T13:00:00+07:00",
    )

    discharged = await process_event(
        connection,
        discharge_event,
    )

    locations = await connection.fetch(
        """
        SELECT *
        FROM admission_locations
        WHERE admission_id = $1
        ORDER BY start_at;
        """,
        admitted["admission_id"],
    )

    assert len(locations) == 2

    return {
        "event": admission_event,
        "patient_id": admitted["patient_id"],
        "admission_id": admitted["admission_id"],
        "original_location": dict(locations[0]),
        "transferred_location": dict(locations[1]),
    }


def build_oru_patient(
    lifecycle,
    location,
    mrn=None,
    visit_number=None,
):
    """
    Construct the patient dictionary normally produced
    by the existing HL7 ORU parser.
    """

    event = lifecycle["event"]

    identifier = mrn or event.data.patient.mrn

    visit = (
        visit_number
        if visit_number is not None
        else event.data.admission.visit_number
    )

    return {
        "patient_id": (
            f"{identifier}^^^CIS_TEST^PI"
        ),
        "patient_identifier": {
            "id": identifier,
            "assigning_authority": "CIS_TEST",
            "identifier_type_code": "PI",
        },
        "visit_number": visit,
        "patient_location_components": {
            "point_of_care": location["department_code"],
            "room": location["room_code"],
            "bed": location["bed_code"],
            "facility": location["facility_code"],
        },
    }


async def insert_and_match_observation(
    connection,
    patient,
    group_time,
    observation_time=None,
):
    """
    Insert synthetic parsed ORU records and run
    the real ORU matching implementation.
    """

    group_timestamp = datetime.fromisoformat(
        group_time
    )

    observation_timestamp = (
        datetime.fromisoformat(observation_time)
        if observation_time is not None
        else group_timestamp
    )

    message_id = await connection.fetchval(
        """
        INSERT INTO integration_messages (
            direction,
            source_system,
            message_type,
            message_control_id,
            raw_message
        )
        VALUES (
            'inbound',
            'MINDRAY_TEST',
            'ORU^R01',
            $1,
            'Synthetic ADT-ORU integration test'
        )
        RETURNING integration_message_id;
        """,
        f"TEST-ORU-{uuid4().hex}",
    )

    group_id = await connection.fetchval(
        """
        INSERT INTO observation_groups (
            integration_message_id,
            group_index,
            group_observed_at
        )
        VALUES ($1, 1, $2)
        RETURNING observation_group_id;
        """,
        message_id,
        group_timestamp,
    )

    observation_id = await connection.fetchval(
        """
        INSERT INTO observations (
            observation_group_id,
            obx_set_id,
            observation_code,
            observation_text,
            value_type,
            value_raw,
            value_numeric,
            units_text,
            result_status,
            observed_at
        )
        VALUES (
            $1,
            '1',
            'HR',
            'Heart rate',
            'NM',
            '85',
            85,
            'bpm',
            'F',
            $2
        )
        RETURNING observation_id;
        """,
        group_id,
        observation_timestamp,
    )

    await match_and_update_observation_groups(
        connection,
        [group_id],
        patient,
    )

    group = await connection.fetchrow(
        """
        SELECT *
        FROM observation_groups
        WHERE observation_group_id = $1;
        """,
        group_id,
    )

    observation = await connection.fetchrow(
        """
        SELECT *
        FROM observations
        WHERE observation_id = $1;
        """,
        observation_id,
    )

    return dict(group), dict(observation)


def assert_matched(
    group,
    observation,
    lifecycle,
    expected_location,
):

    assert group["match_status"] == "matched"

    assert group["resolved_patient_id"] == (
        lifecycle["patient_id"]
    )

    assert group["resolved_admission_id"] == (
        lifecycle["admission_id"]
    )

    assert group["resolved_admission_location_id"] == (
        expected_location["admission_location_id"]
    )

    assert observation["resolved_admission_location_id"] == (
        expected_location["admission_location_id"]
    )


def assert_temporal_conflict(group, observation):

    assert group["match_status"] == "conflict"

    assert group["resolved_patient_id"] is None
    assert group["resolved_admission_id"] is None
    assert group["resolved_admission_location_id"] is None

    assert observation["resolved_admission_location_id"] is None


# ---------------------------------------------------------
# Historical location matching
# ---------------------------------------------------------

def test_delayed_oru_matches_original_bed(
    event_payload,
):

    async def scenario(connection):

        lifecycle = await prepare_adt_lifecycle(
            connection,
            event_payload,
        )

        location = lifecycle["original_location"]

        patient = build_oru_patient(
            lifecycle,
            location,
        )

        group, observation = (
            await insert_and_match_observation(
                connection,
                patient,
                group_time="2026-12-04T09:00:00+07:00",
            )
        )

        assert_matched(
            group,
            observation,
            lifecycle,
            location,
        )

    db_test(scenario)


def test_delayed_oru_matches_transferred_bed(
    event_payload,
):

    async def scenario(connection):

        lifecycle = await prepare_adt_lifecycle(
            connection,
            event_payload,
        )

        location = lifecycle["transferred_location"]

        patient = build_oru_patient(
            lifecycle,
            location,
        )

        group, observation = (
            await insert_and_match_observation(
                connection,
                patient,
                group_time="2026-12-04T11:00:00+07:00",
            )
        )

        assert_matched(
            group,
            observation,
            lifecycle,
            location,
        )

    db_test(scenario)


# ---------------------------------------------------------
# Temporal boundaries
# ---------------------------------------------------------

def test_oru_at_admission_boundary(event_payload):

    async def scenario(connection):

        lifecycle = await prepare_adt_lifecycle(
            connection,
            event_payload,
        )

        location = lifecycle["original_location"]

        patient = build_oru_patient(
            lifecycle,
            location,
        )

        group, observation = (
            await insert_and_match_observation(
                connection,
                patient,
                group_time="2026-12-04T08:00:00+07:00",
            )
        )

        assert_matched(
            group,
            observation,
            lifecycle,
            location,
        )

    db_test(scenario)


def test_oru_at_transfer_boundary(event_payload):

    async def scenario(connection):

        lifecycle = await prepare_adt_lifecycle(
            connection,
            event_payload,
        )

        location = lifecycle["transferred_location"]

        patient = build_oru_patient(
            lifecycle,
            location,
        )

        group, observation = (
            await insert_and_match_observation(
                connection,
                patient,
                group_time="2026-12-04T10:00:00+07:00",
            )
        )

        assert_matched(
            group,
            observation,
            lifecycle,
            location,
        )

    db_test(scenario)


def test_oru_before_admission_rejected(event_payload):

    async def scenario(connection):

        lifecycle = await prepare_adt_lifecycle(
            connection,
            event_payload,
        )

        patient = build_oru_patient(
            lifecycle,
            lifecycle["original_location"],
        )

        group, observation = (
            await insert_and_match_observation(
                connection,
                patient,
                group_time="2026-12-04T07:30:00+07:00",
            )
        )

        assert_temporal_conflict(
            group,
            observation,
        )

    db_test(scenario)


def test_oru_at_discharge_boundary_rejected(
    event_payload,
):

    async def scenario(connection):

        lifecycle = await prepare_adt_lifecycle(
            connection,
            event_payload,
        )

        patient = build_oru_patient(
            lifecycle,
            lifecycle["transferred_location"],
        )

        group, observation = (
            await insert_and_match_observation(
                connection,
                patient,
                group_time="2026-12-04T13:00:00+07:00",
            )
        )

        assert_temporal_conflict(
            group,
            observation,
        )

    db_test(scenario)


def test_oru_after_discharge_rejected(event_payload):

    async def scenario(connection):

        lifecycle = await prepare_adt_lifecycle(
            connection,
            event_payload,
        )

        patient = build_oru_patient(
            lifecycle,
            lifecycle["transferred_location"],
        )

        group, observation = (
            await insert_and_match_observation(
                connection,
                patient,
                group_time="2026-12-04T14:00:00+07:00",
            )
        )

        assert_temporal_conflict(
            group,
            observation,
        )

    db_test(scenario)


# ---------------------------------------------------------
# Individual observation timestamp safety
# ---------------------------------------------------------

def test_valid_obr_but_invalid_obx_time(
    event_payload,
):

    async def scenario(connection):

        lifecycle = await prepare_adt_lifecycle(
            connection,
            event_payload,
        )

        patient = build_oru_patient(
            lifecycle,
            lifecycle["transferred_location"],
        )

        group, observation = (
            await insert_and_match_observation(
                connection,
                patient,
                group_time="2026-12-04T12:00:00+07:00",
                observation_time=(
                    "2026-12-04T14:00:00+07:00"
                ),
            )
        )

        assert_temporal_conflict(
            group,
            observation,
        )

    db_test(scenario)


# ---------------------------------------------------------
# Patient and encounter safety
# ---------------------------------------------------------

def test_unknown_mrn_cannot_use_occupied_bed(
    event_payload,
):

    async def scenario(connection):

        lifecycle = await prepare_adt_lifecycle(
            connection,
            event_payload,
        )

        patient = build_oru_patient(
            lifecycle,
            lifecycle["original_location"],
            mrn=f"UNKNOWN-{uuid4().hex}",
        )

        group, observation = (
            await insert_and_match_observation(
                connection,
                patient,
                group_time="2026-12-04T09:00:00+07:00",
            )
        )

        assert group["match_status"] != "matched"
        assert group["resolved_patient_id"] is None
        assert group["resolved_admission_id"] is None
        assert group["resolved_admission_location_id"] is None
        assert observation["resolved_admission_location_id"] is None

    db_test(scenario)


def test_wrong_visit_cannot_use_location_fallback(
    event_payload,
):

    async def scenario(connection):

        lifecycle = await prepare_adt_lifecycle(
            connection,
            event_payload,
        )

        patient = build_oru_patient(
            lifecycle,
            lifecycle["original_location"],
            visit_number=f"UNKNOWN-{uuid4().hex}",
        )

        group, observation = (
            await insert_and_match_observation(
                connection,
                patient,
                group_time="2026-12-04T09:00:00+07:00",
            )
        )

        assert group["match_status"] != "matched"

        assert group["resolved_admission_id"] is None
        assert group["resolved_admission_location_id"] is None
        assert observation["resolved_admission_location_id"] is None

    db_test(scenario)


def test_stale_bed_does_not_resolve_wrong_location(
    event_payload,
):

    async def scenario(connection):

        lifecycle = await prepare_adt_lifecycle(
            connection,
            event_payload,
        )

        # ORU contains the old bed after the transfer.
        patient = build_oru_patient(
            lifecycle,
            lifecycle["original_location"],
        )

        group, observation = (
            await insert_and_match_observation(
                connection,
                patient,
                group_time="2026-12-04T11:00:00+07:00",
            )
        )

        assert group["resolved_admission_location_id"] is None

        assert observation["resolved_admission_location_id"] is None

    db_test(scenario)
