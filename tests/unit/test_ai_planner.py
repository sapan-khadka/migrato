"""Offline tests for AI planning safeguards."""

from types import SimpleNamespace

import pytest

from backend.migrato.ai.planner import (
    AIPlanningDraft,
    MappingSuggestion,
    prepare_evidence,
    propose_migration,
)


def schema(dialect, table_name, column_name):
    return {
        "dialect": dialect,
        "tables": [
            {
                "name": table_name,
                "columns": [
                    {
                        "name": column_name,
                        "type": "TEXT",
                        "nullable": False,
                    }
                ],
                "primary_key": [column_name],
                "foreign_keys": [],
                "unique_constraints": [],
            }
        ],
    }


def schemas():
    return (
        schema("mysql", "legacy_person", "person_name"),
        schema("postgresql", "people", "full_name"),
    )


def suggestion(**overrides):
    data = {
        "source_table": "legacy_person",
        "source_column": "person_name",
        "target_table": "people",
        "target_column": "full_name",
        "operation": "copy",
        "explanation": "Possible semantic correspondence.",
        "needs_review": True,
        "confidence": 0.75,
    }
    data.update(overrides)
    return MappingSuggestion(**data)


def fake_client(draft):
    def parse(**kwargs):
        assert kwargs["store"] is False
        assert kwargs["text_format"] is AIPlanningDraft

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


def test_evidence_does_not_include_row_values_or_secrets():
    source, target = schemas()

    source["tables"][0]["sample_rows"] = [{"person_name": "DO_NOT_SEND"}]
    source["database_password"] = "DO_NOT_SEND"

    evidence = prepare_evidence(source, target)

    assert "DO_NOT_SEND" not in str(evidence)
    assert evidence["source"]["tables"][0]["name"] == ("legacy_person")


def test_ambiguous_draft_requires_review():
    source, target = schemas()

    draft = AIPlanningDraft(
        suggestions=[suggestion()],
        plan=None,
        questions=["Is the name copied without modification?"],
        assumptions=[],
    )

    result = propose_migration(
        fake_client(draft),
        "test-model",
        source,
        target,
    )

    assert result["status"] == "review_required"
    assert result["approved"] is False
    assert result["candidate_plan"] is None
    assert result["plan_validation_errors"] == []
    assert result["usage"]["total_tokens"] == 150


def test_unknown_source_column_is_rejected():
    source, target = schemas()

    draft = AIPlanningDraft(
        suggestions=[suggestion(source_column="invented_column")],
        plan=None,
        questions=[],
        assumptions=[],
    )

    result = propose_migration(
        fake_client(draft),
        "test-model",
        source,
        target,
    )

    assert "unknown source column" in str(result["plan_validation_errors"])
    assert result["approved"] is False


def test_unknown_operation_requires_review():
    source, target = schemas()

    draft = AIPlanningDraft(
        suggestions=[
            suggestion(
                operation="unknown",
                needs_review=False,
            )
        ],
        plan=None,
        questions=[],
        assumptions=[],
    )

    result = propose_migration(
        fake_client(draft),
        "test-model",
        source,
        target,
    )

    assert "must require review" in str(result["plan_validation_errors"])


def test_invalid_confidence_is_rejected():
    with pytest.raises(ValueError):
        suggestion(confidence=1.5)


def test_evidence_size_limit_is_enforced():
    source, target = schemas()
    source["tables"][0]["columns"][0]["name"] = "x" * 60_000

    with pytest.raises(ValueError, match="safety limit"):
        prepare_evidence(source, target)
