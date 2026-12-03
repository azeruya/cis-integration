import logging

from app.integration.handlers.oru_handler import handle_oru

logger = logging.getLogger(__name__)


async def route_message(parsed_data, raw_message):
    """
    Route incoming HL7 messages to supported handlers.

    This listener receives ORU messages from Mindray.
    SIMRS ADT events are received through the separate HTTP API.
    """

    if parsed_data is None:
        logger.error("Cannot route an invalid message")
        return None

    message_type = parsed_data["metadata"]["message_type"]

    if message_type.startswith("ORU"):
        return await handle_oru(parsed_data, raw_message)

    logger.warning(
        "Unsupported inbound HL7 message type: %s",
        message_type,
    )

    return {
        "status": "unsupported",
        "message_type": message_type,
    }