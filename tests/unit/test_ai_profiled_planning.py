"""Offline tests for AI planning evidence modes."""

import json
from types import SimpleNamespace

import pytest

from backend.migrato.ai.planner import (
    AIPlanningDraft,
    prepare_evidence,
    propose_migration,
)


def schemas():
    def make(dialect):
        return {
            "dialect": dialect,
            "tables": [
                {
                    "name": "people",
                    "row_count": 5,
                    "primary_key": ["id"],
                    "foreign_keys": [],
                    "unique_constraints": [],
                    "columns": [
                        {
                            "name": "id",
                            "type": "BIGINT",
                            "nullable": False,
                            "null_count": 0,
                            "distinct_count": 5,
                        }
                    ],
                }
            ],
        }

    return make("mysql"), make("postgresql")


def recording_client(captured):
    def parse(**kwargs):
        captured.update(kwargs)

        return SimpleNamespace(
            output_parsed=AIPlanningDraft(
                suggestions=[],
                plan=None,
                questions=[],
                assumptions=[],
            ),
            model=kwargs["model"],
            usage=None,
        )

    return SimpleNamespace(responses=SimpleNamespace(parse=parse))


def extract_payload(captured):
    return json.loads(captured["input"].split("\n\n", 1)[1])


def test_profiled_mode_sends_only_allowed_statistics():
    source, target = schemas()

    source["password"] = "DO_NOT_SEND"
    source["tables"][0]["sample_rows"] = ["DO_NOT_SEND"]
    source["tables"][0]["columns"][0]["sample_values"] = ["DO_NOT_SEND"]

    target["tables"][0]["row_count"] = 999
    target["tables"][0]["columns"][0]["distinct_count"] = 999

    captured = {}

    result = propose_migration(
        recording_client(captured),
        "test-model",
        source,
        target,
        evidence_mode="profiled",
    )

    payload = extract_payload(captured)

    assert result["evidence_mode"] == "profiled"
    assert payload["evidence_version"] == "2.0"

    source_table = payload["source"]["tables"][0]
    target_table = payload["target"]["tables"][0]

    assert source_table["row_count"] == 5
    assert source_table["columns"][0]["distinct_count"] == 5
    assert "row_count" not in target_table
    assert "distinct_count" not in target_table["columns"][0]
    assert "DO_NOT_SEND" not in captured["input"]
    assert captured["store"] is False


def test_default_mode_preserves_original_evidence():
    source, target = schemas()
    captured = {}

    result = propose_migration(
        recording_client(captured),
        "test-model",
        source,
        target,
    )

    assert result["evidence_mode"] == "schema"
    assert extract_payload(captured) == prepare_evidence(
        source,
        target,
    )


def test_unknown_evidence_mode_is_rejected():
    source, target = schemas()

    with pytest.raises(ValueError, match="Unsupported"):
        propose_migration(
            recording_client({}),
            "test-model",
            source,
            target,
            evidence_mode="untrusted",
        )


def test_missing_source_profiles_are_rejected():
    source, target = schemas()
    del source["tables"][0]["row_count"]

    captured = {}

    with pytest.raises(KeyError):
        propose_migration(
            recording_client(captured),
            "test-model",
            source,
            target,
            evidence_mode="profiled",
        )

    assert captured == {}


def financial_inputs():
    source, target = schemas()

    source["tables"][0]["name"] = "tbl_prk_vio"

    profile = {
        "scenario": "synthetic_parking",
        "grouped_by": "tbl_prk_vio.stat_cd",
        "groups": [
            {
                "status_code": 1,
                "citation_count": 5,
                "assessed_total": "250.00",
                "adjustment_total": "25.00",
                "payment_total": "225.00",
                "citations_without_payments": 0,
                "citations_with_multiple_payments": 1,
                "fully_adjusted_citations": 0,
            }
        ],
    }

    return source, target, profile


def test_financial_mode_sends_validated_aggregates():
    source, target, profile = financial_inputs()

    profile["business_rules"] = "DO_NOT_SEND"
    profile["status_meanings"] = "DO_NOT_SEND"
    profile["groups"][0]["extra"] = "DO_NOT_SEND"

    captured = {}

    result = propose_migration(
        recording_client(captured),
        "test-model",
        source,
        target,
        evidence_mode="financial",
        financial_profile=profile,
    )

    payload = extract_payload(captured)
    financial = payload["financial_relationships"]

    assert result["evidence_mode"] == "financial"
    assert financial["groups"][0]["payment_total"] == "225.00"
    assert financial["status_meanings"] == "unconfirmed"
    assert financial["currency_unit"] == "unconfirmed"
    assert "DO_NOT_SEND" not in captured["input"]
    assert "row_count" not in payload["target"]["tables"][0]
    assert captured["store"] is False
    assert result["approved"] is False


def test_financial_mode_requires_profile():
    source, target = schemas()
    captured = {}

    with pytest.raises(ValueError, match="required"):
        propose_migration(
            recording_client(captured),
            "test-model",
            source,
            target,
            evidence_mode="financial",
        )

    assert captured == {}


def test_financial_profile_count_mismatch():
    source, target, profile = financial_inputs()
    profile["groups"][0]["citation_count"] = 4

    captured = {}

    with pytest.raises(ValueError, match="row count mismatch"):
        propose_migration(
            recording_client(captured),
            "test-model",
            source,
            target,
            evidence_mode="financial",
            financial_profile=profile,
        )

    assert captured == {}


def test_financial_profile_rejected_in_schema_mode():
    source, target, profile = financial_inputs()
    captured = {}

    with pytest.raises(ValueError, match="requires financial mode"):
        propose_migration(
            recording_client(captured),
            "test-model",
            source,
            target,
            financial_profile=profile,
        )

    assert captured == {}


def test_financial_mode_requires_citation_table():
    source, target, profile = financial_inputs()
    source["tables"][0]["name"] = "unrelated_table"

    captured = {}

    with pytest.raises(ValueError, match="source table is missing"):
        propose_migration(
            recording_client(captured),
            "test-model",
            source,
            target,
            evidence_mode="financial",
            financial_profile=profile,
        )

    assert captured == {}


def test_complete_coverage_prompt_is_opt_in():
    source, target = schemas()
    captured = {}

    result = propose_migration(
        recording_client(captured),
        "test-model",
        source,
        target,
        complete_coverage=True,
    )

    assert "exactly one MappingSuggestion" in captured["instructions"]
    assert 'operation="unknown"' in captured["instructions"]
    assert result["complete_coverage_requested"] is True
    assert result["approved"] is False


def test_default_prompt_is_unchanged():
    source, target = schemas()
    captured = {}

    result = propose_migration(
        recording_client(captured),
        "test-model",
        source,
        target,
    )

    assert "Coverage requirement:" not in captured["instructions"]
    assert result["complete_coverage_requested"] is False


def test_invalid_complete_coverage_flag_is_rejected():
    source, target = schemas()
    captured = {}

    with pytest.raises(ValueError, match="boolean"):
        propose_migration(
            recording_client(captured),
            "test-model",
            source,
            target,
            complete_coverage="yes",
        )

    assert captured == {}
