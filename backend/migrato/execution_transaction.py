"""One-shot, deterministic inserts under restricted PostgreSQL credentials.

The MySQL reader cannot freeze outside writes. Source rows are re-read before
commit; a concurrent change after the final read remains an MVP limitation.
"""

from sqlalchemy import MetaData, Table, select, text

from backend.migrato.api import preflight, review
from backend.migrato.dry_run import read_source_rows, transform_rows, validate_rows
from backend.migrato.execution_destination import (
    COUNT_QUERIES,
    IDENTITY_SQL,
    TABLES_SQL,
    check_identity,
)
from backend.migrato.preflight import financial_checks, source_snapshot_digest
from examples.parking.ground_truth.verify_records import verify_records

# The lock key is fixed for this fictional database. Advisory locks only
# coordinate cooperating sessions; external writers are not excluded.
ADVISORY_LOCK_SQL = "SELECT pg_try_advisory_xact_lock(5174382, 20261227)"
LOCK_TABLE_SQL = (
    "LOCK TABLE public.account_holders, public.registered_vehicles, "
    "public.citations, public.parking_passes, public.transactions "
    "IN ROW EXCLUSIVE MODE NOWAIT"
)
MAX_EXPECTED_RECORDS = 100_000


class ExecutionRejected(RuntimeError):
    """Execution was aborted without a committed migration."""


def table_rows(conn, tables):
    # Explicit column projection and bounded reads. Never return raw rows to API.
    output = {}
    total = 0
    for name, table in tables.items():
        remaining = MAX_EXPECTED_RECORDS - total
        rows = [
            dict(row)
            for row in conn.execute(select(table).limit(remaining + 1)).mappings()
        ]
        total += len(rows)
        if total > MAX_EXPECTED_RECORDS:
            raise ExecutionRejected("Destination verification row limit exceeded.")
        output[name] = rows
    return output


def transaction_identity(conn):
    identity = conn.execute(text(IDENTITY_SQL)).mappings().one()
    tables = conn.execute(text(TABLES_SQL)).mappings().all()
    return check_identity(identity, tables)


def read_fixed_counts(conn):
    result = {name: conn.scalar(text(sql)) for name, sql in COUNT_QUERIES.items()}
    if any(type(n) is not int or n < 0 for n in result.values()):
        raise ExecutionRejected("Invalid destination table count.")
    return result


def run_transaction(
    artifact,
    approved,
    source,
    target,
    *,
    still_approved,
):
    """Recompute, write and verify in one target transaction or roll back."""
    if not callable(still_approved):
        raise ExecutionRejected("Approval validation is required.")
    if approved["plan_sha256"] != artifact.plan_sha256:
        raise ExecutionRejected("Approved plan differs from the candidate.")
    if approved["destination"]["database"] != "migrato_execution":
        raise ExecutionRejected("Wrong execution destination.")

    # A new MySQL snapshot, not the cached preflight snapshot.
    source_schema, target_schema = preflight.inspect_current_evidence(
        source, target, artifact.evidence_sha256
    )
    if (
        review.canonical_digest(source_schema) != approved["source_schema_sha256"]
        or review.canonical_digest(target_schema) != approved["target_schema_sha256"]
    ):
        raise ExecutionRejected("Source or target schema changed.")
    rows, total = read_source_rows(source, source_schema)
    current_sha = source_snapshot_digest(rows)
    if current_sha != approved["source_snapshot_sha256"]:
        raise ExecutionRejected("Source snapshot changed since human approval.")
    if total != sum(len(value) for value in rows.values()) or {
        name: len(value) for name, value in rows.items()
    } != {entry["name"]: entry["row_count"] for entry in source_schema["tables"]}:
        raise ExecutionRejected("Source records changed during execution preparation.")

    # The plan is the already-replayed, deterministically compiled archived plan.
    plan = artifact.candidate_plan
    transformed = transform_rows(plan, rows)
    if validate_rows(transformed, target_schema):
        raise ExecutionRejected("Candidate failed destination constraint validation.")
    verified_before = verify_records(rows, transformed)
    finance_before = financial_checks(rows, transformed)
    if not verified_before["passed"] or not finance_before["passed"]:
        raise ExecutionRejected("Candidate failed independent pre-insert verification.")
    if verified_before["expected_records"] != total:
        raise ExecutionRejected("Transformed record coverage mismatch.")
    still_approved()

    # SQLAlchemy .begin() rolls back on *any* exception, including a verification
    # or timestamp failure. The writer role has no UPDATE/DELETE/DDL privileges.
    with target.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
        conn.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
        conn.exec_driver_sql("SET LOCAL statement_timeout = '120s'")
        if conn.scalar(text(ADVISORY_LOCK_SQL)) is not True:
            raise ExecutionRejected("Another migration holds the database lock.")
        conn.exec_driver_sql(LOCK_TABLE_SQL)

        if transaction_identity(conn) != approved["destination_identity"]:
            raise ExecutionRejected("Destination identity changed after approval.")
        if any(read_fixed_counts(conn).values()):
            raise ExecutionRejected("Execution destination is no longer empty.")

        metadata = MetaData()
        tables = {
            entry.target_table: Table(
                entry.target_table, metadata, schema="public", autoload_with=conn
            )
            for entry in plan.tables
        }
        if set(tables) != set(COUNT_QUERIES):
            raise ExecutionRejected("Unexpected migration table coverage.")

        inserted = {}
        for entry in plan.tables:
            name = entry.target_table
            values = transformed[name]
            for start in range(0, len(values), 1000):
                conn.execute(tables[name].insert(), values[start : start + 1000])
            inserted[name] = len(values)
        if read_fixed_counts(conn) != inserted:
            raise ExecutionRejected("Inserted row count mismatch.")

        committed_view = table_rows(conn, tables)
        verification = verify_records(rows, committed_view)
        financial = financial_checks(rows, committed_view)
        if (
            not verification["passed"]
            or verification["matched_records"] != total
            or verification["matched_fields"] != verification["expected_fields"]
            or not financial["passed"]
            or any(financial["differences_cents"].values())
        ):
            raise ExecutionRejected("Independent in-transaction reconciliation failed.")

        # Reread a separate MySQL snapshot before COMMIT. This catches source
        # changes visible at that point but is not a cross-database source lock.
        rows_after, total_after = read_source_rows(source, source_schema)
        if total_after != total or source_snapshot_digest(rows_after) != current_sha:
            raise ExecutionRejected("Source snapshot changed before commit.")
        current_source_schema, current_target_schema = (
            preflight.inspect_current_evidence(source, target, artifact.evidence_sha256)
        )
        if (
            current_source_schema != source_schema
            or current_target_schema != target_schema
        ):
            raise ExecutionRejected("Evidence changed before commit.")
        still_approved()
        # Return only safe aggregates. SQLAlchemy commits when block exits.
        result = {
            "status": "committed",
            "source_records": total,
            "inserted_records": sum(inserted.values()),
            "table_counts": inserted,
            "record_verification": verification,
            "financial_reconciliation": financial,
            "source_snapshot_sha256": current_sha,
            "destination_sha256": approved["destination_sha256"],
            "plan_sha256": approved["plan_sha256"],
            "destination_writes": sum(inserted.values()),
            "live_api_requests": 0,
        }
    return result
