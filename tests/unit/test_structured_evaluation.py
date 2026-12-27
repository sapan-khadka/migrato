"""Tests for complete structured transformation evaluation."""

import pytest

from benchmarks.evaluate_structured import evaluate


def reference(operation="copy", *, namespace=None):
    field = {
        "target_column": "id",
        "operation": operation,
        "inputs": [{"kind": "column", "column": "legacy_id"}],
    }

    if namespace is not None:
        field["namespace"] = namespace

    return {
        "tables": [
            {
                "source_table": "legacy",
                "target_table": "modern",
                "fields": [field],
            }
        ]
    }


def proposal(
    operation="copy",
    *,
    column="legacy_id",
    namespace=None,
    needs_review=False,
):
    return {
        "suggestions": [
            {
                "source_table": "legacy",
                "target_table": "modern",
                "target_column": "id",
                "operation": operation,
                "inputs": [
                    {
                        "kind": "column",
                        "column": column,
                        "table": "legacy",
                        "value_column": None,
                        "foreign_key": None,
                        "local_key": None,
                    }
                ],
                "namespace": namespace,
                "part": None,
                "enum_entries": None,
                "needs_review": needs_review,
            }
        ]
    }


def test_exact_mapping_is_fully_correct():
    result = evaluate(proposal(), reference())

    assert result["fully_correct_fields"] == 1
    assert result["fully_correct_percent"] == 100


def test_incorrect_operation_is_detected():
    result = evaluate(
        proposal(operation="normalize_plate"),
        reference(),
    )

    assert result["operation_correct_fields"] == 0
    assert result["fully_correct_fields"] == 0


def test_incorrect_source_column_is_detected():
    result = evaluate(
        proposal(column="wrong_id"),
        reference(),
    )

    assert result["input_correct_fields"] == 0
    assert result["fully_correct_fields"] == 0


def test_missing_uuid_namespace_is_not_fully_correct():
    result = evaluate(
        proposal(operation="stable_uuid", namespace=None),
        reference("stable_uuid", namespace="legacy.person"),
    )

    assert result["operation_correct_fields"] == 1
    assert result["input_correct_fields"] == 1
    assert result["parameter_correct_fields"] == 0
    assert result["fully_correct_fields"] == 0


def test_correct_uuid_namespace_is_fully_correct():
    result = evaluate(
        proposal(
            operation="stable_uuid",
            namespace="legacy.person",
        ),
        reference("stable_uuid", namespace="legacy.person"),
    )

    assert result["fully_correct_fields"] == 1


def test_review_flag_is_preserved():
    result = evaluate(
        proposal(needs_review=True),
        reference(),
    )

    assert result["fully_correct_fields"] == 1
    assert result["fully_correct_without_review"] == 0


def test_duplicate_suggestions_are_rejected():
    report = proposal()
    report["suggestions"].append(report["suggestions"][0])

    with pytest.raises(ValueError, match="Duplicate"):
        evaluate(report, reference())


def test_missing_suggestion_is_counted():
    result = evaluate(
        {"suggestions": []},
        reference(),
    )

    assert result["covered_fields"] == 0
    assert result["fully_correct_fields"] == 0


def test_conflicting_source_table_is_rejected():
    report = proposal()
    report["suggestions"][0]["inputs"][0]["table"] = "wrong_table"

    with pytest.raises(ValueError, match="Conflicting"):
        evaluate(report, reference())


def test_unexpected_aggregate_parameter_is_rejected():
    report = proposal()
    report["suggestions"][0]["inputs"][0]["foreign_key"] = "wrong_key"

    with pytest.raises(ValueError, match="Unexpected aggregate"):
        evaluate(report, reference())


def aggregate_example():
    truth = reference("outstanding_cents")
    report = proposal("outstanding_cents")

    inputs = [
        {"kind": "column", "column": "assessed"},
        {"kind": "column", "column": "adjustment"},
        {
            "kind": "sum",
            "table": "payments",
            "value_column": "amount",
            "foreign_key": "invoice_ref",
            "local_key": "legacy_id",
        },
    ]

    truth["tables"][0]["fields"][0]["inputs"] = [dict(item) for item in inputs]

    report["suggestions"][0]["inputs"] = [dict(item) for item in inputs]

    return report, truth


def test_complete_aggregation_is_correct():
    report, truth = aggregate_example()

    result = evaluate(report, truth)

    assert result["input_correct_fields"] == 1
    assert result["fully_correct_fields"] == 1


def test_incorrect_aggregate_join_is_detected():
    report, truth = aggregate_example()

    report["suggestions"][0]["inputs"][2]["foreign_key"] = "wrong_ref"

    result = evaluate(report, truth)

    assert result["operation_correct_fields"] == 1
    assert result["input_correct_fields"] == 0
    assert result["fully_correct_fields"] == 0


def test_incorrect_aggregate_input_order_is_detected():
    report, truth = aggregate_example()

    inputs = report["suggestions"][0]["inputs"]
    inputs[0], inputs[1] = inputs[1], inputs[0]

    result = evaluate(report, truth)

    assert result["input_correct_fields"] == 0


def test_enum_mapping_parameters_are_compared():
    truth = reference("enum_map")
    truth["tables"][0]["fields"][0]["mapping"] = {
        "0": "open",
        "1": "paid",
    }

    report = proposal("enum_map")
    report["suggestions"][0]["enum_entries"] = [
        {"source_value": "1", "target_value": "paid"},
        {"source_value": "0", "target_value": "open"},
    ]

    assert evaluate(report, truth)["fully_correct_fields"] == 1

    report["suggestions"][0]["enum_entries"][0]["target_value"] = "void"

    assert evaluate(report, truth)["fully_correct_fields"] == 0
