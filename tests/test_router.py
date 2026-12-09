import asyncio
import pytest
from unittest.mock import AsyncMock, patch

from app.integration.router import route_message


def test_route_oru_message():
    parsed_data = {
        "metadata": {
            "message_type": "ORU^R01^ORU_R01"
        }
    }

    raw_message = "sample ORU message"

    expected = {
        "status": "processed",
        "observation_count": 2,
    }

    with patch(
        "app.integration.router.handle_oru",
        new_callable=AsyncMock,
    ) as mock_handler:

        mock_handler.return_value = expected

        result = asyncio.run(
            route_message(parsed_data, raw_message)
        )

        assert result == expected

        mock_handler.assert_awaited_once_with(
            parsed_data,
            raw_message,
        )


def test_route_adt_a01_message():
    parsed_data = {
        "metadata": {
            "message_type": "ADT^A01"
        }
    }

    result = asyncio.run(
        route_message(parsed_data, "sample ADT")
    )

    assert result["status"] == "unsupported"
    assert result["message_type"] == "ADT^A01"


def test_route_unsupported_message():
    parsed_data = {
        "metadata": {
            "message_type": "XYZ^R01"
        }
    }

    result = asyncio.run(
        route_message(parsed_data, "sample message")
    )

    assert result["status"] == "unsupported"


def test_route_invalid_message():
    result = asyncio.run(
        route_message(None, "")
    )

    assert result is None


@pytest.mark.parametrize(
    "message_type",
    [
        "ORU^R40^ORU_R40",
        "ORU^R42^ORU_R01",
        "ORU^R99",
        "ORU",
    ],
)
def test_unimplemented_oru_types_are_not_routed(
    message_type,
):

    parsed_data = {
        "metadata": {
            "message_type": message_type,
        }
    }

    with patch(
        "app.integration.router.handle_oru",
        new_callable=AsyncMock,
    ) as mock_handler:

        result = asyncio.run(
            route_message(
                parsed_data,
                "sample message",
            )
        )

        assert result["status"] == "unsupported"

        assert result["message_type"] == message_type

        mock_handler.assert_not_awaited()


def test_short_r01_message_type_is_supported():

    parsed_data = {
        "metadata": {
            "message_type": "ORU^R01",
        }
    }

    with patch(
        "app.integration.router.handle_oru",
        new_callable=AsyncMock,
    ) as mock_handler:

        mock_handler.return_value = {
            "status": "processed",
        }

        result = asyncio.run(
            route_message(
                parsed_data,
                "sample message",
            )
        )

        assert result["status"] == "processed"

        mock_handler.assert_awaited_once_with(
            parsed_data,
            "sample message",
        )
