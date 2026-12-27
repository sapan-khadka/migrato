"""Offline tests for parking financial profiling."""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from examples.parking.profiling.financial import (
    profile_financial_relationships,
)


def make_engine(rows, *, dialect="mysql"):
    conn = MagicMock()
    conn.execute.return_value.mappings.return_value.all.return_value = rows

    context = MagicMock()
    context.__enter__.return_value = conn

    engine = MagicMock()
    engine.dialect.name = dialect
    engine.connect.return_value = context

    return engine, conn


def test_financial_profile_returns_aggregate_groups():
    engine, conn = make_engine(
        [
            {
                "status_code": 1,
                "citation_count": 2,
                "assessed_total": Decimal("50.00"),
                "adjustment_total": Decimal("5.00"),
                "payment_total": Decimal("45.00"),
                "citations_without_payments": 0,
                "citations_with_multiple_payments": 1,
                "fully_adjusted_citations": 0,
            }
        ]
    )

    result = profile_financial_relationships(engine)

    assert result["evidence_type"] == "observed_aggregates"
    assert result["currency_unit"] == "unconfirmed"
    assert result["status_meanings"] == "unconfirmed"

    group = result["groups"][0]

    assert group["status_code"] == 1
    assert group["citation_count"] == 2
    assert group["payment_total"] == "45.00"
    assert group["citations_with_multiple_payments"] == 1

    conn.exec_driver_sql.assert_called_once_with(
        "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY"
    )
    conn.rollback.assert_called_once()


def test_rejects_non_mysql_engine():
    engine, _ = make_engine([], dialect="postgresql")

    with pytest.raises(ValueError, match="MySQL"):
        profile_financial_relationships(engine)

    engine.connect.assert_not_called()


def test_rolls_back_when_query_fails():
    engine, conn = make_engine([])
    conn.execute.side_effect = RuntimeError("Simulated read failure")

    with pytest.raises(RuntimeError, match="Simulated"):
        profile_financial_relationships(engine)

    conn.rollback.assert_called_once()


def test_empty_profile_preserves_unconfirmed_semantics():
    engine, _ = make_engine([])

    result = profile_financial_relationships(engine)

    assert result["groups"] == []
    assert result["status_meanings"] == "unconfirmed"
    assert result["currency_unit"] == "unconfirmed"
