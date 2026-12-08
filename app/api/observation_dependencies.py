from dataclasses import dataclass
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Depends, HTTPException

from app.api.dependencies import (
    verify_simrs_api_key,
)

from app.config import (
    SIMRS_SOURCE_SYSTEM,
    SIMRS_FACILITY_CODE,
    OBSERVATION_API_ENABLED,
    OBSERVATION_SENDER_APPLICATION,
    OBSERVATION_SENDER_FACILITY,
    OBSERVATION_HOSPITAL_TIMEZONE,
)


# =========================================================
# Authorized observation retrieval scope
# =========================================================

@dataclass(frozen=True)
class ObservationRetrievalScope:

    source_system: str

    facility_code: str

    sender_application: str

    sender_facility: str

    timezone_name: str


# =========================================================
# Authentication and configuration validation
# =========================================================

async def get_observation_retrieval_scope(
    authenticated: bool = Depends(
        verify_simrs_api_key
    ),
):

    if authenticated is not True:

        raise HTTPException(
            status_code=401,
            detail="Unauthorized",
        )

    if not OBSERVATION_API_ENABLED:

        raise HTTPException(
            status_code=503,
            detail="Observation retrieval is disabled",
        )

    values = (
        SIMRS_SOURCE_SYSTEM,
        SIMRS_FACILITY_CODE,
        OBSERVATION_SENDER_APPLICATION,
        OBSERVATION_SENDER_FACILITY,
        OBSERVATION_HOSPITAL_TIMEZONE,
    )

    for value in values:

        if (
            not isinstance(value, str)
            or not value
            or value != value.strip()
        ):

            raise HTTPException(
                status_code=503,
                detail=(
                    "Observation retrieval "
                    "is not configured"
                ),
            )

        if any(
            ord(character) < 32
            or 127 <= ord(character) <= 159
            for character in value
        ):

            raise HTTPException(
                status_code=503,
                detail=(
                    "Observation retrieval "
                    "is not configured"
                ),
            )

    try:

        ZoneInfo(
            OBSERVATION_HOSPITAL_TIMEZONE
        )

    except (
        ZoneInfoNotFoundError,
        TypeError,
        ValueError,
    ) as exc:

        raise HTTPException(
            status_code=503,
            detail=(
                "Observation retrieval "
                "is not configured"
            ),
        ) from exc

    return ObservationRetrievalScope(
        source_system=SIMRS_SOURCE_SYSTEM,
        facility_code=SIMRS_FACILITY_CODE,
        sender_application=(
            OBSERVATION_SENDER_APPLICATION
        ),
        sender_facility=(
            OBSERVATION_SENDER_FACILITY
        ),
        timezone_name=(
            OBSERVATION_HOSPITAL_TIMEZONE
        ),
    )