"""Review and compile synthetic migration candidates without execution authority."""

import hashlib
import json
import logging
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from backend.migrato.ai.aggregate_evidence import clean_financial_profile
from backend.migrato.ai.compiler import PlanCompilationError, compile_plan
from backend.migrato.ai.evidence import build_evidence
from backend.migrato.ai.structured import StructuredDraft, StructuredSuggestion
from backend.migrato.api.live_ai import (
    MODEL,
    SCENARIO,
    SOURCE_COLUMNS,
    TARGET_COLUMNS,
    validate_demo_schema,
)
from backend.migrato.api.recorded_ai import load_recorded_proposal
from backend.migrato.connections import create_migration_engines
from backend.migrato.discovery import discover_database
from backend.migrato.plan import plan_digest
from examples.parking.profiling.financial import profile_financial_relationships

router = APIRouter(prefix="/api/planning/review", tags=["Human mapping review"])
logger = logging.getLogger(__name__)

ARTIFACT_DIR = Path(__file__).resolve().parents[3] / "artifacts" / "planning"
MAX_ARTIFACT_BYTES = 256_000
Source = Literal["recorded_revised", "local_live_revised"]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
ReviewNote = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1500)
]

OPERATIONS = {
    "copy": "Preserve the source value without transformation.",
    "normalize_plate": "Trim surrounding whitespace, uppercase text, reject empty plates.",
    "split_name": "Extract the first or last part of an exactly two-component name.",
    "dollars_to_cents": "Convert dollars to integer cents using exact arithmetic.",
    "stable_uuid": "Generate a stable UUID using an explicit namespace.",
    "enum_map": "Map a source value using an explicit value dictionary.",
    "outstanding_cents": "Subtract adjustments and related payments from assessed amount.",
}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class FieldCorrection(StrictModel):
    replacement: StructuredSuggestion
    reason: ReviewNote


class QuestionAnswer(StrictModel):
    index: int = Field(ge=0, le=49)
    answer: ReviewNote


class ReviewRequest(StrictModel):
    scenario: Literal["parking_clean_v1"]
    proposal_sha256: Digest
    confirmed: Literal[True]
    corrections: list[FieldCorrection] = Field(max_length=30)
    question_answers: list[QuestionAnswer] = Field(max_length=50)

    @field_validator("confirmed", mode="before")
    @classmethod
    def require_explicit_confirmation(cls, value):
        if value is not True:
            raise ValueError("Explicit review confirmation is required.")
        return value


def canonical_digest(value):
    payload = json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def read_artifact(name):
    path = ARTIFACT_DIR / name
    if path.is_symlink():
        raise ValueError("Artifact symlink is not supported.")
    with path.open("rb") as handle:
        raw = handle.read(MAX_ARTIFACT_BYTES + 1)
    if len(raw) > MAX_ARTIFACT_BYTES:
        raise ValueError("Artifact exceeds size limit.")
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def draft_from_report(report):
    return StructuredDraft.model_validate(
        {key: report[key] for key in ("suggestions", "questions", "assumptions")}
    )


def validate_local_scope(report, mode):
    if (
        report["mode"] != mode
        or report["scenario"] != SCENARIO
        or report["model"] != MODEL
        or report["status"] != "review_required"
        or report["proposal_format"] != "structured_v1"
        or report["approved"] is not False
        or report["migration_execution_authorized"] is not False
        or report["candidate_plan"] is not None
        or type(report["live_api_requests"]) is not int
        or report["live_api_requests"] != 1
        or type(report["destination_writes"]) is not int
        or report["destination_writes"] != 0
    ):
        raise ValueError("Unsafe local evidence scope.")


def is_digest(value):
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(ch in "0123456789abcdef" for ch in value)
    )


def load_local_revision():
    initial, initial_sha = read_artifact("ui_live_initial_v1.json")
    revised, revised_sha = read_artifact("ui_live_revised_v1.json")
    manifest, _ = read_artifact("ui_live_semantic_evaluation_v1.json")

    validate_local_scope(initial, "live_ai")
    validate_local_scope(revised, "live_ai_revision")
    if (
        initial["evidence_mode"] != "financial"
        or revised["evidence_mode"] != "human_assisted_revision"
        or initial["proposal_id"] != revised["proposal_id"]
        or initial["evidence_sha256"] != revised["evidence_sha256"]
        or not all(
            is_digest(revised[key])
            for key in (
                "evidence_sha256",
                "clarification_sha256",
                "revision_input_sha256",
            )
        )
        or manifest["experiment"] != "ui_live_human_assisted_revision_v1"
        or manifest["scenario"] != SCENARIO
        or manifest["model"] != MODEL
        or manifest["same_proposal_id"] is not True
        or manifest["migration_execution_authorized"] is not False
        or manifest["evidence_sha256"] != revised["evidence_sha256"]
        or manifest["clarification_sha256"] != revised["clarification_sha256"]
        or manifest["revision_input_sha256"] != revised["revision_input_sha256"]
        or manifest["reports"]["initial"]["saved_file_sha256"] != initial_sha
        or manifest["reports"]["revised"]["saved_file_sha256"] != revised_sha
    ):
        raise ValueError("Archived proposal provenance mismatch.")
    # Validate both structured reports; do not trust the manifest's accuracy score.
    draft_from_report(initial)
    return (
        draft_from_report(revised),
        revised["model"],
        revised["evidence_sha256"],
        revised["clarification_sha256"],
        revised_sha,
    )


def load_snapshot(source: Source):
    try:
        if source == "recorded_revised":
            report = load_recorded_proposal("revised")
            draft = report.proposal
            model = report.model
            evidence_sha = report.provenance.evidence_sha256
            clarification_sha = report.provenance.clarification_sha256
            original_sha = report.provenance.original_sha256
        else:
            draft, model, evidence_sha, clarification_sha, original_sha = (
                load_local_revision()
            )
        if not all(
            is_digest(x) for x in (evidence_sha, clarification_sha, original_sha)
        ):
            raise ValueError("Invalid proposal provenance digest.")
        snapshot = {
            "source": source,
            "scenario": SCENARIO,
            "model": model,
            "evidence_sha256": evidence_sha,
            "clarification_sha256": clarification_sha,
            "original_artifact_sha256": original_sha,
            "proposal": draft.model_dump(mode="json"),
        }
        return {
            **snapshot,
            "proposal_sha256": canonical_digest(snapshot),
        }
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.warning("Review evidence unavailable: %s", type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail="Selected review evidence is unavailable or invalid.",
        ) from None


def apply_review(snapshot, request):
    original = StructuredDraft.model_validate(snapshot["proposal"])
    # Only a complete, unique proposal may be reviewed in this MVP.
    original_keys = [(s.target_table, s.target_column) for s in original.suggestions]
    expected = {
        (table, column)
        for table, columns in TARGET_COLUMNS.items()
        for column in columns
    }
    if len(original_keys) != len(expected) or set(original_keys) != expected:
        raise ValueError("Original proposal coverage is incomplete or duplicated.")

    replacements = {}
    for correction in request.corrections:
        item = correction.replacement
        key = (item.target_table, item.target_column)
        if key not in expected or key in replacements:
            raise ValueError("Invalid or duplicate correction target.")
        if item.needs_review or item.operation not in OPERATIONS:
            raise ValueError("Corrections must specify a resolved operation.")
        replacements[key] = correction

    answered = {answer.index for answer in request.question_answers}
    if len(answered) != len(request.question_answers) or answered != set(
        range(len(original.questions))
    ):
        raise ValueError("Every question requires exactly one explicit answer.")

    revised = []
    changes = []
    for original_item in original.suggestions:
        key = (original_item.target_table, original_item.target_column)
        correction = replacements.get(key)
        if correction is None:
            if original_item.needs_review or original_item.operation == "unknown":
                raise ValueError("Every unresolved field requires explicit review.")
            revised.append(original_item)
            continue
        replacement = correction.replacement.model_copy(
            update={
                "explanation": "Human review: " + correction.reason,
                # Preserve the original model's confidence, not a new AI score.
                "confidence": original_item.confidence,
            }
        )
        revised.append(replacement)
        changes.append(
            {
                "target_table": key[0],
                "target_column": key[1],
                "original_operation": original_item.operation,
                "replacement_operation": replacement.operation,
                "reason": correction.reason,
            }
        )

    answers = [
        {
            "index": answer.index,
            "question": original.questions[answer.index],
            "answer": answer.answer,
        }
        for answer in sorted(request.question_answers, key=lambda item: item.index)
    ]
    # Preserve the original questions in the review record; only the new draft
    # has them resolved. Assumptions remain visible for human acknowledgement.
    return (
        StructuredDraft(
            suggestions=revised, questions=[], assumptions=original.assumptions
        ),
        changes,
        answers,
    )


def current_evidence_digest(source_schema, target_schema, profile):
    evidence = build_evidence(source_schema, target_schema)
    evidence["financial_relationships"] = clean_financial_profile(profile)
    count = next(
        table["row_count"]
        for table in evidence["source"]["tables"]
        if table["name"] == "tbl_prk_vio"
    )
    if (
        sum(
            group["citation_count"]
            for group in evidence["financial_relationships"]["groups"]
        )
        != count
    ):
        raise ValueError("Financial profile row count mismatch.")
    # Match the original planner's canonical serialization exactly.
    return hashlib.sha256(
        json.dumps(evidence, sort_keys=True).encode("utf-8")
    ).hexdigest()


@router.get("/{source}")
def review_proposal(source: Source):
    return {
        **load_snapshot(source),
        "mode": "human_mapping_review",
        "synthetic": True,
        "approved": False,
        "migration_execution_authorized": False,
        "live_api_requests": 0,
        "destination_writes": 0,
        "supported_operations": OPERATIONS,
    }


@router.post("/{source}/validate")
def validate_review(source: Source, request: ReviewRequest):
    snapshot = load_snapshot(source)
    if request.proposal_sha256 != snapshot["proposal_sha256"]:
        raise HTTPException(
            status_code=409, detail="Proposal changed. Reload and review again."
        )

    try:
        reviewed_draft, changes, answers = apply_review(snapshot, request)
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail="Review is incomplete or invalid. Resolve every flagged field and answer every question.",
        ) from None

    source_engine = None
    target_engine = None
    try:
        source_engine, target_engine = create_migration_engines()
        source_schema = discover_database(source_engine, profile=True)
        target_schema = discover_database(target_engine, profile=False)
        validate_demo_schema(source_schema, "mysql", SOURCE_COLUMNS)
        validate_demo_schema(target_schema, "postgresql", TARGET_COLUMNS)
        profile = profile_financial_relationships(source_engine)

        if (
            current_evidence_digest(source_schema, target_schema, profile)
            != snapshot["evidence_sha256"]
        ):
            raise HTTPException(
                status_code=409,
                detail="Current database evidence differs from the proposal. No candidate compiled.",
            )

        plan = compile_plan(reviewed_draft, source_schema, target_schema)
        record = {
            "source": source,
            "scenario": SCENARIO,
            "proposal_sha256": snapshot["proposal_sha256"],
            "evidence_sha256": snapshot["evidence_sha256"],
            "clarification_sha256": snapshot["clarification_sha256"],
            "confirmed_by": "local_demo_user",
            "confirmation_scope": "mapping_review_only",
            "changes": changes,
            "question_answers": answers,
            "reviewed_draft": reviewed_draft.model_dump(mode="json"),
            "candidate_plan": plan.model_dump(mode="json"),
            "plan_sha256": plan_digest(plan),
            "status": "compiled_unapproved",
            "approved": False,
            "migration_execution_authorized": False,
        }
        return {
            **record,
            "review_sha256": canonical_digest(record),
            "mode": "human_review_compilation",
            "synthetic": True,
            "schema_validation_passed": True,
            "dry_run_performed": False,
            "live_api_requests": 0,
            "destination_writes": 0,
        }

    except HTTPException:
        raise
    except PlanCompilationError as exc:
        logger.warning(
            "Reviewed candidate compilation rejected: %s", type(exc).__name__
        )
        raise HTTPException(
            status_code=422,
            detail="Reviewed mappings failed deterministic compilation. Check operations, inputs, parameters, coverage and relationships.",
        ) from None
    except Exception as exc:  # noqa: BLE001
        logger.warning("Review validation unavailable: %s", type(exc).__name__)
        raise HTTPException(
            status_code=503, detail="Review validation unavailable."
        ) from None
    finally:
        if source_engine is not None:
            source_engine.dispose()
        if target_engine is not None:
            target_engine.dispose()
