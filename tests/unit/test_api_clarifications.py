"""Tests for local business clarification preparation."""

from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from backend.migrato.ai.clarifications import validate_clarifications
from backend.migrato.api.main import app

client = TestClient(app)

BASE = "/api/planning/clarifications"


@pytest.fixture
def request_data():
    response = client.get(f"{BASE}/template")
    assert response.status_code == 200

    return {
        "scenario": "parking_clean_v1",
        "confirmed": True,
        "rules": [
            {
                "id": rule["id"],
                "requirement": rule["sample_requirement"],
            }
            for rule in response.json()["rules"]
        ],
    }


def test_template():
    response = client.get(f"{BASE}/template")
    assert response.status_code == 200

    data = response.json()

    assert data["synthetic"] is True
    assert len(data["rules"]) == 8
    assert data["migration_execution_authorized"] is False

    rules = {rule["id"]: rule for rule in data["rules"]}

    assert "legacy_parking.person" in rules["BR-001"]["sample_requirement"]
    assert '"0": "open"' in rules["BR-002"]["sample_requirement"]


def test_prepare(request_data):
    response = client.post(f"{BASE}/prepare", json=request_data)

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "prepared"
    assert data["live_api_requests"] == 0
    assert data["destination_writes"] == 0
    assert data["migration_execution_authorized"] is False

    document = data["clarifications"]

    validated = validate_clarifications(
        document,
        scenario="parking_clean_v1",
    )

    assert len(validated["rules"]) == 8
    assert document["approval"]["scope"] == "business_clarifications_only"


def test_preserve_user_edit(request_data):
    request_data["rules"][2]["requirement"] = "Translate annual permits to yearly."

    response = client.post(f"{BASE}/prepare", json=request_data)

    assert response.status_code == 200

    rules = response.json()["clarifications"]["rules"]

    assert rules[2]["requirement"] == "Translate annual permits to yearly."


def test_reject_unconfirmed(request_data):
    request_data["confirmed"] = False

    assert client.post(f"{BASE}/prepare", json=request_data).status_code == 422


def test_reject_missing_rule(request_data):
    request_data["rules"].pop()

    assert client.post(f"{BASE}/prepare", json=request_data).status_code == 422


def test_reject_duplicate_rule(request_data):
    request_data["rules"][1]["id"] = request_data["rules"][0]["id"]

    assert client.post(f"{BASE}/prepare", json=request_data).status_code == 422


def test_reject_unknown_rule(request_data):
    request_data["rules"][0]["id"] = "BR-999"

    assert client.post(f"{BASE}/prepare", json=request_data).status_code == 422


@pytest.mark.parametrize("requirement", ["", "   ", "x" * 1501])
def test_reject_invalid_requirement(request_data, requirement):
    request_data["rules"][0]["requirement"] = requirement

    assert client.post(f"{BASE}/prepare", json=request_data).status_code == 422


def test_reject_wrong_scenario(request_data):
    request_data["scenario"] = "unknown"

    assert client.post(f"{BASE}/prepare", json=request_data).status_code == 422


def test_reject_execution_authorization(request_data):
    request_data["migration_execution_authorized"] = True

    assert client.post(f"{BASE}/prepare", json=request_data).status_code == 422


def test_detect_tampering(request_data):
    response = client.post(f"{BASE}/prepare", json=request_data)

    assert response.status_code == 200

    document = deepcopy(response.json()["clarifications"])
    document["rules"][0]["requirement"] = "Changed after confirmation."

    with pytest.raises(ValueError, match="digest mismatch"):
        validate_clarifications(
            document,
            scenario="parking_clean_v1",
        )
