"""Offline contract tests for the AI correction provider."""

import json
from types import SimpleNamespace

import pytest
from test_ai_clarifications import approved_document
from test_ai_structured_planner import valid_draft

from backend.migrato.ai.correction_provider import (
    make_correction_callback,
)
from backend.migrato.ai.structured import StructuredDraft

SOURCE = {
    "dialect": "mysql",
    "tables": [
        {
            "name": "old",
            "primary_key": ["id"],
            "foreign_keys": [],
            "unique_constraints": [],
            "columns": [
                {
                    "name": "id",
                    "type": "BIGINT",
                    "nullable": False,
                }
            ],
        }
    ],
}

TARGET = {
    "dialect": "postgresql",
    "tables": [
        {
            "name": "new",
            "primary_key": ["id"],
            "foreign_keys": [],
            "unique_constraints": [],
            "columns": [
                {
                    "name": "id",
                    "type": "UUID",
                    "nullable": False,
                }
            ],
        }
    ],
}

DIAGNOSTICS = [
    {
        "stage": "compilation",
        "code": "PLAN_COMPILATION_FAILED",
        "message": (
            "Cannot compile target field: ('new', 'id'); password=SECRET_PASSWORD"
        ),
    }
]


def fake_client(captured, output=None):
    if output is None:
        output = valid_draft()

    def parse(**kwargs):
        captured.append(kwargs)
        return SimpleNamespace(
            output_parsed=output,
            model=kwargs["model"],
            usage=SimpleNamespace(
                input_tokens=120,
                output_tokens=60,
                total_tokens=180,
            ),
        )

    return SimpleNamespace(responses=SimpleNamespace(parse=parse))


def test_provider_receives_sanitized_evidence():
    captured = []
    metrics = []

    source = dict(SOURCE, secret="SECRET_SOURCE")
    target = dict(TARGET, secret="SECRET_TARGET")

    callback = make_correction_callback(
        fake_client(captured),
        "test-model",
        source,
        target,
        clarifications=approved_document(),
        scenario="test_scenario",
        metrics=metrics,
    )

    revised = callback(valid_draft(), DIAGNOSTICS)

    assert isinstance(revised, StructuredDraft)
    assert len(captured) == 1

    request = captured[0]
    payload = json.loads(request["input"])

    assert request["store"] is False
    assert request["text_format"] is StructuredDraft
    assert payload["diagnostics"][0]["code"] == ("PLAN_COMPILATION_FAILED")
    assert "message" not in payload["diagnostics"][0]

    for secret in (
        "SECRET_PASSWORD",
        "SECRET_SOURCE",
        "SECRET_TARGET",
    ):
        assert secret not in request["input"]

    assert metrics[0]["total_tokens"] == 180


def test_callback_creation_never_calls_provider():
    captured = []

    make_correction_callback(
        fake_client(captured),
        "test-model",
        SOURCE,
        TARGET,
        clarifications=approved_document(),
        scenario="test_scenario",
        metrics=[],
    )

    assert captured == []


def test_empty_diagnostics_rejected_without_provider_call():
    captured = []

    callback = make_correction_callback(
        fake_client(captured),
        "test-model",
        SOURCE,
        TARGET,
        clarifications=approved_document(),
        scenario="test_scenario",
        metrics=[],
    )

    with pytest.raises(ValueError, match="No usable"):
        callback(valid_draft(), [])

    assert captured == []


def test_unsupported_diagnostic_rejected_without_call():
    captured = []

    callback = make_correction_callback(
        fake_client(captured),
        "test-model",
        SOURCE,
        TARGET,
        clarifications=approved_document(),
        scenario="test_scenario",
        metrics=[],
    )

    with pytest.raises(ValueError, match="Unsupported"):
        callback(
            valid_draft(),
            [{"stage": "unknown", "code": "UNKNOWN"}],
        )

    assert captured == []


def test_missing_business_rules_rejected():
    with pytest.raises(ValueError, match="clarification version"):
        make_correction_callback(
            fake_client([]),
            "test-model",
            SOURCE,
            TARGET,
            clarifications={},
            scenario="test_scenario",
            metrics=[],
        )


def test_provider_empty_response_fails_closed():

    client = SimpleNamespace(
        responses=SimpleNamespace(
            parse=lambda **kwargs: SimpleNamespace(
                output_parsed=None,
                model=kwargs["model"],
                usage=None,
            )
        )
    )

    callback = make_correction_callback(
        client,
        "test-model",
        SOURCE,
        TARGET,
        clarifications=approved_document(),
        scenario="test_scenario",
        metrics=[],
    )

    with pytest.raises(RuntimeError, match="no correction"):
        callback(valid_draft(), DIAGNOSTICS)


def test_unapproved_clarifications_rejected():
    captured = []
    document = approved_document()
    document["status"] = "pending_review"

    with pytest.raises(ValueError, match="not approved"):
        make_correction_callback(
            fake_client(captured),
            "test-model",
            SOURCE,
            TARGET,
            clarifications=document,
            scenario="test_scenario",
            metrics=[],
        )

    assert captured == []


def test_modified_clarifications_rejected():
    captured = []
    document = approved_document()
    document["rules"][0]["requirement"] = "Modified requirement."

    with pytest.raises(ValueError, match="digest mismatch"):
        make_correction_callback(
            fake_client(captured),
            "test-model",
            SOURCE,
            TARGET,
            clarifications=document,
            scenario="test_scenario",
            metrics=[],
        )

    assert captured == []


def test_provider_budget_enforced():
    captured = []

    callback = make_correction_callback(
        fake_client(captured),
        "test-model",
        SOURCE,
        TARGET,
        clarifications=approved_document(),
        scenario="test_scenario",
        metrics=[],
    )

    callback(valid_draft(), DIAGNOSTICS)
    callback(valid_draft(), DIAGNOSTICS)

    with pytest.raises(RuntimeError, match="budget exhausted"):
        callback(valid_draft(), DIAGNOSTICS)

    assert len(captured) == 2


def test_proposal_explanation_not_transmitted():
    captured = []

    callback = make_correction_callback(
        fake_client(captured),
        "test-model",
        SOURCE,
        TARGET,
        clarifications=approved_document(),
        scenario="test_scenario",
        metrics=[],
    )

    draft = valid_draft()
    draft.suggestions[0].explanation = "PRIVATE_EXPLANATION"

    callback(draft, DIAGNOSTICS)

    assert "PRIVATE_EXPLANATION" not in captured[0]["input"]
    assert draft.suggestions[0].explanation == "PRIVATE_EXPLANATION"


def test_unresolved_business_questions_block_provider():
    captured = []

    callback = make_correction_callback(
        fake_client(captured),
        "test-model",
        SOURCE,
        TARGET,
        clarifications=approved_document(),
        scenario="test_scenario",
        metrics=[],
    )

    draft = valid_draft()
    draft.questions = ["PRIVATE_QUESTION"]

    with pytest.raises(ValueError, match="Unresolved"):
        callback(draft, DIAGNOSTICS)

    assert captured == []
