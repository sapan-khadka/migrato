"""Independently verify persisted synthetic rows without executing a migration."""

import logging
import re
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import MetaData, Table

from backend.migrato.ai.compiler import PlanCompilationError, compile_plan
from backend.migrato.api import execution_preparation as prep
from backend.migrato.api import execution_run, preflight, review
from backend.migrato.dry_run import DryRunError, read_source_rows, validate_rows
from backend.migrato.execution_destination import (
    COUNT_QUERIES,
    create_execution_engines,
    destination_label,
    verify_engine_urls,
)
from backend.migrato.execution_transaction import (
    MAX_EXPECTED_RECORDS,
    ExecutionRejected,
    read_fixed_counts,
    table_rows,
    transaction_identity,
)
from backend.migrato.plan import plan_digest
from backend.migrato.preflight import (
    evaluate_rows,
    financial_checks,
    source_snapshot_digest,
)
from examples.parking.ground_truth.verify_records import verify_records

router = APIRouter(prefix="/api/planning/execution", tags=["Persisted verification"])
logger = logging.getLogger(__name__)


class VerifyRequest(preflight.RunRequest):
    destination_sha256: review.Digest


@contextmanager
def verification_engines():
    """Serialize cooperating API operations, without altering approval state."""
    if not prep._lock.acquire(blocking=False):
        raise HTTPException(409, "Another execution operation is running.")
    source = target = None
    try:
        source, target = create_execution_engines()
        verify_engine_urls(source, target)
        yield source, target
    except HTTPException:
        raise
    except PlanCompilationError:
        raise HTTPException(409, "Archived candidate no longer compiles.") from None
    except (DryRunError, ExecutionRejected):
        raise HTTPException(422, "Bounded verification snapshot unavailable.") from None
    except Exception as exc:  # noqa: BLE001
        logger.warning("Persisted verification unavailable: %s", type(exc).__name__)
        raise HTTPException(
            503, "Isolated destination verification unavailable."
        ) from None
    finally:
        try:
            if source is not None:
                source.dispose()
        finally:
            try:
                if target is not None:
                    target.dispose()
            finally:
                prep._lock.release()


@contextmanager
def destination_snapshot(target):
    """A single bounded read-only target transaction, always rolled back."""
    with target.connect() as conn:
        try:
            conn.exec_driver_sql(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
            )
            conn.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
            conn.exec_driver_sql("SET LOCAL statement_timeout = '120s'")
            yield conn
        finally:
            conn.rollback()


def counts_checked(conn):
    counts = read_fixed_counts(conn)
    if set(counts) != set(COUNT_QUERIES) or any(
        type(count) is not int or count < 0 for count in counts.values()
    ):
        raise ValueError("Invalid destination counts.")
    return counts


def observed_destination(identity, counts):
    return {
        "scenario": preflight.SCENARIO,
        "synthetic": True,
        "destination": destination_label(),
        "destination_identity": identity,
        "destination_sha256": review.canonical_digest(identity),
        "destination_table_counts": counts,
        "destination_records": sum(counts.values()),
        "destination_empty": not any(counts.values()),
        "historical_commit_proven": False,
        "migration_execution_authorized": False,
        "destination_writes": 0,
        "live_api_requests": 0,
    }


@router.get("/destination")
def destination_state():
    with verification_engines() as (_, target), destination_snapshot(target) as conn:
        identity = transaction_identity(conn)
        counts = counts_checked(conn)
        observed = observed_destination(identity, counts)
        return {
            **observed,
            "mode": "read_only_destination_observation",
            "execution_enabled": execution_run.execution_enabled(),
            "observed_at_utc": prep.now().isoformat(),
            "status": (
                "empty_destination"
                if observed["destination_empty"]
                else "populated_destination"
            ),
        }


def checked_source_counts(rows, total, schema):
    if total != sum(map(len, rows.values())) or {
        name: len(records) for name, records in rows.items()
    } != {item["name"]: item["row_count"] for item in schema["tables"]}:
        raise HTTPException(409, "Source counts changed during verification.")


def read_persisted_rows(target, request, target_schema):
    with destination_snapshot(target) as conn:
        identity = transaction_identity(conn)
        if review.canonical_digest(identity) != request.destination_sha256:
            raise HTTPException(
                409, "Destination identity changed. Refresh destination."
            )
        counts = counts_checked(conn)
        if sum(counts.values()) > MAX_EXPECTED_RECORDS:
            raise HTTPException(422, "Destination verification row limit exceeded.")
        metadata = MetaData()
        tables = {
            name: Table(name, metadata, schema="public", autoload_with=conn)
            for name in COUNT_QUERIES
        }
        expected_columns = {
            item["name"]: {column["name"] for column in item["columns"]}
            for item in target_schema["tables"]
        }
        if any(
            set(table.c.keys()) != expected_columns[name]
            for name, table in tables.items()
        ):
            raise HTTPException(409, "Destination columns changed during verification.")
        actual = table_rows(conn, tables)
        if {name: len(records) for name, records in actual.items()} != counts:
            raise HTTPException(409, "Destination snapshot counts are inconsistent.")
        if transaction_identity(conn) != identity:
            raise HTTPException(
                409, "Destination identity changed during verification."
            )
        return identity, counts, actual, prep.now().isoformat()


def verify_persisted(request, artifact, file_sha, source, target):
    source_schema, target_schema = preflight.inspect_current_evidence(
        source, target, artifact.evidence_sha256
    )
    compiled = compile_plan(artifact.reviewed_draft, source_schema, target_schema)
    if (
        compiled != artifact.candidate_plan
        or plan_digest(compiled) != artifact.plan_sha256
    ):
        raise HTTPException(409, "Saved plan no longer matches current schemas.")
    rows, total = read_source_rows(source, source_schema)
    checked_source_counts(rows, total, source_schema)
    source_sha = source_snapshot_digest(rows)

    # The reviewed plan must itself pass the independently evaluated dry run.
    # The persisted rows are then read and checked separately, not inferred
    # from the in-memory transformation or a historical execution response.
    candidate = evaluate_rows(compiled, rows, target_schema)
    identity, counts, actual, observed_at = read_persisted_rows(
        target, request, target_schema
    )
    constraint_errors = validate_rows(actual, target_schema)
    records = verify_records(rows, actual)
    finance = financial_checks(rows, actual)
    passed = (
        total > 0
        and candidate["dry_run_passed"] is True
        and not constraint_errors
        and records["passed"] is True
        and records["expected_records"]
        == records["actual_records"]
        == records["matched_records"]
        == total
        == sum(counts.values())
        and records["matched_fields"] == records["expected_fields"]
        and records["error_count"] == 0
        and finance["passed"] is True
        and not any(finance["differences_cents"].values())
        and counts == candidate["expected_table_counts"]
    )

    # Recheck separate source snapshot and current schema/aggregate evidence.
    # This detects visible changes but does not freeze either database.
    after, after_total = read_source_rows(source, source_schema)
    if after_total != total or source_snapshot_digest(after) != source_sha:
        raise HTTPException(409, "Source snapshot changed during verification.")
    if preflight.inspect_current_evidence(source, target, artifact.evidence_sha256) != (
        source_schema,
        target_schema,
    ):
        raise HTTPException(409, "Schema evidence changed during verification.")
    prep.bound_candidate(request)

    report = {
        **preflight.candidate_metadata(artifact, file_sha),
        **observed_destination(identity, counts),
        "mode": "read_only_persisted_destination_verification",
        "status": "destination_verified" if passed else "verification_failed",
        "verification_passed": passed,
        "source_records": total,
        "source_snapshot_sha256": source_sha,
        "source_schema_sha256": review.canonical_digest(source_schema),
        "target_schema_sha256": review.canonical_digest(target_schema),
        "destination_snapshot_sha256": source_snapshot_digest(actual),
        "expected_table_counts": candidate["expected_table_counts"],
        "candidate_dry_run_passed": candidate["dry_run_passed"],
        "constraint_validation_passed": not constraint_errors,
        "constraint_errors": constraint_errors,
        "record_verification": records,
        "financial_reconciliation": finance,
        "destination_observed_at_utc": observed_at,
        "verified_at_utc": prep.now().isoformat(),
        "execution_available": False,
    }
    return {**report, "verification_sha256": review.canonical_digest(report)}


@router.post("/verify")
def verify(request: VerifyRequest):
    # Validate the archived candidate before touching any database.
    artifact, file_sha = prep.bound_candidate(request)
    with verification_engines() as (source, target):
        return verify_persisted(request, artifact, file_sha, source, target)


_LIMITATIONS = (
    "Scope is limited to synthetic snapshots. Verification does not prove a historical commit, "
    "authorize migration, or guarantee later database state. The verification_sha256 "
    "identifies the original report. Connection details and raw diagnostics are omitted."
)
_AMOUNTS = ("assessed", "adjustments", "payments", "outstanding")
_TOTALS = ("expected_totals_cents", "candidate_totals_cents", "differences_cents")


def _numbers(data, keys):
    return {key: data[key] for key in keys if type(data.get(key)) is int}


def _audit_summary(report):
    """Project only known evidence, including for callers supplying partial reports."""
    records = report.get("record_verification") or {}
    finance = report.get("financial_reconciliation") or {}
    summary = {
        "limitations": _LIMITATIONS,
        **_numbers(report, ("source_records", "destination_records")),
        "record_verification": _numbers(
            records,
            (
                "expected_records",
                "actual_records",
                "matched_records",
                "expected_fields",
                "matched_fields",
                "error_count",
            ),
        ),
        "financial_reconciliation": {
            **_numbers(finance, ("invalid_citations", "invalid_payments")),
            **{key: _numbers(finance.get(key) or {}, _AMOUNTS) for key in _TOTALS},
        },
    }
    for key in (
        "verification_passed",
        "synthetic",
        "candidate_dry_run_passed",
        "constraint_validation_passed",
        "historical_commit_proven",
    ):
        if type(report.get(key)) is bool:
            summary[key] = report[key]
    for key in ("passed", "status_counts_match"):
        if type(finance.get(key)) is bool:
            summary["financial_reconciliation"][key] = finance[key]
    for key in (
        "verification_sha256",
        "artifact_sha256",
        "plan_sha256",
        "review_sha256",
        "evidence_sha256",
        "source_snapshot_sha256",
        "destination_sha256",
        "destination_snapshot_sha256",
    ):
        if re.fullmatch(r"[0-9a-fA-F]{64}", report.get(key) or ""):
            summary[key] = report[key]
    for key in ("verified_at_utc", "destination_observed_at_utc"):
        if re.fullmatch(r"[0-9T:+.Z-]+", report.get(key) or ""):
            summary[key] = report[key]
    if report.get("scenario") == preflight.SCENARIO:
        summary["scenario"] = preflight.SCENARIO
    if report.get("status") in ("destination_verified", "verification_failed"):
        summary["status"] = report["status"]
    if isinstance(report.get("constraint_errors"), list):
        summary["constraint_error_count"] = len(report["constraint_errors"])
    tables = records.get("table_results") or {}
    summary["record_verification"]["table_results"] = {
        name: _numbers(
            tables[name],
            (
                "expected_records",
                "actual_records",
                "matched_records",
                "missing_records",
                "unexpected_records",
            ),
        )
        for name in COUNT_QUERIES
        if name in tables
    }
    return summary


def format_verification_markdown(report):
    """Render a credential-free summary without inferring missing results."""
    summary = _audit_summary(report)
    records = summary.pop("record_verification")
    finance = summary.pop("financial_reconciliation")
    limitations = summary.pop("limitations")

    def show(data, key):
        return data.get(key, "unavailable")

    lines = [
        "# Persisted verification audit",
        "",
        f"- Verification passed: {show(summary, 'verification_passed')}",
        f"- Source records: {show(summary, 'source_records')}",
        f"- Destination records: {show(summary, 'destination_records')}",
        f"- Matched records: {show(records, 'matched_records')} / {show(records, 'expected_records')} expected",
        f"- Actual records: {show(records, 'actual_records')}",
        f"- Matched fields: {show(records, 'matched_fields')} / {show(records, 'expected_fields')} expected",
        "",
        "## Financial reconciliation (cents)",
        "",
        "| Total | Expected | Destination | Difference |",
        "| --- | ---: | ---: | ---: |",
    ]
    for amount in _AMOUNTS:
        values = " | ".join(str(show(finance[key], amount)) for key in _TOTALS)
        lines.append(f"| {amount.title()} | {values} |")
    lines.extend(
        [
            "",
            "## Discrepancies",
            "",
            f"- Record errors: {show(records, 'error_count')}",
            f"- Constraint errors: {show(summary, 'constraint_error_count')}",
            f"- Financial checks passed: {show(finance, 'passed')}",
            f"- Invalid citations: {show(finance, 'invalid_citations')}",
            f"- Invalid payments: {show(finance, 'invalid_payments')}",
            f"- Status counts match: {show(finance, 'status_counts_match')}",
        ]
    )
    for name, counts in records["table_results"].items():
        lines.append(
            f"- {name}: {show(counts, 'matched_records')} matched, "
            f"{show(counts, 'missing_records')} missing, "
            f"{show(counts, 'unexpected_records')} unexpected"
        )
    lines.extend(["", "## Provenance", ""])
    summary.setdefault("verification_sha256", "unavailable")
    displayed = {
        "verification_passed",
        "source_records",
        "destination_records",
        "constraint_error_count",
    }
    lines.extend(
        f"- {key}: `{value}`" for key, value in summary.items() if key not in displayed
    )
    lines.extend(["", "## Limitations", "", limitations, ""])
    return "\n".join(lines)


@router.post("/verify/export")
def export_verification(
    request: VerifyRequest, http_request: Request, format: str = "json"
):
    if (
        format not in ("json", "md")
        or len(http_request.query_params.getlist("format")) > 1
    ):
        raise HTTPException(422, "Specify json or md once.")
    report = verify(request)
    if format == "md":
        return PlainTextResponse(
            format_verification_markdown(report), media_type="text/markdown"
        )
    return _audit_summary(report)
