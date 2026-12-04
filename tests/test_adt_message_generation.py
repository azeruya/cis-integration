
import json

from copy import deepcopy
from datetime import datetime

import pytest

from hl7apy.consts import VALIDATION_LEVEL
from hl7apy.parser import parse_message

from app.outbound.adt_builder import (
    ADTBuildError,
    build_adt_message,
    build_message_from_outbox,
)

from tests.test_adt_mapper import (
    admission_snapshot,
)


MESSAGE_TIMESTAMP = datetime.fromisoformat(
    "2026-12-04T08:05:00+07:00"
)

CONTROL_ID = "CIS-TEST-001"


# ---------------------------------------------------------
# Helpers
# ---------------------------------------------------------

def make_transfer_snapshot(admission_snapshot):

    snapshot = deepcopy(admission_snapshot)

    snapshot["event"]["event_id"] = "TEST-EVT-002"

    snapshot["event"]["event_type"] = "TRANSFER"

    snapshot["event"]["occurred_at"] = (
        "2026-12-04T10:00:00+07:00"
    )

    previous = deepcopy(
        snapshot["location"]
    )

    previous["end_at"] = (
        "2026-12-04T10:00:00+07:00"
    )

    snapshot["previous_location"] = previous

    snapshot["location"]["admission_location_id"] = (
        "location-002"
    )

    snapshot["location"]["bed_code"] = "BED05"

    snapshot["location"]["start_at"] = (
        "2026-12-04T10:00:00+07:00"
    )

    return snapshot


def make_discharge_snapshot(admission_snapshot):

    snapshot = deepcopy(admission_snapshot)

    snapshot["event"]["event_id"] = "TEST-EVT-003"

    snapshot["event"]["event_type"] = "DISCHARGE"

    discharge_time = (
        "2026-12-04T13:00:00+07:00"
    )

    snapshot["event"]["occurred_at"] = (
        discharge_time
    )

    snapshot["admission"]["status"] = (
        "discharged"
    )

    snapshot["admission"]["discharged_at"] = (
        discharge_time
    )

    snapshot["location"]["end_at"] = (
        discharge_time
    )

    return snapshot


def make_update_snapshot(admission_snapshot):

    snapshot = deepcopy(admission_snapshot)

    snapshot["event"]["event_id"] = "TEST-EVT-004"

    snapshot["event"]["event_type"] = (
        "PATIENT_UPDATE"
    )

    snapshot["event"]["occurred_at"] = (
        "2026-12-04T11:00:00+07:00"
    )

    snapshot["patient"]["display_name"] = (
        "Updated Patient"
    )

    snapshot["admission"] = None

    snapshot["location"] = None

    snapshot["previous_location"] = None

    return snapshot


def generate_message(snapshot):

    return build_adt_message(
        snapshot=snapshot,
        message_control_id=CONTROL_ID,
        message_timestamp=MESSAGE_TIMESTAMP,
    )


def parse_hl7(payload):

    return parse_message(
        payload,
        validation_level=VALIDATION_LEVEL.TOLERANT,
        find_groups=False,
    )


def get_segment_names(payload):

    return [
        segment.split("|")[0]
        for segment in payload.split("\r")
        if segment
    ]


@pytest.fixture
def outbox_record(admission_snapshot):

    return {
        "outbox_id": "outbox-001",
        "adt_event_id": "adt-event-001",
        "admission_id": "admission-001",
        "destination_system": "MINDRAY",
        "message_type": "ADT^A01",
        "message_control_id": CONTROL_ID,
        "event_snapshot": admission_snapshot,
        "payload": None,
        "status": "pending",
        "attempt_count": 0,
    }


# ---------------------------------------------------------
# Complete message generation
# ---------------------------------------------------------

def test_generate_a01(admission_snapshot):

    payload = generate_message(
        admission_snapshot
    )

    assert get_segment_names(payload) == [
        "MSH",
        "EVN",
        "PID",
        "PV1",
    ]

    message = parse_hl7(payload)

    assert message.msh.msh_9.msh_9_1.value == "ADT"

    assert message.msh.msh_9.msh_9_2.value == "A01"

    assert message.msh.msh_10.value == CONTROL_ID

    assert message.msh.msh_12.value == "2.6"

    assert message.evn.evn_1.value == "A01"

    assert message.pid.pid_3.pid_3_1.value == "000123"

    assert message.pv1.pv1_19.value == "REG001"

    assert message.pv1.pv1_3.pv1_3_3.value == "BED03"


def test_generate_a02(admission_snapshot):

    snapshot = make_transfer_snapshot(
        admission_snapshot
    )

    payload = generate_message(snapshot)

    assert get_segment_names(payload) == [
        "MSH",
        "EVN",
        "PID",
        "PV1",
    ]

    message = parse_hl7(payload)

    assert message.msh.msh_9.msh_9_2.value == "A02"

    assert message.evn.evn_1.value == "A02"

    assert message.pv1.pv1_19.value == "REG001"

    assert message.pv1.pv1_3.pv1_3_3.value == "BED05"


def test_generate_a03(admission_snapshot):

    snapshot = make_discharge_snapshot(
        admission_snapshot
    )

    payload = generate_message(snapshot)

    assert get_segment_names(payload) == [
        "MSH",
        "EVN",
        "PID",
        "PV1",
    ]

    message = parse_hl7(payload)

    assert message.msh.msh_9.msh_9_2.value == "A03"

    assert message.evn.evn_1.value == "A03"

    assert message.pv1.pv1_19.value == "REG001"

    assert message.pv1.pv1_45.value == (
        "20261204130000+0700"
    )


def test_generate_a08(admission_snapshot):

    snapshot = make_update_snapshot(
        admission_snapshot
    )

    payload = generate_message(snapshot)

    assert get_segment_names(payload) == [
        "MSH",
        "EVN",
        "PID",
    ]

    message = parse_hl7(payload)

    assert message.msh.msh_9.msh_9_2.value == "A08"

    assert message.evn.evn_1.value == "A08"

    assert message.pid.pid_5.value == (
        "Updated Patient"
    )


# ---------------------------------------------------------
# Message formatting
# ---------------------------------------------------------

def test_message_uses_carriage_returns(
    admission_snapshot,
):

    payload = generate_message(
        admission_snapshot
    )

    assert "\n" not in payload

    assert payload.count("\r") == 4

    assert payload.endswith("\r")


def test_message_has_no_mllp_framing(
    admission_snapshot,
):

    payload = generate_message(
        admission_snapshot
    )

    assert payload.startswith("MSH|")

    assert "\x0b" not in payload

    assert "\x1c" not in payload


def test_message_preserves_patient_identity(
    admission_snapshot,
):

    payload = generate_message(
        admission_snapshot
    )

    message = parse_hl7(payload)

    assert message.pid.pid_3.value == (
        "000123^^^HOSPITAL01^PI"
    )


def test_message_preserves_utf8(
    admission_snapshot,
):

    admission_snapshot["patient"]["display_name"] = (
        "José Ahmad"
    )

    payload = generate_message(
        admission_snapshot
    )

    encoded = payload.encode("utf-8")

    assert encoded.decode("utf-8") == payload

    assert "José Ahmad" in payload

    message = parse_hl7(payload)

    assert message.pid.pid_5.value == (
        "José Ahmad"
    )


def test_message_rejects_segment_injection(
    admission_snapshot,
):

    admission_snapshot["patient"]["display_name"] = (
        "Patient\rPV1||I|OTHER-BED"
    )

    with pytest.raises(ValueError):

        generate_message(
            admission_snapshot
        )


def test_message_is_deterministic(
    admission_snapshot,
):

    first = generate_message(
        admission_snapshot
    )

    second = generate_message(
        admission_snapshot
    )

    assert first == second


def test_message_does_not_modify_snapshot(
    admission_snapshot,
):

    original = deepcopy(
        admission_snapshot
    )

    generate_message(
        admission_snapshot
    )

    assert admission_snapshot == original


def test_default_message_timestamp(
    admission_snapshot,
):

    payload = build_adt_message(
        snapshot=admission_snapshot,
        message_control_id=CONTROL_ID,
    )

    message = parse_hl7(payload)

    timestamp = message.msh.msh_7.value

    assert timestamp

    assert timestamp.endswith("+0000")

    datetime.strptime(
        timestamp,
        "%Y%m%d%H%M%S%z",
    )


# ---------------------------------------------------------
# Outbox message generation
# ---------------------------------------------------------

def test_generate_message_from_outbox(
    outbox_record,
):

    payload = build_message_from_outbox(
        outbox_record,
        message_timestamp=MESSAGE_TIMESTAMP,
    )

    message = parse_hl7(payload)

    assert message.msh.msh_10.value == (
        outbox_record["message_control_id"]
    )

    assert message.msh.msh_9.msh_9_2.value == "A01"


def test_outbox_accepts_json_string_snapshot(
    outbox_record,
):

    outbox_record["event_snapshot"] = json.dumps(
        outbox_record["event_snapshot"]
    )

    payload = build_message_from_outbox(
        outbox_record,
        message_timestamp=MESSAGE_TIMESTAMP,
    )

    assert payload.startswith("MSH|")


def test_outbox_rejects_wrong_destination(
    outbox_record,
):

    outbox_record["destination_system"] = (
        "UNKNOWN"
    )

    with pytest.raises(
        ADTBuildError,
        match="Unsupported outbox destination",
    ):

        build_message_from_outbox(
            outbox_record
        )


def test_outbox_rejects_missing_control_id(
    outbox_record,
):

    outbox_record["message_control_id"] = None

    with pytest.raises(ADTBuildError):

        build_message_from_outbox(
            outbox_record
        )


def test_outbox_rejects_missing_snapshot(
    outbox_record,
):

    outbox_record["event_snapshot"] = None

    with pytest.raises(ADTBuildError):

        build_message_from_outbox(
            outbox_record
        )


def test_outbox_rejects_message_type_mismatch(
    outbox_record,
):

    outbox_record["message_type"] = "ADT^A03"

    with pytest.raises(
        ADTBuildError,
        match="message type does not match",
    ):

        build_message_from_outbox(
            outbox_record
        )


def test_outbox_rejects_admission_id_mismatch(
    outbox_record,
):

    outbox_record["admission_id"] = (
        "different-admission"
    )

    with pytest.raises(
        ADTBuildError,
        match="admission ID does not match",
    ):

        build_message_from_outbox(
            outbox_record
        )


def test_outbox_rejects_payload_regeneration(
    outbox_record,
):

    outbox_record["payload"] = (
        "Existing persisted HL7 message"
    )

    with pytest.raises(
        ADTBuildError,
        match="already contains an HL7 payload",
    ):

        build_message_from_outbox(
            outbox_record
        )


def test_outbox_patient_only_update(
    outbox_record,
    admission_snapshot,
):

    outbox_record["event_snapshot"] = (
        make_update_snapshot(
            admission_snapshot
        )
    )

    outbox_record["message_type"] = "ADT^A08"

    outbox_record["admission_id"] = None

    payload = build_message_from_outbox(
        outbox_record,
        message_timestamp=MESSAGE_TIMESTAMP,
    )

    assert get_segment_names(payload) == [
        "MSH",
        "EVN",
        "PID",
    ]


def test_outbox_record_not_modified(
    outbox_record,
):

    original = deepcopy(
        outbox_record
    )

    build_message_from_outbox(
        outbox_record,
        message_timestamp=MESSAGE_TIMESTAMP,
    )

    assert outbox_record == original
