"""Mapping review stays independent of provider calls and destination writes."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from backend.migrato.api import review
from backend.migrato.api.main import app
from backend.migrato.plan import MigrationPlan, plan_digest

client = TestClient(app)
BASE = "/api/planning/review"
LOCAL = f"{BASE}/local_live_revised"
FIXTURES = Path("tests/fixtures/parking")


def read_fixture(name):
    return json.loads((FIXTURES / name).read_text())


def save_json(path, data):
    raw = json.dumps(data).encode("utf-8")
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture
def review_environment(monkeypatch, tmp_path):
    source_schema = read_fixture("legacypark.json")
    target_schema = read_fixture("parkflow.json")
    source_schema["dialect"] = "mysql"
    target_schema["dialect"] = "postgresql"
    for table in source_schema["tables"]:
        table["row_count"] = 0
        for column in table["columns"]:
            column["null_count"] = 0
            column["distinct_count"] = 0

    profile = {
        "scenario": "synthetic_parking",
        "grouped_by": "tbl_prk_vio.stat_cd",
        "groups": [],
    }
    evidence_sha = review.current_evidence_digest(source_schema, target_schema, profile)
    original = read_fixture("known_correct_proposal.json")
    flagged = next(
        s
        for s in original["suggestions"]
        if (s["target_table"], s["target_column"])
        == ("registered_vehicles", "license_plate")
    )
    flagged["operation"] = "copy"
    flagged["needs_review"] = True
    original["questions"] = ["How should the plate be normalized?"]
    initial = {
        **original,
        "mode": "live_ai",
        "scenario": review.SCENARIO,
        "model": review.MODEL,
        "status": "review_required",
        "proposal_format": "structured_v1",
        "evidence_mode": "financial",
        "approved": False,
        "candidate_plan": None,
        "migration_execution_authorized": False,
        "live_api_requests": 1,
        "destination_writes": 0,
        "proposal_id": "PRIVATE_SESSION_SENTINEL",
        "evidence_sha256": evidence_sha,
    }
    revised = {
        **initial,
        "mode": "live_ai_revision",
        "evidence_mode": "human_assisted_revision",
        "clarification_sha256": "a" * 64,
        "revision_input_sha256": "b" * 64,
    }
    initial_path = tmp_path / "ui_live_initial_v1.json"
    revised_path = tmp_path / "ui_live_revised_v1.json"
    manifest_path = tmp_path / "ui_live_semantic_evaluation_v1.json"
    manifest = {
        "experiment": "ui_live_human_assisted_revision_v1",
        "scenario": review.SCENARIO,
        "model": review.MODEL,
        "same_proposal_id": True,
        "migration_execution_authorized": False,
        "evidence_sha256": evidence_sha,
        "clarification_sha256": revised["clarification_sha256"],
        "revision_input_sha256": revised["revision_input_sha256"],
        "reports": {
            "initial": {"saved_file_sha256": save_json(initial_path, initial)},
            "revised": {"saved_file_sha256": save_json(revised_path, revised)},
        },
    }
    save_json(manifest_path, manifest)
    source = Mock()
    target = Mock()
    engines = Mock(return_value=(source, target))
    discovery = Mock(side_effect=[source_schema, target_schema])
    profiler = Mock(return_value=profile)
    monkeypatch.setenv("MIGRATO_LIVE_AI_ENABLED", "0")
    monkeypatch.setattr(review, "ARTIFACT_DIR", tmp_path)
    monkeypatch.setattr(review, "create_migration_engines", engines)
    monkeypatch.setattr(review, "discover_database", discovery)
    monkeypatch.setattr(review, "profile_financial_relationships", profiler)

    return {
        "source": source,
        "target": target,
        "engines": engines,
        "discovery": discovery,
        "profiler": profiler,
        "profile": profile,
        "path": revised_path,
        "manifest": manifest_path,
    }


def request_data():
    response = client.get(LOCAL)
    assert response.status_code == 200, response.text
    data = response.json()
    field = next(s for s in data["proposal"]["suggestions"] if s["needs_review"])
    replacement = deepcopy(field)
    replacement["operation"] = "normalize_plate"
    replacement["needs_review"] = False
    return {
        "scenario": review.SCENARIO,
        "proposal_sha256": data["proposal_sha256"],
        "confirmed": True,
        "corrections": [
            {
                "replacement": replacement,
                "reason": "Trim and uppercase per confirmed business requirement.",
            }
        ],
        "question_answers": [
            {"index": 0, "answer": "Use the deterministic normalize_plate operation."}
        ],
    }


def test_recorded_review_available():
    response = client.get(f"{BASE}/recorded_revised")
    assert response.status_code == 200
    assert len(response.json()["proposal"]["suggestions"]) == 30
    assert response.json()["approved"] is False


def test_local_read_is_review_only(review_environment):
    response = client.get(LOCAL)
    assert response.status_code == 200
    data = response.json()
    assert data["approved"] is False
    assert data["migration_execution_authorized"] is False
    assert data["destination_writes"] == data["live_api_requests"] == 0
    assert "normalize_plate" in data["supported_operations"]
    assert "PRIVATE_SESSION_SENTINEL" not in response.text
    review_environment["engines"].assert_not_called()


def test_compile_human_corrected_candidate(review_environment):
    original = review_environment["path"].read_bytes()
    response = client.post(f"{LOCAL}/validate", json=request_data())
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "compiled_unapproved"
    assert data["schema_validation_passed"] is True
    assert data["dry_run_performed"] is False
    assert data["approved"] is False
    assert data["migration_execution_authorized"] is False
    assert data["destination_writes"] == data["live_api_requests"] == 0
    assert data["changes"][0]["original_operation"] == "copy"
    assert data["changes"][0]["replacement_operation"] == "normalize_plate"
    assert (
        data["question_answers"][0]["question"] == "How should the plate be normalized?"
    )
    assert data["reviewed_draft"]["questions"] == []
    plan = MigrationPlan.model_validate(data["candidate_plan"])
    assert sum(len(t.fields) for t in plan.tables) == 30
    assert plan_digest(plan) == data["plan_sha256"]
    assert review_environment["path"].read_bytes() == original
    review_environment["source"].dispose.assert_called_once()
    review_environment["target"].dispose.assert_called_once()
    review_environment["source"].connect.assert_not_called()
    review_environment["target"].connect.assert_not_called()


@pytest.mark.parametrize("confirmed", [False, 1, "true"])
def test_confirmation_is_strict(review_environment, confirmed):
    payload = request_data()
    payload["confirmed"] = confirmed
    assert client.post(f"{LOCAL}/validate", json=payload).status_code == 422
    review_environment["engines"].assert_not_called()


@pytest.mark.parametrize("field", ["corrections", "question_answers"])
def test_requires_all_resolutions(review_environment, field):
    payload = request_data()
    payload[field] = []
    assert client.post(f"{LOCAL}/validate", json=payload).status_code == 422
    review_environment["engines"].assert_not_called()


def test_rejects_duplicate_resolutions(review_environment):
    payload = request_data()
    payload["corrections"].append(payload["corrections"][0])
    assert client.post(f"{LOCAL}/validate", json=payload).status_code == 422
    review_environment["engines"].assert_not_called()


def test_rejects_stale_proposal_digest(review_environment):
    payload = request_data()
    payload["proposal_sha256"] = "f" * 64
    assert client.post(f"{LOCAL}/validate", json=payload).status_code == 409
    review_environment["engines"].assert_not_called()


def test_rejects_execution_authorization(review_environment):
    payload = request_data()
    payload["migration_execution_authorized"] = True
    assert client.post(f"{LOCAL}/validate", json=payload).status_code == 422
    review_environment["engines"].assert_not_called()


def test_rejects_tampered_artifact(review_environment):
    path = review_environment["path"]
    path.write_bytes(path.read_bytes() + b" ")
    response = client.get(LOCAL)
    assert response.status_code == 503
    review_environment["engines"].assert_not_called()


def test_rejects_missing_archive(review_environment):
    review_environment["manifest"].unlink()
    assert client.get(LOCAL).status_code == 503
    review_environment["engines"].assert_not_called()


def test_rejects_changed_evidence(review_environment, monkeypatch):
    payload = request_data()
    monkeypatch.setattr(review, "current_evidence_digest", Mock(return_value="f" * 64))
    assert client.post(f"{LOCAL}/validate", json=payload).status_code == 409
    review_environment["source"].dispose.assert_called_once()
    review_environment["target"].dispose.assert_called_once()


def test_rejects_invalid_source_column(review_environment):
    payload = request_data()
    payload["corrections"][0]["replacement"]["inputs"][0]["column"] = "nonexistent"
    assert client.post(f"{LOCAL}/validate", json=payload).status_code == 422
    review_environment["source"].dispose.assert_called_once()
    review_environment["target"].dispose.assert_called_once()


def test_rejects_unauthorized_archive_even_with_updated_file_digest(review_environment):
    path = review_environment["path"]
    data = json.loads(path.read_text())
    data["approved"] = True
    new_sha = save_json(path, data)
    manifest_path = review_environment["manifest"]
    manifest = json.loads(manifest_path.read_text())
    manifest["reports"]["revised"]["saved_file_sha256"] = new_sha
    save_json(manifest_path, manifest)
    assert client.get(LOCAL).status_code == 503
    review_environment["engines"].assert_not_called()
