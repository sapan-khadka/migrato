"""Offline verification of the guarded CE-01 V2 runner."""

import json
from types import SimpleNamespace

import pytest

from backend.migrato.ai.correction import proposal_digest
from backend.migrato.ai.patch import CorrectionPatch, PatchError
from benchmarks.experiments import ce01_v2_live as live
from benchmarks.experiments.ce01 import load_experiment
from benchmarks.experiments.ce01_v2 import preview_experiment


@pytest.fixture(autouse=True)
def preview_file(tmp_path, monkeypatch):
    path = tmp_path / "preview.json"
    path.write_text(json.dumps(preview_experiment()))
    monkeypatch.setattr(live, "PREVIEW", path)
    return path


def correct_patch():
    draft = load_experiment()[3]

    field = next(
        item
        for item in draft.suggestions
        if item.target_table == "transactions" and item.target_column == "amount_cents"
    ).model_copy(deep=True)

    field.operation = "dollars_to_cents"

    return CorrectionPatch(
        base_digest=proposal_digest(draft),
        replacements=[field],
        questions=[],
        assumptions=[],
    )


def fake_client(patch, captured):
    def parse(**kwargs):
        captured.append(kwargs)

        return SimpleNamespace(
            model=kwargs["model"],
            output_parsed=patch,
            usage=SimpleNamespace(
                input_tokens=1000,
                output_tokens=200,
                total_tokens=1200,
            ),
        )

    return SimpleNamespace(responses=SimpleNamespace(parse=parse))


def test_guarded_success():
    report = live.new_report()
    captured = []

    live.run_experiment(
        report,
        fake_client(correct_patch(), captured),
    )

    assert report["success"] is True
    assert report["live_api_requests"] == 1
    assert len(captured) == 1
    assert report["destination_writes"] == 0
    assert report["approved"] is False

    final = report["final_verification"]

    assert final["preserved_mappings"] == 29
    assert final["verification"]["matched_records"] == 10000
    assert final["verification"]["matched_fields"] == 63000


def test_rejected_patch_still_records_usage():
    report = live.new_report()
    patch = correct_patch()
    patch.replacements[0].target_column = "paid_at"

    captured = []

    with pytest.raises(PatchError, match="outside"):
        live.run_experiment(
            report,
            fake_client(patch, captured),
        )

    assert report["live_api_requests"] == 1
    assert report["provider_usage"][0]["total_tokens"] == 1200
    assert report["success"] is False
    assert len(captured) == 1


def test_tampered_preview_blocks_request(preview_file):
    preview = json.loads(preview_file.read_text())

    preview["requests"][0]["input"]["task"] = "changed"

    preview_file.write_text(json.dumps(preview))

    report = live.new_report()
    captured = []

    with pytest.raises(ValueError, match="hash mismatch"):
        live.run_experiment(
            report,
            fake_client(correct_patch(), captured),
        )

    assert report["live_api_requests"] == 0
    assert captured == []


def test_exhausted_budget_blocks_request():
    report = live.new_report()
    report["live_api_requests"] = 1

    captured = []

    with pytest.raises(ValueError, match="budget exhausted"):
        live.run_experiment(
            report,
            fake_client(correct_patch(), captured),
        )

    assert captured == []


def test_clarification_remains_unapproved():
    report = live.new_report()

    patch = correct_patch()
    patch.replacements = []
    patch.questions = ["Additional evidence required."]

    live.run_experiment(
        report,
        fake_client(patch, []),
    )

    assert report["status"] == "clarification_required"
    assert report["success"] is False
    assert report["live_api_requests"] == 1
    assert report["migration_execution_authorized"] is False


def test_request_checkpoint_precedes_provider_call():
    report = live.new_report()
    checkpoints = []

    def checkpoint():
        checkpoints.append(report["live_api_requests"])

    client = fake_client(correct_patch(), [])
    original_parse = client.responses.parse

    def checked_parse(**kwargs):
        assert checkpoints == [1]
        return original_parse(**kwargs)

    client.responses.parse = checked_parse

    live.run_experiment(report, client, checkpoint)

    assert len(checkpoints) >= 3
