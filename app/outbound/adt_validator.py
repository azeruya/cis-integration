
from datetime import datetime

from hl7apy.consts import VALIDATION_LEVEL
from hl7apy.parser import parse_message

from app.outbound.adt_mapper import (
    map_adt_snapshot,
)

from app.outbound.hl7_utils import (
    escape_hl7,
    build_components,
)


class ADTValidationError(ValueError):
    pass


# ---------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------

def ensure(condition, message):

    if not condition:
        raise ADTValidationError(message)


def get_field(segment, position):
    """
    Return an HL7 field using its actual field number.
    Account for the special numbering of MSH.
    """

    fields = segment.split("|")

    if fields[0] == "MSH":

        if position == 1:
            return "|"

        index = position - 1

    else:

        index = position

    if index >= len(fields):
        return ""

    return fields[index]


# ---------------------------------------------------------
# Structural validation
# ---------------------------------------------------------

def validate_structure(payload, mapped):

    ensure(
        isinstance(payload, str) and bool(payload),
        "HL7 payload is required",
    )

    ensure(
        payload.startswith("MSH|"),
        "HL7 payload must begin with MSH",
    )

    ensure(
        payload.endswith("\r"),
        "HL7 payload must end with a carriage return",
    )

    ensure(
        not any(
            ord(character) < 32
            and character != "\r"
            for character in payload
        ),
        "Unexpected control character in HL7 payload",
    )

    segments = payload[:-1].split("\r")

    ensure(
        all(segments),
        "Unexpected empty HL7 segment",
    )

    names = [
        segment.split("|")[0]
        for segment in segments
    ]

    expected_names = [
        "MSH",
        "EVN",
        "PID",
    ]

    if mapped["admission"] is not None:
        expected_names.append("PV1")

    ensure(
        names == expected_names,
        "Unexpected HL7 segment structure",
    )

    return {
        segment.split("|")[0]: segment
        for segment in segments
    }


# ---------------------------------------------------------
# Header validation
# ---------------------------------------------------------

def validate_msh(
    msh,
    mapped,
    expected_control_id,
    expected_sending_application,
    expected_processing_id,
):

    ensure(
        get_field(msh, 2) == "^~\\&",
        "Invalid MSH encoding characters",
    )

    ensure(
        get_field(msh, 3)
        == escape_hl7(expected_sending_application),
        "Sending application mismatch",
    )

    ensure(
        get_field(msh, 4)
        == escape_hl7(mapped["facility_code"]),
        "Sending facility mismatch",
    )

    timestamp = get_field(msh, 7)

    try:

        datetime.strptime(
            timestamp,
            "%Y%m%d%H%M%S%z",
        )

    except ValueError as exc:

        raise ADTValidationError(
            "Invalid message timestamp"
        ) from exc

    ensure(
        get_field(msh, 9)
        == mapped["message_type"],
        "Message type mismatch",
    )

    ensure(
        get_field(msh, 10)
        == expected_control_id,
        "Message control ID mismatch",
    )

    ensure(
        get_field(msh, 11)
        == expected_processing_id,
        "Processing ID mismatch",
    )

    ensure(
        get_field(msh, 12) == "2.6",
        "Unsupported HL7 version",
    )

    ensure(
        get_field(msh, 18) == "UNICODE UTF-8",
        "Character encoding mismatch",
    )


# ---------------------------------------------------------
# Event validation
# ---------------------------------------------------------

def validate_evn(evn, mapped):

    ensure(
        get_field(evn, 1)
        == mapped["event_code"],
        "EVN event code mismatch",
    )

    ensure(
        get_field(evn, 2)
        == mapped["occurred_at"],
        "Event timestamp mismatch",
    )


# ---------------------------------------------------------
# Patient validation
# ---------------------------------------------------------

def validate_pid(pid, mapped):

    patient = mapped["patient"]

    expected_identifier = build_components(
        patient["identifier_value"],
        None,
        None,
        patient["assigning_authority"],
        patient["identifier_type"],
    )

    ensure(
        get_field(pid, 3)
        == expected_identifier,
        "Patient identifier mismatch",
    )

    ensure(
        get_field(pid, 5)
        == escape_hl7(patient["display_name"]),
        "Patient name mismatch",
    )

    ensure(
        get_field(pid, 7)
        == patient["date_of_birth"],
        "Patient date of birth mismatch",
    )

    expected_sex = patient[
        "administrative_sex"
    ]

    if expected_sex == "O":
        expected_sex = "U"

    ensure(
        get_field(pid, 8)
        == expected_sex,
        "Patient administrative sex mismatch",
    )


# ---------------------------------------------------------
# Visit and location validation
# ---------------------------------------------------------

def validate_pv1(pv1, mapped):

    admission = mapped["admission"]
    location = mapped["location"]

    ensure(
        admission is not None
        and location is not None,
        "Missing encounter context",
    )

    expected_location = build_components(
        location["department_code"],
        location["room_code"],
        location["bed_code"],
        location["facility_code"],
    )

    ensure(
        get_field(pv1, 2) == "I",
        "Unexpected patient class",
    )

    ensure(
        get_field(pv1, 3)
        == expected_location,
        "Assigned patient location mismatch",
    )

    ensure(
        get_field(pv1, 19)
        == escape_hl7(admission["visit_number"]),
        "Visit number mismatch",
    )

    ensure(
        get_field(pv1, 44)
        == admission["admitted_at"],
        "Admission timestamp mismatch",
    )

    expected_discharge = (
        admission["discharged_at"]
        if mapped["event_code"] == "A03"
        else ""
    )

    ensure(
        get_field(pv1, 45)
        == expected_discharge,
        "Discharge timestamp mismatch",
    )


# ---------------------------------------------------------
# Complete message validation
# ---------------------------------------------------------

def validate_adt_message(
    payload,
    snapshot,
    expected_control_id,
    expected_sending_application="CIS",
    expected_processing_id="T",
):

    """
    Validate the generated HL7 message against
    its original canonical outbox snapshot.

    Raises ADTValidationError if a validation
    requirement is not satisfied.
    """

    ensure(
        isinstance(expected_control_id, str)
        and bool(expected_control_id.strip()),
        "Expected control ID is required",
    )

    ensure(
        expected_processing_id in ("P", "T", "D"),
        "Invalid expected processing ID",
    )

    mapped = map_adt_snapshot(snapshot)

    segments = validate_structure(
        payload,
        mapped,
    )

    validate_msh(
        segments["MSH"],
        mapped,
        expected_control_id,
        expected_sending_application,
        expected_processing_id,
    )

    validate_evn(
        segments["EVN"],
        mapped,
    )

    validate_pid(
        segments["PID"],
        mapped,
    )

    if "PV1" in segments:

        validate_pv1(
            segments["PV1"],
            mapped,
        )

    # Independent parsing with hl7apy.
    try:

        parsed = parse_message(
            payload,
            validation_level=(
                VALIDATION_LEVEL.TOLERANT
            ),
            find_groups=False,
        )

        parsed_control_id = (
            parsed.msh.msh_10.value
        )

    except Exception as exc:

        raise ADTValidationError(
            "HL7 parsing failed"
        ) from exc

    ensure(
        parsed_control_id == expected_control_id,
        "Parsed control ID mismatch",
    )

    return {
        "valid": True,
        "message_type": mapped["message_type"],
        "message_control_id": expected_control_id,
        "event_id": mapped["event_id"],
        "segment_count": len(segments),
    }
