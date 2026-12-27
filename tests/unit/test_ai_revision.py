"""Offline integration tests for human-assisted AI revision."""

import hashlib
import json
from types import SimpleNamespace

import pytest
from test_ai_clarifications import approved_document
from test_ai_structured_planner import fixtures, valid_draft

from backend.migrato.ai.aggregate_evidence import clean_financial_profile
from backend.migrato.ai.evidence import build_evidence
from backend.migrato.ai.revision import revise_migration
from backend.migrato.ai.structured import StructuredDraft


def revision_inputs():
    source, target, profile = fixtures()

    evidence = build_evidence(source, target)
    evidence["financial_relationships"] = clean_financial_profile(profile)

    payload = json.dumps(evidence, sort_keys=True)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()

    original = valid_draft().model_dump(mode="json")
    original["evidence_sha256"] = digest
    original["questions"] = ["Which business rules apply?"]

    return {
        "model": "test-model",
        "source_schema": source,
        "target_schema": target,
        "original_report": original,
        "financial_profile": profile,
        "clarifications": approved_document(),
        "scenario": "test_scenario",
    }


def fake_client(captured, draft):
    def parse(**kwargs):
        captured.update(kwargs)

        return SimpleNamespace(
            output_parsed=draft,
            model=kwargs["model"],
            usage=SimpleNamespace(
                input_tokens=100,
                output_tokens=50,
                total_tokens=150,
            ),
        )

    return SimpleNamespace(responses=SimpleNamespace(parse=parse))


def test_revision_remains_review_only():
    captured = {}
    report = revise_migration(
        fake_client(captured, valid_draft()),
        **revision_inputs(),
    )

    assert report["status"] == "review_required"
    assert report["approved"] is False
    assert report["migration_execution_authorized"] is False
    assert report["candidate_plan"] is None
    assert report["mapping_coverage"]["complete"]
    assert report["usage"]["total_tokens"] == 150


def test_revision_receives_approved_business_rules():
    captured = {}
    inputs = revision_inputs()

    report = revise_migration(
        fake_client(captured, valid_draft()),
        **inputs,
    )

    payload = json.loads(captured["input"])

    assert captured["text_format"] is StructuredDraft
    assert captured["store"] is False

    assert (
        payload["approved_business_requirements"]["rules"]
        == (inputs["clarifications"]["rules"])
    )

    assert payload["original_proposal"]["questions"] == ["Which business rules apply?"]

    assert (
        report["clarification_sha256"] == (inputs["clarifications"]["approval_sha256"])
    )


def test_unapproved_rules_stop_before_provider_call():
    captured = {}
    inputs = revision_inputs()
    inputs["clarifications"]["status"] = "pending_review"

    with pytest.raises(ValueError, match="not approved"):
        revise_migration(
            fake_client(captured, valid_draft()),
            **inputs,
        )

    assert captured == {}


def test_modified_rules_stop_before_provider_call():
    captured = {}
    inputs = revision_inputs()

    inputs["clarifications"]["rules"][0]["requirement"] = "Modified after approval."

    with pytest.raises(ValueError, match="digest mismatch"):
        revise_migration(
            fake_client(captured, valid_draft()),
            **inputs,
        )

    assert captured == {}


def test_changed_evidence_stops_before_provider_call():
    captured = {}
    inputs = revision_inputs()

    inputs["source_schema"]["tables"][0]["row_count"] = 6

    with pytest.raises(ValueError, match="evidence mismatch"):
        revise_migration(
            fake_client(captured, valid_draft()),
            **inputs,
        )

    assert captured == {}


def test_missing_revision_response_is_rejected():
    with pytest.raises(RuntimeError, match="revised proposal"):
        revise_migration(
            fake_client({}, None),
            **revision_inputs(),
        )


def test_unresolved_questions_are_preserved():
    draft = valid_draft()
    draft.questions = ["Additional clarification required."]
    draft.suggestions[0].needs_review = True

    report = revise_migration(
        fake_client({}, draft),
        **revision_inputs(),
    )

    assert report["questions"] == ["Additional clarification required."]

    assert len(report["mapping_coverage"]["unresolved_fields"]) == 1

    assert report["candidate_plan"] is None


def test_revision_excludes_unrelated_metadata():
    captured = {}
    inputs = revision_inputs()

    inputs["source_schema"]["secret"] = "DO_NOT_SEND"
    inputs["original_report"]["reference_plan"] = "DO_NOT_SEND"
    inputs["target_schema"]["tables"][0]["sample_rows"] = ["DO_NOT_SEND"]

    revise_migration(
        fake_client(captured, valid_draft()),
        **inputs,
    )

    assert "DO_NOT_SEND" not in captured["input"]


def test_original_proposal_is_not_modified():
    inputs = revision_inputs()
    before = json.dumps(inputs["original_report"], sort_keys=True)

    revise_migration(
        fake_client({}, valid_draft()),
        **inputs,
    )

    after = json.dumps(inputs["original_report"], sort_keys=True)

    assert before == after
