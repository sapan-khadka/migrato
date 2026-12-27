from decimal import Decimal

import pytest

from backend.migrato.transformations import (
    TransformationError,
    apply_operation,
    dollars_to_cents,
    enum_map,
    normalize_plate,
    outstanding_cents,
    split_name,
    stable_uuid,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("25.00", 2500),
        ("120869.87", 12086987),
        (Decimal("0.01"), 1),
        (0, 0),
        ("-5.25", -525),
    ],
)
def test_exact_currency_conversion(value, expected):
    assert dollars_to_cents(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "1.001",
        "NaN",
        "Infinity",
        "invalid",
        0.1,
        None,
        True,
    ],
)
def test_rejects_invalid_currency(value):
    with pytest.raises(TransformationError):
        dollars_to_cents(value)


def test_split_name():
    assert split_name("John Smith", part="first") == "John"

    assert split_name("John Smith", part="last") == "Smith"


@pytest.mark.parametrize(
    "value",
    ["John", "John Michael Smith", "", None],
)
def test_rejects_ambiguous_names(value):
    with pytest.raises(TransformationError):
        split_name(value, part="first")


def test_plate_normalization():
    assert normalize_plate(" abc123 ") == "ABC123"


def test_rejects_empty_plate():
    with pytest.raises(TransformationError):
        normalize_plate("  ")


def test_uuid_reproducibility():
    assert stable_uuid(42, namespace="example.accounts") == stable_uuid(
        42, namespace="example.accounts"
    )


def test_uuid_namespace_isolation():
    assert stable_uuid(42, namespace="example.accounts") != stable_uuid(
        42, namespace="example.vehicles"
    )


def test_uuid_identifier_isolation():
    assert stable_uuid(42, namespace="example.accounts") != stable_uuid(
        43, namespace="example.accounts"
    )


def test_enum_mapping():
    mapping = {
        "0": "open",
        "1": "paid",
        "2": "void",
    }

    assert enum_map(0, mapping=mapping) == "open"
    assert enum_map(1, mapping=mapping) == "paid"
    assert enum_map(2, mapping=mapping) == "void"


def test_unknown_enum_rejected():
    with pytest.raises(TransformationError):
        enum_map(9, mapping={"0": "open"})


def test_outstanding_balance():
    assert outstanding_cents("100.00", "10.00", "25.25") == 6475


@pytest.mark.parametrize(
    "values",
    [
        ("100", "110", "0"),
        ("100", "10", "100"),
        ("-100", "0", "0"),
        ("100", "-10", "0"),
        ("100", "0", "-10"),
    ],
)
def test_invalid_financial_balance(values):
    with pytest.raises(TransformationError):
        outstanding_cents(*values)


def test_copy_operation():
    assert apply_operation("copy", "example") == "example"


def test_allowlisted_operation():
    assert apply_operation("dollars_to_cents", "12.34") == 1234


def test_unsupported_operation_rejected():
    with pytest.raises(TransformationError):
        apply_operation("execute_sql", "DROP TABLE accounts")
