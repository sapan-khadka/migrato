"""Compile structured proposals into validated migration candidates."""

from backend.migrato.ai.structured import (
    StructuredDraft,
    compile_field,
)
from backend.migrato.plan import (
    MigrationPlan,
    TableMapping,
    validate_against_schemas,
)


class PlanCompilationError(ValueError):
    """A proposal cannot safely become a migration candidate."""


def compile_plan(draft, source_schema, target_schema):
    draft = StructuredDraft.model_validate(draft.model_dump())

    if draft.questions:
        raise PlanCompilationError("Unresolved business questions.")

    targets = {table["name"]: table for table in target_schema["tables"]}

    expected = {
        (table["name"], column["name"])
        for table in target_schema["tables"]
        for column in table["columns"]
    }

    seen = set()
    grouped = {}

    for suggestion in draft.suggestions:
        key = (
            suggestion.target_table,
            suggestion.target_column,
        )

        if key not in expected:
            raise PlanCompilationError(f"Unexpected target field: {key}")

        if key in seen:
            raise PlanCompilationError(f"Duplicate target field: {key}")

        seen.add(key)

        try:
            field = compile_field(suggestion)
        except ValueError as exc:
            raise PlanCompilationError(f"Cannot compile target field: {key}") from exc

        table = grouped.setdefault(
            suggestion.target_table,
            {
                "source_table": suggestion.source_table,
                "fields": [],
            },
        )

        if table["source_table"] != suggestion.source_table:
            raise PlanCompilationError(
                "Inconsistent source tables for one target table."
            )

        table["fields"].append(field)

    missing = expected - seen

    if missing:
        raise PlanCompilationError(f"Missing target fields: {sorted(missing)}")

    ordered = []
    completed = set()
    remaining = set(targets)

    while remaining:
        ready = sorted(
            name
            for name in remaining
            if all(
                fk["referred_table"] in completed
                for fk in targets[name]["foreign_keys"]
            )
        )

        if not ready:
            raise PlanCompilationError("Unresolved or cyclic target dependencies.")

        for name in ready:
            ordered.append(
                TableMapping(
                    source_table=grouped[name]["source_table"],
                    target_table=name,
                    fields=grouped[name]["fields"],
                )
            )

            completed.add(name)
            remaining.remove(name)

    plan = MigrationPlan(
        planner="ai",
        tables=ordered,
    )

    errors = validate_against_schemas(
        plan,
        source_schema,
        target_schema,
    )

    if errors:
        raise PlanCompilationError("; ".join(errors))

    return plan
