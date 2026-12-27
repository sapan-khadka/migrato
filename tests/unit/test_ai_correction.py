"""Offline tests for bounded AI correction orchestration."""

import pytest
from test_ai_structured_planner import valid_draft

from backend.migrato.ai import correction


def successful_evaluation():
    return {
        "status": "review_required",
        "diagnostics": [],
        "plan": None,
    }


def failed_evaluation():
    return {
        "status": "correction_required",
        "diagnostics": [
            {
                "stage": "compilation",
                "code": "PLAN_COMPILATION_FAILED",
            }
        ],
        "plan": None,
    }


def run(draft, revise, **kwargs):
    return correction.correct_proposal(
        draft,
        {},
        {},
        {},
        revise=revise,
        verifier=lambda source, actual: {"passed": True},
        **kwargs,
    )


def unexpected_revision(*args):
    pytest.fail("Unexpected correction request.")


def test_valid_proposal_needs_no_correction(monkeypatch):
    monkeypatch.setattr(
        correction,
        "evaluate_proposal",
        lambda *args, **kwargs: successful_evaluation(),
    )

    result = run(valid_draft(), unexpected_revision)

    assert result["status"] == "review_required"
    assert result["correction_attempts"] == 0
    assert result["approved"] is False
    assert result["migration_execution_authorized"] is False


def test_successful_correction(monkeypatch):
    evaluations = iter(
        [
            failed_evaluation(),
            successful_evaluation(),
        ]
    )

    monkeypatch.setattr(
        correction,
        "evaluate_proposal",
        lambda *args, **kwargs: next(evaluations),
    )

    captured = []

    def revise(draft, diagnostics):
        captured.extend(diagnostics)
        draft.suggestions[0].operation = "normalize_plate"
        return draft

    result = run(valid_draft(), revise)

    assert result["status"] == "review_required"
    assert result["correction_attempts"] == 1
    assert len(result["history"]) == 2
    assert captured[0]["code"] == "PLAN_COMPILATION_FAILED"
    assert result["approved"] is False
    assert result["destination_writes"] == 0


def test_repeated_proposal_stops(monkeypatch):
    monkeypatch.setattr(
        correction,
        "evaluate_proposal",
        lambda *args, **kwargs: failed_evaluation(),
    )

    result = run(
        valid_draft(),
        lambda draft, diagnostics: draft,
    )

    assert result["status"] == "no_progress"
    assert result["correction_attempts"] == 1
    assert result["candidate_plan"] is None


def test_explanation_changes_do_not_count_as_progress(monkeypatch):
    monkeypatch.setattr(
        correction,
        "evaluate_proposal",
        lambda *args, **kwargs: failed_evaluation(),
    )

    def revise(draft, diagnostics):
        draft.suggestions[0].explanation = "New explanation."
        draft.suggestions[0].confidence = 0.01
        return draft

    result = run(valid_draft(), revise)

    assert result["status"] == "no_progress"
    assert result["correction_attempts"] == 1


def test_correction_budget_exhausted(monkeypatch):
    monkeypatch.setattr(
        correction,
        "evaluate_proposal",
        lambda *args, **kwargs: failed_evaluation(),
    )

    calls = []

    def revise(draft, diagnostics):
        calls.append(1)
        draft.suggestions[0].namespace = f"revision-{len(calls)}"
        return draft

    result = run(valid_draft(), revise)

    assert result["status"] == "budget_exhausted"
    assert result["correction_attempts"] == 2
    assert len(calls) == 2
    assert len(result["history"]) == 3
    assert result["candidate_plan"] is None


def test_business_ambiguity_stops_before_revision():
    draft = valid_draft()
    draft.questions = ["Which currency unit applies?"]

    result = run(draft, unexpected_revision)

    assert result["status"] == "clarification_required"
    assert result["correction_attempts"] == 0
    assert result["candidate_plan"] is None


def test_unresolved_assumptions_stop_before_revision():
    draft = valid_draft()
    draft.assumptions = ["Currency units are assumed."]

    result = run(draft, unexpected_revision)

    assert result["status"] == "clarification_required"


def test_review_flag_stops_before_revision():
    draft = valid_draft()
    draft.suggestions[0].needs_review = True

    result = run(draft, unexpected_revision)

    assert result["status"] == "clarification_required"


def test_unknown_operation_stops_before_revision():
    draft = valid_draft()
    draft.suggestions[0].operation = "unknown"

    result = run(draft, unexpected_revision)

    assert result["status"] == "clarification_required"


@pytest.mark.parametrize("budget", [-1, 3, True, 1.5])
def test_invalid_budget_is_rejected(budget):
    with pytest.raises(ValueError, match="budget"):
        run(
            valid_draft(),
            unexpected_revision,
            max_attempts=budget,
        )


def test_zero_budget_disables_correction(monkeypatch):
    monkeypatch.setattr(
        correction,
        "evaluate_proposal",
        lambda *args, **kwargs: failed_evaluation(),
    )

    result = run(
        valid_draft(),
        unexpected_revision,
        max_attempts=0,
    )

    assert result["status"] == "budget_exhausted"
    assert result["correction_attempts"] == 0


def test_original_proposal_is_preserved(monkeypatch):
    monkeypatch.setattr(
        correction,
        "evaluate_proposal",
        lambda *args, **kwargs: failed_evaluation(),
    )

    original = valid_draft()
    before = original.model_dump_json()

    def revise(draft, diagnostics):
        draft.suggestions[0].namespace = "changed"
        return draft

    run(original, revise)

    assert original.model_dump_json() == before


def test_invalid_revision_response_is_rejected(monkeypatch):
    monkeypatch.setattr(
        correction,
        "evaluate_proposal",
        lambda *args, **kwargs: failed_evaluation(),
    )

    with pytest.raises(TypeError, match="structured draft"):
        run(valid_draft(), lambda *args: None)
