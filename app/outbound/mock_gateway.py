
import argparse
import asyncio
import logging

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

from app.outbound.mllp import (
    frame_message,
    MLLPFrameDecoder,
    MLLPProtocolError,
)


logger = logging.getLogger(__name__)


SUPPORTED_EVENT_CODES = {
    "A01",
    "A02",
    "A03",
    "A08",
}

SUPPORTED_MODES = {
    "accept",
    "error",
    "reject",
    "wrong-id",
    "timeout",
    "disconnect",
}


# ---------------------------------------------------------
# Exceptions and parsed message metadata
# ---------------------------------------------------------

class MockADTValidationError(ValueError):
    pass


@dataclass(frozen=True)
class ReceivedADT:

    message_control_id: str
    event_code: str
    patient_identifier: str
    visit_number: Optional[str]


# ---------------------------------------------------------
# HL7 field helper
# ---------------------------------------------------------

def get_field(
    segment: str,
    position: int,
) -> str:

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
# Inspect incoming ADT message
# ---------------------------------------------------------

def inspect_adt_message(
    payload: str,
) -> ReceivedADT:

    if (
        not payload.startswith("MSH|")
        or not payload.endswith("\r")
    ):

        raise MockADTValidationError(
            "Invalid HL7 message structure"
        )

    segments = payload[:-1].split("\r")

    segment_names = [
        segment.split("|")[0]
        for segment in segments
    ]

    if segment_names not in [
        ["MSH", "EVN", "PID"],
        ["MSH", "EVN", "PID", "PV1"],
    ]:

        raise MockADTValidationError(
            "Unexpected ADT segment structure"
        )

    msh = segments[0]
    evn = segments[1]
    pid = segments[2]

    pv1 = (
        segments[3]
        if len(segments) == 4
        else None
    )

    # MSH validation

    message_type = get_field(msh, 9)
    control_id = get_field(msh, 10)

    components = message_type.split("^")

    if (
        len(components) != 2
        or components[0] != "ADT"
        or components[1]
        not in SUPPORTED_EVENT_CODES
    ):

        raise MockADTValidationError(
            "Unsupported ADT message type"
        )

    event_code = components[1]

    if not control_id.strip():

        raise MockADTValidationError(
            "Missing message control ID"
        )

    if get_field(msh, 12) != "2.6":

        raise MockADTValidationError(
            "Unsupported HL7 version"
        )

    # EVN validation

    if get_field(evn, 1) != event_code:

        raise MockADTValidationError(
            "EVN event code mismatch"
        )

    if not get_field(evn, 2):

        raise MockADTValidationError(
            "Missing event timestamp"
        )

    # PID validation

    patient_identifier = (
        get_field(pid, 3)
        .split("^")[0]
    )

    if not patient_identifier.strip():

        raise MockADTValidationError(
            "Missing patient identifier"
        )

    if not get_field(pid, 5):

        raise MockADTValidationError(
            "Missing patient name"
        )

    visit_number = None

    # Admission-specific validation

    if event_code in {
        "A01",
        "A02",
        "A03",
    }:

        if pv1 is None:

            raise MockADTValidationError(
                "PV1 segment is required"
            )

    if pv1 is not None:

        visit_number = (
            get_field(pv1, 19) or None
        )

        if not visit_number:

            raise MockADTValidationError(
                "Missing visit number"
            )

        location = get_field(
            pv1, 3
        ).split("^")

        if (
            len(location) < 3
            or not location[0]
            or not location[2]
        ):

            raise MockADTValidationError(
                "Missing department or bed"
            )

        if not get_field(pv1, 44):

            raise MockADTValidationError(
                "Missing admission timestamp"
            )

    if event_code == "A03":

        if not get_field(pv1, 45):

            raise MockADTValidationError(
                "Missing discharge timestamp"
            )

    return ReceivedADT(
        message_control_id=control_id,
        event_code=event_code,
        patient_identifier=patient_identifier,
        visit_number=visit_number,
    )


# ---------------------------------------------------------
# ACK generation
# ---------------------------------------------------------

def build_mock_ack(
    original_control_id: str,
    event_code: Optional[str],
    ack_code: str = "AA",
    message: Optional[str] = None,
) -> str:

    if ack_code not in {"AA", "AE", "AR"}:

        raise ValueError(
            "Unsupported ACK code"
        )

    if (
        not original_control_id
        or any(
            character in "|^~\\&"
            or ord(character) < 32
            for character in original_control_id
        )
    ):

        raise ValueError(
            "Invalid original message control ID"
        )

    if (
        event_code is not None
        and event_code
        not in SUPPORTED_EVENT_CODES
    ):

        raise ValueError(
            "Unsupported ACK trigger event"
        )

    timestamp = datetime.now(
        timezone.utc
    ).strftime("%Y%m%d%H%M%S%z")

    ack_control_id = uuid4().hex

    message_type = (
        f"ACK^{event_code}"
        if event_code
        else "ACK"
    )

    msh = (
        "MSH|^~\\&"
        "|MOCK_MINDRAY|HOSPITAL01"
        "|CIS|HOSPITAL01"
        f"|{timestamp}||"
        f"{message_type}"
        f"|{ack_control_id}|T|2.6"
    )

    msa = (
        f"MSA|{ack_code}"
        f"|{original_control_id}"
    )

    if message is not None:

        if any(
            character in "|^~\\&"
            or ord(character) < 32
            for character in message
        ):

            raise ValueError(
                "Unsafe ACK message text"
            )

        msa += f"|{message}"

    return msh + "\r" + msa + "\r"


# ---------------------------------------------------------
# Standalone mock TCP server
# ---------------------------------------------------------

class MockMindrayGateway:

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 2576,
        mode: str = "accept",
        ack_delay: float = 0.0,
    ):

        # This mock is deliberately local-only.

        if host != "127.0.0.1":

            raise ValueError(
                "Mock gateway must use loopback"
            )

        if not 0 <= port <= 65535:

            raise ValueError(
                "Invalid mock gateway port"
            )

        if mode not in SUPPORTED_MODES:

            raise ValueError(
                "Unsupported mock gateway mode"
            )

        if ack_delay < 0:

            raise ValueError(
                "ACK delay cannot be negative"
            )

        self.host = host
        self.port = port
        self.mode = mode
        self.ack_delay = ack_delay

        self.server = None

        self.connection_count = 0
        self.received_count = 0
        self.valid_count = 0
        self.invalid_count = 0

        self.writers = set()
        self.handlers = set()

    # -----------------------------------------------------
    # Start and stop server
    # -----------------------------------------------------

    async def start(self):

        if self.server is not None:
            return self

        self.server = await asyncio.start_server(
            self.handle_connection,
            host=self.host,
            port=self.port,
        )

        self.port = (
            self.server.sockets[0]
            .getsockname()[1]
        )

        logger.info(
            "Mock gateway listening on %s:%s "
            "(mode=%s, ack_delay=%s)",
            self.host,
            self.port,
            self.mode,
            self.ack_delay,
        )

        return self

    async def close(self):

        if self.server is not None:

            self.server.close()

            await self.server.wait_closed()

            self.server = None

        for writer in list(self.writers):

            writer.close()

        tasks = list(self.handlers)

        for task in tasks:

            task.cancel()

        if tasks:

            await asyncio.gather(
                *tasks,
                return_exceptions=True,
            )

    async def serve_forever(self):

        await self.start()

        await self.server.serve_forever()

    # -----------------------------------------------------
    # Handle a complete ADT message
    # -----------------------------------------------------

    async def handle_message(
        self,
        payload: str,
        writer: asyncio.StreamWriter,
    ) -> bool:

        self.received_count += 1

        try:

            metadata = inspect_adt_message(
                payload
            )

        except MockADTValidationError:

            self.invalid_count += 1

            logger.warning(
                "Invalid ADT message received"
            )

            # Try to correlate a rejection using
            # the original message control ID.

            msh = payload.split(
                "\r", 1
            )[0]

            if not msh.startswith("MSH|"):
                return False

            control_id = get_field(msh, 10)

            try:

                response = build_mock_ack(
                    original_control_id=control_id,
                    event_code=None,
                    ack_code="AR",
                    message="Invalid ADT structure",
                )

            except ValueError:

                # Cannot safely correlate the message.
                return False

            writer.write(
                frame_message(response)
            )

            await writer.drain()

            return True

        self.valid_count += 1

        logger.info(
            "Received ADT^%s "
            "(message_number=%s)",
            metadata.event_code,
            self.received_count,
        )

        # No patient identifiers or HL7 payloads
        # are written to normal application logs.

        if self.mode == "disconnect":

            logger.warning(
                "Simulating disconnect before ACK"
            )

            return False

        if self.mode == "timeout":

            logger.warning(
                "Simulating missing ACK"
            )

            return True

        if self.ack_delay > 0:

            await asyncio.sleep(
                self.ack_delay
            )

        ack_code = "AA"
        ack_message = None

        control_id = (
            metadata.message_control_id
        )

        if self.mode == "error":

            ack_code = "AE"

            ack_message = (
                "Simulated application error"
            )

        elif self.mode == "reject":

            ack_code = "AR"

            ack_message = (
                "Simulated application rejection"
            )

        elif self.mode == "wrong-id":

            control_id = (
                "WRONG-" + uuid4().hex
            )

        response = build_mock_ack(
            original_control_id=control_id,
            event_code=metadata.event_code,
            ack_code=ack_code,
            message=ack_message,
        )

        writer.write(
            frame_message(response)
        )

        await writer.drain()

        logger.info(
            "Sent ACK: %s",
            ack_code,
        )

        return True

    # -----------------------------------------------------
    # Handle persistent TCP connections
    # -----------------------------------------------------

    async def handle_connection(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ):

        task = asyncio.current_task()

        self.handlers.add(task)
        self.writers.add(writer)

        self.connection_count += 1

        decoder = MLLPFrameDecoder()

        logger.info(
            "Client connected "
            "(connection_number=%s)",
            self.connection_count,
        )

        try:

            while True:

                data = await reader.read(4096)

                if not data:

                    if decoder.has_partial_frame:

                        logger.warning(
                            "Connection closed with "
                            "incomplete MLLP frame"
                        )

                    break

                messages = decoder.feed(data)

                for payload in messages:

                    keep_connection = (
                        await self.handle_message(
                            payload,
                            writer,
                        )
                    )

                    if not keep_connection:
                        return

        except MLLPProtocolError:

            logger.warning(
                "Invalid MLLP frame received"
            )

        except (OSError, ConnectionError):

            logger.warning(
                "Mock connection interrupted"
            )

        finally:

            self.writers.discard(writer)

            writer.close()

            try:

                await asyncio.wait_for(
                    writer.wait_closed(),
                    timeout=2.0,
                )

            except (
                OSError,
                asyncio.TimeoutError,
            ):

                writer.transport.abort()

            finally:

                self.handlers.discard(task)

            logger.info(
                "Client disconnected"
            )


# ---------------------------------------------------------
# Command-line entry point
# ---------------------------------------------------------

async def main(args):

    gateway = MockMindrayGateway(
        port=args.port,
        mode=args.mode,
        ack_delay=args.ack_delay,
    )

    try:

        await gateway.serve_forever()

    finally:

        await gateway.close()


def cli():

    parser = argparse.ArgumentParser(
        description="Local mock Mindray ADT gateway"
    )

    parser.add_argument(
        "--port",
        type=int,
        default=2576,
    )

    parser.add_argument(
        "--mode",
        choices=sorted(SUPPORTED_MODES),
        default="accept",
    )

    parser.add_argument(
        "--ack-delay",
        type=float,
        default=0.0,
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format=(
            "%(asctime)s "
            "%(levelname)s "
            "%(message)s"
        ),
    )

    try:

        asyncio.run(main(args))

    except KeyboardInterrupt:

        logger.info(
            "Mock gateway stopped"
        )


if __name__ == "__main__":

    cli()
