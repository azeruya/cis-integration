
import logging

from app.integration.handlers.oru_handler import (
    handle_oru,
)

from app.integration.obr_classifier import (
    SUPPORTED_RESULT_MESSAGE_TYPES,
)

logger = logging.getLogger(__name__)


async def route_message(parsed_data, raw_message):
    """
    Route incoming HL7 messages to supported handlers.

    Currently, only ORU R01 result messages are supported.

    Alert and pump-event messages require dedicated
    handlers and acknowledgement behavior.
    """

    if parsed_data is None:
        logger.error("Cannot route an invalid message")
        return None

    message_type = parsed_data["metadata"]["message_type"]

    if message_type in SUPPORTED_RESULT_MESSAGE_TYPES:

        return await handle_oru(
            parsed_data,
            raw_message,
        )

    logger.warning(
        "Unsupported inbound HL7 message type: %s",
        message_type,
    )

    return {
        "status": "unsupported",
        "message_type": message_type,
    }
