"""Conventional schema-mapping candidate ranking."""

import re
from difflib import SequenceMatcher


def normalize_name(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def name_similarity(left, right):
    return SequenceMatcher(
        None,
        normalize_name(left),
        normalize_name(right),
        autojunk=False,
    ).ratio()


def type_family(value):
    value = value.upper()

    if "UUID" in value:
        return "uuid"

    if "BOOL" in value:
        return "boolean"

    if any(x in value for x in ("TIMESTAMP", "DATETIME")):
        return "timestamp"

    if value.startswith("DATE"):
        return "date"

    if any(x in value for x in ("DECIMAL", "NUMERIC")):
        return "decimal"

    if any(x in value for x in ("FLOAT", "DOUBLE", "REAL")):
        return "float"

    if "INT" in value:
        return "integer"

    if any(x in value for x in ("CHAR", "TEXT", "VARCHAR")):
        return "text"

    return value


def type_similarity(left, right):
    a = type_family(left)
    b = type_family(right)

    if a == b:
        return 1.0

    numeric = {"integer", "decimal", "float"}

    if a in numeric and b in numeric:
        return 0.6

    if {a, b} == {"integer", "uuid"}:
        return 0.4

    if {a, b} == {"date", "timestamp"}:
        return 0.6

    return 0.0


def foreign_key_columns(table):
    return {column for fk in table["foreign_keys"] for column in fk["columns"]}


def column_score(source, target, source_table, target_table):
    name = name_similarity(source["name"], target["name"])

    dtype = type_similarity(source["type"], target["type"])

    source_pk = source["name"] in source_table["primary_key"]
    target_pk = target["name"] in target_table["primary_key"]

    source_fk = source["name"] in foreign_key_columns(source_table)
    target_fk = target["name"] in foreign_key_columns(target_table)

    pk = float(source_pk == target_pk)
    fk = float(source_fk == target_fk)

    score = 0.50 * name + 0.30 * dtype + 0.10 * pk + 0.10 * fk

    return {
        "score": round(score, 4),
        "evidence": {
            "name_similarity": round(name, 4),
            "type_similarity": dtype,
            "primary_key_role_match": bool(pk),
            "foreign_key_role_match": bool(fk),
        },
    }


def table_score(source, target):
    name = name_similarity(source["name"], target["name"])

    source_columns = source["columns"]
    target_columns = target["columns"]

    size = min(len(source_columns), len(target_columns)) / max(
        len(source_columns), len(target_columns), 1
    )

    matches = []

    for column in target_columns:
        best = max(
            (
                column_score(candidate, column, source, target)["score"]
                for candidate in source_columns
            ),
            default=0.0,
        )
        matches.append(best)

    structure = sum(matches) / max(len(matches), 1)

    return round(
        0.45 * name + 0.15 * size + 0.40 * structure,
        4,
    )


def rank_mappings(source_schema, target_schema, *, top_k=3):
    if top_k < 1:
        raise ValueError("top_k must be positive.")

    results = []

    for target in target_schema["tables"]:
        table_candidates = []

        for source in source_schema["tables"]:
            columns = []

            for target_column in target["columns"]:
                candidates = []

                for source_column in source["columns"]:
                    match = column_score(
                        source_column,
                        target_column,
                        source,
                        target,
                    )

                    candidates.append(
                        {
                            "source_column": source_column["name"],
                            **match,
                        }
                    )

                candidates.sort(
                    key=lambda item: (
                        -item["score"],
                        item["source_column"],
                    )
                )

                columns.append(
                    {
                        "target_column": target_column["name"],
                        "candidates": candidates[:top_k],
                        "requires_review": True,
                    }
                )

            table_candidates.append(
                {
                    "source_table": source["name"],
                    "score": table_score(source, target),
                    "columns": columns,
                }
            )

        table_candidates.sort(
            key=lambda item: (
                -item["score"],
                item["source_table"],
            )
        )

        results.append(
            {
                "target_table": target["name"],
                "candidates": table_candidates[:top_k],
                "requires_review": True,
            }
        )

    return {
        "planner": "traditional_v1",
        "score_kind": "heuristic_similarity",
        "approved": False,
        "mappings": results,
    }
