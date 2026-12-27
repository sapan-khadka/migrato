"""Safety and reproducibility tests for CE-01 V2 preview."""

from benchmarks.experiments.ce01_v2 import preview_experiment


def test_preview_requires_no_live_api():
    report = preview_experiment()

    assert report["live_api_requests"] == 0
    assert report["synthetic"] is True
    assert report["source_records"] == 10000
    assert report["destination_writes"] == 0
    assert report["approved"] is False
    assert report["migration_execution_authorized"] is False


def test_preview_targets_only_failed_field():
    report = preview_experiment()
    payload = report["requests"][0]["input"]

    assert payload["authorized_target_fields"] == [
        {
            "table": "transactions",
            "column": "amount_cents",
        }
    ]

    assert len(payload["failing_mappings"]) == 1
    assert payload["failing_mappings"][0]["operation"] == "copy"
    assert len(payload["related_mappings"]) < 29


def test_preview_uses_patch_contract():
    report = preview_experiment()
    request = report["requests"][0]

    assert request["response_format"] == "CorrectionPatch"
    assert request["max_output_tokens"] == 4000
    assert request["store"] is False
    assert 0 < request["input_bytes"] <= 50000
    assert len(request["input_sha256"]) == 64


def test_preview_preserves_approval_boundary():
    report = preview_experiment()

    assert report["correction_status"] == "clarification_required"
    assert report["correction_attempts"] == 1


def test_preview_excludes_reference_answers():
    report = preview_experiment()
    payload = report["requests"][0]["input"]

    assert "known_correct_proposal" not in payload
    assert "expected_records" not in payload
    assert "source_rows" not in payload
    assert "reference_plan" not in payload

    assert len(payload["approved_business_requirements"]) == 8


def test_preview_diagnostics_are_sanitized():
    report = preview_experiment()
    diagnostics = report["requests"][0]["input"]["diagnostics"]

    assert diagnostics
    assert diagnostics[0]["code"] == ("INDEPENDENT_VERIFICATION_FAILED")
    assert diagnostics[0]["count"] == 2500
    assert "message" not in diagnostics[0]
