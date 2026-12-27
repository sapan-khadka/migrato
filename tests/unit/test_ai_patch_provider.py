"""Offline tests for targeted provider correction."""

import json
from types import SimpleNamespace

import pytest

from backend.migrato.ai.correction import (
    correct_proposal,
    proposal_digest,
)
from backend.migrato.ai.patch import (
    CorrectionPatch,
    PatchError,
)
from backend.migrato.ai.patch_provider import (
    MAX_OUTPUT_TOKENS,
    make_patch_correction_callback,
)
from benchmarks.experiments.ce01 import load_experiment
from examples.parking.ground_truth.verify_records import (
    verify_records,
)


@pytest.fixture
def experiment():
    return load_experiment()


def valid_patch(draft):
    item = next(
        item
        for item in draft.suggestions
        if item.target_table == "transactions" and item.target_column == "amount_cents"
    ).model_copy(deep=True)

    item.operation = "dollars_to_cents"

    return CorrectionPatch(
        base_digest=proposal_digest(draft),
        replacements=[item],
        questions=[],
        assumptions=[],
    )


def client_for(patch, captured):
    def parse(**kwargs):
        captured.append(kwargs)
        return SimpleNamespace(
            output_parsed=patch,
            model=kwargs["model"],
            usage=SimpleNamespace(
                input_tokens=700,
                output_tokens=200,
                total_tokens=900,
            ),
        )

    return SimpleNamespace(responses=SimpleNamespace(parse=parse))


def make_callback(experiment, patch, captured, metrics):
    source, target, _, _, clarifications = experiment

    return make_patch_correction_callback(
        client_for(patch, captured),
        "mock-model",
        source,
        target,
        clarifications=clarifications,
        scenario="parking_clean_v1",
        metrics=metrics,
    )


def failure_diagnostic():
    return [
        {
            "stage": "reconciliation",
            "code": "INDEPENDENT_VERIFICATION_FAILED",
            "message": (
                "transactions.amount_cents: mismatch; password=SECRET_SENTINEL"
            ),
            "count": 2500,
        }
    ]


def test_end_to_end_targeted_recovery(experiment):
    source, target, rows, draft, _ = experiment

    captured = []
    metrics = []
    callback = make_callback(
        experiment,
        valid_patch(draft),
        captured,
        metrics,
    )

    result = correct_proposal(
        draft,
        source,
        target,
        rows,
        revise=callback,
        verifier=verify_records,
        max_attempts=2,
    )

    assert result["status"] == "review_required"
    assert result["correction_attempts"] == 1
    assert result["candidate_plan"] is not None
    assert result["approved"] is False
    assert result["migration_execution_authorized"] is False
    assert result["destination_writes"] == 0

    assert len(captured) == 1
    assert metrics[0]["total_tokens"] == 900
    assert metrics[0]["patched_fields"] == [
        {
            "table": "transactions",
            "column": "amount_cents",
        }
    ]


def test_request_contains_only_targeted_and_related_fields(experiment):
    draft = experiment[3]
    captured = []

    callback = make_callback(
        experiment,
        valid_patch(draft),
        captured,
        [],
    )

    merged = callback(draft, failure_diagnostic())
    payload = json.loads(captured[0]["input"])

    assert len(payload["failing_mappings"]) == 1
    assert payload["authorized_target_fields"] == [
        {
            "table": "transactions",
            "column": "amount_cents",
        }
    ]

    assert payload["failing_mappings"][0]["operation"] == "copy"
    assert all(
        item["explanation"] == ""
        for item in (payload["failing_mappings"] + payload["related_mappings"])
    )

    assert merged.questions == []
    assert len(merged.suggestions) == 30
    assert len(payload["related_mappings"]) < 29


def test_diagnostics_are_sanitized(experiment):
    draft = experiment[3]
    captured = []

    callback = make_callback(
        experiment,
        valid_patch(draft),
        captured,
        [],
    )
    callback(draft, failure_diagnostic())

    request = captured[0]
    payload = json.loads(request["input"])

    assert "SECRET_SENTINEL" not in request["input"]
    assert "message" not in payload["diagnostics"][0]
    assert payload["diagnostics"][0]["count"] == 2500


def test_provider_configuration(experiment):
    draft = experiment[3]
    captured = []

    callback = make_callback(
        experiment,
        valid_patch(draft),
        captured,
        [],
    )

    callback(draft, failure_diagnostic())

    assert captured[0]["store"] is False
    assert captured[0]["text_format"] is CorrectionPatch
    assert captured[0]["max_output_tokens"] == MAX_OUTPUT_TOKENS


def test_out_of_scope_patch_rejected(experiment):
    draft = experiment[3]
    patch = valid_patch(draft)
    patch.replacements[0].target_column = "paid_at"

    captured = []
    callback = make_callback(experiment, patch, captured, [])

    with pytest.raises(PatchError, match="outside"):
        callback(draft, failure_diagnostic())


def test_stale_patch_rejected(experiment):
    draft = experiment[3]
    patch = valid_patch(draft)
    patch.base_digest = "0" * 64

    callback = make_callback(experiment, patch, [], [])

    with pytest.raises(PatchError, match="Stale"):
        callback(draft, failure_diagnostic())


def test_missing_diagnostic_scope_blocks_provider(experiment):
    draft = experiment[3]
    captured = []

    callback = make_callback(
        experiment,
        valid_patch(draft),
        captured,
        [],
    )

    with pytest.raises(PatchError, match="identify"):
        callback(
            draft,
            [
                {
                    "stage": "reconciliation",
                    "code": "INDEPENDENT_VERIFICATION_FAILED",
                    "message": "Generic mismatch.",
                }
            ],
        )

    assert captured == []


def test_unresolved_original_blocks_provider(experiment):
    draft = experiment[3]
    draft.questions = ["Unknown business rule."]
    captured = []

    callback = make_callback(
        experiment,
        valid_patch(draft),
        captured,
        [],
    )

    with pytest.raises(PatchError, match="unresolved"):
        callback(draft, failure_diagnostic())

    assert captured == []


def test_patch_budget_is_enforced(experiment):
    draft = experiment[3]
    captured = []

    callback = make_callback(
        experiment,
        valid_patch(draft),
        captured,
        [],
    )

    callback(draft, failure_diagnostic())
    callback(draft, failure_diagnostic())

    with pytest.raises(RuntimeError, match="budget exhausted"):
        callback(draft, failure_diagnostic())

    assert len(captured) == 2


def test_clarification_patch_stops_without_compilation(experiment):
    source, target, rows, draft, _ = experiment

    patch = CorrectionPatch(
        base_digest=proposal_digest(draft),
        replacements=[],
        questions=["Missing business requirement."],
        assumptions=[],
    )

    callback = make_callback(experiment, patch, [], [])

    result = correct_proposal(
        draft,
        source,
        target,
        rows,
        revise=callback,
        verifier=verify_records,
    )

    assert result["status"] == "clarification_required"
    assert result["candidate_plan"] is None
    assert result["correction_attempts"] == 1
