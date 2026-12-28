"""Migrato interactive migration API."""

from fastapi import FastAPI
from pydantic import BaseModel

from backend.migrato.api.clarifications import router as clarifications_router
from backend.migrato.api.execution_preparation import (
    router as execution_preparation_router,
)
from backend.migrato.api.execution_run import router as execution_run_router
from backend.migrato.api.execution_verification import (
    router as execution_verification_router,
)
from backend.migrato.api.live_ai import router as live_ai_router
from backend.migrato.api.planning import router as planning_router
from backend.migrato.api.preflight import router as preflight_router
from backend.migrato.api.recorded_ai import router as recorded_ai_router
from backend.migrato.api.review import router as review_router
from backend.migrato.api.schemas import router as schemas_router

app = FastAPI(
    title="Migrato API",
    description="AI-assisted, independently verified data migration.",
    version="0.1.0",
)


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(
        status="healthy",
        service="migrato",
        version=app.version,
    )


app.include_router(schemas_router)

app.include_router(planning_router)

app.include_router(recorded_ai_router)

app.include_router(clarifications_router)

app.include_router(live_ai_router)

app.include_router(review_router)

app.include_router(preflight_router)

app.include_router(execution_preparation_router)

app.include_router(execution_run_router)

app.include_router(execution_verification_router)
