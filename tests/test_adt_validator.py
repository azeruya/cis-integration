
import pytest

from app.outbound.adt_builder import (
    build_adt_message,
    build_validated_message_from_outbox,
)

from app.outbound.adt_validator import (
    validate_adt_message,
    ADTValidationError,
)

from tests.test_adt_mapper import (
    admission_snapshot,
)

from tests.test_adt_message_generation import (
    MESSAGE_TIMESTAMP,
    CONTROL_ID,
    outbox_record,
    make_transfer_snapshot,
    make_discharge_snapshot,
    make_update_snapshot,
)


# ---------------------------------------------------------
# Helpers
# ---------------------------------------------------------

def generate(snapshot):

    return build_adt_message(
        snapshot=snapshot,
        message_control_id=CONTROL_ID,
        message_timestamp=MESSAGE_TIMESTAMP,
    )


def validate(payload, snapshot):

    return validate_adt_message(
        payload=payload,
        snapshot=snapshot,
        expected_control_id=CONTROL_ID,
    )


def replace_field(
    payload,
    segment_name,
    position,
    new_value,
):

    segments = payload.rstrip("\r").split("\r")

    for index, segment in enumerate(segments):

        fields = segment.split("|")

        if fields[0] != segment_name:
            continue

        field_index = (
            position - 1
            if segment_name == "MSH"
            else position
        )

        while len(fields) <= field_index:
            fields.append("")

        fields[field_index] = new_value

        segments[index] = "|".join(fields)

        return "\r".join(segments) + "\r"

    raise AssertionError(
        "Segment not found"
    )


# ---------------------------------------------------------
# Valid messages
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "event_code",
    ["A01", "A02", "A03", "A08"],
)
def test_validate_supported_events(
    admission_snapshot,
    event_code,
):

    snapshot = admission_snapshot

    if event_code == "A02":

        snapshot = make_transfer_snapshot(
            snapshot
        )

    elif event_code == "A03":

        snapshot = make_discharge_snapshot(
            snapshot
        )

    elif event_code == "A08":

        snapshot = make_update_snapshot(
            snapshot
        )

    payload = generate(snapshot)

    result = validate(payload, snapshot)

    assert result["valid"] is True

    assert result["message_type"] == (
        f"ADT^{event_code}"
    )

    assert result["message_control_id"] == (
        CONTROL_ID
    )

    expected_count = (
        3 if event_code == "A08" else 4
    )

    assert result["segment_count"] == (
        expected_count
    )


# ---------------------------------------------------------
# Header and clinical data corruption
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "segment, position, new_value, error",
    [
        (
            "MSH", 9, "ADT^A03",
            "Message type mismatch",
        ),
        (
            "MSH", 10, "WRONG-CONTROL-ID",
            "Message control ID mismatch",
        ),
        (
            "MSH", 12, "2.5",
            "Unsupported HL7 version",
        ),
        (
            "MSH", 4, "WRONG-FACILITY",
            "Sending facility mismatch",
        ),
        (
            "MSH", 7, "INVALID-TIME",
            "Invalid message timestamp",
        ),
        (
            "MSH", 11, "P",
            "Processing ID mismatch",
        ),
        (
            "EVN", 1, "A02",
            "EVN event code mismatch",
        ),
        (
            "EVN", 2, "20261204100000+0700",
            "Event timestamp mismatch",
        ),
        (
            "PID", 3, "999999^^^HOSPITAL01^PI",
            "Patient identifier mismatch",
        ),
        (
            "PID", 5, "Wrong Patient",
            "Patient name mismatch",
        ),
        (
            "PID", 7, "19900101",
            "Patient date of birth mismatch",
        ),
        (
            "PID", 8, "F",
            "Patient administrative sex mismatch",
        ),
        (
            "PV1", 3,
            "ICU^ICU01^WRONG-BED^HOSPITAL01",
            "Assigned patient location mismatch",
        ),
        (
            "PV1", 19, "WRONG-VISIT",
            "Visit number mismatch",
        ),
        (
            "PV1", 44, "20261204090000+0700",
            "Admission timestamp mismatch",
        ),
    ],
)
def test_reject_corrupted_fields(
    admission_snapshot,
    segment,
    position,
    new_value,
    error,
):

    payload = generate(
        admission_snapshot
    )

    corrupted = replace_field(
        payload,
        segment,
        position,
        new_value,
    )

    with pytest.raises(
        ADTValidationError,
        match=error,
    ):

        validate(
            corrupted,
            admission_snapshot,
        )


# ---------------------------------------------------------
# Structural validation
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "scenario",
    [
        "missing_pid",
        "duplicate_pid",
        "missing_pv1",
        "wrong_segment_order",
        "newline_delimiter",
        "mllp_framing",
        "missing_final_cr",
        "empty_segment",
    ],
)
def test_reject_invalid_structure(
    admission_snapshot,
    scenario,
):

    payload = generate(
        admission_snapshot
    )

    segments = payload.rstrip("\r").split("\r")

    if scenario == "missing_pid":

        segments.pop(2)

    elif scenario == "duplicate_pid":

        segments.insert(3, segments[2])

    elif scenario == "missing_pv1":

        segments.pop(3)

    elif scenario == "wrong_segment_order":

        segments[1], segments[2] = (
            segments[2],
            segments[1],
        )

    elif scenario == "empty_segment":

        segments.insert(2, "")

    corrupted = "\r".join(segments) + "\r"

    if scenario == "newline_delimiter":

        corrupted = corrupted.replace(
            "\r",
            "\n",
        )

    elif scenario == "mllp_framing":

        corrupted = (
            "\x0b"
            + corrupted
            + "\x1c\r"
        )

    elif scenario == "missing_final_cr":

        corrupted = corrupted.rstrip("\r")

    with pytest.raises(ADTValidationError):

        validate(
            corrupted,
            admission_snapshot,
        )


# ---------------------------------------------------------
# Specific event safety
# ---------------------------------------------------------

def test_reject_wrong_discharge_timestamp(
    admission_snapshot,
):

    snapshot = make_discharge_snapshot(
        admission_snapshot
    )

    payload = generate(snapshot)

    corrupted = replace_field(
        payload,
        "PV1",
        45,
        "20261204140000+0700",
    )

    with pytest.raises(
        ADTValidationError,
        match="Discharge timestamp mismatch",
    ):

        validate(corrupted, snapshot)


def test_reject_old_bed_in_transfer(
    admission_snapshot,
):

    snapshot = make_transfer_snapshot(
        admission_snapshot
    )

    payload = generate(snapshot)

    corrupted = replace_field(
        payload,
        "PV1",
        3,
        "ICU^ICU01^BED03^HOSPITAL01",
    )

    with pytest.raises(
        ADTValidationError,
        match="Assigned patient location mismatch",
    ):

        validate(corrupted, snapshot)


# ---------------------------------------------------------
# Validated builder integration
# ---------------------------------------------------------

def test_build_validated_outbox_message(
    outbox_record,
):

    result = build_validated_message_from_outbox(
        outbox_record,
        message_timestamp=MESSAGE_TIMESTAMP,
    )

    assert result["payload"].startswith("MSH|")

    assert result["validation"]["valid"] is True

    assert result["validation"][
        "message_control_id"
    ] == CONTROL_ID


def test_validate_custom_builder_configuration(
    outbox_record,
):

    result = build_validated_message_from_outbox(
        outbox_record,
        message_timestamp=MESSAGE_TIMESTAMP,
        sending_application="CIS-PADANG",
        processing_id="P",
    )

    assert result["validation"]["valid"] is True

    assert "CIS-PADANG" in result["payload"]
