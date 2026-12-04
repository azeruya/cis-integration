
import logging

from fastapi import APIRouter, HTTPException

from app.database.connection import get_db_pool

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Health"])


@router.get("/health")
async def health_check():
    """
    Check whether the HTTP API is running.
    """
    return {
        "status": "healthy",
        "service": "cis-integration-api",
    }


@router.get("/health/ready")
async def readiness_check():
    """
    Check whether the API can communicate with PostgreSQL.
    """
    try:
        pool = await get_db_pool()

        async with pool.acquire(timeout=3) as connection:
            await connection.fetchval("SELECT 1;", timeout=3)

        return {
            "status": "ready",
            "database": "connected",
        }

    except Exception:
        logger.exception("Database readiness check failed")

        raise HTTPException(
            status_code=503,
            detail="Database unavailable",
        )
