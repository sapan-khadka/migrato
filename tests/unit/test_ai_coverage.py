"""Tests for AI mapping coverage validation."""

from types import SimpleNamespace

from backend.migrato.ai.coverage import check_mapping_coverage


def target():
    return {
        "tables": [
            {
                "name": "people",
                "columns": [
                    {"name": "id"},
                    {"name": "full_name"},
                ],
            }
        ]
    }


def item(column, operation="copy", needs_review=False):
    return SimpleNamespace(
        target_table="people",
        target_column=column,
        operation=operation,
        needs_review=needs_review,
    )


def test_complete_mapping():
    result = check_mapping_coverage(
        [item("id"), item("full_name")],
        target(),
    )

    assert result["expected_count"] == 2
    assert result["covered_count"] == 2
    assert result["complete"] is True
    assert result["fully_resolved"] is True


def test_missing_field():
    result = check_mapping_coverage(
        [item("full_name")],
        target(),
    )

    assert result["complete"] is False
    assert result["missing"] == [{"table": "people", "column": "id"}]


def test_duplicate_field():
    result = check_mapping_coverage(
        [item("id"), item("id"), item("full_name")],
        target(),
    )

    assert result["complete"] is False
    assert result["duplicates"] == [{"table": "people", "column": "id"}]


def test_unknown_target_field():
    result = check_mapping_coverage(
        [item("id"), item("full_name"), item("invented")],
        target(),
    )

    assert result["complete"] is False
    assert result["unexpected"] == [{"table": "people", "column": "invented"}]


def test_explicit_abstention_counts_as_covered():
    result = check_mapping_coverage(
        [
            item("id"),
            item(
                "full_name",
                operation="unknown",
                needs_review=True,
            ),
        ],
        target(),
    )

    assert result["complete"] is True
    assert result["fully_resolved"] is False
    assert result["explicit_abstentions"] == [
        {"table": "people", "column": "full_name"}
    ]


def test_empty_suggestions():
    result = check_mapping_coverage([], target())

    assert result["expected_count"] == 2
    assert result["covered_count"] == 0
    assert len(result["missing"]) == 2
    assert result["complete"] is False


def test_unknown_without_review_is_not_resolved():
    result = check_mapping_coverage(
        [
            item("id"),
            item("full_name", operation="unknown"),
        ],
        target(),
    )

    assert result["complete"] is True
    assert result["fully_resolved"] is False
    assert result["unresolved_fields"] == [{"table": "people", "column": "full_name"}]


def test_known_operation_requiring_review_is_unresolved():
    result = check_mapping_coverage(
        [
            item("id"),
            item("full_name", needs_review=True),
        ],
        target(),
    )

    assert result["complete"] is True
    assert result["fully_resolved"] is False
    assert result["unresolved_fields"] == [{"table": "people", "column": "full_name"}]
