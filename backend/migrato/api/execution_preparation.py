"""Read-only isolated preflight and separate, ephemeral human approval.

No execution endpoint exists in this milestone. Approval is a local demo
confirmation, not authentication, a signature, or permission to write rows.
"""

import logging
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from secrets import token_hex
from threading import Lock
from typing import Literal

from fastapi import APIRouter, HTTPException

from backend.migrato.ai.compiler import PlanCompilationError, compile_plan
from backend.migrato.api import preflight, review
from backend.migrato.dry_run import DryRunError, read_source_rows
from backend.migrato.execution_destination import (
    create_execution_engines,
    destination_label,
    read_destination_state,
    verify_engine_urls,
)
from backend.migrato.plan import plan_digest
from backend.migrato.preflight import evaluate_rows, source_snapshot_digest

router = APIRouter(
    prefix="/api/planning/execution", tags=["Isolated execution preparation"]
)
logger = logging.getLogger(__name__)
TTL = timedelta(minutes=15)
_lock = Lock()
_pending = None
_approval = None


class ApproveRequest(preflight.RunRequest):
    preflight_sha256: review.Digest
    source_snapshot_sha256: review.Digest
    destination_sha256: review.Digest
    confirm_destination: Literal["migrato_execution"]


def now():
    return datetime.now(UTC)


def candidate_metadata(artifact, file_sha):
    return {
        **preflight.candidate_metadata(artifact, file_sha),
        "mode": "isolated_execution_preparation",
        "destination": destination_label(),
        "execution_available": False,
    }


def bound_candidate(request):
    artifact, file_sha = preflight.load_candidate()
    if (
        request.artifact_sha256 != file_sha
        or request.review_sha256 != artifact.review_sha256
        or request.plan_sha256 != artifact.plan_sha256
    ):
        raise HTTPException(409, "Selected archived candidate changed.")
    return artifact, file_sha


def inspect_candidate(artifact, file_sha):
    """Reuse archived review, current evidence, compiler and independent oracle."""
    source = target = None
    try:
        source, target = create_execution_engines()
        verify_engine_urls(source, target)
        identity_before, _ = read_destination_state(target)
        source_schema, target_schema = preflight.inspect_current_evidence(
            source, target, artifact.evidence_sha256
        )
        compiled = compile_plan(artifact.reviewed_draft, source_schema, target_schema)
        if (
            compiled != artifact.candidate_plan
            or plan_digest(compiled) != artifact.plan_sha256
        ):
            raise HTTPException(409, "Saved plan no longer matches current schemas.")
        rows, total = read_source_rows(source, source_schema)
        if total != sum(map(len, rows.values())) or {
            name: len(records) for name, records in rows.items()
        } != {item["name"]: item["row_count"] for item in source_schema["tables"]}:
            raise HTTPException(409, "Source counts changed during preparation.")
        snapshot_sha = source_snapshot_digest(rows)
        results = evaluate_rows(compiled, rows, target_schema)
        source_after, target_after = preflight.inspect_current_evidence(
            source, target, artifact.evidence_sha256
        )
        if source_after != source_schema or target_after != target_schema:
            raise HTTPException(409, "Database evidence changed during preparation.")
        identity, counts = read_destination_state(target)
        if identity != identity_before:
            raise HTTPException(
                409, "Execution destination changed during preparation."
            )
        destination_empty = all(count == 0 for count in counts.values())
        eligible = results["dry_run_passed"] is True and destination_empty
        return {
            **candidate_metadata(artifact, file_sha),
            "destination_identity": identity,
            "destination_sha256": review.canonical_digest(identity),
            "source_snapshot_sha256": snapshot_sha,
            "source_schema_sha256": review.canonical_digest(source_schema),
            "target_schema_sha256": review.canonical_digest(target_schema),
            **results,
            "dry_run_performed": True,
            "destination_table_counts": counts,
            "destination_records": sum(counts.values()),
            "destination_empty": destination_empty,
            "approval_eligible": eligible,
            "status": "ready_for_approval" if eligible else "blocked",
            "execution_blockers": (
                ([] if results["dry_run_passed"] else ["Dry-run checks failed."])
                + ([] if destination_empty else ["Isolated destination is not empty."])
                + [
                    "Separate human approval is required.",
                    "Execution is not available.",
                ]
            ),
        }
    except HTTPException:
        raise
    except PlanCompilationError:
        raise HTTPException(409, "Archived candidate no longer compiles.") from None
    except DryRunError:
        raise HTTPException(422, "Bounded source snapshot unavailable.") from None
    except Exception as exc:  # noqa: BLE001
        logger.warning("Execution preparation unavailable: %s", type(exc).__name__)
        raise HTTPException(
            503, "Isolated execution preparation unavailable."
        ) from None
    finally:
        if source is not None:
            source.dispose()
        if target is not None:
            target.dispose()


def issued_report(report):
    issued = now()
    result = {
        **report,
        "preflight_id": token_hex(16),
        "issued_at_utc": issued.isoformat(),
        "expires_at_utc": (issued + TTL).isoformat(),
        "approval_storage": "server_process_memory",
    }
    return {**result, "preflight_sha256": review.canonical_digest(result)}


BINDINGS = (
    "artifact_sha256",
    "review_sha256",
    "plan_sha256",
    "proposal_sha256",
    "evidence_sha256",
    "source_snapshot_sha256",
    "source_schema_sha256",
    "target_schema_sha256",
    "destination_sha256",
)


def reject_conflict(detail):
    raise HTTPException(status_code=409, detail=detail)


@router.get("/candidate")
def execution_candidate():
    artifact, file_sha = preflight.load_candidate()
    return candidate_metadata(artifact, file_sha)


@router.get("/status")
def execution_status():
    from backend.migrato.api import execution_run

    with _lock:
        current = now()
        pending = _pending is not None and current < datetime.fromisoformat(
            _pending["expires_at_utc"]
        )
        approved = _approval is not None and current < datetime.fromisoformat(
            _approval["expires_at_utc"]
        )
        last = execution_run._last_commit
        return {
            "scenario": preflight.SCENARIO,
            "destination": destination_label(),
            "pending_preflight": pending,
            "active_approval": approved,
            "approval_storage": "server_process_memory",
            "execution_available": execution_run.execution_enabled() and approved,
            "migration_execution_authorized": False,
            "live_api_requests": 0,
            "destination_writes": 0 if last is None else last["inserted_records"],
            "execution_completed": last is not None,
            "committed_records": 0 if last is None else last["inserted_records"],
            "postcommit_verification_pending": last is not None,
        }


@router.post("/preflight")
def execution_preflight(request: preflight.RunRequest):
    global _pending, _approval
    if not _lock.acquire(blocking=False):
        reject_conflict("Another execution preparation operation is running.")
    try:
        # A new attempt invalidates all prior preparation state, even on failure.
        _pending = _approval = None
        artifact, file_sha = bound_candidate(request)
        evaluated = inspect_candidate(artifact, file_sha)
        bound_candidate(request)
        result = issued_report(evaluated)
        if result["approval_eligible"]:
            _pending = deepcopy(result)
        return result
    finally:
        _lock.release()


@router.post("/approve")
def execution_approve(request: ApproveRequest):
    global _pending, _approval
    if not _lock.acquire(blocking=False):
        reject_conflict("Another execution preparation operation is running.")
    try:
        previous = _pending
        if previous is None:
            reject_conflict("No eligible server-issued preflight. Run preflight again.")
        if now() >= datetime.fromisoformat(previous["expires_at_utc"]):
            _pending = None
            reject_conflict("Preflight expired. Run preflight again.")
        if any(
            getattr(request, key) != previous[key]
            for key in (
                "artifact_sha256",
                "review_sha256",
                "plan_sha256",
                "preflight_sha256",
                "source_snapshot_sha256",
                "destination_sha256",
            )
        ):
            reject_conflict("Approval does not match the server-issued preflight.")

        # Consume once before performing any fresh database reads, even if they fail.
        _pending = _approval = None
        artifact, file_sha = bound_candidate(request)
        fresh = inspect_candidate(artifact, file_sha)
        bound_candidate(request)
        if not fresh["approval_eligible"] or any(
            fresh[key] != previous[key] for key in BINDINGS
        ):
            reject_conflict("Preflight evidence or destination changed; run again.")
        confirmed = now()
        if confirmed >= datetime.fromisoformat(previous["expires_at_utc"]):
            reject_conflict("Preflight expired during revalidation. Run again.")
        # Bind the approval to the exact existing snapshot and destination.
        # This does not freeze either database; execution must revalidate again.
        record = {
            **{key: previous[key] for key in BINDINGS},
            "preflight_sha256": previous["preflight_sha256"],
            "scenario": preflight.SCENARIO,
            "mode": "isolated_execution_approval",
            "synthetic": True,
            "destination": previous["destination"],
            "destination_identity": previous["destination_identity"],
            "approved": True,
            "approved_by": "local_demo_user",
            "approval_scope": "isolated_candidate_only",
            "status": "approved_execution_locked",
            "approved_at_utc": confirmed.isoformat(),
            "expires_at_utc": (confirmed + TTL).isoformat(),
            "approval_storage": "server_process_memory",
            "execution_available": False,
            "migration_execution_authorized": False,
            "live_api_requests": 0,
            "destination_writes": 0,
        }
        result = {**record, "approval_sha256": review.canonical_digest(record)}
        _approval = deepcopy(result)
        return result
    finally:
        _lock.release()
