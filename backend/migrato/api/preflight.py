"""Read-only preflight for a preserved locally reviewed parking proposal."""

import logging
from threading import Lock
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field, field_validator

from backend.migrato.ai.compiler import PlanCompilationError, compile_plan
from backend.migrato.ai.structured import StructuredDraft
from backend.migrato.api import review
from backend.migrato.api.live_ai import (
    SCENARIO,
    SOURCE_COLUMNS,
    TARGET_COLUMNS,
    validate_demo_schema,
)
from backend.migrato.connections import create_migration_engines
from backend.migrato.discovery import discover_database
from backend.migrato.dry_run import DryRunError, read_source_rows
from backend.migrato.plan import MigrationPlan, plan_digest
from backend.migrato.preflight import (
    evaluate_rows,
    read_destination_counts,
    source_snapshot_digest,
)
from examples.parking.profiling.financial import profile_financial_relationships

router = APIRouter(prefix="/api/planning/preflight", tags=["Dry-run preflight"])
logger = logging.getLogger(__name__)
ARTIFACT = "ui_live_review_compiled_v1.json"
SOURCE = "local_live_revised"
_lock = Lock()


class Change(review.StrictModel):
    target_table: str
    target_column: str
    original_operation: str
    replacement_operation: str
    reason: review.ReviewNote


class Answer(review.QuestionAnswer):
    question: str


class CompiledArtifact(review.StrictModel):
    source: Literal["local_live_revised"]
    scenario: Literal["parking_clean_v1"]
    proposal_sha256: review.Digest
    evidence_sha256: review.Digest
    clarification_sha256: review.Digest
    confirmed_by: Literal["local_demo_user"]
    confirmation_scope: Literal["mapping_review_only"]
    changes: list[Change] = Field(max_length=30)
    question_answers: list[Answer] = Field(max_length=50)
    reviewed_draft: StructuredDraft
    candidate_plan: MigrationPlan
    plan_sha256: review.Digest
    status: Literal["compiled_unapproved"]
    approved: Literal[False]
    migration_execution_authorized: Literal[False]
    review_sha256: review.Digest
    mode: Literal["human_review_compilation"]
    synthetic: Literal[True]
    schema_validation_passed: Literal[True]
    dry_run_performed: Literal[False]
    live_api_requests: Literal[0]
    destination_writes: Literal[0]


ENVELOPE_FIELDS = {
    "review_sha256",
    "mode",
    "synthetic",
    "schema_validation_passed",
    "dry_run_performed",
    "live_api_requests",
    "destination_writes",
}


class RunRequest(review.StrictModel):
    scenario: Literal["parking_clean_v1"]
    artifact_sha256: review.Digest
    review_sha256: review.Digest
    plan_sha256: review.Digest
    confirmed: Literal[True]

    @field_validator("confirmed", mode="before")
    @classmethod
    def strict_confirmation(cls, value):
        if value is not True:
            raise ValueError("Explicit read-only dry-run confirmation is required.")
        return value


def validate_artifact(raw):
    # Literal bool/int values can compare equal in Python. Check the raw types.
    if (
        any(
            raw.get(name) is not False
            for name in (
                "approved",
                "migration_execution_authorized",
                "dry_run_performed",
            )
        )
        or any(
            raw.get(name) is not True
            for name in ("synthetic", "schema_validation_passed")
        )
        or any(
            type(raw.get(name)) is not int or raw[name] != 0
            for name in ("live_api_requests", "destination_writes")
        )
    ):
        raise ValueError("Unsafe archived review scope.")

    artifact = CompiledArtifact.model_validate(raw)
    record = {key: value for key, value in raw.items() if key not in ENVELOPE_FIELDS}
    if (
        review.canonical_digest(record) != artifact.review_sha256
        or plan_digest(artifact.candidate_plan) != artifact.plan_sha256
    ):
        raise ValueError("Archived review or plan digest mismatch.")

    snapshot = review.load_snapshot(SOURCE)
    if any(
        getattr(artifact, key) != snapshot[key]
        for key in ("proposal_sha256", "evidence_sha256", "clarification_sha256")
    ):
        raise ValueError("Original proposal provenance mismatch.")

    # A digest is not an authorization mechanism. Replay the review against the
    # original validated proposal and require both the decisions and draft match.
    items = {
        (item.target_table, item.target_column): item
        for item in artifact.reviewed_draft.suggestions
    }
    request = review.ReviewRequest(
        scenario=SCENARIO,
        proposal_sha256=artifact.proposal_sha256,
        confirmed=True,
        corrections=[
            review.FieldCorrection(
                replacement=items[(change.target_table, change.target_column)],
                reason=change.reason,
            )
            for change in artifact.changes
        ],
        question_answers=[
            review.QuestionAnswer(index=answer.index, answer=answer.answer)
            for answer in artifact.question_answers
        ],
    )
    replay, changes, answers = review.apply_review(snapshot, request)
    if (
        replay != artifact.reviewed_draft
        or changes != [item.model_dump(mode="json") for item in artifact.changes]
        or answers
        != [item.model_dump(mode="json") for item in artifact.question_answers]
    ):
        raise ValueError("Archived review replay mismatch.")
    return artifact


def load_candidate():
    try:
        raw, file_sha = review.read_artifact(ARTIFACT)
        if not isinstance(raw, dict):
            raise TypeError("Invalid archived review.")
        return validate_artifact(raw), file_sha
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.warning("Preflight candidate unavailable: %s", type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail="Saved compiled review is unavailable or invalid.",
        ) from None


def candidate_metadata(artifact, file_sha):
    return {
        "scenario": SCENARIO,
        "source": SOURCE,
        "mode": "read_only_preflight",
        "synthetic": True,
        "artifact_sha256": file_sha,
        "review_sha256": artifact.review_sha256,
        "plan_sha256": artifact.plan_sha256,
        "proposal_sha256": artifact.proposal_sha256,
        "evidence_sha256": artifact.evidence_sha256,
        "candidate_tables": len(artifact.candidate_plan.tables),
        "candidate_fields": sum(
            len(table.fields) for table in artifact.candidate_plan.tables
        ),
        "approved": False,
        "migration_execution_authorized": False,
        "live_api_requests": 0,
        "destination_writes": 0,
    }


@router.get("/candidate")
def preflight_candidate():
    artifact, file_sha = load_candidate()
    return candidate_metadata(artifact, file_sha)


def verify_local_engines(source, target):
    """Restrict the interactive endpoint to the configured fictional databases."""
    for engine, dialect, name, port in (
        (source, "mysql", "legacy_parking", 3307),
        (target, "postgresql", "modern_parking", 15433),
    ):
        if (
            engine.dialect.name != dialect
            or engine.url.host != "127.0.0.1"
            or engine.url.database != name
            or engine.url.port != port
        ):
            raise ValueError("Unsupported local demonstration database.")


def inspect_current_evidence(source, target, evidence_sha):
    source_schema = discover_database(source, profile=True)
    target_schema = discover_database(target, profile=False)
    validate_demo_schema(source_schema, "mysql", SOURCE_COLUMNS)
    validate_demo_schema(target_schema, "postgresql", TARGET_COLUMNS)
    profile = profile_financial_relationships(source)
    if (
        review.current_evidence_digest(source_schema, target_schema, profile)
        != evidence_sha
    ):
        raise HTTPException(
            status_code=409,
            detail="Current schema or aggregate evidence changed. Review again.",
        )
    return source_schema, target_schema


def run_candidate(artifact, file_sha):
    source = target = None
    try:
        source, target = create_migration_engines()
        verify_local_engines(source, target)
        source_schema, target_schema = inspect_current_evidence(
            source, target, artifact.evidence_sha256
        )
        compiled = compile_plan(artifact.reviewed_draft, source_schema, target_schema)
        if (
            compiled != artifact.candidate_plan
            or plan_digest(compiled) != artifact.plan_sha256
        ):
            raise HTTPException(
                status_code=409,
                detail="Compiled plan does not match the saved reviewed candidate.",
            )

        # All transformation and independent verification use these same rows.
        rows, total = read_source_rows(source, source_schema)
        if total != sum(len(table_rows) for table_rows in rows.values()) or {
            name: len(table_rows) for name, table_rows in rows.items()
        } != {item["name"]: item["row_count"] for item in source_schema["tables"]}:
            raise HTTPException(
                status_code=409,
                detail="Source row counts changed during preflight.",
            )
        snapshot_sha = source_snapshot_digest(rows)
        results = evaluate_rows(compiled, rows, target_schema)
        # Evidence reads are separate from the consistent row snapshot. Recheck
        # afterwards; this detects observable aggregate/schema changes, but does
        # not claim a cross-database lock or freeze future source writes.
        inspect_current_evidence(source, target, artifact.evidence_sha256)
        destination_counts = read_destination_counts(target, target_schema)
        if set(destination_counts) != set(TARGET_COLUMNS) or any(
            type(count) is not int or count < 0 for count in destination_counts.values()
        ):
            raise ValueError("Invalid destination count coverage.")
        destination_empty = all(count == 0 for count in destination_counts.values())
        report = {
            **candidate_metadata(artifact, file_sha),
            "dry_run_performed": True,
            "status": "dry_run_passed"
            if results["dry_run_passed"]
            else "dry_run_failed",
            "source_snapshot_sha256": snapshot_sha,
            **results,
            "destination_table_counts": destination_counts,
            "destination_records": sum(destination_counts.values()),
            "destination_empty": destination_empty,
            "execution_blockers": (
                ([] if results["dry_run_passed"] else ["Dry-run checks failed."])
                + (
                    []
                    if destination_empty
                    else ["Configured destination is not empty."]
                )
                + ["Separate execution approval is required."]
            ),
        }
        return {**report, "preflight_sha256": review.canonical_digest(report)}
    except HTTPException:
        raise
    except PlanCompilationError:
        raise HTTPException(
            status_code=409,
            detail="Archived candidate no longer compiles against current schemas.",
        ) from None
    except DryRunError:
        raise HTTPException(
            status_code=422,
            detail="Source snapshot could not be read within dry-run limits.",
        ) from None
    except Exception as exc:  # noqa: BLE001
        logger.warning("Preflight unavailable: %s", type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail="Read-only preflight unavailable.",
        ) from None
    finally:
        if source is not None:
            source.dispose()
        if target is not None:
            target.dispose()


@router.post("/run")
def preflight_run(request: RunRequest):
    artifact, file_sha = load_candidate()
    if (
        request.artifact_sha256 != file_sha
        or request.review_sha256 != artifact.review_sha256
        or request.plan_sha256 != artifact.plan_sha256
    ):
        raise HTTPException(
            status_code=409,
            detail="Selected candidate changed. Reload candidate metadata.",
        )
    if not _lock.acquire(blocking=False):
        raise HTTPException(
            status_code=409,
            detail="A preflight is already running.",
        )
    try:
        return run_candidate(artifact, file_sha)
    finally:
        _lock.release()
