"""Transactional execution of approved migration plans."""

from time import perf_counter

from sqlalchemy import MetaData, Table, func, select

from backend.migrato.dry_run import dry_run
from backend.migrato.plan import MigrationPlan, plan_digest


class MigrationExecutionError(RuntimeError):
    """Raised when a migration cannot safely complete."""


def execute_migration(
    plan,
    source_engine,
    target_engine,
    *,
    approved_digest,
    verifier,
):
    started = perf_counter()

    plan = MigrationPlan.model_validate_json(plan.model_dump_json())

    digest = plan_digest(plan)

    if digest != approved_digest:
        raise MigrationExecutionError("Plan does not match the approved digest.")

    if not callable(verifier):
        raise MigrationExecutionError("Independent verification is required.")

    if target_engine.dialect.name != "postgresql":
        raise MigrationExecutionError("Only PostgreSQL destinations are supported.")

    report, rows = dry_run(plan, source_engine, target_engine)

    if not report["passed"]:
        raise MigrationExecutionError("Dry-run validation failed.")

    inserted = {}

    with target_engine.begin() as conn:
        metadata = MetaData()

        tables = {
            mapping.target_table: Table(
                mapping.target_table,
                metadata,
                autoload_with=conn,
            )
            for mapping in plan.tables
        }

        for name, table in tables.items():
            count = conn.scalar(select(func.count()).select_from(table))

            if count:
                raise MigrationExecutionError(f"Destination table is not empty: {name}")

        for mapping in plan.tables:
            name = mapping.target_table
            records = rows[name]

            for start in range(0, len(records), 1000):
                conn.execute(
                    tables[name].insert(),
                    records[start : start + 1000],
                )

            inserted[name] = len(records)

        for name, table in tables.items():
            count = conn.scalar(select(func.count()).select_from(table))

            if count != inserted[name]:
                raise MigrationExecutionError(f"Record count mismatch: {name}")

        verification = verifier(conn)

        if verification.get("passed") is not True:
            raise MigrationExecutionError("Independent verification failed.")

    return {
        "mode": "migration",
        "status": "committed",
        "plan_digest": digest,
        "source_records": report["source_records"],
        "inserted_records": sum(inserted.values()),
        "table_counts": inserted,
        "verification": verification,
        "elapsed_seconds": round(perf_counter() - started, 4),
    }
