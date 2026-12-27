import pytest

from backend.migrato.ai.compiler import (
    PlanCompilationError,
    compile_plan,
)
from backend.migrato.ai.structured import (
    StructuredDraft,
    StructuredSuggestion,
)


def table(name, columns, foreign_keys=None):
    return {
        "name": name,
        "columns": [{"name": column} for column in columns],
        "foreign_keys": foreign_keys or [],
    }


def schemas():
    source = {
        "tables": [
            table("old_customers", ["id"]),
            table(
                "old_orders",
                ["id", "customer_ref"],
                [
                    {
                        "columns": ["customer_ref"],
                        "referred_table": "old_customers",
                        "referred_columns": ["id"],
                    }
                ],
            ),
        ]
    }

    target = {
        "tables": [
            table(
                "orders",
                ["id", "customer_id"],
                [
                    {
                        "columns": ["customer_id"],
                        "referred_table": "customers",
                        "referred_columns": ["id"],
                    }
                ],
            ),
            table("customers", ["id"]),
        ]
    }

    return source, target


def suggestion(source, target, column, source_column):
    return StructuredSuggestion(
        source_table=source,
        target_table=target,
        target_column=column,
        operation="copy",
        inputs=[
            {
                "kind": "column",
                "column": source_column,
                "table": None,
                "value_column": None,
                "foreign_key": None,
                "local_key": None,
            }
        ],
        part=None,
        namespace=None,
        enum_entries=None,
        explanation="Direct mapping.",
        needs_review=False,
        confidence=0.95,
    )


def draft():
    return StructuredDraft(
        suggestions=[
            suggestion("old_orders", "orders", "id", "id"),
            suggestion(
                "old_orders",
                "orders",
                "customer_id",
                "customer_ref",
            ),
            suggestion(
                "old_customers",
                "customers",
                "id",
                "id",
            ),
        ],
        questions=[],
        assumptions=[],
    )


def test_compile_complete_plan():
    source, target = schemas()
    plan = compile_plan(draft(), source, target)

    assert plan.planner == "ai"
    assert len(plan.tables) == 2
    assert sum(len(t.fields) for t in plan.tables) == 3


def test_dependency_order_is_automatic():
    source, target = schemas()
    plan = compile_plan(draft(), source, target)

    assert [t.target_table for t in plan.tables] == [
        "customers",
        "orders",
    ]


def test_missing_field_is_rejected():
    source, target = schemas()
    proposal = draft()
    proposal.suggestions.pop()

    with pytest.raises(PlanCompilationError, match="Missing"):
        compile_plan(proposal, source, target)


def test_duplicate_field_is_rejected():
    source, target = schemas()
    proposal = draft()
    proposal.suggestions.append(proposal.suggestions[0])

    with pytest.raises(PlanCompilationError, match="Duplicate"):
        compile_plan(proposal, source, target)


def test_unexpected_field_is_rejected():
    source, target = schemas()
    proposal = draft()
    proposal.suggestions[0].target_column = "unexpected"

    with pytest.raises(PlanCompilationError, match="Unexpected"):
        compile_plan(proposal, source, target)


def test_unresolved_questions_are_rejected():
    source, target = schemas()
    proposal = draft()
    proposal.questions.append("What does this code mean?")

    with pytest.raises(PlanCompilationError, match="questions"):
        compile_plan(proposal, source, target)


def test_review_required_is_rejected():
    source, target = schemas()
    proposal = draft()
    proposal.suggestions[0].needs_review = True

    with pytest.raises(PlanCompilationError, match="Cannot compile"):
        compile_plan(proposal, source, target)


def test_inconsistent_source_tables_are_rejected():
    source, target = schemas()
    proposal = draft()
    proposal.suggestions[1].source_table = "old_customers"

    with pytest.raises(PlanCompilationError, match="Inconsistent"):
        compile_plan(proposal, source, target)


def test_unknown_source_column_is_rejected():
    source, target = schemas()
    proposal = draft()
    proposal.suggestions[0].inputs[0].column = "nonexistent"

    with pytest.raises(PlanCompilationError, match="Unknown source column"):
        compile_plan(proposal, source, target)


def test_unknown_source_table_is_rejected():
    source, target = schemas()
    proposal = draft()
    proposal.suggestions[2].source_table = "nonexistent"

    with pytest.raises(PlanCompilationError, match="Unknown source table"):
        compile_plan(proposal, source, target)


def test_cyclic_dependencies_are_rejected():
    source, target = schemas()

    target["tables"][1]["foreign_keys"] = [
        {
            "columns": ["id"],
            "referred_table": "orders",
            "referred_columns": ["id"],
        }
    ]

    with pytest.raises(PlanCompilationError, match="cyclic"):
        compile_plan(draft(), source, target)


def test_unmapped_source_table_is_rejected():
    source, target = schemas()
    source["tables"].append(table("old_payments", ["id"]))

    with pytest.raises(PlanCompilationError, match="Unmapped source table"):
        compile_plan(draft(), source, target)


def test_missing_source_relationship_is_rejected():
    source, target = schemas()
    source["tables"][1]["foreign_keys"] = []

    with pytest.raises(PlanCompilationError, match="Source relationship mismatch"):
        compile_plan(draft(), source, target)


def test_wrong_source_relationship_column_is_rejected():
    source, target = schemas()
    proposal = draft()

    proposal.suggestions[1].inputs[0].column = "id"

    with pytest.raises(PlanCompilationError, match="Source relationship mismatch"):
        compile_plan(proposal, source, target)


def uuid_draft():
    proposal = draft()

    for item in proposal.suggestions:
        item.operation = "stable_uuid"
        item.namespace = (
            "test.orders"
            if item.target_table == "orders" and item.target_column == "id"
            else "test.customers"
        )

    return proposal


def test_matching_uuid_namespaces_are_accepted():
    source, target = schemas()

    plan = compile_plan(uuid_draft(), source, target)

    assert plan.planner == "ai"


def test_mismatched_uuid_namespace_is_rejected():
    source, target = schemas()
    proposal = uuid_draft()

    proposal.suggestions[1].namespace = "wrong.namespace"

    with pytest.raises(PlanCompilationError, match="UUID namespace mismatch"):
        compile_plan(proposal, source, target)


def test_incompatible_relationship_operations_are_rejected():
    source, target = schemas()
    proposal = uuid_draft()

    proposal.suggestions[1].operation = "copy"
    proposal.suggestions[1].namespace = None

    with pytest.raises(
        PlanCompilationError,
        match="Incompatible relationship operations",
    ):
        compile_plan(proposal, source, target)


def test_duplicate_source_table_mapping_is_rejected():
    source, target = schemas()

    target["tables"].append(table("archived_customers", ["id"]))

    proposal = draft()

    proposal.suggestions.append(
        suggestion(
            "old_customers",
            "archived_customers",
            "id",
            "id",
        )
    )

    with pytest.raises(
        PlanCompilationError,
        match="Source table mapped multiple times",
    ):
        compile_plan(proposal, source, target)
