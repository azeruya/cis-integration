
import asyncio
from uuid import uuid4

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

        test_control_id = f"MULTI-{uuid4().hex}"

        message = "\r".join([
            f"MSH|^~\\&|MINDRAY_EGATEWAY|MINDRAY|CIS|HOSPITAL|20190521153718.0000+0800||ORU^R01^ORU_R01|{test_control_id}|P|2.6",
            "PID|||PatientID^^^Hospital^PI||Test^Patient",
            "PV1||I|ICU^ROOM1^BED1",
            "OBR|1|ORDER1|FILLER1|182777000^monitoring^SCT|||20190521153715.0000+0800",
            "OBX|1|NM|8867-4^Heart rate^LN|1.0.0.0|75|bpm^beats per minute^UCUM|||||R|||20190521153715.0000+0800|||661000049B000205^BIG_DIPPER^661000049B000205^EUI-64",
            "OBX|2|NM|8310-5^Body temperature^LN|1.0.0.0|37.2|Cel^degree Celsius^UCUM|||||R|||20190521153716.0000+0800",
            "OBR|2|ORDER2|FILLER2|182777000^monitoring^SCT|||20190521153815.0000+0800",
            "OBX|1|NM|59408-5^Oxygen saturation^LN|1.0.0.0|98|%^percent^UCUM|||||R|||20190521153815.0000+0800",
        ])

        parsed_data = parse_hl7_message(message)

        if parsed_data is None:
            raise ValueError("Failed to parse multi-OBR message")

        print("Test MSH-10:", test_control_id)
        print("Parsed group count:", len(parsed_data["observation_groups"]))

        async with pool.acquire() as connection:
            async with connection.transaction():

                message_result = await save_incoming_message(
                    connection,
                    message,
                    parsed_data["metadata"],
                )

                print("Message result:", message_result)

                if message_result["status"] == "new":
                    integration_message_id = message_result["message_id"]

                    result = await save_observation_group_and_results(
                        connection,
                        integration_message_id,
                        parsed_data,
                    )

                    print("Persistence result:", result)

                    assert result["group_count"] == 2
                    assert result["observation_count"] == 3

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

    finally:
        await close_db_connection()


if __name__ == "__main__":
    asyncio.run(main())
