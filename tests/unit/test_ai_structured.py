import pytest
from pydantic import ValidationError

from backend.migrato.ai.structured import (
    StructuredSuggestion,
    compile_field,
)
from backend.migrato.plan import ColumnInput, SumInput


def column(name):
    return {
        "kind": "column",
        "column": name,
        "table": None,
        "value_column": None,
        "foreign_key": None,
        "local_key": None,
    }


def aggregate():
    return {
        "kind": "sum",
        "column": None,
        "table": "payments",
        "value_column": "amount",
        "foreign_key": "invoice_ref",
        "local_key": "invoice_id",
    }


def suggestion(**changes):
    data = {
        "source_table": "invoices",
        "target_table": "modern_invoices",
        "target_column": "legacy_id",
        "operation": "copy",
        "inputs": [column("invoice_id")],
        "part": None,
        "namespace": None,
        "enum_entries": None,
        "explanation": "Proposed transformation.",
        "needs_review": False,
        "confidence": 0.9,
    }

    data.update(changes)

    return StructuredSuggestion.model_validate(data)


def test_compile_direct_mapping():
    field = compile_field(suggestion())

    assert field.operation == "copy"
    assert field.inputs[0].column == "invoice_id"


def test_compile_uuid_mapping():
    field = compile_field(
        suggestion(
            target_column="id",
            operation="stable_uuid",
            namespace="example.invoice",
        )
    )

    assert field.namespace == "example.invoice"


def test_compile_name_split():
    field = compile_field(
        suggestion(
            operation="split_name",
            inputs=[column("full_name")],
            part="first",
        )
    )

    assert field.part == "first"


def test_compile_complex_aggregation():
    field = compile_field(
        suggestion(
            target_column="balance_cents",
            operation="outstanding_cents",
            inputs=[
                column("assessed"),
                column("adjustment"),
                aggregate(),
            ],
        )
    )

    assert len(field.inputs) == 3
    assert isinstance(field.inputs[0], ColumnInput)
    assert isinstance(field.inputs[2], SumInput)
    assert field.inputs[2].table == "payments"
    assert field.inputs[2].local_key == "invoice_id"


def test_compile_enum_mapping():
    field = compile_field(
        suggestion(
            operation="enum_map",
            inputs=[column("status")],
            enum_entries=[
                {"source_value": "0", "target_value": "open"},
                {"source_value": "1", "target_value": "paid"},
            ],
        )
    )

    assert field.mapping == {
        "0": "open",
        "1": "paid",
    }


def test_review_required_is_blocked():
    with pytest.raises(ValueError, match="human review"):
        compile_field(suggestion(needs_review=True))


def test_unknown_operation_is_blocked():
    with pytest.raises(ValueError, match="Unknown operation"):
        compile_field(suggestion(operation="unknown"))


def test_missing_source_table_is_blocked():
    with pytest.raises(ValueError, match="Source table"):
        compile_field(suggestion(source_table=None))


def test_missing_uuid_namespace_is_blocked():
    with pytest.raises(ValidationError):
        compile_field(suggestion(operation="stable_uuid"))


def test_incomplete_aggregation_is_blocked():
    with pytest.raises(ValidationError):
        compile_field(
            suggestion(
                operation="outstanding_cents",
                inputs=[column("assessed")],
            )
        )


def test_duplicate_enum_values_are_blocked():
    with pytest.raises(ValueError, match="Duplicate enum"):
        compile_field(
            suggestion(
                operation="enum_map",
                enum_entries=[
                    {"source_value": "0", "target_value": "open"},
                    {"source_value": "0", "target_value": "paid"},
                ],
            )
        )


def test_unsupported_operation_is_rejected():
    with pytest.raises(ValidationError):
        suggestion(operation="execute_sql")


def test_unexpected_input_parameters_are_rejected():
    item = column("invoice_id")
    item["value_column"] = "unexpected_amount"

    with pytest.raises(ValueError, match="Invalid column input parameters"):
        compile_field(suggestion(inputs=[item]))


def test_unrelated_transformation_parameters_are_rejected():
    with pytest.raises(ValidationError):
        compile_field(suggestion(namespace="unexpected"))


def test_compile_model_column_with_matching_table():
    item = column("invoice_id")
    item["table"] = "invoices"

    field = compile_field(suggestion(inputs=[item]))

    assert field.inputs[0].column == "invoice_id"
    assert field.inputs[0].model_dump() == {
        "kind": "column",
        "column": "invoice_id",
    }


def test_compile_model_column_with_conflicting_table():
    item = column("invoice_id")
    item["table"] = "other_invoices"

    with pytest.raises(ValueError, match="different source table"):
        compile_field(suggestion(inputs=[item]))


def test_compile_model_aggregation_with_table_qualified_columns():
    assessed = column("assessed")
    adjustment = column("adjustment")

    assessed["table"] = "invoices"
    adjustment["table"] = "invoices"

    field = compile_field(
        suggestion(
            target_column="balance_cents",
            operation="outstanding_cents",
            inputs=[assessed, adjustment, aggregate()],
        )
    )

    assert isinstance(field.inputs[0], ColumnInput)
    assert isinstance(field.inputs[2], SumInput)
    assert field.inputs[2].foreign_key == "invoice_ref"


def test_aggregate_rejects_conflicting_column_parameter():
    item = aggregate()
    item["column"] = "unexpected"

    with pytest.raises(ValueError, match="Aggregate cannot"):
        compile_field(
            suggestion(
                target_column="balance_cents",
                operation="outstanding_cents",
                inputs=[
                    column("assessed"),
                    column("adjustment"),
                    item,
                ],
            )
        )
