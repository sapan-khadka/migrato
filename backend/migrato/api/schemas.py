"""Read-only database discovery endpoints."""

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.migrato.connections import create_migration_engines
from backend.migrato.discovery import discover_database

router = APIRouter(prefix="/api", tags=["Discovery"])
logger = logging.getLogger(__name__)


class ColumnSchema(BaseModel):
    name: str
    type: str
    nullable: bool
    null_count: int | None = None
    distinct_count: int | None = None


class ForeignKeySchema(BaseModel):
    columns: list[str]
    referred_table: str
    referred_columns: list[str]


class TableSchema(BaseModel):
    name: str
    row_count: int | None
    columns: list[ColumnSchema]
    primary_key: list[str]
    foreign_keys: list[ForeignKeySchema]
    unique_constraints: list[list[str]]


class DatabaseSchema(BaseModel):
    dialect: str
    table_count: int
    tables: list[TableSchema]


class DiscoveryResponse(BaseModel):
    source: DatabaseSchema
    target: DatabaseSchema
    profiled: bool


@router.get("/schemas", response_model=DiscoveryResponse)
def schemas(profile: bool = False):
    source = None
    target = None

    try:
        source, target = create_migration_engines()

        return DiscoveryResponse(
            source=discover_database(source, profile=profile),
            target=discover_database(target, profile=profile),
            profiled=profile,
        )

    # Sanitize all errors at this HTTP boundary; never expose internals.
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Schema discovery failed: %s",
            type(exc).__name__,
        )

        raise HTTPException(
            status_code=503,
            detail="Database discovery unavailable.",
        ) from None

    finally:
        if source is not None:
            source.dispose()

        if target is not None:
            target.dispose()
