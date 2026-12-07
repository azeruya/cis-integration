import asyncio
import logging
import math

from app.database.connection import (
    get_db_pool,
)

from app.repositories.outbox_repository import (
    find_outbox_queue_head,
)

from app.outbound.recovery_service import (
    inspect_interrupted_deliveries,
)


logger = logging.getLogger(__name__)


# ---------------------------------------------------------
# Read-only operational queue inspection
# ---------------------------------------------------------

async def inspect_queue(
    stale_after_seconds=120.0,
):

    pool = await get_db_pool()

    async with pool.acquire() as connection:

        head = await find_outbox_queue_head(
            connection,
            destination_system="MINDRAY",
        )

    stale = await inspect_interrupted_deliveries(
        stale_after_seconds=stale_after_seconds,
    )

    if head is None:

        return {
            "head_status": "empty",
            "head_sequence": None,
            "head_message_type": None,
            "stale_claim_count": len(stale),
        }

    # Return operational metadata only.
    return {
        "head_status": head["status"],
        "head_sequence": head["delivery_sequence"],
        "head_message_type": head["message_type"],
        "stale_claim_count": len(stale),
    }


# ---------------------------------------------------------
# Report queue state
# ---------------------------------------------------------

def report_queue_state(state):

    status = state["head_status"]

    sequence = state["head_sequence"]

    message_type = state["head_message_type"]

    stale_count = state["stale_claim_count"]

    if status in (
        "failed",
        "needs_reconciliation",
        "sent",
    ):

        logger.warning(
            "Queue blocked: sequence=%s type=%s status=%s",
            sequence,
            message_type,
            status,
        )

    elif status == "sending":

        logger.info(
            "Queue awaiting delivery completion: "
            "sequence=%s",
            sequence,
        )

    elif status == "empty":

        logger.info(
            "Outbound queue is empty"
        )

    else:

        logger.info(
            "Queue head: sequence=%s type=%s status=%s",
            sequence,
            message_type,
            status,
        )

    if stale_count > 0:

        logger.warning(
            "Potentially interrupted deliveries=%s; "
            "operator investigation required",
            stale_count,
        )


# ---------------------------------------------------------
# Report completed worker cycle
# ---------------------------------------------------------

def report_processing_result(result):

    if not result["processed"]:
        return

    status = result.get("status")

    level = (
        logging.INFO
        if status == "acknowledged"
        else logging.WARNING
    )

    logger.log(
        level,
        "Delivery cycle completed: "
        "sequence=%s type=%s status=%s attempts=%s "
        "outcome=%s",
        result.get("delivery_sequence"),
        result.get("message_type"),
        status,
        result.get("attempt_count"),
        result.get("outcome"),
    )


# ---------------------------------------------------------
# Interruptible polling delay
# ---------------------------------------------------------

async def wait_for_next_poll(
    stop_event,
    interval,
):

    if stop_event.is_set():
        return

    try:

        await asyncio.wait_for(
            stop_event.wait(),
            timeout=interval,
        )

    except asyncio.TimeoutError:

        pass


# ---------------------------------------------------------
# Continuous outbound worker loop
# ---------------------------------------------------------

async def run_worker_loop(
    worker,
    stop_event,
    poll_interval=1.0,
    monitor_interval=30.0,
    stale_after_seconds=120.0,
):

    for name, value, minimum, maximum in (
        ("poll_interval", poll_interval, 0.1, 60),
        ("monitor_interval", monitor_interval, 0.1, 300),
        (
            "stale_after_seconds",
            stale_after_seconds,
            30,
            86400,
        ),
    ):

        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not minimum <= value <= maximum
        ):
            raise ValueError(
                f"Invalid {name}"
            )

    loop = asyncio.get_running_loop()

    next_monitor_at = 0.0

    logger.info(
        "Outbound worker loop started"
    )

    try:

        while not stop_event.is_set():

            # ---------------------------------------------
            # Periodic read-only queue inspection
            # ---------------------------------------------

            if loop.time() >= next_monitor_at:

                state = await inspect_queue(
                    stale_after_seconds=stale_after_seconds,
                )

                report_queue_state(state)

                next_monitor_at = (
                    loop.time() + monitor_interval
                )

            # Shutdown may have been requested
            # during queue inspection.
            if stop_event.is_set():
                break

            # ---------------------------------------------
            # Process at most one message
            # ---------------------------------------------

            result = await worker.process_once()

            report_processing_result(result)

            if stop_event.is_set():
                break

            # Drain successful deliveries without
            # an unnecessary polling delay.

            if (
                result["processed"]
                and result.get("status") == "acknowledged"
            ):

                # Yield control to the event loop.
                await asyncio.sleep(0)

                continue

            # Idle, retry, failed and reconciliation
            # outcomes use the normal polling interval.

            await wait_for_next_poll(
                stop_event,
                poll_interval,
            )

    finally:

        logger.info(
            "Outbound worker loop stopped"
        )