"""Deterministic coverage checks for AI mapping suggestions."""

from collections import Counter


def check_mapping_coverage(suggestions, target_schema):
    """Account for every target field, including explicit abstentions."""
    expected = {
        (table["name"], column["name"])
        for table in target_schema["tables"]
        for column in table["columns"]
    }

    keys = [(item.target_table, item.target_column) for item in suggestions]

    counts = Counter(keys)

    covered = expected.intersection(counts)

    missing = sorted(expected - covered)
    duplicates = sorted(key for key, count in counts.items() if count > 1)
    unexpected = sorted(set(counts) - expected)

    abstentions = sorted(
        key
        for key in covered
        if any(
            item.target_table == key[0]
            and item.target_column == key[1]
            and item.operation == "unknown"
            and item.needs_review
            for item in suggestions
        )
    )

    unresolved = sorted(
        {
            (item.target_table, item.target_column)
            for item in suggestions
            if (item.operation == "unknown" or item.needs_review)
            and (item.target_table, item.target_column) in expected
        }
    )

    return {
        "expected_count": len(expected),
        "covered_count": len(covered),
        "missing": [{"table": table, "column": column} for table, column in missing],
        "duplicates": [
            {"table": table, "column": column} for table, column in duplicates
        ],
        "unexpected": [
            {"table": table, "column": column} for table, column in unexpected
        ],
        "explicit_abstentions": [
            {"table": table, "column": column} for table, column in abstentions
        ],
        "complete": (not missing and not duplicates and not unexpected),
        "unresolved_fields": [
            {"table": table, "column": column} for table, column in unresolved
        ],
        "fully_resolved": (
            not missing and not duplicates and not unexpected and not unresolved
        ),
    }
