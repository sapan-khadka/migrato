import pytest

from backend.migrato.baseline import (
    name_similarity,
    rank_mappings,
    type_family,
    type_similarity,
)


def table(name, columns, primary_key=None):
    return {
        "name": name,
        "columns": [
            {
                "name": column_name,
                "type": dtype,
                "nullable": False,
            }
            for column_name, dtype in columns
        ],
        "primary_key": primary_key or [],
        "foreign_keys": [],
        "unique_constraints": [],
    }


def test_normalized_names():
    assert name_similarity("user_id", "UserID") == 1.0


def test_type_families():
    assert type_family("BIGINT") == "integer"
    assert type_family("DECIMAL(12,2)") == "decimal"
    assert type_family("VARCHAR(200)") == "text"
    assert type_family("UUID") == "uuid"
    assert type_family("DATETIME") == "timestamp"


def test_type_compatibility():
    assert type_similarity("BIGINT", "INTEGER") == 1.0
    assert type_similarity("DECIMAL", "BIGINT") == 0.6
    assert type_similarity("VARCHAR", "INTEGER") == 0.0


def test_exact_table_and_column_rank_first():
    source = {
        "tables": [
            table("vehicles", [("plate", "VARCHAR")]),
            table(
                "accounts",
                [("id", "BIGINT"), ("email", "VARCHAR")],
                ["id"],
            ),
        ]
    }

    target = {
        "tables": [
            table(
                "accounts",
                [("id", "BIGINT"), ("email", "TEXT")],
                ["id"],
            )
        ]
    }

    result = rank_mappings(source, target)

    best = result["mappings"][0]["candidates"][0]

    assert best["source_table"] == "accounts"
    assert best["score"] == 1.0

    for column in best["columns"]:
        assert column["candidates"][0]["source_column"] == column["target_column"]


def test_requires_human_review():
    schema = {"tables": [table("accounts", [("id", "BIGINT")])]}

    result = rank_mappings(schema, schema)

    assert result["approved"] is False
    assert result["mappings"][0]["requires_review"]

    best = result["mappings"][0]["candidates"][0]
    assert best["columns"][0]["requires_review"]


def test_deterministic_results():
    schema = {"tables": [table("accounts", [("id", "BIGINT")])]}

    assert rank_mappings(schema, schema) == rank_mappings(schema, schema)


def test_empty_source():
    result = rank_mappings(
        {"tables": []},
        {"tables": [table("accounts", [("id", "BIGINT")])]},
    )

    assert result["mappings"][0]["candidates"] == []


def test_invalid_top_k():
    with pytest.raises(ValueError):
        rank_mappings(
            {"tables": []},
            {"tables": []},
            top_k=0,
        )
