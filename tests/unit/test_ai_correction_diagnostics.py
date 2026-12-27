"""Exercise correction against real migration diagnostics."""

import json
from pathlib import Path

import pytest

from backend.migrato.ai.correction import correct_proposal
from backend.migrato.ai.structured import StructuredDraft
from backend.migrato.plan import MigrationPlan, plan_digest
from examples.parking.fixtures.generate import generate
from examples.parking.ground_truth.verify_records import verify_records

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def parking():
    paths = {
        "source": ROOT / "tests/fixtures/parking/legacypark.json",
        "target": ROOT / "tests/fixtures/parking/parkflow.json",
        "proposal": ROOT / "tests/fixtures/parking/known_correct_proposal.json",
    }

    if not all(path.exists() for path in paths.values()):
        pytest.fail("Required parking regression fixtures missing.")

    source = json.loads(paths["source"].read_text())
    target = json.loads(paths["target"].read_text())
    report = json.loads(paths["proposal"].read_text())

    draft = StructuredDraft.model_validate(
        {
            "suggestions": report["suggestions"],
            "questions": report["questions"],
            "assumptions": report["assumptions"],
        }
    )

    rows = generate(seed=42, scale=1)

    return source, target, rows, draft


def field(draft, table, column):
    return next(
        item
        for item in draft.suggestions
        if item.target_table == table and item.target_column == column
    )


def wrong_money(draft):
    field(draft, "transactions", "amount_cents").operation = "copy"


def wrong_namespace(draft):
    field(draft, "registered_vehicles", "account_id").namespace = "incorrect.owner"


def incomplete_aggregate(draft):
    field(draft, "citations", "outstanding_balance_cents").inputs.pop()


def wrong_owner(draft):
    field(draft, "registered_vehicles", "account_id").inputs[0].column = "veh_no"


def wrong_status(draft):
    entries = field(draft, "citations", "citation_status").enum_entries

    for entry in entries:
        if entry.source_value == "0":
            entry.target_value = "paid"


def wrong_name(draft):
    item = field(draft, "account_holders", "first_name")
    item.inputs[0].column = "prs_no"


def missing_field(draft):
    draft.suggestions.pop()


CASES = [
    (wrong_money, "reconciliation"),
    (wrong_namespace, "compilation"),
    (incomplete_aggregate, "compilation"),
    (wrong_owner, "compilation"),
    (wrong_status, "reconciliation"),
    (wrong_name, "transformation"),
    (missing_field, "compilation"),
]


@pytest.mark.parametrize(
    ("inject", "expected_stage"),
    CASES,
    ids=[case[0].__name__ for case in CASES],
)
def test_real_diagnostic_recovery(parking, inject, expected_stage):
    source, target, rows, correct = parking

    corrupted = correct.model_copy(deep=True)
    inject(corrupted)

    captured = []

    def revise(draft, diagnostics):
        captured.extend(diagnostics)
        return correct.model_copy(deep=True)

    result = correct_proposal(
        corrupted,
        source,
        target,
        rows,
        revise=revise,
        verifier=verify_records,
    )

    assert captured
    assert captured[0]["stage"] == expected_stage

    assert result["status"] == "review_required"
    assert result["correction_attempts"] == 1
    assert result["candidate_plan"] is not None

    plan = MigrationPlan.model_validate(result["candidate_plan"])

    assert result["plan_digest"] == plan_digest(plan)
    assert result["approved"] is False
    assert result["migration_execution_authorized"] is False
    assert result["destination_writes"] == 0

    assert len(result["history"]) == 2
    assert result["history"][0]["status"] == "correction_required"
    assert result["history"][1]["status"] == "review_required"


def test_real_valid_proposal_requires_no_revision(parking):
    source, target, rows, draft = parking

    def unexpected_revision(*args):
        pytest.fail("Valid proposal requested correction.")

    result = correct_proposal(
        draft,
        source,
        target,
        rows,
        revise=unexpected_revision,
        verifier=verify_records,
    )

    assert result["status"] == "review_required"
    assert result["correction_attempts"] == 0
    assert result["candidate_plan"] is not None


def test_real_failure_stops_without_progress(parking):
    source, target, rows, correct = parking

    corrupted = correct.model_copy(deep=True)
    wrong_namespace(corrupted)

    result = correct_proposal(
        corrupted,
        source,
        target,
        rows,
        revise=lambda draft, diagnostics: draft,
        verifier=verify_records,
    )

    assert result["status"] == "no_progress"
    assert result["correction_attempts"] == 1
    assert result["candidate_plan"] is None


def test_real_failure_respects_zero_budget(parking):
    source, target, rows, correct = parking

    corrupted = correct.model_copy(deep=True)
    incomplete_aggregate(corrupted)

    def unexpected_revision(*args):
        pytest.fail("Correction budget exceeded.")

    result = correct_proposal(
        corrupted,
        source,
        target,
        rows,
        revise=unexpected_revision,
        verifier=verify_records,
        max_attempts=0,
    )

    assert result["status"] == "budget_exhausted"
    assert result["correction_attempts"] == 0
    assert result["candidate_plan"] is None
