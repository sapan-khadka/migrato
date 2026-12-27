import hashlib
import json
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from fastapi.testclient import TestClient

from backend.migrato.ai.compiler import compile_plan
from backend.migrato.api import preflight, review
from backend.migrato.api.main import app
from backend.migrato.plan import plan_digest
from backend.migrato.preflight import evaluate_rows, source_snapshot_digest

client = TestClient(app)
BASE = "/api/planning/preflight"
FIXTURES = Path("tests/fixtures/parking")


def fixture(name):
    return json.loads((FIXTURES / name).read_text())


def source_rows():
    timestamp = datetime(2024, 1, 1)
    return {
        "tbl_prk_person": [
            {
                "prs_no": 1,
                "nm_full": "Test Person",
                "eml_addr": "private-sentinel@example.test",
                "created_on": timestamp,
            }
        ],
        "tbl_prk_veh": [
            {"veh_no": 1, "prs_ref": 1, "plate_txt": "ABC1", "plate_state": "MO"},
            {"veh_no": 2, "prs_ref": 1, "plate_txt": "ABC2", "plate_state": "MO"},
        ],
        "tbl_prk_vio": [
            {
                "vio_no": 1,
                "veh_ref": 1,
                "issued_on": timestamp,
                "ass_amt": Decimal(25),
                "adj_amt": Decimal(0),
                "stat_cd": 1,
            },
            {
                "vio_no": 2,
                "veh_ref": 2,
                "issued_on": timestamp,
                "ass_amt": Decimal(50),
                "adj_amt": Decimal(5),
                "stat_cd": 0,
            },
        ],
        "tbl_prk_pmt": [
            {
                "pmt_no": 1,
                "vio_ref": 1,
                "pmt_amt": Decimal(25),
                "paid_on": timestamp,
            }
        ],
        "tbl_prk_permit": [
            {
                "permit_no": 1,
                "veh_ref": 2,
                "permit_kind": "student",
                "starts_on": date(2024, 1, 1),
                "exp_dt": date(2024, 12, 31),
            }
        ],
    }


def schema_for(rows):
    schema = fixture("legacypark.json")
    schema["dialect"] = "mysql"
    for table in schema["tables"]:
        values = rows[table["name"]]
        table["row_count"] = len(values)
        for column in table["columns"]:
            distinct = {row[column["name"]] for row in values}
            column["null_count"] = sum(row[column["name"]] is None for row in values)
            column["distinct_count"] = len(distinct - {None})
    return schema


def profile_for_fixture():
    return {
        "scenario": "synthetic_parking",
        "grouped_by": "tbl_prk_vio.stat_cd",
        "groups": [
            {
                "status_code": 0,
                "citation_count": 1,
                "assessed_total": "50.00",
                "adjustment_total": "5.00",
                "payment_total": "0.00",
                "citations_without_payments": 1,
                "citations_with_multiple_payments": 0,
                "fully_adjusted_citations": 0,
            },
            {
                "status_code": 1,
                "citation_count": 1,
                "assessed_total": "25.00",
                "adjustment_total": "0.00",
                "payment_total": "25.00",
                "citations_without_payments": 0,
                "citations_with_multiple_payments": 0,
                "fully_adjusted_citations": 0,
            },
        ],
    }


def write_artifact(path, value):
    path.write_text(json.dumps(value))


def resign(value):
    value["review_sha256"] = review.canonical_digest(
        {
            key: item
            for key, item in value.items()
            if key not in preflight.ENVELOPE_FIELDS
        }
    )


@pytest.fixture
def environment(monkeypatch, tmp_path):
    rows = source_rows()
    source_schema = schema_for(rows)
    target_schema = fixture("parkflow.json")
    target_schema["dialect"] = "postgresql"
    profile = profile_for_fixture()
    evidence = review.current_evidence_digest(source_schema, target_schema, profile)
    proposal = fixture("known_correct_proposal.json")
    flagged = next(
        s for s in proposal["suggestions"] if s["target_column"] == "license_plate"
    )
    flagged["operation"] = "copy"
    flagged["needs_review"] = True
    proposal["questions"] = ["Normalize license plates?"]
    snapshot = {
        "source": preflight.SOURCE,
        "scenario": review.SCENARIO,
        "model": review.MODEL,
        "evidence_sha256": evidence,
        "clarification_sha256": "a" * 64,
        "original_artifact_sha256": "b" * 64,
        "proposal": proposal,
    }
    snapshot["proposal_sha256"] = review.canonical_digest(snapshot)
    replacement = {**flagged, "operation": "normalize_plate", "needs_review": False}
    request = review.ReviewRequest.model_validate(
        {
            "scenario": review.SCENARIO,
            "proposal_sha256": snapshot["proposal_sha256"],
            "confirmed": True,
            "corrections": [
                {"replacement": replacement, "reason": "Trim and uppercase."}
            ],
            "question_answers": [{"index": 0, "answer": "Use normalize_plate."}],
        }
    )
    draft, changes, answers = review.apply_review(snapshot, request)
    plan = compile_plan(draft, source_schema, target_schema)
    record = {
        "source": preflight.SOURCE,
        "scenario": review.SCENARIO,
        "proposal_sha256": snapshot["proposal_sha256"],
        "evidence_sha256": evidence,
        "clarification_sha256": snapshot["clarification_sha256"],
        "confirmed_by": "local_demo_user",
        "confirmation_scope": "mapping_review_only",
        "changes": changes,
        "question_answers": answers,
        "reviewed_draft": draft.model_dump(mode="json"),
        "candidate_plan": plan.model_dump(mode="json"),
        "plan_sha256": plan_digest(plan),
        "status": "compiled_unapproved",
        "approved": False,
        "migration_execution_authorized": False,
    }
    artifact = {
        **record,
        "review_sha256": review.canonical_digest(record),
        "mode": "human_review_compilation",
        "synthetic": True,
        "schema_validation_passed": True,
        "dry_run_performed": False,
        "live_api_requests": 0,
        "destination_writes": 0,
    }
    path = tmp_path / preflight.ARTIFACT
    write_artifact(path, artifact)
    monkeypatch.setattr(review, "ARTIFACT_DIR", tmp_path)
    monkeypatch.setattr(review, "load_snapshot", Mock(return_value=snapshot))
    source = MagicMock()
    source.dialect.name = "mysql"
    source.url = SimpleNamespace(host="127.0.0.1", database="legacy_parking", port=3307)
    target = MagicMock()
    target.dialect.name = "postgresql"
    target.url = SimpleNamespace(
        host="127.0.0.1", database="modern_parking", port=15433
    )
    engines = Mock(return_value=(source, target))
    discovery = Mock(
        side_effect=lambda engine, **_: (
            source_schema if engine is source else target_schema
        )
    )
    profiler = Mock(return_value=profile)
    reader = Mock(return_value=(rows, sum(map(len, rows.values()))))
    destination = Mock(return_value={name: 1 for name in preflight.TARGET_COLUMNS})
    monkeypatch.setattr(preflight, "create_migration_engines", engines)
    monkeypatch.setattr(preflight, "discover_database", discovery)
    monkeypatch.setattr(preflight, "profile_financial_relationships", profiler)
    monkeypatch.setattr(preflight, "read_source_rows", reader)
    monkeypatch.setattr(preflight, "read_destination_counts", destination)
    return SimpleNamespace(
        rows=rows,
        source_schema=source_schema,
        target_schema=target_schema,
        profile=profile,
        plan=plan,
        artifact=artifact,
        path=path,
        engines=engines,
        source=source,
        target=target,
        reader=reader,
        destination=destination,
        discovery=discovery,
        profiler=profiler,
    )


def payload(env):
    return {
        "scenario": review.SCENARIO,
        "artifact_sha256": hashlib.sha256(env.path.read_bytes()).hexdigest(),
        "review_sha256": env.artifact["review_sha256"],
        "plan_sha256": env.artifact["plan_sha256"],
        "confirmed": True,
    }


def test_candidate_metadata_is_read_only(environment):
    env = environment
    response = client.get(f"{BASE}/candidate")
    assert response.status_code == 200
    result = response.json()
    assert result["candidate_tables"] == 5
    assert result["candidate_fields"] == 30
    assert result["approved"] is False
    assert result["migration_execution_authorized"] is False
    assert result["artifact_sha256"] == payload(env)["artifact_sha256"]
    env.engines.assert_not_called()


def test_complete_dry_run_preserves_nonempty_target(environment):
    env = environment
    original = env.path.read_bytes()
    response = client.post(f"{BASE}/run", json=payload(env))
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "dry_run_passed"
    assert data["dry_run_passed"] is True
    assert data["dry_run_performed"] is True
    assert data["source_records"] == data["transformed_records"] == 7
    assert data["record_verification"]["matched_records"] == 7
    assert (
        data["record_verification"]["matched_fields"]
        == data["record_verification"]["expected_fields"]
    )
    assert data["financial_reconciliation"]["passed"] is True
    assert data["license_plate_collision_count"] == 0
    assert data["destination_empty"] is False
    assert data["destination_records"] == 5
    assert "Configured destination is not empty." in data["execution_blockers"]
    assert data["migration_execution_authorized"] is False
    assert data["approved"] is False
    assert data["live_api_requests"] == data["destination_writes"] == 0
    assert data["source_snapshot_sha256"] == source_snapshot_digest(env.rows)
    digest = data.pop("preflight_sha256")
    assert digest == review.canonical_digest(data)
    assert "private-sentinel" not in response.text
    assert env.path.read_bytes() == original
    env.reader.assert_called_once()
    env.source.begin.assert_not_called()
    env.target.begin.assert_not_called()
    env.source.dispose.assert_called_once()
    env.target.dispose.assert_called_once()


def test_empty_target_still_requires_separate_approval(environment):
    env = environment
    env.destination.return_value = {name: 0 for name in preflight.TARGET_COLUMNS}
    data = client.post(f"{BASE}/run", json=payload(env)).json()
    assert data["destination_empty"] is True
    assert data["dry_run_passed"] is True
    assert data["execution_blockers"] == ["Separate execution approval is required."]


@pytest.mark.parametrize("value", [False, 1, "true"])
def test_confirmation_is_strict(environment, value):
    env = environment
    assert (
        client.post(
            f"{BASE}/run", json={**payload(env), "confirmed": value}
        ).status_code
        == 422
    )
    env.engines.assert_not_called()


def test_request_cannot_authorize_execution(environment):
    env = environment
    assert (
        client.post(
            f"{BASE}/run", json={**payload(env), "migration_execution_authorized": True}
        ).status_code
        == 422
    )
    env.engines.assert_not_called()


def test_stale_candidate_rejected(environment):
    env = environment
    assert (
        client.post(
            f"{BASE}/run", json={**payload(env), "artifact_sha256": "f" * 64}
        ).status_code
        == 409
    )
    env.engines.assert_not_called()


def test_missing_archive(environment):
    env = environment
    env.path.unlink()
    assert client.get(f"{BASE}/candidate").status_code == 503
    env.engines.assert_not_called()


def test_tampered_review_rejected(environment):
    env = environment
    env.artifact["changes"][0]["reason"] = "PRIVATE_FAKE"
    write_artifact(env.path, env.artifact)
    response = client.get(f"{BASE}/candidate")
    assert response.status_code == 503
    assert "PRIVATE_FAKE" not in response.text
    env.engines.assert_not_called()


def test_resigned_unauthorized_artifact_rejected(environment):
    env = environment
    env.artifact["approved"] = True
    resign(env.artifact)
    write_artifact(env.path, env.artifact)
    assert client.get(f"{BASE}/candidate").status_code == 503
    env.engines.assert_not_called()


def test_resigned_edited_unreviewed_field_rejected(environment):
    env = environment
    item = next(
        s
        for s in env.artifact["reviewed_draft"]["suggestions"]
        if s["target_column"] == "email"
    )
    item["inputs"][0]["column"] = "nm_full"
    resign(env.artifact)
    write_artifact(env.path, env.artifact)
    assert client.get(f"{BASE}/candidate").status_code == 503
    env.engines.assert_not_called()


def test_resigned_changed_plan_rejected_by_recompilation(environment):
    env = environment
    table = next(
        t
        for t in env.artifact["candidate_plan"]["tables"]
        if t["target_table"] == "account_holders"
    )
    field = next(f for f in table["fields"] if f["target_column"] == "email")
    field["inputs"][0]["column"] = "nm_full"
    env.artifact["plan_sha256"] = review.canonical_digest(
        env.artifact["candidate_plan"]
    )
    resign(env.artifact)
    write_artifact(env.path, env.artifact)
    response = client.post(f"{BASE}/run", json=payload(env))
    assert response.status_code == 409
    env.reader.assert_not_called()


def test_changed_evidence_stops_before_row_read(environment):
    env = environment
    env.profile["groups"][0]["payment_total"] = "1.00"
    assert client.post(f"{BASE}/run", json=payload(env)).status_code == 409
    env.reader.assert_not_called()


def test_source_count_change_stops_preflight(environment):
    env = environment
    env.rows["tbl_prk_veh"].pop()
    env.reader.return_value = (env.rows, sum(map(len, env.rows.values())))
    assert client.post(f"{BASE}/run", json=payload(env)).status_code == 409


def test_nonlocal_database_rejected(environment):
    env = environment
    env.target.url.host = "unexpected"
    assert client.post(f"{BASE}/run", json=payload(env)).status_code == 503
    env.discovery.assert_not_called()


def test_transformation_failure_is_sanitized(environment):
    env = environment
    env.rows["tbl_prk_person"][0]["nm_full"] = "PRIVATE_SENTINEL_NAME"
    response = client.post(f"{BASE}/run", json=payload(env))
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "dry_run_failed"
    assert result["transformation_passed"] is False
    assert result["transformed_records"] is None
    assert result["destination_writes"] == 0
    assert "PRIVATE_SENTINEL_NAME" not in response.text


def test_license_plate_collision_detected(environment):
    env = environment
    env.rows["tbl_prk_veh"][1]["plate_txt"] = " abc1 "
    result = evaluate_rows(env.plan, env.rows, env.target_schema)
    assert result["license_plate_collision_count"] == 1
    assert result["dry_run_passed"] is False
    assert result["constraint_validation_passed"] is False


def test_independent_oracle_catches_wrong_copy(environment):
    env = environment
    plan = env.plan.model_copy(deep=True)
    table = next(t for t in plan.tables if t.target_table == "account_holders")
    field = next(f for f in table.fields if f.target_column == "email")
    field.inputs[0].column = "nm_full"
    result = evaluate_rows(plan, env.rows, env.target_schema)
    assert result["constraint_validation_passed"] is True
    assert result["record_verification"]["passed"] is False
    assert result["dry_run_passed"] is False


def test_financial_differences_detected(environment):
    env = environment
    plan = env.plan.model_copy(deep=True)
    table = next(t for t in plan.tables if t.target_table == "citations")
    field = next(f for f in table.fields if f.target_column == "original_fine_cents")
    field.inputs[0].column = "adj_amt"
    result = evaluate_rows(plan, env.rows, env.target_schema)
    assert result["financial_reconciliation"]["passed"] is False
    assert result["financial_reconciliation"]["differences_cents"]["assessed"] != 0
    assert result["dry_run_passed"] is False


def test_source_snapshot_digest_stable_by_order(environment):
    env = environment
    reordered = {
        key: list(reversed(value)) for key, value in reversed(list(env.rows.items()))
    }
    assert source_snapshot_digest(env.rows) == source_snapshot_digest(reordered)
    changed = deepcopy(env.rows)
    changed["tbl_prk_person"][0]["nm_full"] = "Different Person"
    assert source_snapshot_digest(env.rows) != source_snapshot_digest(changed)


def test_provider_and_db_errors_do_not_leak(environment):
    env = environment
    env.reader.side_effect = RuntimeError("PRIVATE_CONNECTION_SENTINEL")
    response = client.post(f"{BASE}/run", json=payload(env))
    assert response.status_code == 503
    assert "PRIVATE_CONNECTION_SENTINEL" not in response.text
    env.source.dispose.assert_called_once()
    env.target.dispose.assert_called_once()


def test_evidence_changed_after_snapshot(environment):
    env = environment
    changed = deepcopy(env.profile)
    # Change an actual evidence field after the source rows have been read.
    changed["groups"][0]["assessed_total"] = "51.00"
    env.profiler.side_effect = [env.profile, changed]
    assert client.post(f"{BASE}/run", json=payload(env)).status_code == 409
    env.reader.assert_called_once()
    env.destination.assert_not_called()


def test_parallel_preflight_rejected(environment):
    env = environment
    assert preflight._lock.acquire(blocking=False)
    try:
        assert client.post(f"{BASE}/run", json=payload(env)).status_code == 409
        env.engines.assert_not_called()
    finally:
        preflight._lock.release()


def test_source_reader_only_selects_and_rolls_back(environment, monkeypatch):
    from backend.migrato import dry_run

    env = environment
    conn = env.source.connect.return_value.__enter__.return_value
    table = Mock()
    statement = Mock()
    statement.limit.return_value = statement
    query = Mock(return_value=statement)
    monkeypatch.setattr(dry_run, "MetaData", Mock())
    monkeypatch.setattr(dry_run, "Table", Mock(return_value=table))
    monkeypatch.setattr(dry_run, "select", query)
    conn.execute.return_value.mappings.return_value = [{"id": 1}]
    rows, total = dry_run.read_source_rows(
        env.source, {"tables": [{"name": "fixture"}]}
    )
    assert total == 1
    assert rows == {"fixture": [{"id": 1}]}
    query.assert_called_once_with(table)
    statement.limit.assert_called_once_with(dry_run.MAX_SOURCE_ROWS + 1)
    conn.execute.assert_called_once_with(statement)
    assert [call.args[0] for call in conn.exec_driver_sql.call_args_list] == [
        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ",
        "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY",
    ]
    conn.rollback.assert_called_once()
    conn.commit.assert_not_called()


def test_destination_reader_only_counts_and_rolls_back(environment, monkeypatch):
    from backend.migrato import preflight as checks

    env = environment
    conn = env.target.connect.return_value.__enter__.return_value
    table = Mock()
    statement = Mock()
    statement.select_from.return_value = statement
    query = Mock(return_value=statement)
    function = Mock()
    monkeypatch.setattr(checks, "MetaData", Mock())
    monkeypatch.setattr(checks, "Table", Mock(return_value=table))
    monkeypatch.setattr(checks, "func", function)
    monkeypatch.setattr(checks, "select", query)
    conn.scalar.return_value = 12
    counts = checks.read_destination_counts(
        env.target, {"tables": [{"name": "fixture"}]}
    )
    assert counts == {"fixture": 12}
    query.assert_called_once_with(function.count.return_value)
    statement.select_from.assert_called_once_with(table)
    conn.scalar.assert_called_once_with(statement)
    conn.exec_driver_sql.assert_called_once_with(
        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
    )
    conn.rollback.assert_called_once()
    conn.commit.assert_not_called()
    env.target.begin.assert_not_called()


def test_broken_foreign_key_is_reported(environment):
    env = environment
    env.rows["tbl_prk_veh"][0]["prs_ref"] = 999
    result = evaluate_rows(env.plan, env.rows, env.target_schema)
    assert result["dry_run_passed"] is False
    assert any(
        "unresolved foreign keys" in error for error in result["constraint_errors"]
    )


def test_required_null_is_reported(environment):
    env = environment
    env.rows["tbl_prk_person"][0]["eml_addr"] = None
    result = evaluate_rows(env.plan, env.rows, env.target_schema)
    assert result["dry_run_passed"] is False
    assert any("null values" in error for error in result["constraint_errors"])
