
import logging

from fastapi import APIRouter, Depends, HTTPException, Response

from app.api.dependencies import verify_simrs_api_key
from app.api.schemas.adt import ADTEvent

from app.config import (
    SIMRS_SOURCE_SYSTEM,
    SIMRS_FACILITY_CODE,
)

from app.services.adt_service import (
    handle_adt_event,
    ADTEventConflictError,
    ADTEventStateError,
)

from app.services.patient_service import (
    PatientNotFoundError,
    PatientIdentityConflictError,
)

from app.services.admission_service import (
    AdmissionNotFoundError,
    AdmissionConflictError,
    AdmissionStateError,
    LocationConflictError,
    EventTimeConflictError,
)


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/adt",
    tags=["ADT"],
)


@router.post(
    "/events",
    status_code=202,
    dependencies=[Depends(verify_simrs_api_key)],
    responses={
        200: {"description": "Duplicate event"},
        401: {"description": "Unauthorized"},
        403: {"description": "Forbidden"},
        404: {"description": "Patient or admission not found"},
        409: {"description": "Event or clinical state conflict"},
        500: {"description": "Internal processing failure"},
        503: {"description": "Integration unavailable"},
    },
)
async def receive_adt_event(
    event: ADTEvent,
    response: Response,
):
    """
    Receive and process an ADT event from SIMRS.

    Successful new events are durably persisted
    before returning HTTP 202.

    Identical retries return HTTP 200.
    """

    # -----------------------------------------------------
    # 1. Authorize source and facility
    # -----------------------------------------------------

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

    # -----------------------------------------------------
    # 2. Process the event transactionally
    # -----------------------------------------------------

    try:

        result = await handle_adt_event(event)

    except (
        PatientNotFoundError,
        AdmissionNotFoundError,
    ) as exc:

        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    except (
        ADTEventConflictError,
        ADTEventStateError,
        PatientIdentityConflictError,
        AdmissionConflictError,
        AdmissionStateError,
        LocationConflictError,
        EventTimeConflictError,
    ) as exc:

        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc

    except Exception as exc:

        logger.error(
            "ADT processing failed: exception_type=%s",
            type(exc).__name__,
        )

        raise HTTPException(
            status_code=500,
            detail="ADT event processing failed",
        ) from exc

    # -----------------------------------------------------
    # 3. Return the committed processing result
    # -----------------------------------------------------

    if result["status"] == "duplicate":

        response.status_code = 200

        logger.info(
            "Duplicate ADT event: id=%s type=%s",
            event.event_id,
            event.event_type,
        )

    else:

        response.status_code = 202

        logger.info(
            "ADT event accepted: id=%s type=%s",
            event.event_id,
            event.event_type,
        )

    return result
