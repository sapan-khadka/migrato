"""Read-only conventional migration planning endpoints."""

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from backend.migrato.baseline import rank_mappings
from backend.migrato.connections import create_migration_engines
from backend.migrato.discovery import discover_database

router = APIRouter(prefix="/api/planning", tags=["Planning"])
logger = logging.getLogger(__name__)


class TraditionalPlanningResponse(BaseModel):
    planner: str
    score_kind: str
    approved: bool
    mappings: list[dict[str, Any]]


@router.get(
    "/traditional",
    response_model=TraditionalPlanningResponse,
)
def traditional_planning(
    top_k: int = Query(default=3, ge=1, le=5),
) -> TraditionalPlanningResponse:
    source = None
    target = None

    try:
        source, target = create_migration_engines()

        source_schema = discover_database(source, profile=False)
        target_schema = discover_database(target, profile=False)

        result = rank_mappings(
            source_schema,
            target_schema,
            top_k=top_k,
        )

        return TraditionalPlanningResponse.model_validate(result)

    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Traditional planning unavailable: %s",
            type(exc).__name__,
        )

        raise HTTPException(
            status_code=503,
            detail="Traditional planning unavailable.",
        ) from None

    finally:
        if source is not None:
            source.dispose()

        if target is not None:
            target.dispose()
