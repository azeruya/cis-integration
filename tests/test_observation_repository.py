from uuid import uuid4
import asyncio
from pathlib import Path

from app.database.connection import (
    connect_to_db,
    close_db_connection,
    get_db_pool,
)
from app.integration.parser import parse_hl7_message
from app.integration.message_repository import save_incoming_message
from app.integration.observation_repository import (
    save_observation_group_and_results,
)


async def main():
    try:
        await connect_to_db()
        pool = await get_db_pool()

        file_path = (
            Path(__file__).parent.parent
            / "sample_messages"
            / "manual_oru_results.hl7"
        )

        raw_message = file_path.read_text()
        raw_message = raw_message.replace(
            "\r\n", "\r"
        ).replace("\n", "\r")

        segments = raw_message.split("\r")
        msh_fields = segments[0].split("|")

        if msh_fields[0] != "MSH" or len(msh_fields) <= 9:
            raise ValueError("Invalid MSH segment")

        test_control_id = f"MANUAL-{uuid4().hex}"
        msh_fields[9] = test_control_id
        segments[0] = "|".join(msh_fields)

        raw_message = "\r".join(segments)

        parsed_data = parse_hl7_message(raw_message)

        if parsed_data is None:
            raise ValueError("Failed to parse manual ORU message")

        async with pool.acquire() as connection:
            async with connection.transaction():

                message_result = await save_incoming_message(
                    connection,
                    raw_message,
                    parsed_data["metadata"],
                )

                print("Message result:", message_result)

                integration_message_id = message_result["message_id"]

                if message_result["status"] == "new":
                    result = await save_observation_group_and_results(
                        connection,
                        integration_message_id,
                        parsed_data,
                    )
                    print("Persistence result:", result)

                elif message_result["status"] == "duplicate":
                    print(
                        "Duplicate detected. "
                        "Skipping observation persistence."
                    )

                else:
                    raise ValueError(
                        "Conflicting message detected. "
                        "Skipping observation persistence."
                    )

                print("Integration message ID:", integration_message_id)

    finally:
        await close_db_connection()


if __name__ == "__main__":
    asyncio.run(main())
