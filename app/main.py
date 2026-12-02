import asyncio
import logging

from app.database.connection import connect_to_db, close_db_connection
from app.integration.listener import start_server

async def main():
    # Set up logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler("listener.log")]
    )

    try:
        # 1. Initialize the database connection pool
        await connect_to_db()
        logging.info("Database connection pool initialized")

        # 2. Start the HL7 listener
        logging.info("Starting CIS application")
        await start_server()

    except Exception:
        logging.exception("CIS application encountered an error")
        raise

    finally:
        # 3. Close database connections during shutdown
        await close_db_connection()
        logging.info("Database connection pool closed")


if __name__ == "__main__":
    asyncio.run(main())