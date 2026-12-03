"""Listener + actual router/parser/ACK generator; ORU persistence mocked."""
import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pytest
from app.integration.listener import handle_message

FIXTURES = Path(__file__).resolve().parents[1] / "sample_messages"


def assert_ack(writer, expected, control_id):
    writer.write.assert_called_once()
    frame = writer.write.call_args.args[0]
    assert frame.startswith(b"\x0b") and frame.endswith(b"\x1c\x0d")
    segments = frame[1:-2].decode("utf-8").split("\r")
    msa = next(segment for segment in segments if segment.startswith("MSA|"))
    assert msa.split("|")[1:3] == [expected, control_id]
    writer.drain.assert_awaited_once()


def fixture_message(name):
    raw = "\r".join((FIXTURES / name).read_text().splitlines()) + "\r"
    return raw, raw.split("\r", 1)[0].split("|")[9]


def test_inbound_adt_rejected():
    raw, control_id = fixture_message("manual_adt_a01.hl7")
    writer = Mock(drain=AsyncMock())
    asyncio.run(handle_message(writer, raw))
    assert_ack(writer, "AR", control_id)


@pytest.mark.parametrize("status,expected", [("processed","AA"), ("duplicate","AA"), ("conflict","AE")])
def test_oru_ack(status, expected):
    raw, control_id = fixture_message("manual_oru_results.hl7")
    writer = Mock(drain=AsyncMock())
    with patch("app.integration.router.handle_oru", new_callable=AsyncMock) as handler:
        handler.return_value = {"status": status}
        asyncio.run(handle_message(writer, raw))
        handler.assert_awaited_once()
    assert_ack(writer, expected, control_id)


def test_oru_exception_ack():
    raw, control_id = fixture_message("manual_oru_results.hl7")
    writer = Mock(drain=AsyncMock())
    with patch("app.integration.router.handle_oru", new_callable=AsyncMock) as handler:
        handler.side_effect = RuntimeError("Synthetic persistence failure")
        asyncio.run(handle_message(writer, raw))
        handler.assert_awaited_once()
    assert_ack(writer, "AE", control_id)
