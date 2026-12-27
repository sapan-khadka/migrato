"""Validated aggregate evidence for the synthetic parking experiment."""

from decimal import Decimal, InvalidOperation

from backend.migrato.ai.evidence import nonnegative_count

COUNT_FIELDS = (
    "citation_count",
    "citations_without_payments",
    "citations_with_multiple_payments",
    "fully_adjusted_citations",
)

AMOUNT_FIELDS = (
    "assessed_total",
    "adjustment_total",
    "payment_total",
)


def validate_amount(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("Invalid aggregate amount.")

    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("Invalid aggregate amount.") from exc

    if not amount.is_finite() or amount < 0:
        raise ValueError("Invalid aggregate amount.")

    return value


def clean_financial_profile(profile):
    if profile["scenario"] != "synthetic_parking":
        raise ValueError("Unsupported aggregate scenario.")

    if profile["grouped_by"] != "tbl_prk_vio.stat_cd":
        raise ValueError("Unexpected grouping column.")

    groups = profile["groups"]

    if not isinstance(groups, list) or len(groups) > 100:
        raise ValueError("Invalid aggregate groups.")

    cleaned = []
    seen = set()

    for group in groups:
        code = group["status_code"]

        if type(code) is not int:
            raise ValueError("Invalid status code.")

        if code in seen:
            raise ValueError("Duplicate status code.")

        seen.add(code)

        item = {"status_code": code}

        for field in COUNT_FIELDS:
            item[field] = nonnegative_count(group[field])

        for field in AMOUNT_FIELDS:
            item[field] = validate_amount(group[field])

        for field in COUNT_FIELDS[1:]:
            if item[field] > item["citation_count"]:
                raise ValueError("Invalid aggregate count.")

        if (
            item["citations_without_payments"]
            + item["citations_with_multiple_payments"]
            > item["citation_count"]
        ):
            raise ValueError("Inconsistent payment counts.")

        cleaned.append(item)

    return {
        "profile_version": "1.0",
        "scenario": "synthetic_parking",
        "evidence_type": "observed_aggregates",
        "grouped_by": "tbl_prk_vio.stat_cd",
        "groups": cleaned,
        "currency_unit": "unconfirmed",
        "status_meanings": "unconfirmed",
    }
