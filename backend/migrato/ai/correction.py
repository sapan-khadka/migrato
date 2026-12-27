"""Bounded, review-only correction of migration proposals."""

import hashlib
import json

from backend.migrato.ai.compiler import (
    PlanCompilationError,
    compile_plan,
)
from backend.migrato.ai.structured import StructuredDraft
from backend.migrato.dry_run import (
    DryRunError,
    transform_rows,
    validate_rows,
)
from backend.migrato.plan import plan_digest

MAX_CORRECTION_ATTEMPTS = 2


def proposal_digest(draft):
    suggestions = []

    for suggestion in draft.suggestions:
        item = suggestion.model_dump(
            mode="json",
            exclude={"explanation", "confidence"},
        )

        if item["enum_entries"] is not None:
            item["enum_entries"] = sorted(
                item["enum_entries"],
                key=lambda entry: (
                    entry["source_value"],
                    entry["target_value"],
                ),
            )

        suggestions.append(item)

    payload = {
        "suggestions": sorted(
            suggestions,
            key=lambda item: json.dumps(item, sort_keys=True),
        ),
        "questions": sorted(draft.questions),
        "assumptions": sorted(draft.assumptions),
    }

    return hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def evaluate_proposal(
    draft,
    source_schema,
    target_schema,
    source_rows,
    *,
    verifier,
):
    """Evaluate a proposal locally without database writes."""

    if (
        draft.questions
        or draft.assumptions
        or any(
            item.needs_review or item.operation == "unknown"
            for item in draft.suggestions
        )
    ):
        return {
            "status": "clarification_required",
            "diagnostics": [
                {
                    "stage": "review",
                    "code": "UNRESOLVED_BUSINESS_REQUIREMENTS",
                }
            ],
            "plan": None,
        }

    try:
        plan = compile_plan(
            draft,
            source_schema,
            target_schema,
        )
    except PlanCompilationError as exc:
        return {
            "status": "correction_required",
            "diagnostics": [
                {
                    "stage": "compilation",
                    "code": "PLAN_COMPILATION_FAILED",
                    "message": str(exc)[:2000],
                }
            ],
            "plan": None,
        }

    try:
        transformed = transform_rows(plan, source_rows)
    except DryRunError as exc:
        return {
            "status": "correction_required",
            "diagnostics": [
                {
                    "stage": "transformation",
                    "code": "TRANSFORMATION_FAILED",
                    "message": str(exc)[:2000],
                }
            ],
            "plan": None,
        }

    errors = validate_rows(transformed, target_schema)

    if errors:
        return {
            "status": "correction_required",
            "diagnostics": [
                {
                    "stage": "validation",
                    "code": "RECORD_CONSTRAINT_FAILED",
                    "message": error[:2000],
                }
                for error in errors[:50]
            ],
            "plan": None,
        }

    verification = verifier(source_rows, transformed)

    if verification.get("passed") is not True:
        return {
            "status": "correction_required",
            "diagnostics": [
                {
                    "stage": "reconciliation",
                    "code": "INDEPENDENT_VERIFICATION_FAILED",
                    "message": str(message)[:500],
                    "count": count,
                }
                for message, count in sorted(verification.get("errors", {}).items())[
                    :50
                ]
            ]
            or [
                {
                    "stage": "reconciliation",
                    "code": "INDEPENDENT_VERIFICATION_FAILED",
                }
            ],
            "plan": None,
        }

    return {
        "status": "review_required",
        "diagnostics": [],
        "plan": plan,
    }


def correct_proposal(
    initial_draft,
    source_schema,
    target_schema,
    source_rows,
    *,
    revise,
    verifier,
    max_attempts=MAX_CORRECTION_ATTEMPTS,
):
    """Return a validated candidate or a bounded failure report."""

    if (
        type(max_attempts) is not int
        or not 0 <= max_attempts <= MAX_CORRECTION_ATTEMPTS
    ):
        raise ValueError("Invalid correction attempt budget.")

    if not callable(revise) or not callable(verifier):
        raise TypeError("Revision and verification callbacks are required.")

    draft = StructuredDraft.model_validate(initial_draft.model_dump())

    history = []
    seen = set()
    attempts = 0

    def finish(status, diagnostics, plan=None):
        return {
            "status": status,
            "approved": False,
            "migration_execution_authorized": False,
            "destination_writes": 0,
            "correction_attempts": attempts,
            "max_attempts": max_attempts,
            "history": history,
            "diagnostics": diagnostics,
            "final_proposal": draft.model_dump(mode="json"),
            "candidate_plan": (
                plan.model_dump(mode="json") if plan is not None else None
            ),
            "plan_digest": (plan_digest(plan) if plan is not None else None),
        }

    while True:
        digest = proposal_digest(draft)

        if digest in seen:
            return finish(
                "no_progress",
                [{"code": "REPEATED_PROPOSAL"}],
            )

        seen.add(digest)

        evaluation = evaluate_proposal(
            draft,
            source_schema,
            target_schema,
            source_rows,
            verifier=verifier,
        )

        history.append(
            {
                "attempt": attempts,
                "proposal_digest": digest,
                "status": evaluation["status"],
                "diagnostics": evaluation["diagnostics"],
            }
        )

        if evaluation["status"] == "review_required":
            return finish(
                "review_required",
                [],
                evaluation["plan"],
            )

        if evaluation["status"] == "clarification_required":
            return finish(
                "clarification_required",
                evaluation["diagnostics"],
            )

        if attempts >= max_attempts:
            return finish(
                "budget_exhausted",
                evaluation["diagnostics"],
            )

        attempts += 1

        revised = revise(
            draft.model_copy(deep=True),
            json.loads(json.dumps(evaluation["diagnostics"])),
        )

        if not isinstance(revised, StructuredDraft):
            raise TypeError("Revision must return a structured draft.")

        draft = StructuredDraft.model_validate(revised.model_dump())
