
import asyncio

from datetime import datetime

from app.api.schemas.adt import (
    AdmissionEvent,
)

from app.services.adt_service import (
    handle_adt_event,
)

from app.outbound.outbox_service import (
    prepare_outbox_message,
    materialize_outbox_payload,
)

from app.repositories.outbox_repository import (
    find_outbox_by_id,
)

from tests.test_admission_service import (
    configure_identity,
    event_payload,
)

from tests.test_adt_concurrency import (
    concurrency_db_test,
)


FIRST_TIMESTAMP = datetime.fromisoformat(
    "2026-12-04T16:00:00+07:00"
)

SECOND_TIMESTAMP = datetime.fromisoformat(
    "2026-12-04T17:00:00+07:00"
)


def test_concurrent_payload_materialization(
    event_payload,
):

    async def scenario(pool):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        accepted = await handle_adt_event(event)

        outbox_id = accepted["outbox_id"]

        async with pool.acquire() as connection1:

            async with pool.acquire() as connection2:

                pid1 = await connection1.fetchval(
                    "SELECT pg_backend_pid();"
                )

                pid2 = await connection2.fetchval(
                    "SELECT pg_backend_pid();"
                )

                assert pid1 != pid2

                start = asyncio.Event()

                async def generate(
                    connection,
                    timestamp,
                ):

                    await start.wait()

                    async with connection.transaction(
                        isolation="read_committed",
                    ):

                        return (
                            await materialize_outbox_payload(
                                connection,
                                outbox_id,
                                message_timestamp=timestamp,
                            )
                        )

                task1 = asyncio.create_task(
                    generate(
                        connection1,
                        FIRST_TIMESTAMP,
                    )
                )

                task2 = asyncio.create_task(
                    generate(
                        connection2,
                        SECOND_TIMESTAMP,
                    )
                )

                start.set()

                results = await asyncio.wait_for(
                    asyncio.gather(
                        task1,
                        task2,
                    ),
                    timeout=30,
                )

        statuses = sorted(
            result["status"]
            for result in results
        )

        assert statuses == [
            "existing",
            "generated",
        ]

        first, second = results

        assert first["payload"] == second["payload"]

        assert first["message_control_id"] == (
            second["message_control_id"]
        )

        async with pool.acquire() as reader:

            stored = await find_outbox_by_id(
                reader,
                outbox_id,
            )

            assert stored["payload"] == (
                first["payload"]
            )

            assert stored["status"] == "pending"
            assert stored["attempt_count"] == 0

    concurrency_db_test(scenario)


def test_public_materialization_commits(
    event_payload,
):

    async def scenario(pool):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        accepted = await handle_adt_event(event)

        outbox_id = accepted["outbox_id"]

        async with pool.acquire() as reader:

            before = await find_outbox_by_id(
                reader,
                outbox_id,
            )

            assert before["payload"] is None

            generated = await prepare_outbox_message(
                outbox_id,
                message_timestamp=FIRST_TIMESTAMP,
            )

            after = await find_outbox_by_id(
                reader,
                outbox_id,
            )

            assert generated["status"] == "generated"

            assert after["payload"] == (
                generated["payload"]
            )

            assert after["status"] == "pending"

            reused = await prepare_outbox_message(
                outbox_id,
                message_timestamp=SECOND_TIMESTAMP,
            )

            assert reused["status"] == "existing"

            assert reused["payload"] == (
                generated["payload"]
            )

    concurrency_db_test(scenario)
