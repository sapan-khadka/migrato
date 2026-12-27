"""Tests for bounded financial evidence."""

import pytest

from backend.migrato.ai.aggregate_evidence import (
    clean_financial_profile,
)


def profile():
    return {
        "scenario": "synthetic_parking",
        "grouped_by": "tbl_prk_vio.stat_cd",
        "groups": [
            {
                "status_code": 1,
                "citation_count": 10,
                "assessed_total": "500.00",
                "adjustment_total": "50.00",
                "payment_total": "450.00",
                "citations_without_payments": 0,
                "citations_with_multiple_payments": 2,
                "fully_adjusted_citations": 0,
            }
        ],
    }


def test_valid_aggregate_profile():
    result = clean_financial_profile(profile())

    assert result["groups"][0]["payment_total"] == "450.00"
    assert result["status_meanings"] == "unconfirmed"
    assert result["currency_unit"] == "unconfirmed"


def test_extra_fields_are_excluded():
    data = profile()
    data["business_rules"] = "DO_NOT_SEND"
    data["groups"][0]["extra"] = "DO_NOT_SEND"
    data["status_meanings"] = "DO_NOT_SEND"

    result = clean_financial_profile(data)

    assert "DO_NOT_SEND" not in str(result)


def test_duplicate_status_codes_are_rejected():
    data = profile()
    data["groups"].append(data["groups"][0].copy())

    with pytest.raises(ValueError, match="Duplicate"):
        clean_financial_profile(data)


@pytest.mark.parametrize(
    "amount",
    ["NaN", "Infinity", "-1.00", "invalid", 50],
)
def test_invalid_amounts_are_rejected(amount):
    data = profile()
    data["groups"][0]["payment_total"] = amount

    with pytest.raises(ValueError):
        clean_financial_profile(data)


def test_impossible_counts_are_rejected():
    data = profile()
    data["groups"][0]["fully_adjusted_citations"] = 11

    with pytest.raises(ValueError):
        clean_financial_profile(data)


def test_inconsistent_payment_counts_are_rejected():
    data = profile()
    data["groups"][0]["citations_without_payments"] = 9

    with pytest.raises(ValueError):
        clean_financial_profile(data)


def test_unsupported_scenario_is_rejected():
    data = profile()
    data["scenario"] = "unknown"

    with pytest.raises(ValueError):
        clean_financial_profile(data)
