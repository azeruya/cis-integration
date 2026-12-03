
import asyncio
from pathlib import Path
from uuid import uuid4

from app.database.connection import (
    connect_to_db,
    close_db_connection,
    get_db_pool,
)
from app.integration.parser import parse_hl7_message
from app.integration.handlers.oru_handler import handle_oru


async def main():
    try:
        await connect_to_db()

        file_path = (
            Path(__file__).parent.parent
            / "sample_messages"
            / "manual_oru_results.hl7"
        )

        raw_message = file_path.read_text()
        raw_message = raw_message.replace(
            "\r\n", "\r"
        ).replace("\n", "\r")

        # Assign a unique MSH-10 for this test run.
        segments = raw_message.split("\r")
        msh_fields = segments[0].split("|")

        if msh_fields[0] != "MSH" or len(msh_fields) <= 9:
            raise ValueError("Invalid MSH segment")

        test_control_id = f"HANDLER-{uuid4().hex}"
        msh_fields[9] = test_control_id
        segments[0] = "|".join(msh_fields)

        raw_message = "\r".join(segments)

        parsed_data = parse_hl7_message(raw_message)

        if parsed_data is None:
            raise ValueError("HL7 parsing failed")

        print("Test MSH-10:", test_control_id)

        # First submission: should process successfully.
        first_result = await handle_oru(parsed_data, raw_message)
        print("First submission:", first_result)

        assert first_result["status"] == "processed"
        assert first_result["observation_group_count"] == 1
        assert first_result["observation_count"] == 20

        # Second submission: should be identified as a duplicate.
        second_result = await handle_oru(parsed_data, raw_message)
        print("Second submission:", second_result)

        assert second_result["status"] == "duplicate"

        # Verify the committed database status and counts.
        pool = await get_db_pool()

        async with pool.acquire() as connection:
            message = await connection.fetchrow(
                """
                SELECT
                    processing_status,
                    processed_at
                FROM integration_messages
                WHERE direction = 'inbound'
                  AND message_control_id = $1;
                """,
                test_control_id,
            )

            counts = await connection.fetchrow(
                """
                SELECT
                    COUNT(DISTINCT og.observation_group_id) AS group_count,
                    COUNT(o.observation_id) AS observation_count
                FROM observation_groups og
                LEFT JOIN observations o
                    ON o.observation_group_id = og.observation_group_id
                JOIN integration_messages im
                    ON im.integration_message_id = og.integration_message_id
                WHERE im.direction = 'inbound'
                  AND im.message_control_id = $1;
                """,
                test_control_id,
            )

        print("Database status:", message["processing_status"])
        print("Processed at:", message["processed_at"])
        print("Database counts:", dict(counts))

        assert message["processing_status"] == "processed"
        assert message["processed_at"] is not None
        assert counts["group_count"] == 1
        assert counts["observation_count"] == 20

        print("\nAll ORU handler tests passed!")

    finally:
        await close_db_connection()


if __name__ == "__main__":
    asyncio.run(main())
