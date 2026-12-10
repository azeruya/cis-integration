
import logging

from app.integration.handlers.oru_handler import (
    handle_oru,
)

from app.integration.obr_classifier import (
    SUPPORTED_RESULT_MESSAGE_TYPES,
    PUMP_EVENT,
    classify_obr_block,
)

from app.mapping.alarm_registry import ALARM_MESSAGE_TYPE
from app.integration.alarm_envelope import validate_alarm_message

logger = logging.getLogger(__name__)

# Separate from the R01 retrieval allowlist.
SUPPORTED_PUMP_MESSAGE_TYPES = ("ORU^R42^ORU_R01",)


def validate_pump_message(parsed_data):
    """Validate the R42 envelope, not clinical eligibility."""
    metadata = parsed_data["metadata"]
    for key in ("sending_application", "sending_facility", "message_control_id"):
        value = metadata.get(key)
        if not isinstance(value, str) or not value.strip():
            return False
    if parsed_data.get("unassociated_observations"):
        return False
    groups = parsed_data.get("observation_groups") or []
    if not groups:
        return False
    for group in groups:
        service = group["observation_group"].get(
            "universal_service_identifier_components"
        ) or {}
        if classify_obr_block(service.get("identifier"), service.get("coding_system")) != PUMP_EVENT:
            return False
        if not group.get("observations"):
            return False
    return True


async def route_message(parsed_data, raw_message):
    """
    Route incoming HL7 messages to supported handlers.

    R01 results and documented R42 pump events share transactional
    persistence with documented R40 alert messages.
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

    if message_type in SUPPORTED_PUMP_MESSAGE_TYPES:
        if not validate_pump_message(parsed_data):
            return {"status": "invalid_pump_envelope", "message_type": message_type}
        return await handle_oru(parsed_data, raw_message)

    if message_type == ALARM_MESSAGE_TYPE:
        if not validate_alarm_message(parsed_data, raw_message):
            return {"status": "invalid_alarm_envelope", "message_type": message_type}
        return await handle_oru(parsed_data, raw_message)

    logger.warning(
        "Unsupported inbound HL7 message type: %s",
        message_type,
    )

    return {
        "status": "unsupported",
        "message_type": message_type,
    }
