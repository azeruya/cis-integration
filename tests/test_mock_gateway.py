
import asyncio
from copy import deepcopy

import pytest

from app.outbound.adt_builder import (
    build_adt_message,
)

from app.outbound.ack_parser import (
    parse_ack,
)

from app.outbound.tcp_client import (
    MindrayTCPClient,
    TCPAckTimeoutError,
    TCPAckProtocolError,
    TCPDeliveryUncertainError,
)

from app.outbound.mock_gateway import (
    MockMindrayGateway,
    MockADTValidationError,
    inspect_adt_message,
    build_mock_ack,
)


# ---------------------------------------------------------
# Synthetic canonical event snapshots
# ---------------------------------------------------------

def make_snapshot(
    event_type="ADMISSION",
):

    admitted_at = (
        "2026-12-06T08:00:00+07:00"
    )

    snapshot = {

        "snapshot_version": 1,

        "event": {
            "event_id": "MOCK-EVENT-001",
            "event_type": event_type,
            "occurred_at": admitted_at,
            "source_system": "SIMRS",
            "facility_code": "HOSPITAL01",
        },

        "patient": {
            "patient_id": "patient-001",
            "identifier_value": "MOCK-MRN-001",
            "assigning_authority": "HOSPITAL01",
            "identifier_type": "PI",
            "display_name": "Dummy Mock Patient",
            "date_of_birth": "2000-05-20",
            "administrative_sex": "M",
        },

        "admission": {
            "admission_id": "admission-001",
            "patient_id": "patient-001",
            "external_visit_id": "MOCK-REG-001",
            "status": "active",
            "admitted_at": admitted_at,
            "discharged_at": None,
            "source_system": "SIMRS",
            "facility_code": "HOSPITAL01",
        },

        "location": {
            "admission_location_id": "location-001",
            "admission_id": "admission-001",
            "facility_code": "HOSPITAL01",
            "department_code": "ICU",
            "room_code": "ICU01",
            "bed_code": "BED03",
            "start_at": admitted_at,
            "end_at": None,
        },

        "previous_location": None,
    }

    if event_type == "TRANSFER":

        transferred_at = (
            "2026-12-06T10:00:00+07:00"
        )

        snapshot["event"]["occurred_at"] = (
            transferred_at
        )

        previous = deepcopy(
            snapshot["location"]
        )

        previous["end_at"] = transferred_at

        snapshot["previous_location"] = (
            previous
        )

        snapshot["location"].update({
            "admission_location_id": "location-002",
            "bed_code": "BED05",
            "start_at": transferred_at,
        })

    elif event_type == "DISCHARGE":

        discharged_at = (
            "2026-12-06T15:00:00+07:00"
        )

        snapshot["event"]["occurred_at"] = (
            discharged_at
        )

        snapshot["admission"].update({
            "status": "discharged",
            "discharged_at": discharged_at,
        })

        snapshot["location"]["end_at"] = (
            discharged_at
        )

    elif event_type == "PATIENT_UPDATE":

        snapshot["event"]["occurred_at"] = (
            "2026-12-06T11:00:00+07:00"
        )

        snapshot["patient"]["display_name"] = (
            "Updated Dummy Patient"
        )

        snapshot["admission"] = None
        snapshot["location"] = None

    return snapshot


def make_payload(
    event_type="ADMISSION",
    control_id="MOCK001",
):

    return build_adt_message(
        snapshot=make_snapshot(event_type),
        message_control_id=control_id,
    )


# ---------------------------------------------------------
# Local gateway and client test helper
# ---------------------------------------------------------

def run_scenario(
    scenario,
    mode="accept",
    ack_delay=0.0,
    ack_timeout=2.0,
):

    async def runner():

        gateway = MockMindrayGateway(
            port=0,
            mode=mode,
            ack_delay=ack_delay,
        )

        await gateway.start()

        client = MindrayTCPClient(
            host="127.0.0.1",
            port=gateway.port,
            ack_timeout=ack_timeout,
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
# ADT inspection tests
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "event_type,event_code",
    [
        ("ADMISSION", "A01"),
        ("TRANSFER", "A02"),
        ("DISCHARGE", "A03"),
        ("PATIENT_UPDATE", "A08"),
    ],
)
def test_inspect_generated_adt(
    event_type,
    event_code,
):

    payload = make_payload(event_type)

    metadata = inspect_adt_message(
        payload
    )

    assert metadata.event_code == (
        event_code
    )

    assert metadata.message_control_id == (
        "MOCK001"
    )

    assert metadata.patient_identifier == (
        "MOCK-MRN-001"
    )

    if event_type == "PATIENT_UPDATE":

        assert metadata.visit_number is None

    else:

        assert metadata.visit_number == (
            "MOCK-REG-001"
        )


def test_reject_missing_pv1():

    payload = make_payload()

    segments = payload.rstrip("\r").split(
        "\r"
    )

    invalid_payload = "\r".join(
        segments[:3]
    ) + "\r"

    with pytest.raises(
        MockADTValidationError,
        match="PV1 segment is required",
    ):

        inspect_adt_message(
            invalid_payload
        )


def test_reject_wrong_evn_code():

    payload = make_payload()

    invalid_payload = payload.replace(
        "EVN|A01|",
        "EVN|A02|",
    )

    with pytest.raises(
        MockADTValidationError,
        match="EVN event code mismatch",
    ):

        inspect_adt_message(
            invalid_payload
        )


def test_reject_missing_visit_number():

    payload = make_payload().replace(
        "MOCK-REG-001",
        "",
    )

    with pytest.raises(
        MockADTValidationError,
        match="Missing visit number",
    ):

        inspect_adt_message(payload)


def test_reject_missing_patient_identifier():

    payload = make_payload().replace(
        "MOCK-MRN-001",
        "",
    )

    with pytest.raises(
        MockADTValidationError,
        match="Missing patient identifier",
    ):

        inspect_adt_message(payload)


def test_reject_missing_discharge_timestamp():

    payload = make_payload("DISCHARGE")

    segments = payload.rstrip("\r").split(
        "\r"
    )

    pv1 = segments[-1].split("|")

    pv1[45] = ""

    segments[-1] = "|".join(pv1)

    invalid_payload = "\r".join(
        segments
    ) + "\r"

    with pytest.raises(
        MockADTValidationError,
        match="Missing discharge timestamp",
    ):

        inspect_adt_message(
            invalid_payload
        )


# ---------------------------------------------------------
# ACK generation tests
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "code",
    ["AA", "AE", "AR"],
)
def test_build_mock_ack(code):

    payload = build_mock_ack(
        original_control_id="MOCK001",
        event_code="A01",
        ack_code=code,
    )

    ack = parse_ack(payload)

    assert ack.ack_code == code

    assert ack.message_control_id == (
        "MOCK001"
    )

    assert ack.trigger_event == "A01"


def test_ack_without_trigger():

    payload = build_mock_ack(
        original_control_id="MOCK001",
        event_code=None,
        ack_code="AR",
    )

    ack = parse_ack(payload)

    assert ack.trigger_event is None

    assert ack.ack_code == "AR"


# ---------------------------------------------------------
# End-to-end builder and TCP client tests
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "event_type,event_code",
    [
        ("ADMISSION", "A01"),
        ("TRANSFER", "A02"),
        ("DISCHARGE", "A03"),
        ("PATIENT_UPDATE", "A08"),
    ],
)
def test_send_generated_message(
    event_type,
    event_code,
):

    async def scenario(client, gateway):

        ack = await client.send_message(
            make_payload(event_type),
            "MOCK001",
            event_code,
        )

        assert ack.accepted is True

        assert gateway.received_count == 1

        assert gateway.valid_count == 1

        assert gateway.invalid_count == 0

    run_scenario(scenario)


def test_multiple_events_one_connection():

    async def scenario(client, gateway):

        events = [
            ("ADMISSION", "A01"),
            ("TRANSFER", "A02"),
            ("PATIENT_UPDATE", "A08"),
            ("DISCHARGE", "A03"),
        ]

        for index, event in enumerate(
            events, start=1
        ):

            event_type, event_code = event

            control_id = f"MOCK{index:03d}"

            payload = make_payload(
                event_type,
                control_id,
            )

            ack = await client.send_message(
                payload,
                control_id,
                event_code,
            )

            assert ack.accepted is True

        assert gateway.connection_count == 1

        assert gateway.received_count == 4

        assert gateway.valid_count == 4

    run_scenario(scenario)


def test_invalid_message_returns_rejection():

    async def scenario(client, gateway):

        payload = make_payload().replace(
            "MOCK-REG-001",
            "",
        )

        ack = await client.send_message(
            payload,
            "MOCK001",
            "A01",
        )

        assert ack.ack_code == "AR"

        assert ack.accepted is False

        assert gateway.invalid_count == 1

        assert gateway.valid_count == 0

    run_scenario(scenario)


# ---------------------------------------------------------
# Simulated failure scenarios
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "mode,expected_code",
    [
        ("error", "AE"),
        ("reject", "AR"),
    ],
)
def test_simulated_negative_ack(
    mode,
    expected_code,
):

    async def scenario(client, gateway):

        ack = await client.send_message(
            make_payload(),
            "MOCK001",
            "A01",
        )

        assert ack.ack_code == expected_code

        assert ack.accepted is False

    run_scenario(
        scenario,
        mode=mode,
    )


def test_simulated_wrong_control_id():

    async def scenario(client, gateway):

        with pytest.raises(
            TCPAckProtocolError
        ):

            await client.send_message(
                make_payload(),
                "MOCK001",
                "A01",
            )

        assert client.is_connected is False

        assert gateway.received_count == 1

    run_scenario(
        scenario,
        mode="wrong-id",
    )


def test_simulated_missing_ack():

    async def scenario(client, gateway):

        with pytest.raises(
            TCPAckTimeoutError
        ):

            await client.send_message(
                make_payload(),
                "MOCK001",
                "A01",
            )

        assert gateway.received_count == 1

        assert client.is_connected is False

    run_scenario(
        scenario,
        mode="timeout",
        ack_timeout=0.3,
    )


def test_simulated_disconnect():

    async def scenario(client, gateway):

        with pytest.raises(
            TCPDeliveryUncertainError
        ):

            await client.send_message(
                make_payload(),
                "MOCK001",
                "A01",
            )

        assert gateway.received_count == 1

        assert client.is_connected is False

    run_scenario(
        scenario,
        mode="disconnect",
    )


def test_delayed_ack_within_timeout():

    async def scenario(client, gateway):

        ack = await client.send_message(
            make_payload(),
            "MOCK001",
            "A01",
        )

        assert ack.accepted is True

    run_scenario(
        scenario,
        ack_delay=0.1,
        ack_timeout=2.0,
    )


def test_delayed_ack_exceeds_timeout():

    async def scenario(client, gateway):

        with pytest.raises(
            TCPAckTimeoutError
        ):

            await client.send_message(
                make_payload(),
                "MOCK001",
                "A01",
            )

        assert client.is_connected is False

    run_scenario(
        scenario,
        ack_delay=1.0,
        ack_timeout=0.2,
    )


# ---------------------------------------------------------
# Configuration safety
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "options",
    [
        {"host": "0.0.0.0"},
        {"port": -1},
        {"port": 65536},
        {"mode": "unknown"},
        {"ack_delay": -1},
    ],
)
def test_invalid_gateway_configuration(
    options,
):

    with pytest.raises(ValueError):

        MockMindrayGateway(**options)
