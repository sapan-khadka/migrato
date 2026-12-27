"""Offline safety checks for the first correction experiment."""

import pytest

from benchmarks.experiments.ce01 import preview_experiment


@pytest.fixture(scope="module")
def report():
    return preview_experiment()


def test_experiment_is_offline(report):
    assert report["mode"] == "offline_preview"
    assert report["synthetic"] is True
    assert report["live_api_requests"] == 0
    assert report["source_records"] == 10000


def test_experiment_cannot_authorize_execution(report):
    assert report["approved"] is False
    assert report["migration_execution_authorized"] is False
    assert report["destination_writes"] == 0


def test_preview_detects_real_failure(report):
    result = report["correction_result"]

    assert result["history"][0]["status"] == "correction_required"
    assert result["status"] == "no_progress"
    assert result["candidate_plan"] is None
    assert result["correction_attempts"] == 1


def test_preview_request_excludes_ground_truth(report):
    requests = report["preview_requests"]
    assert len(requests) == 1

    payload = requests[0]["input"]

    assert set(payload) == {
        "task",
        "source_schema",
        "target_schema",
        "approved_business_requirements",
        "original_proposal",
        "diagnostics",
    }

    field = next(
        item
        for item in payload["original_proposal"]["suggestions"]
        if item["target_table"] == "transactions"
        and item["target_column"] == "amount_cents"
    )

    assert field["operation"] == "copy"


def test_preview_diagnostics_are_sanitized(report):
    payload = report["preview_requests"][0]["input"]

    assert payload["diagnostics"]

    for item in payload["diagnostics"]:
        assert item["stage"] == "reconciliation"
        assert item["code"] == "INDEPENDENT_VERIFICATION_FAILED"
        assert "message" not in item


def test_preview_request_configuration(report):
    request = report["preview_requests"][0]

    assert request["store"] is False
    assert request["model"] == report["model"]
    assert request["max_output_tokens"] == 16000
    assert 0 < request["input_bytes"] <= 100000
    assert len(request["input_sha256"]) == 64
