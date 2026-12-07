
import pytest

from app.outbound.mllp import (
    MLLP_START,
    MLLP_END,
    MLLPFrameDecoder,
    MLLPProtocolError,
    frame_message,
)


PAYLOAD = (
    "MSH|^~\\&|CIS|HOSPITAL01"
    "|||20261204080500+0700"
    "||ADT^A01|TEST001|T|2.6\r"
    "EVN|A01|20261204080000+0700\r"
    "PID|||000123||Test Patient\r"
)


def test_frame_message():

    framed = frame_message(PAYLOAD)

    assert framed == (
        b"\x0b"
        + PAYLOAD.encode("utf-8")
        + b"\x1c\r"
    )


def test_frame_preserves_unicode():

    payload = PAYLOAD.replace(
        "Test Patient",
        "José Ahmad",
    )

    framed = frame_message(payload)

    assert framed[1:-2].decode(
        "utf-8"
    ) == payload


@pytest.mark.parametrize(
    "payload",
    [
        "",
        "PID|||000123\r",
        "MSH|TEST",
        "MSH|TEST\n",
        "\x0bMSH|TEST\r",
        "MSH|TEST\x1c\r",
    ],
)
def test_reject_invalid_payload(payload):

    with pytest.raises(MLLPProtocolError):

        frame_message(payload)


def test_decode_complete_frame():

    decoder = MLLPFrameDecoder()

    result = decoder.feed(
        frame_message(PAYLOAD)
    )

    assert result == [PAYLOAD]

    assert decoder.has_partial_frame is False


def test_decode_fragmented_frame():

    decoder = MLLPFrameDecoder()

    framed = frame_message(PAYLOAD)

    assert decoder.feed(
        framed[:10]
    ) == []

    assert decoder.has_partial_frame is True

    assert decoder.feed(
        framed[10:30]
    ) == []

    assert decoder.feed(
        framed[30:]
    ) == [PAYLOAD]

    assert decoder.has_partial_frame is False


def test_decode_split_end_delimiter():

    decoder = MLLPFrameDecoder()

    framed = frame_message(PAYLOAD)

    assert decoder.feed(
        framed[:-1]
    ) == []

    assert decoder.feed(
        framed[-1:]
    ) == [PAYLOAD]


def test_decode_multiple_frames():

    decoder = MLLPFrameDecoder()

    second_payload = PAYLOAD.replace(
        "TEST001",
        "TEST002",
    )

    data = (
        frame_message(PAYLOAD)
        + frame_message(second_payload)
    )

    assert decoder.feed(data) == [
        PAYLOAD,
        second_payload,
    ]


def test_decode_complete_and_partial_frame():

    decoder = MLLPFrameDecoder()

    framed = frame_message(PAYLOAD)

    assert decoder.feed(
        framed + framed[:10]
    ) == [PAYLOAD]

    assert decoder.has_partial_frame is True

    assert decoder.feed(
        framed[10:]
    ) == [PAYLOAD]


def test_decode_unicode_split_between_bytes():

    decoder = MLLPFrameDecoder()

    payload = PAYLOAD.replace(
        "Test Patient",
        "José Ahmad",
    )

    framed = frame_message(payload)

    position = framed.index(
        "é".encode("utf-8")
    ) + 1

    assert decoder.feed(
        framed[:position]
    ) == []

    assert decoder.feed(
        framed[position:]
    ) == [payload]


@pytest.mark.parametrize(
    "data",
    [
        b"garbage",
        b"\x0bMSH|TEST\x1cX",
        b"\x0bMSH|\x0bTEST",
        b"\x0b\x1c\r",
        b"\x0bMSH|\xff\r\x1c\r",
    ],
)
def test_reject_invalid_frames(data):

    decoder = MLLPFrameDecoder()

    with pytest.raises(MLLPProtocolError):

        decoder.feed(data)

    assert decoder.has_partial_frame is False


def test_reject_oversized_incomplete_frame():

    decoder = MLLPFrameDecoder(
        max_frame_size=10,
    )

    with pytest.raises(
        MLLPProtocolError,
        match="maximum size",
    ):

        decoder.feed(
            b"\x0b" + b"A" * 11
        )


def test_reject_oversized_complete_frame():

    decoder = MLLPFrameDecoder(
        max_frame_size=10,
    )

    with pytest.raises(
        MLLPProtocolError,
        match="maximum size",
    ):

        decoder.feed(
            b"\x0b" + b"A" * 11 + MLLP_END
        )


def test_reset_partial_frame():

    decoder = MLLPFrameDecoder()

    decoder.feed(b"\x0bMSH|")

    assert decoder.has_partial_frame is True

    decoder.reset()

    assert decoder.has_partial_frame is False

    assert decoder.feed(
        frame_message(PAYLOAD)
    ) == [PAYLOAD]
