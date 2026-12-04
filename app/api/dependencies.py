
import secrets

from fastapi import Depends, HTTPException
from fastapi.security import APIKeyHeader

from app.config import SIMRS_API_KEY


api_key_header = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
)


async def verify_simrs_api_key(
    api_key: str = Depends(api_key_header),
):
    """
    Authenticate requests from the SIMRS integration.
    """

    if not SIMRS_API_KEY:
        raise HTTPException(
            status_code=503,
            detail="SIMRS integration is not configured",
        )

    if not api_key or not secrets.compare_digest(
        api_key.encode("utf-8"),
        SIMRS_API_KEY.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API key",
        )

    return True
