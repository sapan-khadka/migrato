"""Offline API tests for digest-bound live revision, no external service."""

import pytest
from fastapi.testclient import TestClient
from test_api_live_ai import generation_environment as _generation_environment
from test_api_live_ai import isolate as _isolate

from backend.migrato.api import live_ai
from backend.migrato.api.main import app

generation_environment = _generation_environment
isolate = _isolate


CLIENT = TestClient(app)
BASE = "/api/planning/ai/live"
INITIAL = {"scenario": "parking_clean_v1", "confirmed": True}


def prepared_document():
    template = CLIENT.get("/api/planning/clarifications/template")
    assert template.status_code == 200
    rules = [
        {"id": rule["id"], "requirement": rule["sample_requirement"]}
        for rule in template.json()["rules"]
    ]
    response = CLIENT.post(
        "/api/planning/clarifications/prepare",
        json={"scenario": "parking_clean_v1", "confirmed": True, "rules": rules},
    )
    assert response.status_code == 200, response.text
    return response.json()["clarifications"]


def start_revision(env):
    response = CLIENT.post(f"{BASE}/generate", json=INITIAL)
    assert response.status_code == 200, response.text
    env.discovery.side_effect = [env.source_schema, env.target_schema]
    return {
        "scenario": "parking_clean_v1",
        "confirmed": True,
        "proposal_id": response.json()["proposal_id"],
        "clarifications": prepared_document(),
    }


def test_successful_revision_binds_server_original(generation_environment):
    env = generation_environment
    request = start_revision(env)
    response = CLIENT.post(f"{BASE}/revise", json=request)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "live_ai_revision"
    assert body["proposal_id"] == request["proposal_id"]
    assert body["status"] == "review_required"
    assert body["approved"] is False
    assert body["candidate_plan"] is None
    assert body["migration_execution_authorized"] is False
    assert body["destination_writes"] == 0
    assert body["clarification_sha256"] == request["clarifications"]["approval_sha256"]
    assert body["evidence_sha256"]
    assert len(body["suggestions"]) == 30
    assert env.provider.responses.parse.call_count == 2
    assert live_ai._requests_used == 2
    assert live_ai._sessions.available() == 0
    assert env.source.dispose.call_count == 2
    assert env.target.dispose.call_count == 2


def test_no_replay_of_consumed_proposal(generation_environment):
    env = generation_environment
    request = start_revision(env)
    assert CLIENT.post(f"{BASE}/revise", json=request).status_code == 200
    again = CLIENT.post(f"{BASE}/revise", json=request)
    assert again.status_code in (409, 429)
    assert env.provider.responses.parse.call_count == 2


def test_invalid_digest_rejected_before_provider(generation_environment):
    env = generation_environment
    request = start_revision(env)
    request["clarifications"]["rules"][0]["requirement"] += " tampered"
    response = CLIENT.post(f"{BASE}/revise", json=request)
    assert response.status_code == 422
    assert live_ai._requests_used == 1
    assert env.provider.responses.parse.call_count == 1
    assert live_ai._sessions.available() == 1


def test_additional_rule_metadata_rejected(generation_environment):
    env = generation_environment
    request = start_revision(env)
    request["clarifications"]["rules"][0]["secret"] = "should-not-send"
    response = CLIENT.post(f"{BASE}/revise", json=request)
    assert response.status_code == 422
    assert env.provider.responses.parse.call_count == 1


def test_wrong_category_rejected_before_provider(generation_environment):
    env = generation_environment
    request = start_revision(env)
    import json
    from hashlib import sha256

    document = request["clarifications"]
    document["rules"][0]["category"] = "other"
    unsigned = {k: v for k, v in document.items() if k != "approval_sha256"}
    document["approval_sha256"] = sha256(
        json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    response = CLIENT.post(f"{BASE}/revise", json=request)
    assert response.status_code == 422
    assert env.provider.responses.parse.call_count == 1


def test_unknown_proposal_rejected(generation_environment):
    env = generation_environment
    request = start_revision(env)
    request["proposal_id"] = "Q" * 32
    response = CLIENT.post(f"{BASE}/revise", json=request)
    assert response.status_code == 404
    assert env.provider.responses.parse.call_count == 1


def test_evidence_changed_before_revision(generation_environment):
    env = generation_environment
    request = start_revision(env)
    env.source_schema["tables"][0]["row_count"] += 1
    response = CLIENT.post(f"{BASE}/revise", json=request)
    assert response.status_code == 503
    assert live_ai._requests_used == 1
    assert live_ai._sessions.available() == 1
    assert env.provider.responses.parse.call_count == 1


def test_provider_failure_consumes_second_attempt(generation_environment):
    env = generation_environment
    request = start_revision(env)
    env.provider.responses.parse.side_effect = RuntimeError("PROVIDER_SECRET")
    response = CLIENT.post(f"{BASE}/revise", json=request)
    assert response.status_code == 503
    assert "PROVIDER_SECRET" not in response.text
    assert live_ai._requests_used == 2
    assert live_ai._sessions.available() == 0
    assert env.provider.responses.parse.call_count == 2


def test_disabled_revision(generation_environment, monkeypatch):
    env = generation_environment
    request = start_revision(env)
    monkeypatch.delenv("MIGRATO_LIVE_AI_ENABLED", raising=False)
    response = CLIENT.post(f"{BASE}/revise", json=request)
    assert response.status_code == 403
    assert env.provider.responses.parse.call_count == 1
    assert live_ai._sessions.available() == 1


@pytest.mark.parametrize(
    "update",
    [
        {"confirmed": False},
        {"scenario": "not_parking"},
        {"model": "another-model"},
        {"proposal_id": "not-valid"},
    ],
)
def test_revision_request_rejects_invalid_input(generation_environment, update):
    env = generation_environment
    request = start_revision(env)
    request.update(update)
    response = CLIENT.post(f"{BASE}/revise", json=request)
    assert response.status_code == 422
    assert env.provider.responses.parse.call_count == 1


def test_in_memory_proposal_disappears_on_restart(generation_environment, monkeypatch):
    env = generation_environment
    request = start_revision(env)
    monkeypatch.setattr(live_ai, "_sessions", live_ai.ProposalSessions())
    response = CLIENT.post(f"{BASE}/revise", json=request)
    assert response.status_code == 404
    assert env.provider.responses.parse.call_count == 1


def test_claim_prevents_concurrent_revision(generation_environment):
    env = generation_environment
    request = start_revision(env)
    live_ai._sessions.claim(request["proposal_id"])
    response = CLIENT.post(f"{BASE}/revise", json=request)
    assert response.status_code == 409
    assert env.provider.responses.parse.call_count == 1
