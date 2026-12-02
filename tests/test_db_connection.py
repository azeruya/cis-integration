import asyncio

from app.database.connection import (
    connect_to_db,
    close_db_connection,
)


async def main():
    try:
        pool = await connect_to_db()

        async with pool.acquire() as connection:
            result = await connection.fetchval("SELECT 1")

        print(f"Database connection successful: {result}")

    finally:
        await close_db_connection()


if __name__ == "__main__":
    asyncio.run(main())
