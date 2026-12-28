"""Export and capture a measured, offline human review of a frozen trial."""

import argparse
import json
import math
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from benchmarks.experiment_runner_v1 import (
    check_session,
    checked_review,
    finalize_trial,
    read,
    review_template,
    save,
)
from benchmarks.scenario_matrix_v1 import load_frozen_scenario
from benchmarks.scenarios_v1 import digest

VERSION = "browser_review_v1"
ASSETS = Path(__file__).resolve().parent
MAX_RECEIPT_BYTES = 2_000_000
MODES = ("smoke", "pilot")


def field_key(item):
    return (item["target_table"], item["target_column"])


def coverage(evidence, draft):
    expected = [
        (table["name"], col["name"])
        for table in evidence["target"]["tables"]
        for col in table["columns"]
    ]
    counts = Counter(field_key(item) for item in draft["suggestions"])
    return {
        "missing": [list(key) for key in expected if not counts[key]],
        "duplicates": [list(key) for key in expected if counts[key] > 1],
        "unexpected": [list(key) for key in sorted(counts.keys() - set(expected))],
    }


def validate_local_trial(scenario, session, evidence, matrix_sha):
    check_session(scenario, session, matrix_sha)
    if (
        evidence != scenario.evidence
        or session["evidence_sha256"] != digest(evidence)
        or evidence.get("synthetic") is not True
    ):
        raise ValueError("Frozen trial evidence differs.")


def review_packet(scenario, session, evidence, matrix_sha, mode):
    validate_local_trial(scenario, session, evidence, matrix_sha)
    if mode not in MODES:
        raise ValueError("Choose smoke or pilot.")
    if mode == "pilot" and session["trial_id"].startswith("smoke-"):
        raise ValueError("Smoke sessions cannot be relabeled as pilots.")
    template = review_template(session, evidence)
    packet = {
        "version": VERSION,
        "ui_sha256": digest(
            {
                name: (ASSETS / name).read_text(encoding="utf-8")
                for name in ("review_ui_v1.html", "review_ui_v1.js")
            }
        ),
        "purpose": mode,
        "scenario": session["scenario"],
        "arm": session["arm"],
        "trial_id": session["trial_id"],
        "session_sha256": session["session_sha256"],
        "evidence_sha256": session["evidence_sha256"],
        "initial_status": session["initial"]["status"],
        "evidence": evidence,
        "template": template,
        "coverage": coverage(evidence, template["draft"]),
    }
    packet["packet_sha256"] = digest(packet)
    return packet


def render_page(packet):
    """Script-safe JSON; content is displayed using textContent, never HTML."""
    encoded = (
        json.dumps(packet, ensure_ascii=True)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    template = (ASSETS / "review_ui_v1.html").read_text(encoding="utf-8")
    script = (ASSETS / "review_ui_v1.js").read_text(encoding="utf-8")
    if template.count("<!--PACKET-->") != 1 or template.count("<!--SCRIPT-->") != 1:
        raise ValueError("Unexpected review template.")
    if re.search(r"</script", script, re.IGNORECASE):
        raise ValueError("Unsafe inline review asset.")
    return template.replace("<!--SCRIPT-->", script).replace("<!--PACKET-->", encoded)


def integer(value, name):
    if type(value) is not int or value < 0:
        raise ValueError(f"Invalid measurement: {name}.")
    return value


def verify_receipt(scenario, session, packet, receipt):
    if (
        set(receipt) != {"version", "packet_sha256", "review", "measurement"}
        or receipt["version"] != VERSION
        or receipt["packet_sha256"] != packet["packet_sha256"]
    ):
        raise ValueError("Submission is not bound to this review packet.")
    review = receipt["review"]
    checked_review(session, review, scenario.evidence)
    measurement = receipt["measurement"]
    if (
        set(measurement)
        != {
            "method",
            "visible_review_ms",
            "structural_edit_events",
            "field_confirmation_events",
            "question_resolution_events",
            "coverage_acknowledged",
            "resolution_notes",
            "started_at_utc",
            "finished_at_utc",
            "pause_events",
        }
        or measurement["method"] != "visible_running_monotonic_browser_v1"
    ):
        raise ValueError("Invalid measurement contract.")
    ms = integer(measurement["visible_review_ms"], "visible_review_ms")
    edits = integer(measurement["structural_edit_events"], "structural_edit_events")
    confirmations = integer(
        measurement["field_confirmation_events"], "field_confirmation_events"
    )
    resolutions = integer(
        measurement["question_resolution_events"], "question_resolution_events"
    )
    integer(measurement["pause_events"], "pause_events")
    if type(measurement["coverage_acknowledged"]) is not bool:
        raise ValueError("Coverage acknowledgement must be boolean.")
    if (
        type(review["human_active_seconds"]) not in (int, float)
        or not math.isfinite(review["human_active_seconds"])
        or review["human_active_seconds"] != ms / 1000
        or review["human_interventions"]
        != edits + resolutions + int(measurement["coverage_acknowledged"])
    ):
        raise ValueError("Review measures disagree with receipt.")
    started = datetime.fromisoformat(measurement["started_at_utc"])
    finished = datetime.fromisoformat(measurement["finished_at_utc"])
    if started.tzinfo is None or finished.tzinfo is None or finished < started:
        raise ValueError("Invalid review timestamps.")
    # Wall time can change with the system clock; tolerate small differences.
    if ms > (finished - started).total_seconds() * 1000 + 2000:
        raise ValueError("Visible time exceeds elapsed wall time.")
    notes = measurement["resolution_notes"]
    template = packet["template"]["draft"]
    if not isinstance(notes, list) or len(notes) != resolutions:
        raise ValueError("Resolution event count differs from notes.")
    pending = {key: list(template[key]) for key in ("questions", "assumptions")}
    for note in notes:
        if (
            not isinstance(note, dict)
            or set(note) != {"kind", "text", "resolution"}
            or note["kind"] not in pending
            or note["text"] not in pending[note["kind"]]
            or not isinstance(note["resolution"], str)
            or not note["resolution"].strip()
            or len(note["resolution"]) > 2000
        ):
            raise ValueError("Invalid question or assumption resolution.")
        pending[note["kind"]].remove(note["text"])
    if any(review["draft"][key] != value for key, value in pending.items()):
        raise ValueError(
            "Pending questions or assumptions changed without a resolution."
        )
    expected = [
        (table["name"], col["name"])
        for table in scenario.evidence["target"]["tables"]
        for col in table["columns"]
    ]
    if [field_key(item) for item in review["draft"]["suggestions"]] != expected:
        raise ValueError("Review must retain all expected destination fields in order.")
    anomalies = any(packet["coverage"].values())
    if measurement["coverage_acknowledged"] and not anomalies:
        raise ValueError("No coverage anomaly to acknowledge.")
    if (
        review["status"] == "submitted"
        and anomalies
        and not measurement["coverage_acknowledged"]
    ):
        raise ValueError(
            "Review original missing, duplicate or unexpected suggestions."
        )
    if (
        sum(not item["needs_review"] for item in review["draft"]["suggestions"])
        > confirmations
    ):
        raise ValueError("Confirmed mappings lack confirmation events.")
    if (
        session["initial"]["status"] == "provider_failed"
        and review["status"] != "aborted"
    ):
        raise ValueError("Provider failure must be retained.")
    return review


def load_packet(run_dir, matrix, mode):
    session = read(run_dir / "session.json")
    evidence = read(run_dir / "evidence.json")
    scenario = load_frozen_scenario(matrix, session["scenario"])
    matrix_sha = read(matrix / "manifest.json")["matrix_sha256"]
    packet = review_packet(scenario, session, evidence, matrix_sha, mode)
    if read(run_dir / "review.json") != packet["template"]:
        raise ValueError("Original review must remain pending and unchanged.")
    return scenario, session, matrix_sha, packet


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("export", "capture", "finalize"))
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--purpose", choices=MODES, required=True)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    run_dir = args.run_dir
    scenario, session, matrix_sha, packet = load_packet(
        run_dir, args.matrix, args.purpose
    )
    page = run_dir / "review_workspace.html"
    captured = run_dir / "review_submission.json"
    result_path = run_dir / "result.json"

    if result_path.exists() or result_path.is_symlink():
        raise FileExistsError("Trial already finalized.")
    if args.action == "export":
        if args.receipt is not None or captured.exists():
            parser.error("Export requires an uncaptured trial and no receipt.")
        with page.open("x", encoding="utf-8") as file:
            file.write(render_page(packet))
        print("Open local review page:", page)
        print("Purpose:", args.purpose)
        print("Packet SHA-256:", packet["packet_sha256"])
    elif args.action == "capture":
        if args.receipt is None or not page.is_file():
            parser.error("Capture requires the exported page and --receipt.")
        if page.read_text(encoding="utf-8") != render_page(packet):
            raise ValueError("Exported review workspace changed.")
        if args.receipt.stat().st_size > MAX_RECEIPT_BYTES:
            raise ValueError("Review receipt exceeds size limit.")
        receipt = read(args.receipt)
        review = verify_receipt(scenario, session, packet, receipt)
        save(
            captured,
            {
                "purpose": args.purpose,
                "receipt": receipt,
                "receipt_sha256": digest(receipt),
            },
        )
        print(
            json.dumps(
                {
                    "status": review["status"],
                    "human_active_seconds": review["human_active_seconds"],
                    "human_interventions": review["human_interventions"],
                    "receipt_sha256": digest(receipt),
                    "purpose": args.purpose,
                },
                indent=2,
            )
        )
        print("Captured:", captured)
        print("No evaluation has been run.")
    else:
        if args.receipt is not None:
            parser.error("Finalize uses the already captured receipt.")
        submission = read(captured)
        receipt = submission["receipt"]
        if submission["purpose"] != args.purpose or submission[
            "receipt_sha256"
        ] != digest(receipt):
            raise ValueError("Captured receipt changed.")
        review = verify_receipt(scenario, session, packet, receipt)
        result = finalize_trial(scenario, session, review, matrix_sha256=matrix_sha)
        save(result_path, result)
        print("Finalized:", result_path)
        print("Status:", result["status"])
        print("Purpose:", args.purpose)
        print("Result SHA-256:", result["result_sha256"])
    print("No provider calls or database writes.")


if __name__ == "__main__":
    main()
