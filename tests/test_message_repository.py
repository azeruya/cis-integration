
import asyncio
from pathlib import Path
from uuid import uuid4

from app.database.connection import (
    connect_to_db,
    close_db_connection,
    get_db_pool,
)
from app.integration.parser import parse_hl7_message
from app.integration.message_repository import save_incoming_message


async def main():
    try:
        await connect_to_db()
        pool = await get_db_pool()

        raw_message = Path(
            "sample_messages/sample_oru.hl7"
        ).read_text()

        raw_message = raw_message.replace(
            "\r\n", "\r"
        ).replace("\n", "\r")

        # Give this test run a unique MSH-10.
        segments = raw_message.split("\r")
        msh_fields = segments[0].split("|")

        if msh_fields[0] != "MSH" or len(msh_fields) <= 9:
            raise ValueError("Invalid MSH segment in sample message")

        test_control_id = f"IDEMPOTENCY-{uuid4().hex}"
        msh_fields[9] = test_control_id
        segments[0] = "|".join(msh_fields)

        test_message = "\r".join(segments)

        parsed_data = parse_hl7_message(test_message)

        if parsed_data is None:
            raise ValueError("Could not parse test HL7 message")

        metadata = parsed_data["metadata"]

        print("Test MSH-10:", metadata["message_control_id"])

        # Test 1: First submission
        async with pool.acquire() as connection:
            async with connection.transaction():
                first_result = await save_incoming_message(
                    connection,
                    test_message,
                    metadata,
                )

        print("Test 1 - First submission:", first_result)
        assert first_result["status"] == "new"

        # Test 2: Identical retransmission
        async with pool.acquire() as connection:
            async with connection.transaction():
                second_result = await save_incoming_message(
                    connection,
                    test_message,
                    metadata,
                )

        print("Test 2 - Identical retransmission:", second_result)

        assert second_result["status"] == "duplicate"
        assert first_result["message_id"] == second_result["message_id"]

        # Test 3: Same MSH-10, different raw payload
        conflicting_message = (
            test_message.rstrip("\r") + "\rZXX|CONFLICT_TEST"
        )

        async with pool.acquire() as connection:
            async with connection.transaction():
                conflict_result = await save_incoming_message(
                    connection,
                    conflicting_message,
                    metadata,
                )

        print("Test 3 - Conflicting payload:", conflict_result)

        assert conflict_result["status"] == "conflict"
        assert first_result["message_id"] == conflict_result["message_id"]

        print("\nAll three idempotency scenarios passed.")

    finally:
        await close_db_connection()


if __name__ == "__main__":
    asyncio.run(main())
