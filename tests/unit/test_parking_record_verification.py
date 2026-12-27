from copy import deepcopy

import pytest

from examples.parking.fixtures.generate import generate
from examples.parking.ground_truth.verify_records import (
    expected_records,
    verify_records,
)


@pytest.fixture(scope="module")
def source():
    return generate(seed=42, scale=1)


@pytest.fixture
def actual(source):
    return expected_records(source)


def test_complete_record_reconciliation(source, actual):
    result = verify_records(source, actual)

    assert result["passed"]
    assert result["matched_records"] == 10000
    assert result["expected_fields"] == 63000
    assert result["matched_fields"] == 63000


def test_wrong_vehicle_owner_is_detected(source, actual):
    vehicle = actual["registered_vehicles"][0]

    vehicle["account_id"] = next(
        row["account_id"]
        for row in actual["account_holders"]
        if row["account_id"] != vehicle["account_id"]
    )

    result = verify_records(source, actual)

    assert not result["passed"]
    assert result["errors"]["registered_vehicles.account_id: mismatch"] == 1


def test_balanced_financial_corruption_is_detected(source, actual):
    first, second = actual["transactions"][:2]

    first["amount_cents"] += 1
    second["amount_cents"] -= 1

    result = verify_records(source, actual)

    assert not result["passed"]
    assert result["errors"]["transactions.amount_cents: mismatch"] == 2


def test_missing_record_is_detected(source, actual):
    actual["parking_passes"].pop()

    result = verify_records(source, actual)

    assert not result["passed"]
    assert result["matched_records"] == 9999


def test_duplicate_record_is_detected(source, actual):
    actual["transactions"].append(deepcopy(actual["transactions"][0]))

    result = verify_records(source, actual)

    assert not result["passed"]
    assert result["errors"]["transactions: duplicate legacy identifier"] == 1


def test_incorrect_status_is_detected(source, actual):
    citation = actual["citations"][0]

    citation["citation_status"] = (
        "paid" if citation["citation_status"] != "paid" else "open"
    )

    assert not verify_records(source, actual)["passed"]


def test_incorrect_uuid_is_detected(source, actual):
    actual["account_holders"][0]["account_id"] = actual["account_holders"][1][
        "account_id"
    ]

    assert not verify_records(source, actual)["passed"]


def test_missing_field_is_detected(source, actual):
    del actual["account_holders"][0]["email"]

    assert not verify_records(source, actual)["passed"]


def test_unexpected_field_is_detected(source, actual):
    actual["account_holders"][0]["unexpected"] = True

    assert not verify_records(source, actual)["passed"]


def test_record_order_does_not_matter(source, actual):
    for rows in actual.values():
        rows.reverse()

    assert verify_records(source, actual)["passed"]
