import copy

import pytest
from pydantic import ValidationError

from backend.migrato.plan import (
    MigrationPlan,
    plan_digest,
    validate_against_schemas,
)
from examples.parking.plans.build_manual_plan import build_plan


def test_complete_reference_plan():
    plan = MigrationPlan.model_validate(build_plan())

    assert len(plan.tables) == 5
    assert sum(len(t.fields) for t in plan.tables) == 30


def test_unknown_operation_rejected():
    data = build_plan()
    data["tables"][0]["fields"][0]["operation"] = "execute_sql"

    with pytest.raises(ValidationError):
        MigrationPlan.model_validate(data)


def test_plan_cannot_approve_itself():
    data = build_plan()
    data["approved"] = True

    with pytest.raises(ValidationError):
        MigrationPlan.model_validate(data)


def test_duplicate_target_column_rejected():
    data = build_plan()
    fields = data["tables"][0]["fields"]
    fields.append(copy.deepcopy(fields[0]))

    with pytest.raises(ValidationError):
        MigrationPlan.model_validate(data)


def test_duplicate_target_table_rejected():
    data = build_plan()
    data["tables"].append(copy.deepcopy(data["tables"][0]))

    with pytest.raises(ValidationError):
        MigrationPlan.model_validate(data)


def test_missing_uuid_namespace_rejected():
    data = build_plan()
    del data["tables"][0]["fields"][0]["namespace"]

    with pytest.raises(ValidationError):
        MigrationPlan.model_validate(data)


def test_digest_is_reproducible():
    first = MigrationPlan.model_validate(build_plan())
    second = MigrationPlan.model_validate(build_plan())

    assert plan_digest(first) == plan_digest(second)


def test_changed_plan_changes_digest():
    data = build_plan()
    original = MigrationPlan.model_validate(data)

    data["tables"][0]["fields"][0]["namespace"] = "changed"

    changed = MigrationPlan.model_validate(data)

    assert plan_digest(original) != plan_digest(changed)


def test_unknown_schema_references_rejected():
    plan = MigrationPlan.model_validate(build_plan())

    errors = validate_against_schemas(
        plan,
        {"tables": []},
        {"tables": []},
    )

    assert errors
    assert any("Unknown source table" in e for e in errors)
    assert any("Unknown target table" in e for e in errors)
