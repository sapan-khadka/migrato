"""No tests in this file write to a real destination database."""

from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from test_api_execution_preparation import (
    approval_payload,
    approve,
)
from test_api_execution_preparation import environment as _environment
from test_api_execution_preparation import isolated as _isolated
from test_api_execution_preparation import run as prepare

from backend.migrato import execution_transaction as tx
from backend.migrato.api import execution_preparation as prep
from backend.migrato.api import execution_run as runner
from backend.migrato.api.main import app
from backend.migrato.preflight import source_snapshot_digest
from examples.parking.ground_truth.verify_records import (
    expected_records,
    verify_records,
)

# Reuse the archived-candidate and database fixtures already tested in C.2.
environment = _environment
isolated = _isolated
client = TestClient(app)
BASE = "/api/planning/execution"


@pytest.fixture
def authorized(isolated, monkeypatch):
    env = isolated
    monkeypatch.setattr(runner, "create_execution_engines", env.engines)
    monkeypatch.setenv("MIGRATO_EXECUTION_ENABLED", "1")
    monkeypatch.setenv("MIGRATO_LIVE_AI_ENABLED", "0")
    monkeypatch.setattr(runner, "_last_commit", None)
    report = prepare(env)
    approval = approve(env, report)
    assert approval.status_code == 200, approval.text
    env.grant = approval.json()
    env.prepared = report
    return env


def execute_payload(env):
    return {
        **approval_payload(env, env.prepared),
        "approval_sha256": env.grant["approval_sha256"],
        "confirm_execution": "EXECUTE INTO migrato_execution",
    }


def synthetic_result(env):
    rows = expected_records(env.rows)
    verify = verify_records(env.rows, rows)
    assert verify["passed"]
    return {
        "status": "committed",
        "source_records": 7,
        "inserted_records": 7,
        "table_counts": {name: len(value) for name, value in rows.items()},
        "record_verification": verify,
        "financial_reconciliation": {"passed": True, "differences_cents": {}},
        "source_snapshot_sha256": source_snapshot_digest(env.rows),
        "destination_sha256": env.grant["destination_sha256"],
        "plan_sha256": env.grant["plan_sha256"],
        "destination_writes": 7,
        "live_api_requests": 0,
    }


def test_disabled_by_default(authorized, monkeypatch):
    env = authorized
    monkeypatch.delenv("MIGRATO_EXECUTION_ENABLED")
    result = client.post(f"{BASE}/execute", json=execute_payload(env))
    assert result.status_code == 403
    assert prep._approval is not None
    assert env.engines.call_count == 2  # preparation + approval only


def test_live_ai_flag_prevents_execution(authorized, monkeypatch):
    env = authorized
    monkeypatch.setenv("MIGRATO_LIVE_AI_ENABLED", "1")
    assert client.post(f"{BASE}/execute", json=execute_payload(env)).status_code == 403
    assert prep._approval is not None


def test_valid_execution_consumes_approval(authorized, monkeypatch):
    env = authorized
    transaction = Mock(return_value=synthetic_result(env))
    monkeypatch.setattr(runner, "run_transaction", transaction)
    response = client.post(f"{BASE}/execute", json=execute_payload(env))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "committed"
    assert result["inserted_records"] == 7
    assert result["postcommit_verification_pending"] is True
    assert result["live_api_requests"] == 0
    assert prep._approval is None
    assert prep._pending is None
    assert transaction.call_count == 1
    assert env.source.dispose.call_count >= 1
    assert env.target.dispose.call_count >= 1
    assert client.post(f"{BASE}/execute", json=execute_payload(env)).status_code == 409
    status = client.get(f"{BASE}/status").json()
    assert status["active_approval"] is False
    assert status["destination_writes"] == 7
    assert status["execution_completed"] is True


@pytest.mark.parametrize(
    "key",
    [
        "artifact_sha256",
        "review_sha256",
        "plan_sha256",
        "preflight_sha256",
        "source_snapshot_sha256",
        "destination_sha256",
        "approval_sha256",
    ],
)
def test_modified_approval_fields_rejected_before_db(authorized, monkeypatch, key):
    env = authorized
    transaction = Mock()
    monkeypatch.setattr(runner, "run_transaction", transaction)
    payload = {**execute_payload(env), key: "f" * 64}
    assert client.post(f"{BASE}/execute", json=payload).status_code == 409
    assert prep._approval is not None
    transaction.assert_not_called()


@pytest.mark.parametrize(
    "key,value",
    [
        ("confirmed", False),
        ("confirmed", 1),
        ("confirm_execution", "YES"),
        ("confirm_destination", "modern_parking"),
        ("migration_execution_authorized", True),
        ("preflight_id", "sneak"),
    ],
)
def test_invalid_request_rejected(authorized, key, value):
    env = authorized
    assert (
        client.post(
            f"{BASE}/execute", json={**execute_payload(env), key: value}
        ).status_code
        == 422
    )
    assert prep._approval is not None


def test_expired_approval_rejected(authorized, monkeypatch):
    env = authorized
    clock = prep.now()
    monkeypatch.setattr(prep, "now", lambda: clock + prep.TTL + timedelta(seconds=1))
    assert client.post(f"{BASE}/execute", json=execute_payload(env)).status_code == 409
    assert env.engines.call_count == 2


def test_missing_approval_rejected(isolated, monkeypatch):
    monkeypatch.setenv("MIGRATO_EXECUTION_ENABLED", "1")
    monkeypatch.setenv("MIGRATO_LIVE_AI_ENABLED", "0")
    assert client.post(f"{BASE}/execute", json={}).status_code == 422
    assert prep._approval is None


def test_double_operation_rejected(authorized):
    env = authorized
    assert prep._lock.acquire(blocking=False)
    try:
        assert (
            client.post(f"{BASE}/execute", json=execute_payload(env)).status_code == 409
        )
        assert prep._approval is not None
    finally:
        prep._lock.release()


def test_changed_source_aborts_before_transaction(authorized, monkeypatch):
    env = authorized
    env.rows["tbl_prk_person"][0]["nm_full"] = "Changed Person"
    transaction = Mock()
    monkeypatch.setattr(runner, "run_transaction", transaction)
    assert client.post(f"{BASE}/execute", json=execute_payload(env)).status_code == 409
    assert prep._approval is None
    transaction.assert_not_called()


def test_target_nonempty_aborts_before_transaction(authorized, monkeypatch):
    env = authorized
    env.counts["transactions"] = 1
    transaction = Mock()
    monkeypatch.setattr(runner, "run_transaction", transaction)
    assert client.post(f"{BASE}/execute", json=execute_payload(env)).status_code == 409
    assert prep._approval is None
    transaction.assert_not_called()


def test_transaction_rejected_consumes_approval(authorized, monkeypatch):
    env = authorized
    monkeypatch.setattr(
        runner, "run_transaction", Mock(side_effect=tx.ExecutionRejected("SENTINEL"))
    )
    response = client.post(f"{BASE}/execute", json=execute_payload(env))
    assert response.status_code == 409
    assert "SENTINEL" not in response.text
    assert prep._approval is None
    assert client.get(f"{BASE}/status").json()["destination_writes"] == 0


def test_database_error_sanitized_and_no_retry(authorized, monkeypatch):
    env = authorized
    monkeypatch.setattr(
        runner, "run_transaction", Mock(side_effect=RuntimeError("PRIVATE_SENTINEL"))
    )
    response = client.post(f"{BASE}/execute", json=execute_payload(env))
    assert response.status_code == 503
    assert "PRIVATE_SENTINEL" not in response.text
    assert prep._approval is None
    assert client.post(f"{BASE}/execute", json=execute_payload(env)).status_code == 409


def test_transaction_guard_source_changed(monkeypatch, authorized):
    env = authorized
    approved = deepcopy(env.grant)
    artifact = SimpleNamespace(
        candidate_plan=env.plan,
        plan_sha256=env.grant["plan_sha256"],
        evidence_sha256=env.artifact["evidence_sha256"],
    )
    monkeypatch.setattr(
        tx.preflight,
        "inspect_current_evidence",
        Mock(return_value=(env.source_schema, env.target_schema)),
    )
    changed = deepcopy(env.rows)
    changed["tbl_prk_person"][0]["nm_full"] = "Other Person"
    monkeypatch.setattr(tx, "read_source_rows", Mock(return_value=(changed, 7)))
    with pytest.raises(tx.ExecutionRejected, match="Source snapshot changed"):
        tx.run_transaction(
            artifact, approved, env.source, env.target, still_approved=lambda: None
        )
    env.target.begin.assert_not_called()


def test_transaction_guard_target_identity_changed(monkeypatch, authorized):
    env = authorized
    approved = deepcopy(env.grant)
    artifact = SimpleNamespace(
        candidate_plan=env.plan,
        plan_sha256=env.grant["plan_sha256"],
        evidence_sha256=env.artifact["evidence_sha256"],
    )
    monkeypatch.setattr(
        tx.preflight,
        "inspect_current_evidence",
        Mock(return_value=(env.source_schema, env.target_schema)),
    )
    monkeypatch.setattr(tx, "read_source_rows", Mock(return_value=(env.rows, 7)))
    monkeypatch.setattr(
        tx, "transform_rows", Mock(return_value=expected_records(env.rows))
    )
    monkeypatch.setattr(tx, "validate_rows", Mock(return_value=[]))
    monkeypatch.setattr(
        tx,
        "financial_checks",
        Mock(return_value={"passed": True, "differences_cents": {"assessed": 0}}),
    )
    monkeypatch.setattr(
        tx,
        "transaction_identity",
        Mock(return_value={**approved["destination_identity"], "database_oid": "NEW"}),
    )
    conn = env.target.begin.return_value.__enter__.return_value
    conn.scalar.return_value = True
    with pytest.raises(tx.ExecutionRejected, match="Destination identity changed"):
        tx.run_transaction(
            artifact, approved, env.source, env.target, still_approved=lambda: None
        )
    conn.exec_driver_sql.assert_any_call(tx.LOCK_TABLE_SQL)
    conn.execute.assert_not_called()
    env.target.begin.return_value.__exit__.assert_called_once()


def test_transaction_guard_nonempty_under_lock(monkeypatch, authorized):
    env = authorized
    approved = deepcopy(env.grant)
    artifact = SimpleNamespace(
        candidate_plan=env.plan,
        plan_sha256=env.grant["plan_sha256"],
        evidence_sha256=env.artifact["evidence_sha256"],
    )
    monkeypatch.setattr(
        tx.preflight,
        "inspect_current_evidence",
        Mock(return_value=(env.source_schema, env.target_schema)),
    )
    monkeypatch.setattr(tx, "read_source_rows", Mock(return_value=(env.rows, 7)))
    monkeypatch.setattr(
        tx, "transform_rows", Mock(return_value=expected_records(env.rows))
    )
    monkeypatch.setattr(tx, "validate_rows", Mock(return_value=[]))
    monkeypatch.setattr(
        tx,
        "financial_checks",
        Mock(return_value={"passed": True, "differences_cents": {"assessed": 0}}),
    )
    monkeypatch.setattr(
        tx, "transaction_identity", Mock(return_value=approved["destination_identity"])
    )
    monkeypatch.setattr(
        tx, "read_fixed_counts", Mock(return_value={**env.counts, "transactions": 1})
    )
    conn = env.target.begin.return_value.__enter__.return_value
    conn.scalar.return_value = True
    with pytest.raises(tx.ExecutionRejected, match="no longer empty"):
        tx.run_transaction(
            artifact, approved, env.source, env.target, still_approved=lambda: None
        )
    assert conn.exec_driver_sql.call_count == 4
    env.target.begin.return_value.__exit__.assert_called_once()


def configure_transaction(monkeypatch, env):
    approved = deepcopy(env.grant)
    artifact = SimpleNamespace(
        candidate_plan=env.plan,
        plan_sha256=env.grant["plan_sha256"],
        evidence_sha256=env.artifact["evidence_sha256"],
    )
    generated = expected_records(env.rows)
    monkeypatch.setattr(
        tx.preflight,
        "inspect_current_evidence",
        Mock(return_value=(env.source_schema, env.target_schema)),
    )
    monkeypatch.setattr(tx, "read_source_rows", Mock(return_value=(env.rows, 7)))
    monkeypatch.setattr(tx, "transform_rows", Mock(return_value=generated))
    monkeypatch.setattr(tx, "validate_rows", Mock(return_value=[]))
    monkeypatch.setattr(
        tx,
        "financial_checks",
        Mock(return_value={"passed": True, "differences_cents": {"assessed": 0}}),
    )
    monkeypatch.setattr(
        tx, "transaction_identity", Mock(return_value=approved["destination_identity"])
    )
    monkeypatch.setattr(
        tx,
        "read_fixed_counts",
        Mock(
            side_effect=[
                dict.fromkeys(generated, 0),
                {name: len(rows) for name, rows in generated.items()},
            ]
        ),
    )
    monkeypatch.setattr(tx, "table_rows", Mock(return_value=generated))
    monkeypatch.setattr(tx, "Table", Mock())
    monkeypatch.setattr(tx, "MetaData", Mock())
    conn = env.target.begin.return_value.__enter__.return_value
    conn.scalar.return_value = True
    return artifact, approved, generated, conn


def test_complete_transaction_inserts_and_reconciles(authorized, monkeypatch):
    env = authorized
    artifact, approved, generated, conn = configure_transaction(monkeypatch, env)
    consent = Mock()
    report = tx.run_transaction(
        artifact, approved, env.source, env.target, still_approved=consent
    )
    assert report["status"] == "committed"
    assert report["source_records"] == report["inserted_records"] == 7
    assert report["record_verification"]["matched_records"] == 7
    assert report["record_verification"]["matched_fields"] == 43
    assert report["live_api_requests"] == 0
    consent.assert_called()
    assert conn.execute.call_count == 5
    for entry in env.plan.tables:
        assert entry.target_table in generated
    assert tx.read_source_rows.call_count == 2
    assert tx.read_fixed_counts.call_count == 2
    assert conn.exec_driver_sql.call_args_list[-1].args[0] == tx.LOCK_TABLE_SQL
    env.target.begin.return_value.__exit__.assert_called_once()


def test_wrong_insert_data_blocks_commit(authorized, monkeypatch):
    env = authorized
    artifact, approved, generated, conn = configure_transaction(monkeypatch, env)
    changed = deepcopy(generated)
    changed["account_holders"][0]["email"] = "incorrect@example.test"
    tx.table_rows.return_value = changed
    with pytest.raises(tx.ExecutionRejected, match="reconciliation failed"):
        tx.run_transaction(
            artifact, approved, env.source, env.target, still_approved=lambda: None
        )
    assert conn.execute.call_count == 5
    env.target.begin.return_value.__exit__.assert_called_once()


def test_source_changes_before_commit_aborts_transaction(authorized, monkeypatch):
    env = authorized
    artifact, approved, _generated, _conn = configure_transaction(monkeypatch, env)
    changed = deepcopy(env.rows)
    changed["tbl_prk_person"][0]["nm_full"] = "Different Person"
    tx.read_source_rows.side_effect = [(env.rows, 7), (changed, 7)]
    with pytest.raises(tx.ExecutionRejected, match="before commit"):
        tx.run_transaction(
            artifact, approved, env.source, env.target, still_approved=lambda: None
        )
    env.target.begin.return_value.__exit__.assert_called_once()


def test_expired_during_transaction_rolls_back(authorized, monkeypatch):
    env = authorized
    artifact, approved, _generated, _conn = configure_transaction(monkeypatch, env)
    check = Mock(side_effect=[None, tx.ExecutionRejected("Expired")])
    with pytest.raises(tx.ExecutionRejected, match="Expired"):
        tx.run_transaction(
            artifact, approved, env.source, env.target, still_approved=check
        )
    assert check.call_count == 2
    env.target.begin.return_value.__exit__.assert_called_once()
