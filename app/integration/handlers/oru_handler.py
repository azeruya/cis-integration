import logging

from app.database.connection import get_db_pool
from app.integration.message_repository import (
    save_incoming_message,
    mark_message_processed,
)
from app.integration.observation_repository import (
    save_observation_group_and_results,
)
from app.integration.patient_matching import (
    match_and_update_observation_groups,
)

logger = logging.getLogger(__name__)


async def handle_oru(parsed_data, raw_message):
    """
    Persist an incoming ORU message and all its OBR/OBX records.

    The integration message and its observations are saved in one
    database transaction.
    """

    metadata = parsed_data["metadata"]
    patient = parsed_data.get("patient") or {}

    pool = await get_db_pool()

    async with pool.acquire() as connection:
        async with connection.transaction():

            message_result = await save_incoming_message(
                connection,
                raw_message,
                metadata,
            )

            message_status = message_result["status"]
            message_id = message_result["message_id"]

            # An identical retransmission has already been stored.
            # Do not insert its observations again.
            if message_status == "duplicate":
                logger.info(
                    "Duplicate ORU message %s; skipping persistence",
                    metadata.get("message_control_id"),
                )

                return {
                    "status": "duplicate",
                    "message_type": metadata.get("message_type"),
                    "message_id": message_id,
                    "observation_count": 0,
                }

            # Same sender identity and MSH-10, but different payload.
            # The repository has marked the existing message for review.
            if message_status == "conflict":
                logger.error(
                    "Conflicting ORU message %s; reconciliation required",
                    metadata.get("message_control_id"),
                )

                return {
                    "status": "conflict",
                    "message_type": metadata.get("message_type"),
                    "message_id": message_id,
                    "observation_count": 0,
                }

            # This is a new message. Save all OBR groups and OBX records.
            observation_result = await save_observation_group_and_results(
                connection,
                message_id,
                parsed_data
            )

            # -------------------------------------------------
            # Match patient and admission
            # -------------------------------------------------

            matching_result = None

            if observation_result["observation_group_ids"]:
                matching_result = await match_and_update_observation_groups(
                    connection,
                    observation_result["observation_group_ids"],
                    patient,
                )

            # -------------------------------------------------
            # Mark message as processed
            # -------------------------------------------------

            await mark_message_processed(connection, message_id)

    # The transaction has committed successfully at this point.
    logger.info(
        "Processed ORU message %s for patient %s: "
        "%d OBR group(s), %d observation(s)",
        metadata.get("message_control_id"),
        patient.get("patient_id"),
        observation_result["group_count"],
        observation_result["observation_count"],
    )


    return {
        "status": "processed",
        "message_type": metadata.get("message_type"),
        "message_id": message_id,
        "observation_group_count": observation_result["group_count"],
        "observation_count": observation_result["observation_count"],
        "matching": matching_result,
    }
