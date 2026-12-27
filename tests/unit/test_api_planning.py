"""Tests for conventional mapping HTTP endpoint."""

from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from backend.migrato.api import planning
from backend.migrato.api.main import app

client = TestClient(app)


@pytest.fixture
def engines(monkeypatch):
    source = Mock()
    target = Mock()

    monkeypatch.setattr(
        planning,
        "create_migration_engines",
        lambda: (source, target),
    )

    return source, target


def fake_schema(dialect):
    return {
        "dialect": dialect,
        "table_count": 0,
        "tables": [],
    }


def test_traditional_planning(monkeypatch, engines):
    discover = Mock(
        side_effect=[
            fake_schema("mysql"),
            fake_schema("postgresql"),
        ]
    )

    rank = Mock(
        return_value={
            "planner": "traditional_v1",
            "score_kind": "heuristic_similarity",
            "approved": False,
            "mappings": [],
        }
    )

    monkeypatch.setattr(planning, "discover_database", discover)
    monkeypatch.setattr(planning, "rank_mappings", rank)

    response = client.get("/api/planning/traditional")

    assert response.status_code == 200
    assert response.json() == {
        "planner": "traditional_v1",
        "score_kind": "heuristic_similarity",
        "approved": False,
        "mappings": [],
    }

    assert rank.call_args.kwargs["top_k"] == 3

    for engine in engines:
        discover.assert_any_call(engine, profile=False)
        engine.dispose.assert_called_once()


def test_custom_top_k(monkeypatch, engines):
    monkeypatch.setattr(
        planning,
        "discover_database",
        Mock(
            side_effect=[
                fake_schema("mysql"),
                fake_schema("postgresql"),
            ]
        ),
    )

    rank = Mock(
        return_value={
            "planner": "traditional_v1",
            "score_kind": "heuristic_similarity",
            "approved": False,
            "mappings": [],
        }
    )

    monkeypatch.setattr(planning, "rank_mappings", rank)

    response = client.get("/api/planning/traditional?top_k=2")

    assert response.status_code == 200
    assert rank.call_args.kwargs["top_k"] == 2


@pytest.mark.parametrize("top_k", [0, -1, 6, 100])
def test_invalid_top_k(top_k):
    response = client.get(f"/api/planning/traditional?top_k={top_k}")

    assert response.status_code == 422


def test_planning_error_is_sanitized(monkeypatch, engines):
    monkeypatch.setattr(
        planning,
        "discover_database",
        Mock(side_effect=RuntimeError("SECRET_CONNECTION")),
    )

    response = client.get("/api/planning/traditional")

    assert response.status_code == 503
    assert "SECRET_CONNECTION" not in response.text

    for engine in engines:
        engine.dispose.assert_called_once()


def test_planning_rejects_post():
    response = client.post("/api/planning/traditional")
    assert response.status_code == 405


def test_planning_openapi_contract():
    response = client.get("/openapi.json")
    assert "/api/planning/traditional" in response.json()["paths"]
