from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.migrato.api import execution_verification as verification

app = FastAPI()
app.include_router(verification.router)
client = TestClient(app)
URL = "/api/planning/execution/verify/export"
BODY = {
    "scenario": "parking_clean_v1",
    "confirmed": True,
    "artifact_sha256": "a" * 64,
    "review_sha256": "b" * 64,
    "plan_sha256": "c" * 64,
    "destination_sha256": "d" * 64,
}


@pytest.fixture
def verifier(monkeypatch):
    stub = Mock(
        return_value={
            "scenario": BODY["scenario"],
            "verification_sha256": "e" * 64,
            "verification_passed": False,
            "source_records": 3,
            "destination_records": 2,
            "destination_identity": {"password": "secret"},
            "record_verification": {
                "expected_records": 3,
                "actual_records": 2,
                "matched_records": 2,
                "expected_fields": 15,
                "matched_fields": 10,
                "error_count": 1,
                "errors": {"secret": 1},
                "table_results": {"citations": {"missing_records": 1}},
            },
            "constraint_errors": ["password=secret"],
            "financial_reconciliation": {
                "expected_totals_cents": {"payments": 500, "credentials": 123},
                "candidate_totals_cents": {"payments": 400},
                "differences_cents": {"payments": -100},
            },
        }
    )
    monkeypatch.setattr(verification, "verify", stub)
    return stub


@pytest.mark.parametrize("fmt", ["json", "md"])
def test_export(verifier, fmt):
    response = client.post(URL, params={"format": fmt}, json=BODY)
    assert response.status_code == 200
    verifier.assert_called_once_with(verification.VerifyRequest(**BODY))
    for sensitive in ("secret", "password", "credentials", "destination_identity"):
        assert sensitive not in response.text
    assert "e" * 64 in response.text
    assert "historical commit" in response.text
    assert BODY["scenario"] in response.text
    if fmt == "json":
        assert response.headers["content-type"] == "application/json"
        data = response.json()
        assert data["verification_passed"] is False
        assert data["record_verification"]["matched_fields"] == 10
        assert data["financial_reconciliation"]["differences_cents"] == {
            "payments": -100
        }
    else:
        assert response.headers["content-type"].startswith("text/markdown")
        assert "Matched records: 2 / 3" in response.text
        assert "Matched fields: 10 / 15" in response.text
        assert "| Payments | 500 | 400 | -100 |" in response.text
        assert "Record errors: 1" in response.text
        assert "1 missing" in response.text
        assert "Constraint errors: 1" in response.text


@pytest.mark.parametrize("query", ["csv", "MD", "", "json%20", "md&format=json"])
def test_invalid_format_rejected_before_verification(verifier, query):
    assert client.post(f"{URL}?format={query}", json=BODY).status_code == 422
    verifier.assert_not_called()


def test_missing_evidence_is_explicit():
    text = verification.format_verification_markdown({})
    assert "Matched fields: unavailable / unavailable" in text
    assert "Record errors: unavailable" in text
    assert "verification_sha256: `unavailable`" in text


def test_zero_discrepancies_are_preserved(verifier):
    verifier.return_value = {
        "verification_passed": True,
        "status": "destination_verified",
        "record_verification": {
            "matched_records": 3,
            "expected_records": 3,
            "error_count": 0,
        },
        "constraint_errors": [],
        "financial_reconciliation": {
            "passed": True,
            "expected_totals_cents": {"outstanding": 0},
            "candidate_totals_cents": {"outstanding": 0},
            "differences_cents": {"outstanding": 0},
        },
    }
    response = client.post(URL, json=BODY)
    assert response.status_code == 200
    assert response.json()["status"] == "destination_verified"
    text = verification.format_verification_markdown(verifier.return_value)
    assert "Matched records: 3 / 3" in text
    assert "Record errors: 0" in text
    assert "Constraint errors: 0" in text
    assert "| Outstanding | 0 | 0 | 0 |" in text
