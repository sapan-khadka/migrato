from decimal import Decimal

import pytest

from backend.migrato.dry_run import (
    DryRunError,
    transform_rows,
    validate_rows,
)
from backend.migrato.plan import MigrationPlan
from examples.parking.fixtures.generate import generate
from examples.parking.plans.build_manual_plan import build_plan


@pytest.fixture(scope="module")
def source():
    return generate(seed=42)


@pytest.fixture(scope="module")
def transformed(source):
    plan = MigrationPlan.model_validate(build_plan())
    return transform_rows(plan, source)


def test_all_records_transformed(transformed):
    assert sum(map(len, transformed.values())) == 10000

    assert len(transformed["account_holders"]) == 1000
    assert len(transformed["registered_vehicles"]) == 1500
    assert len(transformed["citations"]) == 3500
    assert len(transformed["transactions"]) == 2500
    assert len(transformed["parking_passes"]) == 1500


def test_financial_totals(transformed):
    citations = transformed["citations"]
    payments = transformed["transactions"]

    assert sum(row["original_fine_cents"] for row in citations) == 25701000

    assert sum(row["adjustment_cents"] for row in citations) == 3427500

    assert sum(row["amount_cents"] for row in payments) == 12086987

    assert sum(row["outstanding_balance_cents"] for row in citations) == 10186513


def test_relationships_preserved(transformed):
    accounts = {row["account_id"] for row in transformed["account_holders"]}

    vehicles = {row["vehicle_id"] for row in transformed["registered_vehicles"]}

    citations = {row["citation_id"] for row in transformed["citations"]}

    assert all(
        row["account_id"] in accounts for row in transformed["registered_vehicles"]
    )

    assert all(row["vehicle_id"] in vehicles for row in transformed["citations"])

    assert all(row["vehicle_id"] in vehicles for row in transformed["parking_passes"])

    assert all(row["citation_id"] in citations for row in transformed["transactions"])


def test_deterministic_transformation(source, transformed):
    plan = MigrationPlan.model_validate(build_plan())

    assert transform_rows(plan, source) == transformed


def test_invalid_currency_rejected():
    source = generate(seed=42)
    source["tbl_prk_vio"][0]["ass_amt"] = Decimal("1.001")

    plan = MigrationPlan.model_validate(build_plan())

    with pytest.raises(DryRunError):
        transform_rows(plan, source)


def test_duplicate_keys_detected():
    schema = {
        "tables": [
            {
                "name": "accounts",
                "columns": [{"name": "id", "nullable": False}],
                "primary_key": ["id"],
                "unique_constraints": [],
                "foreign_keys": [],
            }
        ]
    }

    errors = validate_rows(
        {"accounts": [{"id": 1}, {"id": 1}]},
        schema,
    )

    assert any("duplicate keys" in error for error in errors)


def test_null_values_detected():
    schema = {
        "tables": [
            {
                "name": "accounts",
                "columns": [{"name": "id", "nullable": False}],
                "primary_key": ["id"],
                "unique_constraints": [],
                "foreign_keys": [],
            }
        ]
    }

    errors = validate_rows(
        {"accounts": [{"id": None}]},
        schema,
    )

    assert any("null values" in error for error in errors)


def test_broken_foreign_key_detected():
    schema = {
        "tables": [
            {
                "name": "accounts",
                "columns": [{"name": "id", "nullable": False}],
                "primary_key": ["id"],
                "unique_constraints": [],
                "foreign_keys": [],
            },
            {
                "name": "vehicles",
                "columns": [{"name": "account_id", "nullable": False}],
                "primary_key": [],
                "unique_constraints": [],
                "foreign_keys": [
                    {
                        "columns": ["account_id"],
                        "referred_table": "accounts",
                        "referred_columns": ["id"],
                    }
                ],
            },
        ]
    }

    errors = validate_rows(
        {
            "accounts": [{"id": 1}],
            "vehicles": [{"account_id": 999}],
        },
        schema,
    )

    assert any("unresolved foreign keys" in error for error in errors)
