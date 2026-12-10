from datetime import datetime, timezone
from uuid import uuid4
from app.mapping.alarm_registry import ALARM_MESSAGE_TYPE, ALARM_ACK_MESSAGE_TYPE

VALID_ACK_CODES = {
    "AA", "AE", "AR",
    "CA", "CE", "CR"
}

def generate_ack(parsed_data, acknowledgement_code="AA"):

    if acknowledgement_code not in VALID_ACK_CODES:
        raise ValueError(
            f"Invalid acknowledgement code: {acknowledgement_code}"
        )

    metadata = parsed_data["metadata"]

    if metadata.get("message_type") == ALARM_MESSAGE_TYPE:
        return generate_alarm_ack(metadata, acknowledgement_code)

    message_control_id = metadata["message_control_id"]

    sending_application = metadata["sending_application"]
    sending_facility = metadata["sending_facility"]

    receiving_application = metadata["receiving_application"]
    receiving_facility = metadata["receiving_facility"]

    processing_id = metadata["processing_id"]
    hl7_version = metadata["hl7_version"]

    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")

    ack_control_id = f"ACK{message_control_id}"

    ack_message = (
        f"MSH|^~\\&|"
        f"{receiving_application}|"
        f"{receiving_facility}|"
        f"{sending_application}|"
        f"{sending_facility}|"
        f"{timestamp}||"
        f"ACK|"
        f"{ack_control_id}|"
        f"{processing_id}|"
        f"{hl7_version}\r"
        f"MSA|{acknowledgement_code}|"
        f"{message_control_id}\r"
    )

    return ack_message

def generate_alarm_ack(metadata, code):
    """R40-specific ACK, preserving sender routing and control ID."""
    d = metadata.get("delimiters") or {}
    field = d.get("field", "|")
    component = d.get("component", "^")
    encoding = "".join(d.get(k, v) for k, v in (("component", "^"), ("repetition", "~"), ("escape", "\\"), ("subcomponent", "&")))
    msh = ["MSH", encoding, metadata.get("receiving_application") or "CIS",
           metadata.get("receiving_facility") or "", metadata.get("sending_application") or "",
           metadata.get("sending_facility") or "", datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%z"),
           "", ALARM_ACK_MESSAGE_TYPE.replace("^", component), uuid4().hex,
           metadata.get("processing_id") or "T", "2.6", "", "", "NE", "NE", "", "UNICODE UTF-8"]
    return field.join(msh) + "\r" + field.join(["MSA", code, metadata.get("message_control_id") or ""]) + "\r"
