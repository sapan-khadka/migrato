"""Opt-in, one-shot local migration endpoint; never calls an AI provider."""

import logging
import os
from copy import deepcopy
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException

from backend.migrato.api import execution_preparation as prep
from backend.migrato.api import preflight, review
from backend.migrato.execution_destination import (
    create_execution_engines,
    verify_engine_urls,
)
from backend.migrato.execution_transaction import ExecutionRejected, run_transaction

router = APIRouter(prefix="/api/planning/execution", tags=["Local execution"])
logger = logging.getLogger(__name__)
_last_commit = None


# Read only process-local environment. Disabled unless the operator explicitly
# restarts their single-worker local API with MIGRATO_EXECUTION_ENABLED=1.
def execution_enabled():
    return (
        os.environ.get("MIGRATO_EXECUTION_ENABLED") == "1"
        and os.environ.get("MIGRATO_LIVE_AI_ENABLED") == "0"
    )


class ExecuteRequest(prep.ApproveRequest):
    approval_sha256: review.Digest
    confirm_execution: Literal["EXECUTE INTO migrato_execution"]


def assert_valid_approval(approval, request):
    if (
        approval.get("approved") is not True
        or approval.get("status") != "approved_execution_locked"
        or approval.get("approval_scope") != "isolated_candidate_only"
        or approval.get("migration_execution_authorized") is not False
        or approval.get("execution_available") is not False
        or approval.get("destination_writes") != 0
        or approval.get("live_api_requests") != 0
    ):
        raise HTTPException(409, "Active approval has an unexpected scope.")
    if prep.now() >= datetime.fromisoformat(approval["expires_at_utc"]):
        raise HTTPException(409, "Human approval expired; run a new preflight.")
    if (
        review.canonical_digest(
            {key: value for key, value in approval.items() if key != "approval_sha256"}
        )
        != approval["approval_sha256"]
    ):
        raise HTTPException(409, "Approval integrity check failed.")
    if any(
        getattr(request, key) != approval[key]
        for key in (*prep.BINDINGS, "preflight_sha256", "approval_sha256")
        if hasattr(request, key)
    ):
        raise HTTPException(409, "Selected approval or migration evidence changed.")
    if request.confirm_destination != approval["destination"]["database"]:
        raise HTTPException(409, "Destination confirmation does not match.")


@router.post("/execute")
def execute(request: ExecuteRequest):
    if not execution_enabled():
        raise HTTPException(403, "Local migration execution is disabled.")
    if not prep._lock.acquire(blocking=False):
        raise HTTPException(409, "Another execution preparation operation is running.")
    global _last_commit
    source = target = None
    try:
        approval = prep._approval
        if approval is None:
            raise HTTPException(409, "No active server-issued human approval.")
        assert_valid_approval(approval, request)
        # Consume BEFORE opening any database connection, even if the attempt
        # subsequently rolls back or fails. No automatic retry is possible.
        prep._approval = prep._pending = None
        artifact, file_sha = preflight.load_candidate()
        if file_sha != approval["artifact_sha256"] or any(
            getattr(artifact, key) != approval[key]
            for key in ("review_sha256", "plan_sha256", "evidence_sha256")
        ):
            raise HTTPException(409, "Archived candidate changed after approval.")
        source, target = create_execution_engines()
        verify_engine_urls(source, target)
        # Last independent preparation pass checks changed schema, source rows,
        # actual destination identity and emptiness before opening write tx.
        fresh = prep.inspect_candidate(artifact, file_sha)
        if not fresh["approval_eligible"] or any(
            fresh[key] != approval[key] for key in prep.BINDINGS
        ):
            raise HTTPException(409, "Approved preflight is stale; run it again.")

        def still_approved():
            if prep.now() >= datetime.fromisoformat(approval["expires_at_utc"]):
                raise ExecutionRejected("Approval expired before database commit.")

        result = run_transaction(
            artifact, approval, source, target, still_approved=still_approved
        )
        _last_commit = deepcopy(result)
        return {
            **result,
            "scenario": preflight.SCENARIO,
            "mode": "isolated_transactional_execution",
            "synthetic": True,
            "approved_by": "local_demo_user",
            "approval_sha256": approval["approval_sha256"],
            "preflight_sha256": approval["preflight_sha256"],
            "execution_available": False,
            "migration_execution_authorized": False,
            "postcommit_verification_pending": True,
        }
    except HTTPException:
        raise
    except ExecutionRejected:
        raise HTTPException(
            409, "Execution cancelled and transaction rolled back."
        ) from None
    except Exception as exc:  # noqa: BLE001
        logger.warning("Local migration execution failed: %s", type(exc).__name__)
        raise HTTPException(
            503,
            "Migration execution failed; verify destination before any new attempt.",
        ) from None
    finally:
        if source is not None:
            source.dispose()
        if target is not None:
            target.dispose()
        prep._lock.release()
