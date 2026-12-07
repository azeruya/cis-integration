import asyncio
import logging
import os
import signal

from dotenv import load_dotenv


# Load configuration before importing application
# modules that read environment variables.
load_dotenv()


from app.database.connection import (
    connect_to_db,
    get_db_pool,
    close_db_connection,
)

from app.outbound.tcp_client import (
    MindrayTCPClient,
)

from app.outbound.worker import (
    OutboundADTWorker,
)

from app.outbound.worker_config import (
    load_worker_config,
    validate_worker_execution,
)

from app.outbound.retry_config import (
    load_retry_policy,
    load_poll_interval,
    load_stale_claim_timeout,
)

from app.outbound.worker_runtime import (
    run_worker_loop,
)


logger = logging.getLogger(__name__)

TEST_DATABASE = "cis_db_delivery_test"


# ---------------------------------------------------------
# Verify actual database connection
# ---------------------------------------------------------

async def verify_runtime_database(connection):

    database_name = await connection.fetchval(
        "SELECT current_database();"
    )

    if database_name != TEST_DATABASE:

        raise RuntimeError(
            "Unsafe database for development worker"
        )

    # NULL indicates a local Unix-domain socket.
    # Otherwise, require a loopback PostgreSQL server.

    local_server = await connection.fetchval(
        """
        SELECT
            inet_server_addr() IS NULL

            OR inet_server_addr() <<= '127.0.0.0/8'::cidr

            OR inet_server_addr() = '::1'::inet;
        """
    )

    if local_server is not True:

        raise RuntimeError(
            "Development worker requires local PostgreSQL"
        )


# ---------------------------------------------------------
# Main application
# ---------------------------------------------------------

async def main():

    # Refuse to start unless explicitly enabled.
    validate_worker_execution(os.environ)

    config = load_worker_config()

    retry_policy = load_retry_policy()

    poll_interval = load_poll_interval()

    stale_timeout = load_stale_claim_timeout()

    stop_event = asyncio.Event()

    loop = asyncio.get_running_loop()

    installed_signals = []

    client = None

    def request_shutdown():

        if not stop_event.is_set():

            logger.info(
                "Shutdown requested; "
                "finishing current delivery cycle"
            )

            stop_event.set()

    try:

        # ---------------------------------------------
        # Graceful process shutdown
        # ---------------------------------------------

        for sig in (
            signal.SIGINT,
            signal.SIGTERM,
        ):

            loop.add_signal_handler(
                sig,
                request_shutdown,
            )

            installed_signals.append(sig)

        # ---------------------------------------------
        # Initialize database
        # ---------------------------------------------

        await connect_to_db()

        pool = await get_db_pool()

        async with pool.acquire() as connection:

            await verify_runtime_database(
                connection
            )

        if stop_event.is_set():
            return

        # ---------------------------------------------
        # Initialize outbound TCP client
        # ---------------------------------------------

        client = MindrayTCPClient(
            host=config.host,
            port=config.port,
            connect_timeout=config.connect_timeout,
            ack_timeout=config.ack_timeout,
        )

        # Do not eagerly connect.
        # The first claimed delivery will initiate
        # the connection through send_message().

        # ---------------------------------------------
        # Initialize worker
        # ---------------------------------------------

        worker = OutboundADTWorker(
            client=client,
            worker_id=config.worker_id,
            retry_policy=retry_policy,
            sending_application=config.sending_application,
            processing_id=config.processing_id,
        )

        logger.info(
            "Outbound ADT worker starting: "
            "worker=%s gateway=%s:%s",
            config.worker_id,
            config.host,
            config.port,
        )

        logger.info(
            "Runtime policy: attempts=%s "
            "poll_interval=%ss stale_threshold=%ss",
            retry_policy.max_attempts,
            poll_interval,
            stale_timeout,
        )

        # ---------------------------------------------
        # Continuous processing
        # ---------------------------------------------

        await run_worker_loop(
            worker=worker,
            stop_event=stop_event,
            poll_interval=poll_interval,
            monitor_interval=config.monitor_interval,
            stale_after_seconds=stale_timeout,
        )

    finally:

        # Close network resources before database pool.

        try:

            if client is not None:

                await client.close()

        finally:

            try:

                await close_db_connection()

            finally:

                for sig in installed_signals:

                    loop.remove_signal_handler(sig)

                logger.info(
                    "Outbound worker shutdown complete"
                )


# ---------------------------------------------------------
# Command-line entry point
# ---------------------------------------------------------

def cli():

    logging.basicConfig(
        level=logging.INFO,
        format=(
            "%(asctime)s | "
            "%(levelname)s | "
            "%(name)s | "
            "%(message)s"
        ),
    )

    try:

        asyncio.run(main())

    except KeyboardInterrupt:

        return 130

    except Exception as error:

        # Avoid logging arbitrary exception contents.
        # Exceptions could contain raw clinical data.

        logger.error(
            "Outbound worker stopped: error_type=%s",
            type(error).__name__,
        )

        return 1

    return 0


if __name__ == "__main__":

    raise SystemExit(cli())