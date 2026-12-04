
import logging

from fastapi import APIRouter, Depends, HTTPException

from app.api.dependencies import verify_simrs_api_key
from app.api.schemas.adt import ADTEvent
from app.config import (
    SIMRS_SOURCE_SYSTEM,
    SIMRS_FACILITY_CODE,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/adt",
    tags=["ADT"],
)


@router.post(
    "/events",
    dependencies=[Depends(verify_simrs_api_key)],
)
async def receive_adt_event(event: ADTEvent):
    """
    Receive and validate an ADT event from SIMRS.

    Phase 5: authentication and validation only.
    Phase 6: transactional database persistence.
    """

    if event.source_system != SIMRS_SOURCE_SYSTEM:
        raise HTTPException(
            status_code=403,
            detail="Unauthorized source system",
        )

    if event.facility_code != SIMRS_FACILITY_CODE:
        raise HTTPException(
            status_code=403,
            detail="Unauthorized facility",
        )

    logger.info(
        "Validated ADT event: id=%s type=%s source=%s",
        event.event_id,
        event.event_type,
        event.source_system,
    )

    return {
        "status": "validated",
        "event_id": event.event_id,
        "event_type": event.event_type,
        "persisted": False,
        "message": (
            "Event validated successfully. "
            "Database persistence is not implemented yet."
        ),
    }
