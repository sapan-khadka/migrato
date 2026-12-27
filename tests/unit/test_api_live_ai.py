"""Offline safety tests for bounded live AI planning."""

from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.migrato.api import live_ai
from backend.migrato.api.main import app

client = TestClient(app)
BASE = "/api/planning/ai/live"

PAYLOAD = {
    "scenario": "parking_clean_v1",
    "confirmed": True,
}

PROVIDER_ARGS = {
    "model": live_ai.MODEL,
    "store": False,
    "max_output_tokens": 16000,
}


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    monkeypatch.delenv("MIGRATO_LIVE_AI_ENABLED", raising=False)
    monkeypatch.setattr(live_ai, "_requests_used", 0)
    monkeypatch.setattr(live_ai, "_sessions", live_ai.ProposalSessions())
    monkeypatch.setattr(live_ai, "provider_key", lambda: "test-key")

    database = Mock(side_effect=AssertionError("Unexpected DB access"))
    provider = Mock(side_effect=AssertionError("Unexpected provider access"))

    monkeypatch.setattr(live_ai, "create_migration_engines", database)
    monkeypatch.setattr(live_ai, "OpenAI", provider)

    yield

    database.assert_not_called()
    provider.assert_not_called()


def test_disabled_by_default():
    response = client.get(f"{BASE}/status")

    assert response.status_code == 200
    assert response.json()["enabled"] is False
    assert response.json()["requests_remaining"] == 2


def test_status_does_not_expose_key():
    response = client.get(f"{BASE}/status")

    assert "test-key" not in response.text


def test_disabled_generation():
    response = client.post(f"{BASE}/generate", json=PAYLOAD)

    assert response.status_code == 403
    assert live_ai._requests_used == 0


def test_missing_confirmation():
    response = client.post(
        f"{BASE}/generate",
        json={"scenario": "parking_clean_v1"},
    )

    assert response.status_code == 422


def test_reject_false_confirmation():
    response = client.post(
        f"{BASE}/generate",
        json={**PAYLOAD, "confirmed": False},
    )

    assert response.status_code == 422


def test_reject_unknown_scenario():
    response = client.post(
        f"{BASE}/generate",
        json={**PAYLOAD, "scenario": "unknown"},
    )

    assert response.status_code == 422


def test_reject_custom_model():
    response = client.post(
        f"{BASE}/generate",
        json={**PAYLOAD, "model": "unapproved-model"},
    )

    assert response.status_code == 422


def test_missing_provider_key(monkeypatch):
    monkeypatch.setenv("MIGRATO_LIVE_AI_ENABLED", "1")
    monkeypatch.setattr(live_ai, "provider_key", lambda: None)

    response = client.post(f"{BASE}/generate", json=PAYLOAD)

    assert response.status_code == 503
    assert live_ai._requests_used == 0


def test_exhausted_budget(monkeypatch):
    monkeypatch.setenv("MIGRATO_LIVE_AI_ENABLED", "1")
    monkeypatch.setattr(live_ai, "_requests_used", 2)

    response = client.post(f"{BASE}/generate", json=PAYLOAD)

    assert response.status_code == 429


def test_bounded_provider_request():
    provider = Mock()
    bounded = live_ai.BoundedResponses(provider)

    bounded.parse(**PROVIDER_ARGS)

    provider.parse.assert_called_once_with(**PROVIDER_ARGS)
    assert live_ai._requests_used == 1


def test_multiple_calls_rejected():
    provider = Mock()
    bounded = live_ai.BoundedResponses(provider)

    bounded.parse(**PROVIDER_ARGS)

    with pytest.raises(RuntimeError):
        bounded.parse(**PROVIDER_ARGS)

    assert provider.parse.call_count == 1
    assert live_ai._requests_used == 1


def test_failed_request_consumes_budget():
    provider = Mock()
    provider.parse.side_effect = RuntimeError("Provider failed")

    bounded = live_ai.BoundedResponses(provider)

    with pytest.raises(RuntimeError):
        bounded.parse(**PROVIDER_ARGS)

    assert live_ai._requests_used == 1


def test_shared_budget():
    provider = Mock()

    live_ai.BoundedResponses(provider).parse(**PROVIDER_ARGS)
    live_ai.BoundedResponses(provider).parse(**PROVIDER_ARGS)

    with pytest.raises(HTTPException) as exc:
        live_ai.BoundedResponses(provider).parse(**PROVIDER_ARGS)

    assert exc.value.status_code == 429
    assert provider.parse.call_count == 2


@pytest.mark.parametrize(
    "override",
    [
        {"model": "unapproved"},
        {"store": True},
        {"max_output_tokens": 16001},
    ],
)
def test_reject_provider_policy_violation(override):
    provider = Mock()
    bounded = live_ai.BoundedResponses(provider)

    with pytest.raises(RuntimeError):
        bounded.parse(**{**PROVIDER_ARGS, **override})

    provider.parse.assert_not_called()
    assert live_ai._requests_used == 0


@pytest.fixture
def generation_environment(monkeypatch):
    import json
    from pathlib import Path
    from types import SimpleNamespace

    from backend.migrato.ai.structured import StructuredDraft
    from examples.parking.fixtures.generate import generate

    root = Path("tests/fixtures/parking")

    source_schema = json.loads((root / "legacypark.json").read_text())
    target_schema = json.loads((root / "parkflow.json").read_text())

    source_schema["dialect"] = "mysql"
    target_schema["dialect"] = "postgresql"

    draft = StructuredDraft.model_validate_json(
        (root / "known_correct_proposal.json").read_text()
    )

    rows = generate(seed=42, scale=1)

    for table in source_schema["tables"]:
        table_rows = rows[table["name"]]
        table["row_count"] = len(table_rows)

        for column in table["columns"]:
            values = [row[column["name"]] for row in table_rows]

            column["null_count"] = sum(value is None for value in values)

            column["distinct_count"] = len(
                {value for value in values if value is not None}
            )

    from decimal import Decimal

    payments = {}

    for payment in rows["tbl_prk_pmt"]:
        payments.setdefault(payment["vio_ref"], []).append(
            Decimal(str(payment["pmt_amt"]))
        )

    groups = []

    for code in (0, 1, 2):
        citations = [row for row in rows["tbl_prk_vio"] if row["stat_cd"] == code]

        associated = [payments.get(row["vio_no"], []) for row in citations]

        groups.append(
            {
                "status_code": code,
                "citation_count": len(citations),
                "assessed_total": str(
                    sum(Decimal(str(row["ass_amt"])) for row in citations)
                ),
                "adjustment_total": str(
                    sum(Decimal(str(row["adj_amt"])) for row in citations)
                ),
                "payment_total": str(sum(sum(items) for items in associated)),
                "citations_without_payments": sum(not items for items in associated),
                "citations_with_multiple_payments": sum(
                    len(items) > 1 for items in associated
                ),
                "fully_adjusted_citations": sum(
                    row["ass_amt"] == row["adj_amt"] for row in citations
                ),
            }
        )

    profile = {
        "profile_version": "1.0",
        "scenario": "synthetic_parking",
        "evidence_type": "observed_aggregates",
        "grouped_by": "tbl_prk_vio.stat_cd",
        "groups": groups,
        "currency_unit": "unconfirmed",
        "status_meanings": "unconfirmed",
    }

    source = Mock()
    target = Mock()

    engines = Mock(return_value=(source, target))

    discovery = Mock(side_effect=[source_schema, target_schema])

    profiling = Mock(return_value=profile)

    provider = Mock()

    provider.responses.parse.return_value = SimpleNamespace(
        output_parsed=draft,
        model=live_ai.MODEL,
        usage=SimpleNamespace(
            input_tokens=100,
            output_tokens=50,
            total_tokens=150,
        ),
    )

    context = Mock()
    context.__enter__ = Mock(return_value=provider)
    context.__exit__ = Mock(return_value=False)

    factory = Mock(return_value=context)

    monkeypatch.setenv("MIGRATO_LIVE_AI_ENABLED", "1")

    monkeypatch.setattr(live_ai, "create_migration_engines", engines)
    monkeypatch.setattr(live_ai, "discover_database", discovery)
    monkeypatch.setattr(live_ai, "profile_financial_relationships", profiling)
    monkeypatch.setattr(live_ai, "OpenAI", factory)

    return SimpleNamespace(
        source=source,
        target=target,
        source_schema=source_schema,
        target_schema=target_schema,
        profile=profile,
        provider=provider,
        factory=factory,
        discovery=discovery,
        profiling=profiling,
    )


def test_generate_complete_pipeline(generation_environment):
    env = generation_environment

    response = client.post(f"{BASE}/generate", json=PAYLOAD)

    assert response.status_code == 200, response.text

    result = response.json()

    assert result["mode"] == "live_ai"
    assert result["status"] == "review_required"
    assert result["approved"] is False
    assert result["candidate_plan"] is None
    assert result["migration_execution_authorized"] is False
    assert result["destination_writes"] == 0
    assert result["live_api_requests"] == 1
    assert len(result["suggestions"]) == 30
    assert result["usage"]["total_tokens"] == 150
    assert live_ai._requests_used == 1

    env.provider.responses.parse.assert_called_once()
    env.source.dispose.assert_called_once()
    env.target.dispose.assert_called_once()

    env.factory.assert_called_once_with(
        api_key="test-key",
        max_retries=0,
        timeout=120.0,
    )


def test_generation_excludes_unrelated_data(
    generation_environment,
):
    env = generation_environment

    env.source_schema["secret"] = "PRIVATE_SENTINEL"
    env.source_schema["tables"][0]["sample_rows"] = ["PRIVATE_SENTINEL"]

    response = client.post(f"{BASE}/generate", json=PAYLOAD)

    assert response.status_code == 200, response.text

    request = env.provider.responses.parse.call_args.kwargs

    assert "PRIVATE_SENTINEL" not in request["input"]
    assert request["store"] is False
    assert request["model"] == live_ai.MODEL


def test_generation_rejects_unknown_schema(
    generation_environment,
):
    env = generation_environment

    env.source_schema["tables"][0]["name"] = "unknown_table"

    response = client.post(f"{BASE}/generate", json=PAYLOAD)

    assert response.status_code == 503
    assert live_ai._requests_used == 0

    env.provider.responses.parse.assert_not_called()
    env.source.dispose.assert_called_once()
    env.target.dispose.assert_called_once()


def test_generation_provider_failure(
    generation_environment,
):
    env = generation_environment

    env.provider.responses.parse.side_effect = RuntimeError("PRIVATE_PROVIDER_ERROR")

    response = client.post(f"{BASE}/generate", json=PAYLOAD)

    assert response.status_code == 503
    assert "PRIVATE_PROVIDER_ERROR" not in response.text
    assert live_ai._requests_used == 1

    env.source.dispose.assert_called_once()
    env.target.dispose.assert_called_once()


def test_generation_evidence_mismatch(
    generation_environment,
):
    env = generation_environment

    env.profile["groups"][0]["citation_count"] += 1

    response = client.post(f"{BASE}/generate", json=PAYLOAD)

    assert response.status_code == 503
    assert live_ai._requests_used == 0

    env.provider.responses.parse.assert_not_called()
    env.source.dispose.assert_called_once()
    env.target.dispose.assert_called_once()


@pytest.mark.parametrize("side", ["source", "target"])
def test_generation_rejects_unknown_column(generation_environment, side):
    env = generation_environment
    schema = getattr(env, f"{side}_schema")

    schema["tables"][0]["columns"][0]["name"] = "PRIVATE_COLUMN_SENTINEL"

    response = client.post(f"{BASE}/generate", json=PAYLOAD)

    assert response.status_code == 503
    assert "PRIVATE_COLUMN_SENTINEL" not in response.text
    assert live_ai._requests_used == 0

    env.provider.responses.parse.assert_not_called()
    env.profiling.assert_not_called()


def test_generation_rejects_duplicate_column(
    generation_environment,
):
    env = generation_environment
    columns = env.source_schema["tables"][0]["columns"]

    columns.append(columns[0].copy())

    response = client.post(f"{BASE}/generate", json=PAYLOAD)

    assert response.status_code == 503
    assert live_ai._requests_used == 0
    env.provider.responses.parse.assert_not_called()


def test_generation_rejects_duplicate_table(
    generation_environment,
):
    env = generation_environment
    tables = env.source_schema["tables"]

    tables.append(tables[0].copy())

    response = client.post(f"{BASE}/generate", json=PAYLOAD)

    assert response.status_code == 503
    assert live_ai._requests_used == 0
    env.provider.responses.parse.assert_not_called()
