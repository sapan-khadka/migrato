"""In-memory migration execution without destination writes."""

from collections import defaultdict
from decimal import Decimal
from time import perf_counter

from sqlalchemy import MetaData, Table, select

from backend.migrato.discovery import discover_database
from backend.migrato.plan import (
    ColumnInput,
    MigrationPlan,
    plan_digest,
    validate_against_schemas,
)
from backend.migrato.transformations import (
    apply_operation,
    exact_decimal,
)

MAX_SOURCE_ROWS = 100_000


class DryRunError(ValueError):
    """Raised when a migration cannot safely proceed."""


def transform_rows(plan, source_rows):
    output = {}
    aggregates = {}

    for table in plan.tables:
        transformed = []

        for row_number, row in enumerate(source_rows[table.source_table], start=1):
            result = {}

            for field in table.fields:
                try:
                    values = []

                    for item in field.inputs:
                        if isinstance(item, ColumnInput):
                            values.append(row[item.column])
                            continue

                        key = (
                            item.table,
                            item.value_column,
                            item.foreign_key,
                        )

                        if key not in aggregates:
                            totals = defaultdict(Decimal)

                            for related in source_rows[item.table]:
                                totals[related[item.foreign_key]] += exact_decimal(
                                    related[item.value_column]
                                )

                            aggregates[key] = totals

                        values.append(
                            aggregates[key].get(row[item.local_key], Decimal(0))
                        )

                    options = {
                        name: getattr(field, name)
                        for name in ("part", "namespace", "mapping")
                        if getattr(field, name) is not None
                    }

                    result[field.target_column] = apply_operation(
                        field.operation, *values, **options
                    )

                except (ValueError, TypeError, KeyError) as exc:
                    raise DryRunError(
                        f"Transformation failed: "
                        f"{table.target_table}."
                        f"{field.target_column}, "
                        f"row {row_number}, "
                        f"operation {field.operation}, "
                        f"error type {type(exc).__name__}"
                    ) from exc

            transformed.append(result)

        output[table.target_table] = transformed

    return output


def validate_rows(rows, target_schema):
    errors = []

    for table in target_schema["tables"]:
        name = table["name"]
        records = rows[name]

        for column in table["columns"]:
            field = column["name"]

            if not column["nullable"]:
                nulls = sum(row[field] is None for row in records)

                if nulls:
                    errors.append(f"{name}.{field}: {nulls} null values")

        constraints = [
            table["primary_key"],
            *table["unique_constraints"],
        ]

        for columns in constraints:
            if not columns:
                continue

            seen = set()
            duplicates = 0

            for row in records:
                key = tuple(row[col] for col in columns)

                if any(value is None for value in key):
                    continue

                if key in seen:
                    duplicates += 1

                seen.add(key)

            if duplicates:
                errors.append(f"{name}.{columns}: {duplicates} duplicate keys")

        for fk in table["foreign_keys"]:
            parents = {
                tuple(row[col] for col in fk["referred_columns"])
                for row in rows[fk["referred_table"]]
            }

            missing = 0

            for row in records:
                key = tuple(row[col] for col in fk["columns"])

                if any(value is None for value in key):
                    continue

                if key not in parents:
                    missing += 1

            if missing:
                errors.append(
                    f"{name}.{fk['columns']}: {missing} unresolved foreign keys"
                )

    return errors


def read_source_rows(source_engine, source_schema):
    """Read bounded source rows in a consistent snapshot, without writes."""
    source_rows = {}
    total = 0

    with source_engine.connect() as conn:
        if source_engine.dialect.name == "mysql":
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            conn.exec_driver_sql(
                "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY"
            )

        try:
            for item in source_schema["tables"]:
                name = item["name"]

                table = Table(name, MetaData(), autoload_with=conn)

                remaining = MAX_SOURCE_ROWS - total

                records = [
                    dict(row)
                    for row in conn.execute(
                        select(table).limit(remaining + 1)
                    ).mappings()
                ]

                total += len(records)

                if total > MAX_SOURCE_ROWS:
                    raise DryRunError("Source row limit exceeded.")

                source_rows[name] = records

        finally:
            conn.rollback()
    return source_rows, total


def dry_run(plan, source_engine, target_engine):
    started = perf_counter()

    # Revalidate the plan instead of trusting mutable model objects.
    plan = MigrationPlan.model_validate_json(plan.model_dump_json())

    source_schema = discover_database(source_engine, profile=False)

    target_schema = discover_database(target_engine, profile=False)

    errors = validate_against_schemas(plan, source_schema, target_schema)

    if errors:
        raise DryRunError("; ".join(errors))

    source_rows, total = read_source_rows(source_engine, source_schema)

    transformed = transform_rows(plan, source_rows)

    errors = validate_rows(transformed, target_schema)

    report = {
        "mode": "dry_run",
        "planner": plan.planner,
        "plan_digest": plan_digest(plan),
        "source_records": total,
        "transformed_records": sum(map(len, transformed.values())),
        "table_counts": {name: len(records) for name, records in transformed.items()},
        "validation_errors": errors,
        "passed": not errors,
        "destination_writes": 0,
        "elapsed_seconds": round(perf_counter() - started, 4),
    }

    return report, transformed
