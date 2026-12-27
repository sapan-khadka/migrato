"""Tests for the external diagnostic information boundary."""

import json

import pytest

from backend.migrato.ai.diagnostics import sanitize_diagnostics

SCHEMA = {
    "tables": [
        {
            "name": "transactions",
            "columns": [{"name": "amount_cents"}],
        },
        {
            "name": "registered_vehicles",
            "columns": [{"name": "account_id"}],
        },
    ]
}


def diagnostic(**changes):
    result = {
        "stage": "reconciliation",
        "code": "INDEPENDENT_VERIFICATION_FAILED",
        "message": "transactions.amount_cents: mismatch",
        "count": 2500,
    }

    result.update(changes)
    return result


def test_recognized_field_and_count_preserved():
    result = sanitize_diagnostics([diagnostic()], SCHEMA)[0]

    assert result["target_fields"] == [
        {
            "table": "transactions",
            "column": "amount_cents",
        }
    ]

    assert result["count"] == 2500
    assert "message" not in result


def test_raw_values_and_credentials_excluded():
    item = diagnostic(
        message=(
            "transactions.amount_cents: mismatch; "
            "password=SECRET_PASSWORD; "
            "email=private@example.test; "
            "actual=999.99"
        ),
        credentials="SECRET_API_KEY",
        raw_rows=["PRIVATE_RECORD"],
    )

    payload = json.dumps(sanitize_diagnostics([item], SCHEMA))

    for secret in (
        "SECRET_PASSWORD",
        "private@example.test",
        "999.99",
        "SECRET_API_KEY",
        "PRIVATE_RECORD",
    ):
        assert secret not in payload


def test_unknown_field_not_transmitted():
    result = sanitize_diagnostics(
        [diagnostic(message="private_table.secret: mismatch")],
        SCHEMA,
    )[0]

    assert "target_fields" not in result


def test_compiler_reason_preserved():
    item = diagnostic(
        stage="compilation",
        code="PLAN_COMPILATION_FAILED",
        message=("UUID namespace mismatch: registered_vehicles.account_id"),
    )

    result = sanitize_diagnostics([item], SCHEMA)[0]

    assert result["reasons"] == ["UUID_NAMESPACE_MISMATCH"]


def test_tuple_field_identifier_recognized():
    item = diagnostic(
        stage="compilation",
        code="PLAN_COMPILATION_FAILED",
        message=("Cannot compile target field: ('transactions', 'amount_cents')"),
    )

    result = sanitize_diagnostics([item], SCHEMA)[0]

    assert result["target_fields"][0]["column"] == "amount_cents"
    assert result["reasons"] == ["INVALID_FIELD_MAPPING"]


def test_transformation_operation_preserved():
    item = diagnostic(
        stage="transformation",
        code="TRANSFORMATION_FAILED",
        message=(
            "Transformation failed: transactions.amount_cents, "
            "row 42, operation dollars_to_cents, "
            "error type ValueError"
        ),
    )

    result = sanitize_diagnostics([item], SCHEMA)[0]

    assert result["operation"] == "dollars_to_cents"
    assert "row 42" not in json.dumps(result)


def test_unknown_operation_excluded():
    result = sanitize_diagnostics(
        [diagnostic(message="operation SECRET_OPERATION")],
        SCHEMA,
    )[0]

    assert "operation" not in result


@pytest.mark.parametrize("count", [-1, True, "2500", 100001, 1.5])
def test_invalid_counts_excluded(count):
    result = sanitize_diagnostics([diagnostic(count=count)], SCHEMA)[0]

    assert "count" not in result


def test_unknown_code_rejected():
    with pytest.raises(ValueError, match="Unsupported"):
        sanitize_diagnostics(
            [diagnostic(code="UNKNOWN_ERROR")],
            SCHEMA,
        )


def test_stage_mismatch_rejected():
    with pytest.raises(ValueError, match="stage mismatch"):
        sanitize_diagnostics(
            [diagnostic(stage="compilation")],
            SCHEMA,
        )


def test_diagnostic_limit():
    result = sanitize_diagnostics(
        [diagnostic() for _ in range(100)],
        SCHEMA,
    )

    assert len(result) == 50


def test_original_diagnostic_not_modified():
    original = diagnostic()
    before = original.copy()

    sanitize_diagnostics([original], SCHEMA)

    assert original == before


def test_empty_diagnostics():
    assert sanitize_diagnostics([], SCHEMA) == []


def test_invalid_diagnostic_type_rejected():
    with pytest.raises(TypeError, match="Invalid diagnostic"):
        sanitize_diagnostics(["invalid"], SCHEMA)


def test_invalid_message_type_rejected():
    with pytest.raises(TypeError, match="Invalid diagnostic message"):
        sanitize_diagnostics(
            [diagnostic(message=123)],
            SCHEMA,
        )
