import logging

from datetime import date

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Path,
    Query,
    Response,
)

from app.api.observation_dependencies import (
    ObservationRetrievalScope,
    get_observation_retrieval_scope,
)

from app.api.schemas.waveforms import (
    WaveformRecord,
    HistoricalWaveformResponse,
)

from app.observations.retrieval_utils import (
    DEFAULT_HISTORY_LIMIT,
    MAX_HISTORY_LIMIT,
    MAX_HISTORY_OFFSET,
    ObservationQueryValidationError,
)

from app.services.observation_service import (
    ObservationAdmissionNotFoundError,
    ObservationNotFoundError,
)


from app.services.waveform_service import (
    get_latest_waveforms, get_historical_waveforms,
)
from app.api.routes.observations import (
    validate_visit_number, retrieval_scope_arguments,
)

logger = logging.getLogger(__name__)


router = APIRouter(
    prefix="/waveforms",
    tags=["Waveforms"],
)


# =========================================================
# Latest observation endpoint
# =========================================================

@router.get(
    "/{visit_number}/latest",
    response_model=WaveformRecord,
    responses={
        401: {
            "description": "Unauthorized",
        },
        404: {
            "description": (
                "Admission or observation not found"
            ),
        },
        422: {
            "description": "Invalid request",
        },
        500: {
            "description": "Retrieval failure",
        },
        503: {
            "description": (
                "Observation retrieval unavailable"
            ),
        },
    },
)
async def retrieve_latest(
    response: Response,

    visit_number: str = Path(
        ...,
        min_length=1,
        max_length=255,
        description=(
            "SIMRS registration or visit number"
        ),
    ),

    scope: ObservationRetrievalScope = Depends(
        get_observation_retrieval_scope
    ),
):

    """
    Retrieve the latest bounded waveform snapshot
    for an authorized patient encounter.

    Measurements are not combined across groups.
    """

    visit_number = validate_visit_number(
        visit_number
    )

    response.headers["Cache-Control"] = (
        "no-store"
    )

    try:

        result = await get_latest_waveforms(
            visit_number=visit_number,
            **retrieval_scope_arguments(scope),
        )

        # Validate explicitly so malformed internal
        # responses are handled by the safe error path.

        return WaveformRecord.model_validate(
            result
        )

    except ObservationAdmissionNotFoundError as exc:

        raise HTTPException(
            status_code=404,
            detail="Admission not found",
        ) from exc

    except ObservationNotFoundError as exc:

        raise HTTPException(
            status_code=404,
            detail="No eligible observations found",
        ) from exc

    except Exception as exc:

        logger.error(
            "Latest waveforms retrieval failed: "
            "exception_type=%s",
            type(exc).__name__,
        )

        raise HTTPException(
            status_code=500,
            detail="Observation retrieval failed",
        ) from exc


# =========================================================
# Historical observation endpoint
# =========================================================

@router.get(
    "/{visit_number}",
    response_model=HistoricalWaveformResponse,
    responses={
        401: {
            "description": "Unauthorized",
        },
        404: {
            "description": "Admission not found",
        },
        422: {
            "description": (
                "Invalid date range or pagination"
            ),
        },
        500: {
            "description": "Retrieval failure",
        },
        503: {
            "description": (
                "Observation retrieval unavailable"
            ),
        },
    },
)
async def retrieve_history(
    response: Response,

    visit_number: str = Path(
        ...,
        min_length=1,
        max_length=255,
        description=(
            "SIMRS registration or visit number"
        ),
    ),

    start_date: date = Query(
        ...,
        description=(
            "First calendar date, inclusive"
        ),
    ),

    end_date: date = Query(
        ...,
        description=(
            "Last calendar date, inclusive"
        ),
    ),

    limit: int = Query(
        10,
        ge=1,
        le=10,
    ),

    offset: int = Query(
        0,
        ge=0,
        le=MAX_HISTORY_OFFSET,
    ),

    scope: ObservationRetrievalScope = Depends(
        get_observation_retrieval_scope
    ),
):

    """
    Retrieve historical bounded waveform snapshots
    within the configured hospital calendar dates.

    Records are returned in chronological order.
    """

    visit_number = validate_visit_number(
        visit_number
    )

    response.headers["Cache-Control"] = (
        "no-store"
    )

    try:

        result = await get_historical_waveforms(
            visit_number=visit_number,

            start_date=start_date,

            end_date=end_date,

            timezone_name=scope.timezone_name,

            limit=limit,

            offset=offset,

            **retrieval_scope_arguments(scope),
        )

        return (
            HistoricalWaveformResponse
            .model_validate(result)
        )

    except ObservationAdmissionNotFoundError as exc:

        raise HTTPException(
            status_code=404,
            detail="Admission not found",
        ) from exc

    except ObservationQueryValidationError as exc:

        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    except Exception as exc:

        logger.error(
            "Historical waveforms retrieval failed: "
            "exception_type=%s",
            type(exc).__name__,
        )

        raise HTTPException(
            status_code=500,
            detail="Observation retrieval failed",
        ) from exc
