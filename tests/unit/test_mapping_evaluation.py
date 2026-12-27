"""Tests for mapping evaluation and review readiness."""

from benchmarks.evaluate_mapping import evaluate


def reference():
    return {
        "tables": [
            {
                "source_table": "legacy",
                "target_table": "modern",
                "fields": [
                    {
                        "target_column": "name",
                        "operation": "copy",
                        "inputs": [{"kind": "column", "column": "nm"}],
                    }
                ],
            }
        ]
    }


def report(*, operation="copy", needs_review=False):
    return {
        "model": "test-model",
        "elapsed_seconds": 1.0,
        "usage": {"total_tokens": 100},
        "suggestions": [
            {
                "source_table": "legacy",
                "source_column": "nm",
                "target_table": "modern",
                "target_column": "name",
                "operation": operation,
                "needs_review": needs_review,
            }
        ],
    }


def test_correct_unflagged_mapping_is_review_ready():
    result = evaluate(report(), reference())

    assert result["mapping_accuracy_percent"] == 100
    assert result["review_ready_accuracy_percent"] == 100
    assert result["review_ready_count"] == 1


def test_correct_but_flagged_mapping_is_not_review_ready():
    result = evaluate(
        report(needs_review=True),
        reference(),
    )

    assert result["mapping_accuracy_percent"] == 100
    assert result["review_ready_accuracy_percent"] == 0
    assert result["review_ready_count"] == 0


def test_wrong_operation_is_not_review_ready():
    result = evaluate(
        report(operation="normalize_plate"),
        reference(),
    )

    assert result["mapping_accuracy_percent"] == 0
    assert result["review_ready_accuracy_percent"] == 0


def test_missing_field_is_not_review_ready():
    draft = report()
    draft["suggestions"] = []

    result = evaluate(draft, reference())

    assert result["coverage_percent"] == 0
    assert result["review_ready_accuracy_percent"] == 0
