
import asyncio
from pathlib import Path
from uuid import uuid4

import app.integration.handlers.oru_handler as oru_handler

from app.database.connection import (
    connect_to_db,
    close_db_connection,
    get_db_pool,
)
from app.integration.parser import parse_hl7_message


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

        # Give this test a unique MSH-10.
        segments = raw_message.split("\r")
        msh_fields = segments[0].split("|")

        if msh_fields[0] != "MSH" or len(msh_fields) <= 9:
            raise ValueError("Invalid MSH segment")

        test_control_id = f"ROLLBACK-{uuid4().hex}"
        msh_fields[9] = test_control_id
        segments[0] = "|".join(msh_fields)

        raw_message = "\r".join(segments)

        parsed_data = parse_hl7_message(raw_message)

        if parsed_data is None:
            raise ValueError("HL7 parsing failed")

        print("Test MSH-10:", test_control_id)

        # Keep the real persistence function.
        original_persistence = (
            oru_handler.save_observation_group_and_results
        )

        # Simulate failure AFTER observations have been inserted,
        # but BEFORE the transaction can commit.
        async def failing_persistence(
            connection,
            integration_message_id,
            parsed_data,
        ):
            result = await original_persistence(
                connection,
                integration_message_id,
                parsed_data,
            )

            print("Inserted groups before simulated failure:",
                  result["group_count"])
            print("Inserted observations before simulated failure:",
                  result["observation_count"])

            raise RuntimeError("Simulated observation persistence failure")

        oru_handler.save_observation_group_and_results = (
            failing_persistence
        )

        try:
            await oru_handler.handle_oru(
                parsed_data,
                raw_message,
            )

            raise AssertionError(
                "Expected the simulated persistence failure"
            )

        except RuntimeError as error:
            if str(error) != "Simulated observation persistence failure":
                raise

            print("Expected failure caught:", error)

        finally:
            # Restore the original function.
            oru_handler.save_observation_group_and_results = (
                original_persistence
            )

        # Verify that the transaction rolled everything back.
        pool = await get_db_pool()

        async with pool.acquire() as connection:
            message_count = await connection.fetchval(
                """
                SELECT COUNT(*)
                FROM integration_messages
                WHERE direction = 'inbound'
                  AND message_control_id = $1;
                """,
                test_control_id,
            )

            group_count = await connection.fetchval(
                """
                SELECT COUNT(*)
                FROM observation_groups og
                JOIN integration_messages im
                    ON im.integration_message_id = og.integration_message_id
                WHERE im.direction = 'inbound'
                  AND im.message_control_id = $1;
                """,
                test_control_id,
            )

            observation_count = await connection.fetchval(
                """
                SELECT COUNT(*)
                FROM observations o
                JOIN observation_groups og
                    ON og.observation_group_id = o.observation_group_id
                JOIN integration_messages im
                    ON im.integration_message_id = og.integration_message_id
                WHERE im.direction = 'inbound'
                  AND im.message_control_id = $1;
                """,
                test_control_id,
            )

        print("Remaining integration messages:", message_count)
        print("Remaining observation groups:", group_count)
        print("Remaining observations:", observation_count)

        assert message_count == 0
        assert group_count == 0
        assert observation_count == 0

        print("\nAtomic rollback test passed!")

    finally:
        await close_db_connection()


if __name__ == "__main__":
    asyncio.run(main())
