"""Offline tests for the structured AI provider boundary."""

from types import SimpleNamespace

import pytest

from backend.migrato.ai.structured import (
    StructuredDraft,
    StructuredSuggestion,
)
from backend.migrato.ai.structured_planner import (
    propose_structured_migration,
)


def fixtures():
    source = {
        "dialect": "mysql",
        "tables": [
            {
                "name": "tbl_prk_vio",
                "row_count": 5,
                "primary_key": ["vio_no"],
                "foreign_keys": [],
                "unique_constraints": [],
                "columns": [
                    {
                        "name": "vio_no",
                        "type": "BIGINT",
                        "nullable": False,
                        "null_count": 0,
                        "distinct_count": 5,
                    }
                ],
            }
        ],
    }

    target = {
        "dialect": "postgresql",
        "tables": [
            {
                "name": "citations",
                "row_count": 999,
                "primary_key": ["legacy_violation_id"],
                "foreign_keys": [],
                "unique_constraints": [],
                "columns": [
                    {
                        "name": "legacy_violation_id",
                        "type": "BIGINT",
                        "nullable": False,
                    }
                ],
            }
        ],
    }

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


def fake_client(captured, draft):
    def parse(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            output_parsed=draft,
            model=kwargs["model"],
            usage=None,
        )

    return SimpleNamespace(responses=SimpleNamespace(parse=parse))


def valid_draft():
    return StructuredDraft(
        suggestions=[
            StructuredSuggestion(
                source_table="tbl_prk_vio",
                target_table="citations",
                target_column="legacy_violation_id",
                operation="copy",
                inputs=[
                    {
                        "kind": "column",
                        "column": "vio_no",
                        "table": None,
                        "value_column": None,
                        "foreign_key": None,
                        "local_key": None,
                    }
                ],
                part=None,
                namespace=None,
                enum_entries=None,
                explanation="Preserve the legacy identifier.",
                needs_review=False,
                confidence=0.95,
            )
        ],
        questions=[],
        assumptions=[],
    )


def test_structured_request_is_review_only():
    source, target, profile = fixtures()
    captured = {}

    report = propose_structured_migration(
        fake_client(captured, valid_draft()),
        "test-model",
        source,
        target,
        financial_profile=profile,
    )

    assert captured["text_format"] is StructuredDraft
    assert captured["store"] is False
    assert report["approved"] is False
    assert report["candidate_plan"] is None
    assert report["mapping_coverage"]["complete"]
    assert report["validation_errors"] == []


def test_untrusted_extra_fields_are_excluded():
    source, target, profile = fixtures()
    source["secret"] = "DO_NOT_SEND"
    target["tables"][0]["sample_rows"] = ["DO_NOT_SEND"]
    profile["business_rules"] = "DO_NOT_SEND"

    captured = {}

    propose_structured_migration(
        fake_client(captured, valid_draft()),
        "test-model",
        source,
        target,
        financial_profile=profile,
    )

    assert "DO_NOT_SEND" not in captured["input"]
    assert '"row_count": 999' not in captured["input"]


def test_count_mismatch_stops_before_api_request():
    source, target, profile = fixtures()
    profile["groups"][0]["citation_count"] = 4
    captured = {}

    with pytest.raises(ValueError, match="row count mismatch"):
        propose_structured_migration(
            fake_client(captured, valid_draft()),
            "test-model",
            source,
            target,
            financial_profile=profile,
        )

    assert captured == {}


def test_invalid_source_reference_is_reported():
    source, target, profile = fixtures()
    draft = valid_draft()
    draft.suggestions[0].inputs[0].column = "invented_column"

    report = propose_structured_migration(
        fake_client({}, draft),
        "test-model",
        source,
        target,
        financial_profile=profile,
    )

    assert "unknown source column" in str(report["validation_errors"])
    assert report["candidate_plan"] is None


def test_missing_parsed_response_is_rejected():
    source, target, profile = fixtures()
    captured = {}

    with pytest.raises(RuntimeError, match="structured draft"):
        propose_structured_migration(
            fake_client(captured, None),
            "test-model",
            source,
            target,
            financial_profile=profile,
        )
