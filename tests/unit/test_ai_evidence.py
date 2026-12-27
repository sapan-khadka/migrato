"""Tests for enriched AI planning evidence."""

from copy import deepcopy

import pytest

from backend.migrato.ai.evidence import build_evidence


def schema():
    return {
        "dialect": "mysql",
        "tables": [
            {
                "name": "people",
                "row_count": 100,
                "primary_key": ["id"],
                "foreign_keys": [],
                "unique_constraints": [],
                "columns": [
                    {
                        "name": "id",
                        "type": "BIGINT",
                        "nullable": False,
                        "null_count": 0,
                        "distinct_count": 100,
                    }
                ],
            }
        ],
    }


def test_source_profiles_are_preserved():
    result = build_evidence(schema(), schema())

    table = result["source"]["tables"][0]

    assert table["row_count"] == 100
    assert table["columns"][0]["distinct_count"] == 100
    assert table["columns"][0]["null_count"] == 0


def test_destination_profiles_are_excluded():
    result = build_evidence(schema(), schema())

    table = result["target"]["tables"][0]

    assert "row_count" not in table
    assert "distinct_count" not in table["columns"][0]
    assert "null_count" not in table["columns"][0]


def test_raw_records_and_extra_fields_are_excluded():
    source = schema()

    source["password"] = "DO_NOT_SEND"

    source["tables"][0]["sample_rows"] = [{"id": "DO_NOT_SEND"}]

    source["tables"][0]["columns"][0]["sample_values"] = ["DO_NOT_SEND"]

    source["tables"][0]["foreign_keys"] = [
        {
            "columns": ["id"],
            "referred_table": "parent",
            "referred_columns": ["id"],
            "extra": "DO_NOT_SEND",
        }
    ]

    result = build_evidence(source, schema())

    assert "DO_NOT_SEND" not in str(result)


@pytest.mark.parametrize("value", [-1, True, "100", None])
def test_invalid_row_counts_are_rejected(value):
    source = schema()
    source["tables"][0]["row_count"] = value

    with pytest.raises(ValueError):
        build_evidence(source, schema())


def test_impossible_null_count_is_rejected():
    source = schema()
    source["tables"][0]["columns"][0]["null_count"] = 101

    with pytest.raises(ValueError):
        build_evidence(source, schema())


def test_impossible_distinct_count_is_rejected():
    source = schema()
    source["tables"][0]["columns"][0]["distinct_count"] = 101

    with pytest.raises(ValueError):
        build_evidence(source, schema())


def test_input_is_not_modified():
    source = schema()
    original = deepcopy(source)

    build_evidence(source, schema())

    assert source == original


def test_evidence_size_limit():
    source = schema()
    source["tables"][0]["name"] = "x" * 60000

    with pytest.raises(ValueError, match="safety limit"):
        build_evidence(source, schema())
