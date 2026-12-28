from copy import deepcopy
from unittest.mock import Mock, call

import pytest
from fastapi.testclient import TestClient
from test_api_execution_preparation import environment as _environment
from test_api_execution_preparation import isolated as _isolated
from test_api_preflight import payload

from backend.migrato.api import execution_preparation as prep
from backend.migrato.api import execution_run, review
from backend.migrato.api import execution_verification as verification
from backend.migrato.api.main import app
from backend.migrato.preflight import source_snapshot_digest
from examples.parking.ground_truth.verify_records import expected_records

environment = _environment
isolated = _isolated
client = TestClient(app)
BASE = "/api/planning/execution"


@pytest.fixture
def persisted(isolated, monkeypatch):
    env = isolated
    env.actual = expected_records(env.rows)
    env.actual_counts = Mock(
        side_effect=lambda _: {name: len(rows) for name, rows in env.actual.items()}
    )
    env.identity_reader = Mock(side_effect=lambda _: deepcopy(env.identity))
    env.row_reader = Mock(side_effect=lambda *_: deepcopy(env.actual))
    env.conn = env.target.connect.return_value.__enter__.return_value
    monkeypatch.setattr(verification, "create_execution_engines", env.engines)
    monkeypatch.setattr(verification, "read_source_rows", env.reader)
    monkeypatch.setattr(verification, "transaction_identity", env.identity_reader)
    monkeypatch.setattr(verification, "read_fixed_counts", env.actual_counts)
    monkeypatch.setattr(verification, "table_rows", env.row_reader)
    monkeypatch.setattr(verification, "MetaData", Mock())
    columns = {
        item["name"]: [column["name"] for column in item["columns"]]
        for item in env.target_schema["tables"]
    }
    monkeypatch.setattr(
        verification,
        "Table",
        Mock(
            side_effect=lambda name, *_args, **_kwargs: Mock(
                c=dict.fromkeys(columns[name])
            )
        ),
    )
    monkeypatch.setattr(execution_run, "_last_commit", None)
    monkeypatch.setattr(execution_run, "execution_enabled", lambda: False)
    return env


def verify_payload(env):
    return {**payload(env), "destination_sha256": review.canonical_digest(env.identity)}


def run(env):
    return client.post(f"{BASE}/verify", json=verify_payload(env))


def assert_safe(report):
    assert report["migration_execution_authorized"] is False
    assert report["historical_commit_proven"] is False
    assert report["destination_writes"] == report["live_api_requests"] == 0


def assert_read_only(env):
    env.target.begin.assert_not_called()
    env.source.begin.assert_not_called()
    env.conn.execute.assert_not_called()  # read helpers are mocked
    assert env.conn.exec_driver_sql.call_args_list == [
        call("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"),
        call("SET LOCAL lock_timeout = '5s'"),
        call("SET LOCAL statement_timeout = '120s'"),
    ]
    env.conn.rollback.assert_called_once()


def test_observe_populated_destination_without_process_history(persisted):
    response = client.get(f"{BASE}/destination")
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["status"] == "populated_destination"
    assert report["destination_records"] == 7
    assert report["destination_empty"] is False
    assert report["execution_enabled"] is False
    assert report["destination_sha256"] == review.canonical_digest(persisted.identity)
    assert_safe(report)
    persisted.reader.assert_not_called()
    persisted.row_reader.assert_not_called()
    assert_read_only(persisted)


def test_observe_empty_destination(persisted):
    for records in persisted.actual.values():
        records.clear()
    report = client.get(f"{BASE}/destination").json()
    assert report["status"] == "empty_destination"
    assert report["destination_records"] == 0
    assert report["destination_empty"] is True
    assert_safe(report)


def test_verify_persisted_matches_oracle_without_process_history(persisted):
    env = persisted
    original = env.path.read_bytes()
    response = run(env)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["status"] == "destination_verified"
    assert report["verification_passed"] is True
    assert report["source_records"] == report["destination_records"] == 7
    assert report["record_verification"]["matched_fields"] == 43
    assert report["record_verification"]["matched_records"] == 7
    assert report["financial_reconciliation"]["passed"] is True
    assert report["candidate_dry_run_passed"] is True
    assert report["constraint_validation_passed"] is True
    assert report["source_snapshot_sha256"] == source_snapshot_digest(env.rows)
    assert report["destination_snapshot_sha256"] == source_snapshot_digest(env.actual)
    assert report["plan_sha256"] == env.artifact["plan_sha256"]
    assert report["verification_sha256"] == review.canonical_digest(
        {k: v for k, v in report.items() if k != "verification_sha256"}
    )
    assert_safe(report)
    assert report["execution_available"] is False
    assert env.path.read_bytes() == original
    assert execution_run._last_commit is None
    assert env.reader.call_count == 2
    assert "private-sentinel" not in response.text
    assert_read_only(env)


def test_verify_does_not_consume_pending_or_approval(persisted, monkeypatch):
    pending = {"sentinel": "pending"}
    approval = {"sentinel": "approval"}
    monkeypatch.setattr(prep, "_pending", pending)
    monkeypatch.setattr(prep, "_approval", approval)
    assert run(persisted).status_code == 200
    assert prep._pending is pending
    assert prep._approval is approval


def test_empty_destination_is_not_verified(persisted):
    for records in persisted.actual.values():
        records.clear()
    report = run(persisted).json()
    assert report["status"] == "verification_failed"
    assert report["verification_passed"] is False
    assert report["record_verification"]["matched_records"] == 0
    assert report["destination_empty"] is True
    assert_safe(report)


def test_same_counts_wrong_value_detected_without_leak(persisted):
    persisted.actual["account_holders"][0]["first_name"] = "private-sentinel"
    response = run(persisted)
    assert response.status_code == 200
    report = response.json()
    assert report["destination_records"] == 7
    assert report["verification_passed"] is False
    assert report["record_verification"]["matched_records"] == 6
    assert (
        report["record_verification"]["errors"]["account_holders.first_name: mismatch"]
        == 1
    )
    assert "private-sentinel" not in response.text


def test_financial_mismatch_detected(persisted):
    persisted.actual["transactions"][0]["amount_cents"] += 100
    report = run(persisted).json()
    assert report["verification_passed"] is False
    assert report["financial_reconciliation"]["passed"] is False
    assert report["financial_reconciliation"]["differences_cents"]["payments"] == 100


def test_extra_record_detected(persisted):
    persisted.actual["account_holders"].append(
        deepcopy(persisted.actual["account_holders"][0])
    )
    report = run(persisted).json()
    assert report["verification_passed"] is False
    assert report["constraint_validation_passed"] is False
    assert report["record_verification"]["passed"] is False


@pytest.mark.parametrize("key", ["artifact_sha256", "review_sha256", "plan_sha256"])
def test_stale_candidate_rejected_before_database(persisted, key):
    request = {**verify_payload(persisted), key: "f" * 64}
    assert client.post(f"{BASE}/verify", json=request).status_code == 409
    persisted.engines.assert_not_called()


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("confirmed", False),
        ("confirmed", 1),
        ("confirmed", "true"),
        ("destination", {"port": 15433}),
        ("migration_execution_authorized", True),
    ],
)
def test_strict_verification_request(persisted, key, value):
    request = {**verify_payload(persisted), key: value}
    assert client.post(f"{BASE}/verify", json=request).status_code == 422
    persisted.engines.assert_not_called()


def test_stale_destination_rejected_before_target_rows(persisted):
    request = {**verify_payload(persisted), "destination_sha256": "f" * 64}
    assert client.post(f"{BASE}/verify", json=request).status_code == 409
    persisted.row_reader.assert_not_called()
    assert_read_only(persisted)


def test_source_change_detected(persisted):
    changed = deepcopy(persisted.rows)
    changed["tbl_prk_person"][0]["nm_full"] = "Changed Person"
    persisted.reader.side_effect = [(persisted.rows, 7), (changed, 7)]
    assert run(persisted).status_code == 409


def test_evidence_change_rejected(persisted):
    persisted.source_schema["tables"][0]["row_count"] += 1
    assert run(persisted).status_code == 409
    persisted.row_reader.assert_not_called()


def test_destination_rows_inconsistent_with_counts(persisted):
    counts = {name: len(rows) for name, rows in persisted.actual.items()}
    counts["citations"] += 1
    persisted.actual_counts.side_effect = None
    persisted.actual_counts.return_value = counts
    assert run(persisted).status_code == 409
    assert_read_only(persisted)


def test_target_limit_stops_before_row_reads(persisted):
    counts = {name: len(rows) for name, rows in persisted.actual.items()}
    counts["citations"] = verification.MAX_EXPECTED_RECORDS + 1
    persisted.actual_counts.side_effect = None
    persisted.actual_counts.return_value = counts
    assert run(persisted).status_code == 422
    persisted.row_reader.assert_not_called()
    assert_read_only(persisted)


def test_wrong_database_rejected(persisted):
    persisted.target.url.port = 15433
    assert run(persisted).status_code == 503
    persisted.row_reader.assert_not_called()
    persisted.reader.assert_not_called()


def test_failure_sanitized_and_lock_released(persisted):
    persisted.row_reader.side_effect = RuntimeError("private-sentinel")
    response = run(persisted)
    assert response.status_code == 503
    assert "private-sentinel" not in response.text
    assert_read_only(persisted)
    assert not prep._lock.locked()


def test_concurrent_operation_rejected(persisted):
    assert prep._lock.acquire(blocking=False)
    try:
        assert client.get(f"{BASE}/destination").status_code == 409
        assert run(persisted).status_code == 409
        persisted.engines.assert_not_called()
    finally:
        prep._lock.release()


def test_target_identity_changes_inside_snapshot(persisted):
    changed = deepcopy(persisted.identity)
    changed["server_started"] = "1234567891.000000"
    persisted.identity_reader.side_effect = [persisted.identity, changed]
    assert run(persisted).status_code == 409
    assert_read_only(persisted)


def test_reflected_columns_change(persisted):
    verification.Table.side_effect = None
    verification.Table.return_value = Mock(c={"wrong_column": None})
    assert run(persisted).status_code == 409
    persisted.row_reader.assert_not_called()
    assert_read_only(persisted)


def test_candidate_dry_run_failure_blocks_verification(persisted, monkeypatch):
    candidate = verification.evaluate_rows(
        persisted.plan, persisted.rows, persisted.target_schema
    )
    candidate["dry_run_passed"] = False
    monkeypatch.setattr(verification, "evaluate_rows", Mock(return_value=candidate))
    report = run(persisted).json()
    assert report["verification_passed"] is False
    assert report["candidate_dry_run_passed"] is False
    assert report["record_verification"]["passed"] is True
