
import pytest

from app.outbound.ack_parser import (
    parse_ack,
    correlate_ack,
    ACKParseError,
    ACKCorrelationError,
)

from app.outbound.mllp import (
    frame_message,
    MLLPFrameDecoder,
)


# ---------------------------------------------------------
# Synthetic ACK helper
# ---------------------------------------------------------

def make_ack(
    ack_code="AA",
    original_control_id="TEST001",
    ack_control_id="ACK001",
    message_type="ACK^A01",
    version="2.6",
    message=None,
):

    msh = (
        "MSH|^~\\&|Mindray|HOSPITAL01"
        "|CIS|HOSPITAL01"
        "|20261204080501+0700||"
        f"{message_type}|{ack_control_id}"
        f"|P|{version}"
    )

    msa = (
        f"MSA|{ack_code}"
        f"|{original_control_id}"
    )

    if message is not None:

        msa += f"|{message}"

    return msh + "\r" + msa + "\r"


# ---------------------------------------------------------
# Valid acknowledgements
# ---------------------------------------------------------

def test_parse_accept_ack():

    ack = parse_ack(make_ack())

    assert ack.ack_code == "AA"

    assert ack.accepted is True

    assert ack.message_control_id == (
        "TEST001"
    )

    assert ack.ack_message_control_id == (
        "ACK001"
    )

    assert ack.trigger_event == "A01"


@pytest.mark.parametrize(
    "code",
    ["AE", "AR"],
)
def test_parse_negative_ack(code):

    ack = parse_ack(
        make_ack(
            ack_code=code,
            message="Receiver reported an error",
        )
    )

    assert ack.ack_code == code

    assert ack.accepted is False

    assert ack.message == (
        "Receiver reported an error"
    )


def test_parse_plain_ack():

    ack = parse_ack(
        make_ack(message_type="ACK")
    )

    assert ack.trigger_event is None
    assert ack.accepted is True


def test_parse_ack_with_err_segment():

    payload = make_ack(
        ack_code="AE"
    ) + "ERR|||207^Application error^HL70357\r"

    ack = parse_ack(payload)

    assert ack.ack_code == "AE"


# ---------------------------------------------------------
# Invalid acknowledgements
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "payload",
    [
        "",
        "MSA|AA|TEST001\r",
        make_ack().split("\r")[0] + "\r",
        make_ack(ack_code="XX"),
        make_ack(original_control_id=""),
        make_ack(ack_control_id=""),
        make_ack(message_type="ADT^A01"),
        make_ack(version="2.5"),
        make_ack().replace("\r", "\n"),
        make_ack().rstrip("\r"),
        make_ack() + "MSA|AA|TEST002\r",
    ],
)
def test_reject_invalid_ack(payload):

    with pytest.raises(ACKParseError):

        parse_ack(payload)


# ---------------------------------------------------------
# Correlation
# ---------------------------------------------------------

def test_correlate_correct_ack():

    ack = parse_ack(make_ack())

    result = correlate_ack(
        ack,
        expected_control_id="TEST001",
        expected_event_code="A01",
    )

    assert result is ack
    assert result.accepted is True


def test_reject_wrong_control_id():

    ack = parse_ack(make_ack())

    with pytest.raises(
        ACKCorrelationError,
        match="control ID mismatch",
    ):

        correlate_ack(
            ack,
            expected_control_id="TEST999",
        )


def test_reject_wrong_trigger_event():

    ack = parse_ack(make_ack())

    with pytest.raises(
        ACKCorrelationError,
        match="trigger event mismatch",
    ):

        correlate_ack(
            ack,
            expected_control_id="TEST001",
            expected_event_code="A02",
        )


def test_correlate_ack_without_trigger():

    ack = parse_ack(
        make_ack(message_type="ACK")
    )

    result = correlate_ack(
        ack,
        expected_control_id="TEST001",
        expected_event_code="A01",
    )

    assert result.accepted is True


def test_correlate_negative_ack():

    ack = parse_ack(
        make_ack(ack_code="AE")
    )

    result = correlate_ack(
        ack,
        expected_control_id="TEST001",
        expected_event_code="A01",
    )

    assert result.ack_code == "AE"
    assert result.accepted is False


# ---------------------------------------------------------
# MLLP and ACK integration
# ---------------------------------------------------------

def test_parse_framed_ack():

    decoder = MLLPFrameDecoder()

    framed = frame_message(
        make_ack()
    )

    payloads = decoder.feed(framed)

    assert len(payloads) == 1

    ack = parse_ack(payloads[0])

    result = correlate_ack(
        ack,
        expected_control_id="TEST001",
        expected_event_code="A01",
    )

    assert result.accepted is True


def test_parse_fragmented_ack():

    decoder = MLLPFrameDecoder()

    framed = frame_message(
        make_ack()
    )

    assert decoder.feed(
        framed[:20]
    ) == []

    payloads = decoder.feed(
        framed[20:]
    )

    assert len(payloads) == 1

    ack = parse_ack(payloads[0])

    assert ack.accepted is True

    assert ack.message_control_id == (
        "TEST001"
    )
