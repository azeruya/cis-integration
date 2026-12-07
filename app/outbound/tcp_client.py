
import asyncio

from typing import Optional

from app.outbound.mllp import (
    frame_message,
    MLLPFrameDecoder,
    MLLPProtocolError,
)

from app.outbound.ack_parser import (
    ADTAcknowledgement,
    ACKParseError,
    ACKCorrelationError,
    parse_ack,
    correlate_ack,
)


# ---------------------------------------------------------
# Exceptions
# ---------------------------------------------------------

class TCPClientError(RuntimeError):
    pass


class TCPConnectionError(TCPClientError):
    """
    Connection could not be established.

    The current message has not been transmitted.
    """
    pass


class TCPDeliveryUncertainError(TCPClientError):
    """
    Transmission was attempted, but a valid correlated
    acknowledgement was not received.

    The receiver may or may not have processed the message.
    """
    pass


class TCPAckTimeoutError(TCPDeliveryUncertainError):
    pass


class TCPAckProtocolError(TCPDeliveryUncertainError):
    pass


# ---------------------------------------------------------
# Persistent outbound TCP client
# ---------------------------------------------------------

class MindrayTCPClient:

    def __init__(
        self,
        host: str,
        port: int,
        connect_timeout: float = 5.0,
        ack_timeout: float = 10.0,
        read_size: int = 4096,
        close_timeout: float = 2.0,
    ):

        if not isinstance(host, str) or not host.strip():
            raise ValueError("Host is required")

        if not 1 <= port <= 65535:
            raise ValueError("Invalid TCP port")

        if connect_timeout <= 0:
            raise ValueError(
                "Connect timeout must be positive"
            )

        if ack_timeout <= 0:
            raise ValueError(
                "ACK timeout must be positive"
            )

        if read_size <= 0:
            raise ValueError(
                "Read size must be positive"
            )

        if close_timeout <= 0:
            raise ValueError(
                "Close timeout must be positive"
            )

        self.host = host
        self.port = port

        self.connect_timeout = connect_timeout
        self.ack_timeout = ack_timeout
        self.read_size = read_size
        self.close_timeout = close_timeout

        self._reader: Optional[
            asyncio.StreamReader
        ] = None

        self._writer: Optional[
            asyncio.StreamWriter
        ] = None

        self._decoder = MLLPFrameDecoder()

        # Only one connection operation or message
        # exchange can run at a time.
        self._operation_lock = asyncio.Lock()

    # -----------------------------------------------------
    # Connection state
    # -----------------------------------------------------

    @property
    def is_connected(self) -> bool:

        return (
            self._reader is not None
            and self._writer is not None
            and not self._writer.is_closing()
            and not self._reader.at_eof()
        )

    # -----------------------------------------------------
    # Connect
    # -----------------------------------------------------

    async def connect(self):

        async with self._operation_lock:
            await self._connect()

    async def _connect(self):

        if self.is_connected:
            return

        await self._close_connection()

        try:

            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(
                    self.host,
                    self.port,
                ),
                timeout=self.connect_timeout,
            )

        except (OSError, asyncio.TimeoutError) as exc:

            raise TCPConnectionError(
                "Unable to connect to Mindray gateway"
            ) from exc

        self._reader = reader
        self._writer = writer

        self._decoder.reset()

    # -----------------------------------------------------
    # Disconnect
    # -----------------------------------------------------

    async def close(self):

        async with self._operation_lock:
            await self._close_connection()

    async def _close_connection(self):

        writer = self._writer

        self._reader = None
        self._writer = None

        self._decoder.reset()

        if writer is None:
            return

        writer.close()

        try:

            await asyncio.wait_for(
                writer.wait_closed(),
                timeout=self.close_timeout,
            )

        except (OSError, asyncio.TimeoutError):

            writer.transport.abort()

        except asyncio.CancelledError:

            writer.transport.abort()
            raise

    # -----------------------------------------------------
    # Read one complete acknowledgement
    # -----------------------------------------------------

    async def _receive_ack(
        self,
        expected_control_id: str,
        expected_event_code: str,
    ) -> ADTAcknowledgement:

        if self._reader is None:
            raise TCPDeliveryUncertainError(
                "TCP reader is unavailable"
            )

        while True:

            data = await self._reader.read(
                self.read_size
            )

            if not data:

                raise TCPDeliveryUncertainError(
                    "Connection closed before ACK"
                )

            messages = self._decoder.feed(data)

            if not messages:
                continue

            # This client permits only one outstanding
            # request and one response per exchange.

            if (
                len(messages) != 1
                or self._decoder.has_partial_frame
            ):

                raise TCPAckProtocolError(
                    "Unexpected additional response data"
                )

            ack = parse_ack(messages[0])

            return correlate_ack(
                ack,
                expected_control_id=(
                    expected_control_id
                ),
                expected_event_code=(
                    expected_event_code
                ),
            )

    # -----------------------------------------------------
    # Validate outbound ADT header
    # -----------------------------------------------------

    @staticmethod
    def _validate_outbound_header(
        payload: str,
        expected_control_id: str,
        expected_event_code: str,
    ):

        if (
            not isinstance(expected_control_id, str)
            or not expected_control_id.strip()
        ):

            raise ValueError(
                "Expected control ID is required"
            )

        if expected_event_code not in {
            "A01",
            "A02",
            "A03",
            "A08",
        }:

            raise ValueError(
                "Unsupported outbound ADT event"
            )

        msh = payload.split("\r", 1)[0].split("|")

        if len(msh) <= 9:

            raise ValueError(
                "Incomplete outbound MSH segment"
            )

        expected_message_type = (
            f"ADT^{expected_event_code}"
        )

        if msh[8] != expected_message_type:

            raise ValueError(
                "Outbound message type mismatch"
            )

        if msh[9] != expected_control_id:

            raise ValueError(
                "Outbound message control ID mismatch"
            )

    # -----------------------------------------------------
    # Send one framed message and receive its ACK
    # -----------------------------------------------------

    async def _exchange(
        self,
        framed_payload: bytes,
        expected_control_id: str,
        expected_event_code: str,
    ) -> ADTAcknowledgement:

        if self._writer is None:

            raise TCPConnectionError(
                "TCP writer is unavailable"
            )

        self._writer.write(framed_payload)

        await self._writer.drain()

        return await self._receive_ack(
            expected_control_id,
            expected_event_code,
        )

    async def send_message(
        self,
        payload: str,
        expected_control_id: str,
        expected_event_code: str,
    ) -> ADTAcknowledgement:

        """
        Send one ADT message and wait for a correlated ACK.

        No database updates.
        No automatic delivery retries.
        """

        # Validate before attempting a network operation.

        framed_payload = frame_message(payload)

        self._validate_outbound_header(
            payload,
            expected_control_id,
            expected_event_code,
        )

        async with self._operation_lock:

            # A connection failure at this point means
            # this message has not been sent.

            await self._connect()

            # From this point onwards, delivery must be
            # considered uncertain if the exchange fails.

            try:

                ack = await asyncio.wait_for(
                    self._exchange(
                        framed_payload,
                        expected_control_id,
                        expected_event_code,
                    ),
                    timeout=self.ack_timeout,
                )

                return ack

            except asyncio.TimeoutError as exc:

                await self._close_connection()

                raise TCPAckTimeoutError(
                    "Timed out waiting for ADT acknowledgement"
                ) from exc

            except (
                MLLPProtocolError,
                ACKParseError,
                ACKCorrelationError,
            ) as exc:

                await self._close_connection()

                raise TCPAckProtocolError(
                    "Invalid or uncorrelated acknowledgement"
                ) from exc

            except TCPDeliveryUncertainError:

                await self._close_connection()
                raise

            except OSError as exc:

                await self._close_connection()

                raise TCPDeliveryUncertainError(
                    "TCP connection failed during message exchange"
                ) from exc

            except asyncio.CancelledError:

                await self._close_connection()
                raise

            except Exception:

                await self._close_connection()
                raise

    # -----------------------------------------------------
    # Async context manager support
    # -----------------------------------------------------

    async def __aenter__(self):

        await self.connect()

        return self

    async def __aexit__(
        self,
        exc_type,
        exc_value,
        traceback,
    ):

        await self.close()
