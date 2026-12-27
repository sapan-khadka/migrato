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
