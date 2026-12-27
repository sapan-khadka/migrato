"""Regression tests for scoped correction patches."""

import pytest

from backend.migrato.ai.correction import (
    evaluate_proposal,
    proposal_digest,
)
from backend.migrato.ai.patch import (
    CorrectionPatch,
    PatchError,
    apply_patch,
)
from benchmarks.experiments.ce01 import load_experiment
from examples.parking.ground_truth.verify_records import (
    verify_records,
)

SCOPE = {("transactions", "amount_cents")}


@pytest.fixture
def experiment():
    return load_experiment()


def build_patch(draft):
    field = next(
        item
        for item in draft.suggestions
        if (item.target_table, item.target_column) in SCOPE
    ).model_copy(deep=True)

    field.operation = "dollars_to_cents"

    return CorrectionPatch(
        base_digest=proposal_digest(draft),
        replacements=[field],
        questions=[],
        assumptions=[],
    )


def test_patch_preserves_unrelated_fields(experiment):
    draft = experiment[3]
    before = draft.model_dump()
    patch = build_patch(draft)

    merged = apply_patch(draft, patch, allowed_fields=SCOPE)

    assert len(merged.suggestions) == 30
    assert draft.model_dump() == before

    changes = [
        (old.target_table, old.target_column)
        for old, new in zip(
            draft.suggestions,
            merged.suggestions,
            strict=True,
        )
        if old != new
    ]

    assert changes == [("transactions", "amount_cents")]


def test_stale_patch_rejected(experiment):
    draft = experiment[3]
    patch = build_patch(draft)
    patch.base_digest = "0" * 64

    with pytest.raises(PatchError, match="Stale"):
        apply_patch(draft, patch, allowed_fields=SCOPE)


def test_out_of_scope_replacement_rejected(experiment):
    draft = experiment[3]
    patch = build_patch(draft)

    unrelated = next(
        item
        for item in draft.suggestions
        if (item.target_table, item.target_column) not in SCOPE
    )

    patch.replacements.append(unrelated)

    with pytest.raises(PatchError, match="outside"):
        apply_patch(draft, patch, allowed_fields=SCOPE)


def test_duplicate_replacement_rejected(experiment):
    draft = experiment[3]
    patch = build_patch(draft)
    patch.replacements.append(patch.replacements[0])

    with pytest.raises(PatchError, match="Duplicate"):
        apply_patch(draft, patch, allowed_fields=SCOPE)


def test_empty_patch_rejected(experiment):
    draft = experiment[3]
    patch = build_patch(draft)
    patch.replacements = []

    with pytest.raises(PatchError, match="Empty"):
        apply_patch(draft, patch, allowed_fields=SCOPE)


def test_empty_scope_rejected(experiment):
    draft = experiment[3]

    with pytest.raises(PatchError, match="No authorized"):
        apply_patch(
            draft,
            build_patch(draft),
            allowed_fields=set(),
        )


def test_unknown_scope_rejected(experiment):
    draft = experiment[3]

    with pytest.raises(PatchError, match="Unknown"):
        apply_patch(
            draft,
            build_patch(draft),
            allowed_fields={("unknown_table", "unknown_field")},
        )


def test_clarification_is_preserved(experiment):
    draft = experiment[3]
    patch = build_patch(draft)

    patch.replacements = []
    patch.questions = ["Additional business evidence required."]

    merged = apply_patch(draft, patch, allowed_fields=SCOPE)

    assert merged.questions == patch.questions
    assert merged.suggestions == draft.suggestions


def test_unresolved_original_rejected(experiment):
    draft = experiment[3]
    draft.questions = ["Unresolved requirement."]

    with pytest.raises(PatchError, match="unresolved"):
        apply_patch(
            draft,
            build_patch(draft),
            allowed_fields=SCOPE,
        )


def test_merged_patch_passes_independent_verification(experiment):
    source, target, rows, draft, _ = experiment

    merged = apply_patch(
        draft,
        build_patch(draft),
        allowed_fields=SCOPE,
    )

    result = evaluate_proposal(
        merged,
        source,
        target,
        rows,
        verifier=verify_records,
    )

    assert result["status"] == "review_required"
