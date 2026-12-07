
from dataclasses import dataclass
from typing import Optional


SUPPORTED_ACK_CODES = {
    "AA",
    "AE",
    "AR",
}


class ACKParseError(ValueError):
    pass


class ACKCorrelationError(ValueError):
    pass


@dataclass(frozen=True)
class ADTAcknowledgement:

    ack_code: str
    message_control_id: str

    ack_message_control_id: str

    trigger_event: Optional[str] = None
    message: Optional[str] = None

    @property
    def accepted(self):

        return self.ack_code == "AA"


# ---------------------------------------------------------
# ACK parsing
# ---------------------------------------------------------

def parse_ack(payload: str) -> ADTAcknowledgement:

    """
    Parse an unframed HL7 acknowledgement payload.

    No database status changes are performed.
    """

    if not isinstance(payload, str) or not payload:

        raise ACKParseError(
            "ACK payload is required"
        )

    if not payload.startswith("MSH|"):

        raise ACKParseError(
            "ACK must begin with MSH"
        )

    if not payload.endswith("\r"):

        raise ACKParseError(
            "ACK must end with CR"
        )

    if any(
        ord(character) < 32
        and character != "\r"
        for character in payload
    ):

        raise ACKParseError(
            "Invalid control character in ACK"
        )

    segments = payload[:-1].split("\r")

    if not all(segments):

        raise ACKParseError(
            "Unexpected empty ACK segment"
        )

    msh_segments = [
        segment
        for segment in segments
        if segment.split("|")[0] == "MSH"
    ]

    msa_segments = [
        segment
        for segment in segments
        if segment.split("|")[0] == "MSA"
    ]

    if len(msh_segments) != 1:

        raise ACKParseError(
            "ACK requires exactly one MSH segment"
        )

    if len(msa_segments) != 1:

        raise ACKParseError(
            "ACK requires exactly one MSA segment"
        )

    # -----------------------------------------------------
    # MSH fields
    # -----------------------------------------------------

    msh = msh_segments[0].split("|")

    if len(msh) <= 11:

        raise ACKParseError(
            "Incomplete ACK header"
        )

    if msh[1] != "^~\\&":

        raise ACKParseError(
            "Unsupported ACK encoding characters"
        )

    message_type = msh[8].split("^")

    if message_type[0] != "ACK":

        raise ACKParseError(
            "Received message is not an ACK"
        )

    trigger_event = (
        message_type[1]
        if len(message_type) > 1
        and message_type[1]
        else None
    )

    ack_message_control_id = msh[9]

    if not ack_message_control_id.strip():

        raise ACKParseError(
            "Missing ACK message control ID"
        )

    if msh[11] != "2.6":

        raise ACKParseError(
            "Unsupported ACK HL7 version"
        )

    # -----------------------------------------------------
    # MSA fields
    # -----------------------------------------------------

    msa = msa_segments[0].split("|")

    if len(msa) < 3:

        raise ACKParseError(
            "Incomplete MSA segment"
        )

    ack_code = msa[1]

    if ack_code not in SUPPORTED_ACK_CODES:

        raise ACKParseError(
            "Unsupported acknowledgement code"
        )

    original_control_id = msa[2]

    if not original_control_id.strip():

        raise ACKParseError(
            "Missing original message control ID"
        )

    message = (
        msa[3]
        if len(msa) > 3 and msa[3]
        else None
    )

    return ADTAcknowledgement(
        ack_code=ack_code,
        message_control_id=original_control_id,
        ack_message_control_id=(
            ack_message_control_id
        ),
        trigger_event=trigger_event,
        message=message,
    )


# ---------------------------------------------------------
# ACK correlation
# ---------------------------------------------------------

def correlate_ack(
    ack: ADTAcknowledgement,
    expected_control_id: str,
    expected_event_code: Optional[str] = None,
) -> ADTAcknowledgement:

    """
    Ensure the ACK corresponds to the outbound message.

    An ACK without a trigger event is accepted if
    its original control ID matches.
    """

    if not expected_control_id:

        raise ACKCorrelationError(
            "Expected message control ID is required"
        )

    if (
        ack.message_control_id
        != expected_control_id
    ):

        raise ACKCorrelationError(
            "ACK message control ID mismatch"
        )

    if (
        expected_event_code is not None
        and ack.trigger_event is not None
        and ack.trigger_event != expected_event_code
    ):

        raise ACKCorrelationError(
            "ACK trigger event mismatch"
        )

    return ack
