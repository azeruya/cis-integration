
import asyncio

import pytest

from app.outbound.tcp_client import (
    MindrayTCPClient,
    TCPConnectionError,
    TCPDeliveryUncertainError,
    TCPAckTimeoutError,
    TCPAckProtocolError,
)

from app.outbound.mllp import (
    MLLP_END,
    MLLPProtocolError,
    frame_message,
)


# ---------------------------------------------------------
# Synthetic ADT and ACK helpers
# ---------------------------------------------------------

def make_adt(
    control_id="TEST001",
    event_code="A01",
):

    return (
        "MSH|^~\\&|CIS|HOSPITAL01"
        "|||20261206080000+0700"
        f"||ADT^{event_code}|{control_id}"
        "|T|2.6\r"
        f"EVN|{event_code}|20261206080000+0700\r"
        "PID|||TEST-MRN-001||Dummy Patient\r"
    )


def make_ack(
    original_control_id="TEST001",
    event_code="A01",
    ack_code="AA",
):

    return (
        "MSH|^~\\&|Mindray|HOSPITAL01"
        "|CIS|HOSPITAL01"
        "|20261206080001+0700"
        f"||ACK^{event_code}|ACK001|T|2.6\r"
        f"MSA|{ack_code}|{original_control_id}\r"
    )


# ---------------------------------------------------------
# Lightweight local TCP receiver
# ---------------------------------------------------------

class LocalGateway:

    def __init__(
        self,
        ack_code="AA",
        fragmented=False,
        wrong_control_id=False,
        wrong_trigger=False,
        malformed_ack=False,
        disconnect=False,
        no_ack=False,
        extra_ack=False,
    ):

        self.ack_code = ack_code
        self.fragmented = fragmented
        self.wrong_control_id = wrong_control_id
        self.wrong_trigger = wrong_trigger
        self.malformed_ack = malformed_ack
        self.disconnect = disconnect
        self.no_ack = no_ack
        self.extra_ack = extra_ack

        self.server = None
        self.port = None

        self.connection_count = 0
        self.received_messages = []

        self.writers = set()
        self.handlers = set()

    async def start(self):

        self.server = await asyncio.start_server(
            self.handle_connection,
            host="127.0.0.1",
            port=0,
        )

        # Port 0 allows the OS to select an available port.

        self.port = (
            self.server.sockets[0]
            .getsockname()[1]
        )

        return self

    async def close(self):

        if self.server is not None:

            self.server.close()

            await self.server.wait_closed()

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

    async def handle_connection(
        self,
        reader,
        writer,
    ):

        task = asyncio.current_task()

        self.handlers.add(task)
        self.writers.add(writer)

        self.connection_count += 1

        try:

            while True:

                frame = await reader.readuntil(
                    MLLP_END
                )

                if not frame.startswith(b"\x0b"):

                    return

                payload = frame[1:-2].decode(
                    "utf-8"
                )

                self.received_messages.append(
                    payload
                )

                msh = payload.split(
                    "\r", 1
                )[0].split("|")

                control_id = msh[9]

                event_code = msh[8].split("^")[1]

                if self.disconnect:

                    return

                if self.no_ack:

                    # Wait until client disconnects.
                    await reader.read()
                    return

                if self.wrong_control_id:

                    control_id = "WRONG-ID"

                if self.wrong_trigger:

                    event_code = "A03"

                if self.malformed_ack:

                    # Valid frame but invalid HL7 ACK.

                    writer.write(
                        b"\x0bINVALID-ACK\r\x1c\r"
                    )

                    await writer.drain()

                    continue

                response = frame_message(
                    make_ack(
                        original_control_id=control_id,
                        event_code=event_code,
                        ack_code=self.ack_code,
                    )
                )

                if self.extra_ack:

                    writer.write(response + response)
                    await writer.drain()

                elif self.fragmented:

                    for byte in response:

                        writer.write(bytes([byte]))

                        await writer.drain()

                        await asyncio.sleep(0.001)

                else:

                    writer.write(response)

                    await writer.drain()

        except (
            asyncio.IncompleteReadError,
            ConnectionError,
        ):

            pass

        finally:

            self.writers.discard(writer)

            writer.close()

            try:

                await writer.wait_closed()

            except OSError:

                pass

            finally:

                self.handlers.discard(task)


# ---------------------------------------------------------
# Test execution helper
# ---------------------------------------------------------

def run_scenario(
    scenario,
    gateway_options=None,
    client_options=None,
):

    async def runner():

        gateway = LocalGateway(
            **(gateway_options or {})
        )

        await gateway.start()

        client = MindrayTCPClient(
            host="127.0.0.1",
            port=gateway.port,
            **(client_options or {}),
        )

        try:

            await asyncio.wait_for(
                scenario(client, gateway),
                timeout=10,
            )

        finally:

            await client.close()

            await gateway.close()

    asyncio.run(runner())


# ---------------------------------------------------------
# Connection tests
# ---------------------------------------------------------

def test_connect_and_close():

    async def scenario(client, gateway):

        assert client.is_connected is False

        await client.connect()

        assert client.is_connected is True

        await client.close()

        assert client.is_connected is False

    run_scenario(scenario)


def test_close_before_connect():

    async def scenario(client, gateway):

        await client.close()

        assert client.is_connected is False

    run_scenario(scenario)


def test_connection_failure():

    async def scenario():

        # Bind a socket to an available port without
        # starting a listening TCP server.

        import socket

        with socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM,
        ) as sock:

            sock.bind(("127.0.0.1", 0))

            port = sock.getsockname()[1]

            client = MindrayTCPClient(
                host="127.0.0.1",
                port=port,
                connect_timeout=0.5,
            )

            try:

                with pytest.raises(
                    TCPConnectionError
                ):

                    await client.send_message(
                        make_adt(),
                        "TEST001",
                        "A01",
                    )

                assert client.is_connected is False

            finally:

                await client.close()

    asyncio.run(scenario())


def test_context_manager():

    async def scenario(client, gateway):

        async with client:

            assert client.is_connected is True

        assert client.is_connected is False

    run_scenario(scenario)


# ---------------------------------------------------------
# Successful message delivery
# ---------------------------------------------------------

def test_send_message_and_receive_ack():

    async def scenario(client, gateway):

        payload = make_adt()

        ack = await client.send_message(
            payload,
            "TEST001",
            "A01",
        )

        assert ack.accepted is True

        assert ack.ack_code == "AA"

        assert ack.message_control_id == (
            "TEST001"
        )

        assert gateway.received_messages == [
            payload
        ]

        assert client.is_connected is True

    run_scenario(scenario)


def test_reuse_persistent_connection():

    async def scenario(client, gateway):

        messages = [
            ("TEST001", "A01"),
            ("TEST002", "A02"),
            ("TEST003", "A03"),
        ]

        for control_id, event_code in messages:

            ack = await client.send_message(
                make_adt(
                    control_id,
                    event_code,
                ),
                control_id,
                event_code,
            )

            assert ack.accepted is True

            assert ack.message_control_id == (
                control_id
            )

        assert gateway.connection_count == 1

        assert len(
            gateway.received_messages
        ) == 3

    run_scenario(scenario)


def test_receive_fragmented_ack():

    async def scenario(client, gateway):

        ack = await client.send_message(
            make_adt(),
            "TEST001",
            "A01",
        )

        assert ack.accepted is True

    run_scenario(
        scenario,
        gateway_options={
            "fragmented": True,
        },
        client_options={
            "read_size": 1,
        },
    )


@pytest.mark.parametrize(
    "ack_code",
    ["AE", "AR"],
)
def test_receive_negative_ack(ack_code):

    async def scenario(client, gateway):

        ack = await client.send_message(
            make_adt(),
            "TEST001",
            "A01",
        )

        assert ack.ack_code == ack_code

        assert ack.accepted is False

        assert ack.message_control_id == (
            "TEST001"
        )

        assert len(
            gateway.received_messages
        ) == 1

    run_scenario(
        scenario,
        gateway_options={
            "ack_code": ack_code,
        },
    )


# ---------------------------------------------------------
# Failure and uncertainty tests
# ---------------------------------------------------------

def test_ack_timeout():

    async def scenario(client, gateway):

        with pytest.raises(
            TCPAckTimeoutError
        ):

            await client.send_message(
                make_adt(),
                "TEST001",
                "A01",
            )

        assert client.is_connected is False

        # Server received the message, but the client
        # did not receive an acknowledgement.

        assert len(
            gateway.received_messages
        ) == 1

    run_scenario(
        scenario,
        gateway_options={
            "no_ack": True,
        },
        client_options={
            "ack_timeout": 0.5,
        },
    )


def test_disconnect_before_ack():

    async def scenario(client, gateway):

        with pytest.raises(
            TCPDeliveryUncertainError
        ):

            await client.send_message(
                make_adt(),
                "TEST001",
                "A01",
            )

        assert client.is_connected is False

        assert len(
            gateway.received_messages
        ) == 1

    run_scenario(
        scenario,
        gateway_options={
            "disconnect": True,
        },
    )


@pytest.mark.parametrize(
    "gateway_options",
    [
        {"wrong_control_id": True},
        {"wrong_trigger": True},
        {"malformed_ack": True},
    ],
)
def test_reject_invalid_ack(gateway_options):

    async def scenario(client, gateway):

        with pytest.raises(
            TCPAckProtocolError
        ):

            await client.send_message(
                make_adt(),
                "TEST001",
                "A01",
            )

        assert client.is_connected is False

        assert len(
            gateway.received_messages
        ) == 1

    run_scenario(
        scenario,
        gateway_options=gateway_options,
    )


def test_reconnect_after_explicit_close():

    async def scenario(client, gateway):

        first_ack = await client.send_message(
            make_adt("TEST001", "A01"),
            "TEST001",
            "A01",
        )

        assert first_ack.accepted is True

        await client.close()

        second_ack = await client.send_message(
            make_adt("TEST002", "A02"),
            "TEST002",
            "A02",
        )

        assert second_ack.accepted is True

        assert gateway.connection_count == 2

    run_scenario(scenario)


# ---------------------------------------------------------
# Concurrency protection
# ---------------------------------------------------------

def test_concurrent_message_calls():

    async def scenario(client, gateway):

        results = await asyncio.gather(

            client.send_message(
                make_adt("TEST001", "A01"),
                "TEST001",
                "A01",
            ),

            client.send_message(
                make_adt("TEST002", "A02"),
                "TEST002",
                "A02",
            ),

            client.send_message(
                make_adt("TEST003", "A03"),
                "TEST003",
                "A03",
            ),
        )

        assert [
            ack.message_control_id
            for ack in results
        ] == [
            "TEST001",
            "TEST002",
            "TEST003",
        ]

        assert all(
            ack.accepted
            for ack in results
        )

        assert gateway.connection_count == 1

        assert len(
            gateway.received_messages
        ) == 3

    run_scenario(
        scenario,
        gateway_options={
            "fragmented": True,
        },
    )


def test_cancel_exchange_closes_connection():

    async def scenario(client, gateway):

        task = asyncio.create_task(
            client.send_message(
                make_adt(),
                "TEST001",
                "A01",
            )
        )

        # Wait until the gateway has actually received
        # the message before cancelling the exchange.

        while not gateway.received_messages:

            await asyncio.sleep(0.01)

        task.cancel()

        with pytest.raises(
            asyncio.CancelledError
        ):

            await task

        assert client.is_connected is False

    run_scenario(
        scenario,
        gateway_options={
            "no_ack": True,
        },
    )


# ---------------------------------------------------------
# Outbound validation before transmission
# ---------------------------------------------------------

def test_reject_outbound_control_id_mismatch():

    async def scenario(client, gateway):

        with pytest.raises(
            ValueError,
            match="control ID mismatch",
        ):

            await client.send_message(
                make_adt("TEST001"),
                "TEST999",
                "A01",
            )

        assert gateway.connection_count == 0

    run_scenario(scenario)


def test_reject_outbound_event_type_mismatch():

    async def scenario(client, gateway):

        with pytest.raises(
            ValueError,
            match="message type mismatch",
        ):

            await client.send_message(
                make_adt("TEST001", "A01"),
                "TEST001",
                "A02",
            )

        assert gateway.connection_count == 0

    run_scenario(scenario)


def test_reject_invalid_outbound_payload():

    async def scenario(client, gateway):

        with pytest.raises(
            MLLPProtocolError
        ):

            await client.send_message(
                "INVALID",
                "TEST001",
                "A01",
            )

        assert gateway.connection_count == 0

    run_scenario(scenario)


def test_reject_unsupported_event_type():

    async def scenario(client, gateway):

        with pytest.raises(
            ValueError,
            match="Unsupported outbound ADT event",
        ):

            await client.send_message(
                make_adt("TEST001", "A99"),
                "TEST001",
                "A99",
            )

        assert gateway.connection_count == 0

    run_scenario(scenario)


# ---------------------------------------------------------
# Configuration validation
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "options",
    [
        {"host": ""},
        {"port": 0},
        {"port": 65536},
        {"connect_timeout": 0},
        {"ack_timeout": 0},
        {"read_size": 0},
        {"close_timeout": 0},
    ],
)
def test_reject_invalid_configuration(options):

    config = {
        "host": "127.0.0.1",
        "port": 2576,
    }

    config.update(options)

    with pytest.raises(ValueError):

        MindrayTCPClient(**config)
