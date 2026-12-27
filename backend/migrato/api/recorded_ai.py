"""Read-only access to recorded synthetic AI experiments."""

import json
import logging
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from backend.migrato.ai.structured import StructuredDraft

router = APIRouter(
    prefix="/api/planning/ai/recorded",
    tags=["Recorded AI planning"],
)

logger = logging.getLogger(__name__)

EVIDENCE_DIR = (
    Path(__file__).resolve().parents[3] / "examples" / "parking" / "demo_evidence"
)

Stage = Literal["initial", "revised"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Provenance(StrictModel):
    original_artifact: str
    original_sha256: str
    evidence_sha256: str
    clarification_sha256: str | None


class RecordedUsage(StrictModel):
    input_tokens: int
    output_tokens: int
    total_tokens: int


class FieldEvaluation(StrictModel):
    target_table: str
    target_column: str
    covered: bool
    operation_correct: bool
    inputs_correct: bool
    parameters_correct: bool
    fully_correct: bool
    needs_review: bool | None


class Evaluation(StrictModel):
    expected_fields: int
    covered_fields: int
    operation_correct_fields: int
    input_correct_fields: int
    parameter_correct_fields: int
    fully_correct_fields: int
    fully_correct_percent: float
    fully_correct_without_review: int
    unexpected_fields: list[list[str]]
    field_results: list[FieldEvaluation]


class RecordedProposal(StrictModel):
    scenario: Literal["parking_clean_v1"]
    stage: Stage
    mode: Literal["recorded_experiment"]
    synthetic: Literal[True]
    model: str
    status: Literal["review_required"]
    approved: Literal[False]
    migration_execution_authorized: Literal[False]
    live_api_requests: Literal[0]
    destination_writes: Literal[0]
    provenance: Provenance
    recorded_usage: RecordedUsage
    recorded_elapsed_seconds: float
    proposal: StructuredDraft
    evaluation: Evaluation


def load_recorded_proposal(stage: Stage) -> RecordedProposal:
    try:
        path = EVIDENCE_DIR / f"{stage}.json"
        data = json.loads(path.read_text())
        result = RecordedProposal.model_validate(data)

        if result.stage != stage:
            raise ValueError("Recorded stage mismatch.")

        return result

    except (OSError, ValueError) as exc:
        logger.warning(
            "Recorded evidence unavailable: %s",
            type(exc).__name__,
        )

        raise HTTPException(
            status_code=503,
            detail="Recorded AI evidence unavailable.",
        ) from None


@router.get("")
def list_recorded_experiments():
    return {
        "scenario": "parking_clean_v1",
        "mode": "recorded_experiment",
        "synthetic": True,
        "live_api_requests": 0,
        "stages": ["initial", "revised"],
    }


@router.get("/{stage}", response_model=RecordedProposal)
def recorded_proposal(stage: Stage) -> RecordedProposal:
    return load_recorded_proposal(stage)
