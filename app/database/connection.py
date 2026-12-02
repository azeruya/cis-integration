import asyncpg
from app.config import (DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD)

_pool = None

async def connect_to_db():
    """Create the PostgreSQL connection pool."""
    global _pool

    if _pool is not None:
        return _pool

    if not DB_USER:
        raise ValueError("DB_USER is not configured")

    _pool = await asyncpg.create_pool(
        host=DB_HOST,
        port=DB_PORT,
        database=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        min_size=1,
        max_size=10,
        command_timeout=60,
    )

    return _pool


async def get_db_pool():
    """Return the existing connection pool."""
    if _pool is None:
        raise RuntimeError(
            "Database pool is not initialized. "
            "Call connect_to_db() first."
        )

    return _pool


async def close_db_connection():
    """Close the connection pool gracefully."""
    global _pool

    if _pool is not None:
        await _pool.close()
        _pool = None
