"""Regression tests for recorded AI planning evidence."""

import json

import pytest
from fastapi.testclient import TestClient

from backend.migrato.api import recorded_ai
from backend.migrato.api.main import app

client = TestClient(app)

BASE = "/api/planning/ai/recorded"


def test_recorded_experiment_list():
    response = client.get(BASE)

    assert response.status_code == 200
    assert response.json()["stages"] == ["initial", "revised"]
    assert response.json()["mode"] == "recorded_experiment"


@pytest.mark.parametrize(
    ("stage", "matches", "review_flags"),
    [
        ("initial", 18, 20),
        ("revised", 30, 0),
    ],
)
def test_recorded_proposal(stage, matches, review_flags):
    response = client.get(f"{BASE}/{stage}")

    assert response.status_code == 200

    data = response.json()

    assert data["stage"] == stage
    assert data["synthetic"] is True
    assert data["mode"] == "recorded_experiment"
    assert data["approved"] is False
    assert data["migration_execution_authorized"] is False
    assert data["live_api_requests"] == 0
    assert data["destination_writes"] == 0

    suggestions = data["proposal"]["suggestions"]

    assert len(suggestions) == 30
    assert sum(item["needs_review"] for item in suggestions) == review_flags

    assert data["evaluation"]["fully_correct_fields"] == matches


def test_unknown_stage():
    response = client.get(f"{BASE}/unknown")
    assert response.status_code == 422


def test_reject_post():
    response = client.post(f"{BASE}/initial")
    assert response.status_code == 405


def test_missing_evidence(monkeypatch, tmp_path):
    monkeypatch.setattr(recorded_ai, "EVIDENCE_DIR", tmp_path)

    response = client.get(f"{BASE}/initial")

    assert response.status_code == 503
    assert response.json()["detail"] == ("Recorded AI evidence unavailable.")


def test_invalid_evidence(monkeypatch, tmp_path):
    path = tmp_path / "initial.json"
    path.write_text("SECRET_INVALID_CONTENT")

    monkeypatch.setattr(recorded_ai, "EVIDENCE_DIR", tmp_path)

    response = client.get(f"{BASE}/initial")

    assert response.status_code == 503
    assert "SECRET_INVALID_CONTENT" not in response.text


@pytest.mark.parametrize(
    "field",
    ["approved", "migration_execution_authorized"],
)
def test_reject_authorized_evidence(monkeypatch, tmp_path, field):
    original = recorded_ai.EVIDENCE_DIR / "initial.json"
    data = json.loads(original.read_text())

    data[field] = True

    (tmp_path / "initial.json").write_text(json.dumps(data))

    monkeypatch.setattr(recorded_ai, "EVIDENCE_DIR", tmp_path)

    response = client.get(f"{BASE}/initial")

    assert response.status_code == 503


def test_reject_stage_mismatch(monkeypatch, tmp_path):
    original = recorded_ai.EVIDENCE_DIR / "revised.json"

    (tmp_path / "initial.json").write_text(original.read_text())

    monkeypatch.setattr(recorded_ai, "EVIDENCE_DIR", tmp_path)

    response = client.get(f"{BASE}/initial")

    assert response.status_code == 503
