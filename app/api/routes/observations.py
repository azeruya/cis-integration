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

from app.api.schemas.observations import (
    ObservationRecord,
    HistoricalObservationResponse,
)

from app.observations.retrieval_utils import (
    DEFAULT_HISTORY_LIMIT,
    MAX_HISTORY_LIMIT,
    MAX_HISTORY_OFFSET,
    ObservationQueryValidationError,
)

from app.services.observation_service import (
    get_latest_observation,
    get_historical_observations,
    ObservationAdmissionNotFoundError,
    ObservationNotFoundError,
)


logger = logging.getLogger(__name__)


router = APIRouter(
    prefix="/observations",
    tags=["Observations"],
)


# =========================================================
# Common request validation
# =========================================================

def validate_visit_number(visit_number):

    if (
        not visit_number
        or visit_number != visit_number.strip()
    ):

        raise HTTPException(
            status_code=422,
            detail="Invalid visit number",
        )

    if any(
        ord(character) < 32
        or 127 <= ord(character) <= 159
        for character in visit_number
    ):

        raise HTTPException(
            status_code=422,
            detail="Invalid visit number",
        )

    return visit_number


def retrieval_scope_arguments(scope):

    return {
        "source_system": scope.source_system,
        "facility_code": scope.facility_code,
        "sender_application": (
            scope.sender_application
        ),
        "sender_facility": (
            scope.sender_facility
        ),
    }


# =========================================================
# Latest observation endpoint
# =========================================================

@router.get(
    "/{visit_number}/latest",
    response_model=ObservationRecord,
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
    Retrieve the latest eligible observation group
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

        result = await get_latest_observation(
            visit_number=visit_number,
            **retrieval_scope_arguments(scope),
        )

        # Validate explicitly so malformed internal
        # responses are handled by the safe error path.

        return ObservationRecord.model_validate(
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
            "Latest observation retrieval failed: "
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
    response_model=HistoricalObservationResponse,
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
        DEFAULT_HISTORY_LIMIT,
        ge=1,
        le=MAX_HISTORY_LIMIT,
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
    Retrieve eligible historical observation groups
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

        result = await get_historical_observations(
            visit_number=visit_number,

            start_date=start_date,

            end_date=end_date,

            timezone_name=scope.timezone_name,

            limit=limit,

            offset=offset,

            **retrieval_scope_arguments(scope),
        )

        return (
            HistoricalObservationResponse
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
            "Historical observation retrieval failed: "
            "exception_type=%s",
            type(exc).__name__,
        )

        raise HTTPException(
            status_code=500,
            detail="Observation retrieval failed",
        ) from exc