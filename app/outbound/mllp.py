
MLLP_START = b"\x0b"
MLLP_END = b"\x1c\r"

DEFAULT_MAX_FRAME_SIZE = 1024 * 1024


class MLLPProtocolError(ValueError):
    pass


# ---------------------------------------------------------
# Outbound framing
# ---------------------------------------------------------

def frame_message(payload: str) -> bytes:

    """
    Encode an HL7 payload and wrap it in MLLP framing.
    """

    if not isinstance(payload, str) or not payload:

        raise MLLPProtocolError(
            "HL7 payload is required"
        )

    if not payload.startswith("MSH|"):

        raise MLLPProtocolError(
            "HL7 payload must begin with MSH"
        )

    if not payload.endswith("\r"):

        raise MLLPProtocolError(
            "HL7 payload must end with CR"
        )

    if any(
        ord(character) < 32
        and character != "\r"
        for character in payload
    ):

        raise MLLPProtocolError(
            "Unexpected control character in payload"
        )

    return (
        MLLP_START
        + payload.encode("utf-8")
        + MLLP_END
    )


# ---------------------------------------------------------
# Incremental inbound frame decoder
# ---------------------------------------------------------

class MLLPFrameDecoder:

    """
    Decode complete MLLP frames from a TCP byte stream.

    Supports fragmented frames and multiple frames
    received within a single TCP read.
    """

    def __init__(
        self,
        max_frame_size=DEFAULT_MAX_FRAME_SIZE,
    ):

        if max_frame_size <= 0:

            raise ValueError(
                "Maximum frame size must be positive"
            )

        self.max_frame_size = max_frame_size
        self.buffer = bytearray()

    def reset(self):

        self.buffer.clear()

    @property
    def has_partial_frame(self):

        return bool(self.buffer)

    def _fail(self, message):

        self.reset()

        raise MLLPProtocolError(message)

    def feed(self, data: bytes):

        if not isinstance(data, bytes):

            raise TypeError(
                "MLLP decoder expects bytes"
            )

        self.buffer.extend(data)

        messages = []

        while self.buffer:

            # Every new frame must start with VT.

            if self.buffer[0:1] != MLLP_START:

                self._fail(
                    "Missing MLLP start block"
                )

            # Locate the first FS byte.

            end_index = self.buffer.find(
                b"\x1c",
                1,
            )

            if end_index == -1:

                if MLLP_START in self.buffer[1:]:

                    self._fail(
                        "Unexpected nested MLLP start block"
                    )

                if (
                    len(self.buffer) - 1
                    > self.max_frame_size
                ):

                    self._fail(
                        "MLLP frame exceeds maximum size"
                    )

                # The remaining frame is incomplete.
                break

            if (
                end_index - 1
                > self.max_frame_size
            ):

                self._fail(
                    "MLLP frame exceeds maximum size"
                )

            # FS may arrive in one TCP read and
            # the trailing CR in the next.

            if len(self.buffer) <= end_index + 1:

                break

            if (
                self.buffer[
                    end_index:end_index + 2
                ]
                != MLLP_END
            ):

                self._fail(
                    "Invalid MLLP end block"
                )

            raw_payload = bytes(
                self.buffer[1:end_index]
            )

            if not raw_payload:

                self._fail(
                    "Empty MLLP payload"
                )

            if any(
                byte < 32 and byte != 13
                for byte in raw_payload
            ):

                self._fail(
                    "Unexpected control character "
                    "inside MLLP payload"
                )

            try:

                payload = raw_payload.decode(
                    "utf-8",
                    errors="strict",
                )

            except UnicodeDecodeError:

                self._fail(
                    "Invalid UTF-8 MLLP payload"
                )

            messages.append(payload)

            # Remove the completed frame.
            # Preserve any remaining bytes.

            del self.buffer[:end_index + 2]

        return messages
