"""Tests for the Migrato HTTP API."""

from fastapi.testclient import TestClient

from backend.migrato.api.main import app

client = TestClient(app)


def test_health_endpoint():
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "service": "migrato",
        "version": "0.1.0",
    }


def test_openapi_schema():
    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert response.json()["info"]["title"] == "Migrato API"
    assert "/api/health" in response.json()["paths"]


def test_unknown_endpoint():
    response = client.get("/api/nonexistent")

    assert response.status_code == 404


def test_health_rejects_post():
    response = client.post("/api/health")

    assert response.status_code == 405
