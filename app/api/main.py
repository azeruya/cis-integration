from app.api.routes.waveforms import router as waveforms_router
from app.api.routes.alarms import router as alarms_router
from app.api.routes.infusions import router as infusions_router
from app.api.routes.ventilator import router as ventilator_router
from app.api.routes.hemodynamics import router as hemodynamics_router

from app.api.routes.observations import (
    router as observations_router,
)

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.database.connection import (
    connect_to_db,
    close_db_connection,
)
from app.api.routes.health import router as health_router
from app.api.routes.adt import router as adt_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Manage the API's database connection pool.
    """
    try:
        await connect_to_db()
        logger.info("API database connection pool initialized")

        yield

    finally:
        await close_db_connection()
        logger.info("API database connection pool closed")


app = FastAPI(
    title="CIS Integration API",
    description="SIMRS-CIS-Mindray integration API",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(
    health_router,
    prefix="/api/v1",
)

app.include_router(
    adt_router,
    prefix="/api/v1",
)

app.include_router(
    observations_router,
    prefix="/api/v1",
)

app.include_router(hemodynamics_router, prefix="/api/v1")

app.include_router(ventilator_router, prefix="/api/v1")

app.include_router(infusions_router, prefix="/api/v1")

app.include_router(alarms_router, prefix="/api/v1")

app.include_router(waveforms_router, prefix="/api/v1")
