
import asyncio
from pathlib import Path

from app.database.connection import (
    connect_to_db,
    close_db_connection,
)

from app.integration.parser import parse_hl7_message
from app.integration.message_repository import save_incoming_message
from app.integration.observation_repository import (
    save_observation_group_and_results,
)



async def main():
    await connect_to_db()

    try:
        file_path = (
            Path(__file__).parent.parent
            / "sample_messages"
            / "manual_oru_results.hl7"
        )

        raw_message = file_path.read_text()
        parsed_data = parse_hl7_message(raw_message)

        if parsed_data is None:
            raise ValueError("Failed to parse manual ORU message")

        message_result = await save_incoming_message(
            raw_message,
            parsed_data["metadata"],
        )

        print("Message result:", message_result)

        integration_message_id = message_result["message_id"]

        if message_result["status"] == "new":
            result = await save_observation_group_and_results(
                integration_message_id,
                parsed_data
            )
            print("Persistence result:", result)

        elif message_result["status"] == "duplicate":
            print("Duplicate detected. Skipping observation persistence.")

        else:
            raise ValueError(
                "Conflicting message detected. Skipping observation persistence."
            )

        print("Integration message ID:", integration_message_id)

    finally:
        await close_db_connection()


if __name__ == "__main__":
    asyncio.run(main())
