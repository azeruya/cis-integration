import logging

from app.integration.handlers.oru_handler import handle_oru
from app.integration.handlers.adt_handler import handle_adt

logger = logging.getLogger(__name__)


async def route_message(parsed_data, raw_message):
    """
    Route a parsed HL7 message to its appropriate handler.
    """

    if parsed_data is None:
        logger.error("Cannot route an invalid message")
        return None

    message_type = parsed_data["metadata"]["message_type"]

    if message_type.startswith("ORU"):
        return await handle_oru(parsed_data, raw_message)

    elif message_type.startswith("ADT"):
        # Keep the existing synchronous ADT handler for now.
        return handle_adt(parsed_data)

    else:
        logger.warning("Unsupported message type: %s", message_type)

        return {
            "status": "unsupported",
            "message_type": message_type,
        }
