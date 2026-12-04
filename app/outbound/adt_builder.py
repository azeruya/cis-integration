from app.outbound.adt_validator import (
    validate_adt_message,
)

from datetime import datetime, timezone

from app.outbound.adt_mapper import (
    map_adt_snapshot,
)

from datetime import datetime

from app.outbound.hl7_utils import (
    escape_hl7,
    format_hl7_datetime,
    build_components,
    build_segment,
)


class ADTBuildError(ValueError):
    pass


SUPPORTED_EVENT_CODES = {
    "A01",
    "A02",
    "A03",
    "A08",
}


# ---------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------

def require_text(value, field_name):

    if (
        not isinstance(value, str)
        or not value.strip()
    ):
        raise ADTBuildError(
            f"{field_name} is required"
        )

    return value


def validate_event_code(mapped):

    event_code = mapped.get("event_code")

    if event_code not in SUPPORTED_EVENT_CODES:
        raise ADTBuildError(
            "Unsupported ADT event code"
        )

    return event_code


# ---------------------------------------------------------
# MSH - Message Header
# ---------------------------------------------------------

def build_msh(
    mapped,
    message_control_id: str,
    message_timestamp: datetime,
    sending_application: str = "CIS",
    processing_id: str = "T",
):

    event_code = validate_event_code(mapped)

    require_text(
        message_control_id,
        "Message control ID",
    )

    require_text(
        sending_application,
        "Sending application",
    )

    if any(
        character in "|^~\\&"
        or ord(character) < 32
        for character in message_control_id
    ):
        raise ADTBuildError(
            "Invalid message control ID"
        )

    if processing_id not in ("P", "T", "D"):

        raise ADTBuildError(
            "Invalid HL7 processing ID"
        )

    timestamp = format_hl7_datetime(
        message_timestamp
    )

    if not timestamp:

        raise ADTBuildError(
            "Message timestamp is required"
        )

    facility = require_text(
        mapped.get("facility_code"),
        "Facility code",
    )

    # MSH is different from other HL7 segments.
    #
    # MSH-1 is the field separator itself.
    # MSH-2 contains the encoding characters.
    #
    # Therefore, after splitting by "|",
    # MSH-9 appears at index 8.

    fields = {
        2: "^~\\&",
        3: escape_hl7(sending_application),
        4: escape_hl7(facility),
        5: "",
        6: "",
        7: timestamp,
        8: "",
        9: f"ADT^{event_code}",
        10: message_control_id,
        11: processing_id,
        12: "2.6",
        13: "",
        14: "",
        15: "",
        16: "",
        17: "",
        18: "UNICODE UTF-8",
    }

    return "MSH|" + "|".join(
        fields.get(position, "")
        for position in range(2, 19)
    )


# ---------------------------------------------------------
# EVN - Event Type
# ---------------------------------------------------------

def build_evn(mapped):

    event_code = validate_event_code(mapped)

    occurred_at = require_text(
        mapped.get("occurred_at"),
        "Event timestamp",
    )

    return build_segment(
        "EVN",
        {
            1: event_code,
            2: escape_hl7(occurred_at),
        },
    )


# ---------------------------------------------------------
# PID - Patient Identification
# ---------------------------------------------------------

def build_pid(mapped):

    patient = mapped.get("patient")

    if not isinstance(patient, dict):

        raise ADTBuildError(
            "Patient data is required"
        )

    identifier = build_components(
        require_text(
            patient.get("identifier_value"),
            "Patient identifier",
        ),
        None,
        None,
        require_text(
            patient.get("assigning_authority"),
            "Assigning authority",
        ),
        require_text(
            patient.get("identifier_type"),
            "Identifier type",
        ),
    )

    # SIMRS currently supplies a complete display name.
    # Preserve it rather than guessing first/last names.

    patient_name = escape_hl7(
        require_text(
            patient.get("display_name"),
            "Patient name",
        )
    )

    sex = patient.get(
        "administrative_sex",
        "U",
    )

    if sex == "O":
        sex = "U"

    if sex not in ("M", "F", "U", None, ""):

        raise ADTBuildError(
            "Unsupported administrative sex"
        )

    return build_segment(
        "PID",
        {
            3: identifier,
            5: patient_name,
            7: escape_hl7(
                patient.get("date_of_birth")
            ),
            8: sex or "U",
        },
    )


# ---------------------------------------------------------
# PL - Patient Location
# ---------------------------------------------------------

def build_patient_location(location):

    if not isinstance(location, dict):

        raise ADTBuildError(
            "Patient location is required"
        )

    department = require_text(
        location.get("department_code"),
        "Department code",
    )

    bed = require_text(
        location.get("bed_code"),
        "Bed code",
    )

    facility = require_text(
        location.get("facility_code"),
        "Location facility code",
    )

    return build_components(
        department,
        location.get("room_code"),
        bed,
        facility,
    )


# ---------------------------------------------------------
# PV1 - Patient Visit
# ---------------------------------------------------------

def build_pv1(mapped):

    event_code = validate_event_code(mapped)

    admission = mapped.get("admission")
    location = mapped.get("location")

    # A patient-only A08 has no encounter context.
    # Do not fabricate a visit or bed assignment.

    if event_code == "A08":

        if admission is None and location is None:
            return None

    if not isinstance(admission, dict):

        raise ADTBuildError(
            "Admission data is required"
        )

    if not isinstance(location, dict):

        raise ADTBuildError(
            "Location data is required"
        )

    visit_number = require_text(
        admission.get("visit_number"),
        "Visit number",
    )

    fields = {
        2: "I",
        3: build_patient_location(location),
        19: escape_hl7(visit_number),
        44: escape_hl7(
            require_text(
                admission.get("admitted_at"),
                "Admission timestamp",
            )
        ),
    }

    # A03 includes the discharge timestamp.
    # Use the final historical location from the snapshot.

    if event_code == "A03":

        fields[45] = escape_hl7(
            require_text(
                admission.get("discharged_at"),
                "Discharge timestamp",
            )
        )

    return build_segment(
        "PV1",
        fields,
    )


# ---------------------------------------------------------
# Complete ADT message assembly
# ---------------------------------------------------------

def build_adt_message(
    snapshot,
    message_control_id: str,
    message_timestamp=None,
    sending_application: str = "CIS",
    processing_id: str = "T",
) -> str:
    """
    Generate a complete HL7 ADT message from an
    immutable outbox event snapshot.

    Returns the raw HL7 payload without MLLP framing.

    No database or network operations are performed.
    """

    mapped = map_adt_snapshot(snapshot)

    if message_timestamp is None:

        message_timestamp = datetime.now(
            timezone.utc
        )

    segments = [
        build_msh(
            mapped,
            message_control_id=message_control_id,
            message_timestamp=message_timestamp,
            sending_application=sending_application,
            processing_id=processing_id,
        ),
        build_evn(mapped),
        build_pid(mapped),
    ]

    pv1 = build_pv1(mapped)

    if pv1 is not None:

        segments.append(pv1)

    # HL7 ER7 uses carriage returns as segment
    # delimiters, including after the final segment.

    return "\r".join(segments) + "\r"


# ---------------------------------------------------------
# Outbox record integration
# ---------------------------------------------------------

def build_message_from_outbox(
    outbox_record,
    message_timestamp=None,
    sending_application: str = "CIS",
    processing_id: str = "T",
) -> str:
    """
    Generate an HL7 payload using an existing
    integration_outbox record.

    The message control ID is reused rather than
    generating a new identifier.

    Does not persist or transmit the message.
    """

    if outbox_record is None:

        raise ADTBuildError(
            "Outbox record is required"
        )

    if outbox_record.get("destination_system") != "MINDRAY":

        raise ADTBuildError(
            "Unsupported outbox destination"
        )

    snapshot = outbox_record.get("event_snapshot")

    if snapshot is None:

        raise ADTBuildError(
            "Outbox event snapshot is required"
        )

    message_control_id = require_text(
        outbox_record.get("message_control_id"),
        "Outbox message control ID",
    )

    mapped = map_adt_snapshot(snapshot)

    expected_message_type = mapped["message_type"]

    actual_message_type = outbox_record.get(
        "message_type"
    )

    if actual_message_type != expected_message_type:

        raise ADTBuildError(
            "Outbox message type does not match "
            "event snapshot"
        )

    # Verify the encounter reference stored in the
    # outbox row matches the snapshot.

    admission = mapped.get("admission")

    expected_admission_id = (
        admission["admission_id"]
        if admission is not None
        else None
    )

    actual_admission_id = outbox_record.get(
        "admission_id"
    )

    if actual_admission_id is not None:

        actual_admission_id = str(
            actual_admission_id
        )

    if actual_admission_id != expected_admission_id:

        raise ADTBuildError(
            "Outbox admission ID does not match "
            "event snapshot"
        )

    # Never regenerate a payload that has already
    # been materialized. Retries must reuse the
    # persisted wire representation.

    if outbox_record.get("payload") is not None:

        raise ADTBuildError(
            "Outbox already contains an HL7 payload"
        )

    return build_adt_message(
        snapshot=snapshot,
        message_control_id=message_control_id,
        message_timestamp=message_timestamp,
        sending_application=sending_application,
        processing_id=processing_id,
    )


def build_validated_message_from_outbox(
    outbox_record,
    message_timestamp=None,
    sending_application="CIS",
    processing_id="T",
):

    """
    Generate and validate an outbound HL7 payload.

    Does not persist or transmit the message.
    """

    payload = build_message_from_outbox(
        outbox_record,
        message_timestamp=message_timestamp,
        sending_application=sending_application,
        processing_id=processing_id,
    )

    validation = validate_adt_message(
        payload=payload,
        snapshot=outbox_record["event_snapshot"],
        expected_control_id=(
            outbox_record["message_control_id"]
        ),
        expected_sending_application=(
            sending_application
        ),
        expected_processing_id=processing_id,
    )

    return {
        "payload": payload,
        "validation": validation,
    }

