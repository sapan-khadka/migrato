"""Regression tests for database discovery endpoints."""

from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from backend.migrato.api import schemas
from backend.migrato.api.main import app

client = TestClient(app)


@pytest.fixture
def engines(monkeypatch):
    source = Mock()
    target = Mock()

    monkeypatch.setattr(
        schemas,
        "create_migration_engines",
        lambda: (source, target),
    )

    return source, target


def schema_result(dialect):
    return {
        "dialect": dialect,
        "table_count": 0,
        "tables": [],
    }


def test_schema_discovery(monkeypatch, engines):
    discover = Mock(
        side_effect=[
            schema_result("mysql"),
            schema_result("postgresql"),
        ]
    )

    monkeypatch.setattr(schemas, "discover_database", discover)

    response = client.get("/api/schemas")

    assert response.status_code == 200
    assert response.json()["source"]["dialect"] == "mysql"
    assert response.json()["target"]["dialect"] == "postgresql"
    assert response.json()["profiled"] is False

    assert discover.call_count == 2

    for engine in engines:
        discover.assert_any_call(engine, profile=False)
        engine.dispose.assert_called_once()


def test_profiled_discovery(monkeypatch, engines):
    discover = Mock(
        side_effect=[
            schema_result("mysql"),
            schema_result("postgresql"),
        ]
    )

    monkeypatch.setattr(schemas, "discover_database", discover)

    response = client.get("/api/schemas?profile=true")

    assert response.status_code == 200
    assert response.json()["profiled"] is True

    for engine in engines:
        discover.assert_any_call(engine, profile=True)


def test_discovery_failure_is_sanitized(monkeypatch, engines):
    discover = Mock(side_effect=RuntimeError("SECRET_DATABASE_PASSWORD"))

    monkeypatch.setattr(schemas, "discover_database", discover)

    response = client.get("/api/schemas")

    assert response.status_code == 503
    assert "SECRET_DATABASE_PASSWORD" not in response.text
    assert response.json()["detail"] == ("Database discovery unavailable.")

    for engine in engines:
        engine.dispose.assert_called_once()


def test_connection_failure_is_sanitized(monkeypatch):
    monkeypatch.setattr(
        schemas,
        "create_migration_engines",
        Mock(side_effect=RuntimeError("SECRET_CONNECTION")),
    )

    response = client.get("/api/schemas")

    assert response.status_code == 503
    assert "SECRET_CONNECTION" not in response.text


def test_invalid_profile_parameter():
    response = client.get("/api/schemas?profile=invalid")
    assert response.status_code == 422


def test_discovery_rejects_post():
    response = client.post("/api/schemas")
    assert response.status_code == 405


def test_discovery_openapi_contract():
    response = client.get("/openapi.json")

    assert "/api/schemas" in response.json()["paths"]
