"""Opt-in integration tests against an isolated PostgreSQL destination."""

import hashlib
import json
import os
from pathlib import Path

import pytest
from sqlalchemy import URL, MetaData, Table, create_engine, select, text

from backend.migrato.connections import create_migration_engines
from backend.migrato.execution import (
    MigrationExecutionError,
    execute_migration,
)
from backend.migrato.plan import MigrationPlan, plan_digest
from examples.parking.ground_truth.verify import verify_parking
from examples.parking.ground_truth.verify_records import verify_records

ROOT = Path(__file__).resolve().parents[2]

APPROVED_DIGEST = "4bbcf62a8b3419acbf9751a645b3c54f3a5c66220f41b11b84e5e42334134828"

SOURCE_TABLES = (
    "tbl_prk_person",
    "tbl_prk_veh",
    "tbl_prk_vio",
    "tbl_prk_pmt",
    "tbl_prk_permit",
)

TARGET_TABLES = (
    "account_holders",
    "registered_vehicles",
    "citations",
    "transactions",
    "parking_passes",
)

pytestmark = pytest.mark.skipif(
    os.environ.get("MIGRATO_RUN_INTEGRATION") != "1",
    reason="Explicit isolated integration opt-in required.",
)


def read_tables(conn, names):
    metadata = MetaData()
    result = {}
    remaining = 100_000

    for name in names:
        table = Table(name, metadata, autoload_with=conn)

        rows = [
            dict(row)
            for row in conn.execute(select(table).limit(remaining + 1)).mappings()
        ]

        if len(rows) > remaining:
            raise RuntimeError("Verification row limit exceeded.")

        result[name] = rows
        remaining -= len(rows)

    return result


def read_snapshot(engine, names):
    with engine.connect() as conn:
        if engine.dialect.name == "mysql":
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            conn.exec_driver_sql(
                "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY"
            )
        else:
            conn.exec_driver_sql(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
            )

        try:
            return read_tables(conn, names)
        finally:
            conn.rollback()


def fingerprint(rows):
    canonical = {
        name: sorted(json.dumps(row, sort_keys=True, default=str) for row in records)
        for name, records in rows.items()
    }

    payload = json.dumps(
        canonical,
        sort_keys=True,
        separators=(",", ":"),
    )

    return hashlib.sha256(payload.encode()).hexdigest()


def record_count(rows):
    return sum(map(len, rows.values()))


def assert_empty(engine):
    rows = read_snapshot(engine, TARGET_TABLES)
    assert all(not records for records in rows.values())


@pytest.fixture
def environment():
    config = json.loads((ROOT / "artifacts/integration/config.json").read_text())

    assert config["container"] == "migrato-ai-integration"
    assert config["database"] == "migrato_integration"
    assert config["writer"] == "integration_writer"
    assert config["port"] == 15434

    source, original = create_migration_engines()

    isolated = create_engine(
        URL.create(
            "postgresql+psycopg",
            username=config["writer"],
            password=config["writer_password"],
            host="127.0.0.1",
            port=config["port"],
            database=config["database"],
        ),
        hide_parameters=True,
        pool_pre_ping=True,
    )

    try:
        assert source.url.port == 3307
        assert original.url.port == 15433
        assert isolated.url.port != original.url.port

        with isolated.connect() as conn:
            assert (
                conn.scalar(text("SELECT current_database()")) == "migrato_integration"
            )

            assert conn.scalar(text("SELECT current_user")) == "integration_writer"

        plan = MigrationPlan.model_validate_json(
            (ROOT / "artifacts/planning/ai_compiled_plan_v1.json").read_text()
        )

        assert plan.planner == "ai"
        assert plan_digest(plan) == APPROVED_DIGEST

        assert_empty(isolated)

        yield source, original, isolated, plan

    finally:
        source.dispose()
        original.dispose()
        isolated.dispose()


def test_authorized_ai_migration_workflow(environment):
    source, original, isolated, plan = environment

    evidence_path = ROOT / "artifacts/integration/ai_execution_v1.json"

    if evidence_path.exists():
        pytest.fail("Integration evidence already exists.")

    source_before = read_snapshot(source, SOURCE_TABLES)
    original_before = read_snapshot(original, TARGET_TABLES)

    assert record_count(source_before) == 10000
    assert record_count(original_before) == 10000

    source_hash = fingerprint(source_before)
    original_hash = fingerprint(original_before)

    results = {}

    def independent_verifier(conn):
        actual = read_tables(conn, TARGET_TABLES)

        records = verify_records(source_before, actual)
        financial = verify_parking(conn)

        return {
            "passed": records["passed"] and financial["passed"],
            "records": records,
            "financial": financial,
        }

    try:
        # IT-01: Incorrect approval must prevent execution.
        with pytest.raises(
            MigrationExecutionError,
            match="approved digest",
        ):
            execute_migration(
                plan,
                source,
                isolated,
                approved_digest="0" * 64,
                verifier=independent_verifier,
            )

        assert_empty(isolated)
        results["IT-01"] = "passed"
        print("IT-01: Incorrect approval rejected.")

        # IT-02: Force failure after all records are inserted.
        observed = {}

        def reject_after_verification(conn):
            verification = independent_verifier(conn)

            assert verification["passed"]
            assert verification["records"]["matched_records"] == 10000

            observed.update(verification)

            return {"passed": False}

        with pytest.raises(
            MigrationExecutionError,
            match="Independent verification failed",
        ):
            execute_migration(
                plan,
                source,
                isolated,
                approved_digest=APPROVED_DIGEST,
                verifier=reject_after_verification,
            )

        assert observed["passed"]
        assert_empty(isolated)

        results["IT-02"] = "passed"
        print("IT-02: All 10,000 attempted inserts rolled back.")

        # Confirm the source has not changed before execution.
        assert fingerprint(read_snapshot(source, SOURCE_TABLES)) == source_hash

        # IT-03: Successful AI-generated migration.
        execution = execute_migration(
            plan,
            source,
            isolated,
            approved_digest=APPROVED_DIGEST,
            verifier=independent_verifier,
        )

        assert execution["status"] == "committed"
        assert execution["inserted_records"] == 10000
        assert execution["plan_digest"] == APPROVED_DIGEST

        committed = read_snapshot(isolated, TARGET_TABLES)

        assert record_count(committed) == 10000

        results["IT-03"] = "passed"
        print("IT-03: AI-generated migration committed.")

        # IT-04: Independently verify committed records.
        records = verify_records(source_before, committed)

        assert records["passed"]
        assert records["matched_records"] == 10000
        assert records["matched_fields"] == 63000

        results["IT-04"] = "passed"
        print("IT-04: All 63,000 fields matched.")

        # IT-05: Independently verify committed financial data.
        with isolated.connect() as conn:
            financial = verify_parking(conn)

        assert financial["passed"]
        assert not any(financial["financial_differences_cents"].values())

        results["IT-05"] = "passed"
        print("IT-05: Zero financial discrepancy.")

        # IT-06: Reject repeated execution.
        committed_hash = fingerprint(committed)

        with pytest.raises(
            MigrationExecutionError,
            match="Destination table is not empty",
        ):
            execute_migration(
                plan,
                source,
                isolated,
                approved_digest=APPROVED_DIGEST,
                verifier=independent_verifier,
            )

        assert fingerprint(read_snapshot(isolated, TARGET_TABLES)) == committed_hash

        results["IT-06"] = "passed"
        print("IT-06: Duplicate execution safely rejected.")

    finally:
        # Check protected databases even if an earlier test fails.
        source_after = read_snapshot(source, SOURCE_TABLES)
        original_after = read_snapshot(original, TARGET_TABLES)

        source_preserved = fingerprint(source_after) == source_hash

        original_preserved = fingerprint(original_after) == original_hash

        assert source_preserved and original_preserved, (
            "Protected database preservation check failed."
        )

        results["IT-07"] = "passed"
        results["IT-08"] = "passed"

        print("IT-07: Source fingerprint unchanged.")
        print("IT-08: Original destination fingerprint unchanged.")

    evidence = {
        "scenario": "parking_clean_v1",
        "plan_digest": APPROVED_DIGEST,
        "destination": "migrato_integration",
        "destination_port": 15434,
        "tests": results,
        "execution": execution,
        "record_verification": records,
        "financial_verification": financial,
        "source_preserved": source_preserved,
        "original_destination_preserved": original_preserved,
        "source_fingerprint": source_hash,
        "original_destination_fingerprint": original_hash,
        "committed_destination_fingerprint": committed_hash,
        "additional_ai_requests": 0,
    }

    with evidence_path.open("x") as file:
        json.dump(evidence, file, indent=2)
        file.write("\n")

    print("\nALL EIGHT INTEGRATION CHECKS PASSED")
    print(json.dumps(evidence, indent=2))
