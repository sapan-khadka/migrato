"""Offline integration of the correction engine and provider."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_ai_correction_diagnostics import (
    incomplete_aggregate,
    wrong_money,
    wrong_namespace,
    wrong_status,
)

from backend.migrato.ai.correction import correct_proposal
from backend.migrato.ai.correction_provider import (
    make_correction_callback,
)
from backend.migrato.ai.structured import StructuredDraft
from examples.parking.fixtures.generate import generate
from examples.parking.ground_truth.verify_records import verify_records

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def parking():
    root = ROOT / "tests/fixtures/parking"

    source = json.loads((root / "legacypark.json").read_text())
    target = json.loads((root / "parkflow.json").read_text())

    source["dialect"] = "mysql"
    target["dialect"] = "postgresql"

    draft = StructuredDraft.model_validate_json(
        (root / "known_correct_proposal.json").read_text()
    )

    clarifications = json.loads(
        (ROOT / "examples/parking/clarifications/business_rules_v1.json").read_text()
    )

    return (
        source,
        target,
        generate(seed=42, scale=1),
        draft,
        clarifications,
    )


def run_pipeline(parking, corrupted, responses):
    source, target, rows, _, clarifications = parking

    captured = []
    metrics = []
    outputs = iter(responses)

    def parse(**kwargs):
        captured.append(kwargs)

        return SimpleNamespace(
            output_parsed=next(outputs),
            model=kwargs["model"],
            usage=SimpleNamespace(
                input_tokens=100,
                output_tokens=50,
                total_tokens=150,
            ),
        )

    client = SimpleNamespace(responses=SimpleNamespace(parse=parse))

    callback = make_correction_callback(
        client,
        "mock-correction-model",
        source,
        target,
        clarifications=clarifications,
        scenario="parking_clean_v1",
        metrics=metrics,
    )

    result = correct_proposal(
        corrupted,
        source,
        target,
        rows,
        revise=callback,
        verifier=verify_records,
    )

    return result, captured, metrics


@pytest.mark.parametrize(
    "inject",
    [
        wrong_money,
        wrong_namespace,
        incomplete_aggregate,
        wrong_status,
    ],
)
def test_full_correction_pipeline(parking, inject):
    correct = parking[3]
    corrupted = correct.model_copy(deep=True)

    inject(corrupted)

    corrupted.suggestions[0].explanation = "PRIVATE_EXPLANATION_SENTINEL"

    result, requests, metrics = run_pipeline(
        parking,
        corrupted,
        [correct.model_copy(deep=True)],
    )

    assert result["status"] == "review_required"
    assert result["correction_attempts"] == 1
    assert result["candidate_plan"] is not None
    assert result["plan_digest"]
    assert result["approved"] is False
    assert result["migration_execution_authorized"] is False
    assert result["destination_writes"] == 0

    assert len(requests) == 1
    assert len(metrics) == 1
    assert metrics[0]["total_tokens"] == 150

    request = requests[0]
    payload = json.loads(request["input"])

    assert request["store"] is False
    assert request["text_format"] is StructuredDraft
    assert payload["diagnostics"]
    assert len(payload["approved_business_requirements"]) == 8

    assert all("message" not in item for item in payload["diagnostics"])

    assert "PRIVATE_EXPLANATION_SENTINEL" not in request["input"]

    assert all(
        item["explanation"] == ""
        for item in payload["original_proposal"]["suggestions"]
    )

    assert "source_rows" not in payload
    assert "expected_records" not in payload
    assert "reference_plan" not in payload
    assert "known_correct_proposal" not in payload


def test_valid_pipeline_uses_no_provider_calls(parking):
    result, requests, metrics = run_pipeline(
        parking,
        parking[3].model_copy(deep=True),
        [],
    )

    assert result["status"] == "review_required"
    assert result["correction_attempts"] == 0
    assert requests == []
    assert metrics == []


def test_pipeline_stops_on_repeated_proposal(parking):
    corrupted = parking[3].model_copy(deep=True)
    wrong_namespace(corrupted)

    result, requests, metrics = run_pipeline(
        parking,
        corrupted,
        [corrupted.model_copy(deep=True)],
    )

    assert result["status"] == "no_progress"
    assert result["candidate_plan"] is None
    assert len(requests) == 1
    assert len(metrics) == 1


def test_pipeline_recovers_on_second_attempt(parking):
    correct = parking[3]

    first = correct.model_copy(deep=True)
    wrong_namespace(first)

    second = correct.model_copy(deep=True)
    wrong_money(second)

    result, requests, metrics = run_pipeline(
        parking,
        first,
        [second, correct.model_copy(deep=True)],
    )

    assert result["status"] == "review_required"
    assert result["correction_attempts"] == 2
    assert result["candidate_plan"] is not None
    assert len(requests) == 2
    assert len(metrics) == 2


def test_pipeline_exhausts_budget(parking):
    correct = parking[3]

    first = correct.model_copy(deep=True)
    wrong_namespace(first)

    second = correct.model_copy(deep=True)
    wrong_money(second)

    third = correct.model_copy(deep=True)
    wrong_status(third)

    result, requests, metrics = run_pipeline(
        parking,
        first,
        [second, third],
    )

    assert result["status"] == "budget_exhausted"
    assert result["correction_attempts"] == 2
    assert result["candidate_plan"] is None
    assert len(requests) == 2
    assert len(metrics) == 2


def test_pipeline_stops_when_provider_requests_clarification(parking):
    corrupted = parking[3].model_copy(deep=True)
    wrong_namespace(corrupted)

    unresolved = corrupted.model_copy(deep=True)
    unresolved.questions = ["Business clarification required."]

    result, requests, metrics = run_pipeline(
        parking,
        corrupted,
        [unresolved],
    )

    assert result["status"] == "clarification_required"
    assert result["candidate_plan"] is None
    assert result["correction_attempts"] == 1
    assert len(requests) == 1
    assert len(metrics) == 1
