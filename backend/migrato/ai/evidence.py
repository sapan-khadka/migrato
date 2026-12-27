"""Bounded, privacy-conscious evidence for migration planning."""

import json

MAX_EVIDENCE_BYTES = 50_000


def nonnegative_count(value):
    if type(value) is not int or value < 0:
        raise ValueError("Invalid profile count.")
    return value


def clean_schema(schema, *, include_profiles=False):
    tables = []

    for table in schema["tables"]:
        item = {
            "name": table["name"],
            "primary_key": list(table["primary_key"]),
            "foreign_keys": [
                {
                    "columns": list(fk["columns"]),
                    "referred_table": fk["referred_table"],
                    "referred_columns": list(fk["referred_columns"]),
                }
                for fk in table["foreign_keys"]
            ],
            "unique_constraints": [
                list(columns) for columns in table["unique_constraints"]
            ],
            "columns": [],
        }

        if include_profiles:
            row_count = nonnegative_count(table["row_count"])
            item["row_count"] = row_count

        for column in table["columns"]:
            field = {
                "name": column["name"],
                "type": column["type"],
                "nullable": column["nullable"],
            }

            if include_profiles:
                nulls = nonnegative_count(column["null_count"])
                distinct = nonnegative_count(column["distinct_count"])

                if nulls > row_count:
                    raise ValueError("Null count exceeds row count.")

                if distinct > row_count - nulls:
                    raise ValueError("Distinct count exceeds non-null count.")

                field["null_count"] = nulls
                field["distinct_count"] = distinct

            item["columns"].append(field)

        tables.append(item)

    return {
        "dialect": schema["dialect"],
        "tables": tables,
    }


def build_evidence(source_schema, target_schema):
    """Include source statistics but never destination records."""

    evidence = {
        "evidence_version": "2.0",
        "source": clean_schema(
            source_schema,
            include_profiles=True,
        ),
        "target": clean_schema(
            target_schema,
            include_profiles=False,
        ),
    }

    encoded = json.dumps(
        evidence,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

    if len(encoded) > MAX_EVIDENCE_BYTES:
        raise ValueError("AI evidence exceeds safety limit.")

    return evidence
