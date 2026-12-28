"""Three-person, nine-trial exploratory study; no writes to migration databases."""

import argparse
import csv
import hashlib
import html
import json
import tempfile
from pathlib import Path
from statistics import mean

from benchmarks import live_budget_v1 as budget
from benchmarks import live_trials_v1 as live
from benchmarks.experiment_runner_v1 import create_session, finalize_trial, read
from benchmarks.review_session_v1 import (
    MAX_RECEIPT_BYTES,
    render_page,
    review_packet,
    verify_receipt,
)
from benchmarks.scenario_matrix_v1 import load_frozen_scenario
from benchmarks.scenarios_v1 import digest

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "artifacts/benchmarks/scenario_matrix_v1"
STUDY = ROOT / "artifacts/benchmarks/participant_pilot_v1"
VERSION = "participant_pilot_v1"
LIMIT_SECONDS = 1800
ENROLL_PHRASE = "VERIFIED CONSENT AND INDEPENDENT PRE-SURVEY"
AUTH_PHRASE = "AUTHORIZE THREE INITIAL CALLS WITH SIX-SLOT LEGACY GRANT"
CLOSE_PHRASE = "CLOSE STUDY AND EVALUATE"
EARLY_PHRASE = "CLOSE INCOMPLETE STUDY AND EVALUATE"
ARMS = {"A": "Manual", "B": "Conventional", "C": "AI-assisted"}
# A cyclic assignment balances arm, scenario and position. Each person
# sees each scenario once. It does not balance every possible carryover.
SCHEDULE = (
    ("reviewer-02", (("A", "alias"), ("B", "codes"), ("C", "decoys"))),
    ("reviewer-03", (("B", "decoys"), ("C", "alias"), ("A", "codes"))),
    ("reviewer-04", (("C", "codes"), ("A", "decoys"), ("B", "alias"))),
)
PARTICIPANTS = tuple(p for p, _ in SCHEDULE)
LIMITATIONS = [
    "Three convenience-sampled participants; descriptive exploratory results only.",
    (
        "Each participant, scenario and arm appears once per position; individual "
        "skill, task difficulty, period and residual carryover can still affect outcomes."
    ),
    "Only three synthetic parking variants of the same business domain.",
    (
        "Active time is browser-visible running time, not verified attention. "
        "The 30-minute limit is procedural; overruns are retained and flagged."
    ),
    (
        "Pre/post questionnaires are collected separately; feedback presence and "
        "reported deviations are operator attestations, not verified survey contents."
    ),
    (
        "Incomplete, aborted and uncompiled trials are retained; unavailable outcomes "
        "are not zero accuracy. Semantic scores use the reference plan, with a "
        "separate confirmed-correct count that excludes unresolved mappings."
    ),
    (
        "Offline evaluation is not a live migration. No monetary cap or billed-cost "
        "claim is established; provider token usage is reported when known."
    ),
    (
        "Local fingerprints and locks detect accidental changes and coordinate "
        "cooperating commands; they are not tamper-proof research attestations."
    ),
]


def assignments():
    return [
        {
            "participant": person,
            "period": pos,
            "arm": arm,
            "scenario": f"parking_{variant}_v1",
        }
        for person, sequence in SCHEDULE
        for pos, (arm, variant) in enumerate(sequence, 1)
    ]


def assignment(person, period):
    for item in assignments():
        if item["participant"] == person and item["period"] == period:
            return item
    raise ValueError("Unknown participant or study period.")


def within(root, *parts):
    path = root.joinpath(*parts)
    for item in (path, *path.parents):
        if item == root.parent:
            break
        if item.is_symlink():
            raise ValueError("Symlink within study evidence path.")
    return path


def file_sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def study_manifest(cohort):
    return budget.signed(
        {
            "version": VERSION,
            "legacy_cohort_sha256": cohort["cohort_sha256"],
            "matrix_sha256": cohort["matrix_sha256"],
            "program_sha256": cohort["program_sha256"],
            "study_module_sha256": file_sha(Path(__file__)),
            "assignments": assignments(),
            "active_time_limit_seconds": LIMIT_SECONDS,
            "time_limit_enforcement": "procedural",
            "study_provider_slots": [
                f"{item['scenario']}.C" for item in assignments() if item["arm"] == "C"
            ],
            "study_max_provider_invocations": 3,
            "legacy_grant_slots": cohort["slots"],
            "monetary_cap_enforced": False,
            "migration_execution_authorized": False,
        },
        "study_sha256",
    )


def init(root, matrix, model):
    matrix_manifest, _ = live.frozen_inputs(matrix)
    cohort = budget.init_cohort(root, matrix_manifest, model)
    study = study_manifest(cohort)
    budget.put(within(root, "study.json"), study)
    return study


def validate(root, matrix):
    cohort = read(within(root, "cohort.json"))
    budget.validate_manifest(cohort, read(matrix / "manifest.json"))
    study = read(within(root, "study.json"))
    if study != study_manifest(cohort):
        raise ValueError("Study program, assignment or cohort changed.")
    ledger = budget.ledger_status(root, cohort)
    if any(
        record["claim"] is not None
        and record["slot"] not in study["study_provider_slots"]
        for record in ledger["records"]
    ):
        raise ValueError("Study ledger contains an out-of-scope provider claim.")
    return cohort, study, ledger


def require_open(root):
    if within(root, "closed.json").exists():
        raise ValueError("Study already closed. No enrollment, release or capture.")


def enrolled(root, study, person):
    path = within(root, f"enrollment-{person}.json")
    if not path.exists():
        raise ValueError("Verify participant pre-survey and consent first.")
    record = read(path)
    budget.verify(record, "enrollment_sha256")
    if (
        record["participant"] != person
        or record["study_sha256"] != study["study_sha256"]
        or record["consent_and_independence_verified"] is not True
    ):
        raise ValueError("Enrollment does not match the study.")


def enroll(root, study, person, phrase):
    require_open(root)
    if person not in PARTICIPANTS or phrase != ENROLL_PHRASE:
        raise ValueError("Explicit enrollment confirmation required.")
    budget.put(
        within(root, f"enrollment-{person}.json"),
        budget.signed(
            {
                "participant": person,
                "study_sha256": study["study_sha256"],
                "consent_and_independence_verified": True,
                "recorded_at_utc": budget.stamp(),
            },
            "enrollment_sha256",
        ),
    )


def authorized(root, cohort, study):
    path = within(root, "study_authorization.json")
    grant = read(path)
    budget.verify(grant, "study_authorization_sha256")
    if (
        grant["study_sha256"] != study["study_sha256"]
        or grant["authorized_slots"] != study["study_provider_slots"]
        or grant["study_max_provider_invocations"] != 3
        or grant["monetary_cap_enforced"] is not False
    ):
        raise ValueError("Authorization not bound to this three-call study.")
    return budget.load_authorization(root, cohort, grant["legacy_authorization_sha256"])


def authorize(root, cohort, study, confirmed_digest, phrase):
    require_open(root)
    if confirmed_digest != study["study_sha256"] or phrase != AUTH_PHRASE:
        raise ValueError("Exact study and explicit three-call authorization required.")
    # The existing adapter persists a six-slot compatibility grant; this CLI
    # additionally binds a three-C-slot study grant and exposes no D command.
    auth = budget.authorize(
        root,
        cohort,
        confirmed_digest=cohort["cohort_sha256"],
        phrase=budget.AUTHORIZATION_PHRASE,
    )
    grant = budget.signed(
        {
            "study_sha256": study["study_sha256"],
            "legacy_authorization_sha256": auth["authorization_sha256"],
            "authorized_slots": study["study_provider_slots"],
            "study_max_provider_invocations": 3,
            "monetary_cap_enforced": False,
        },
        "study_authorization_sha256",
    )
    budget.put(within(root, "study_authorization.json"), grant)
    return grant


def path_for(root, item):
    return within(root, item["scenario"], item["arm"])


def checked_packet(root, cohort, study, item, scenario):
    path = path_for(root, item)
    session = read(within(path, "session.json"))
    if session["arm"] != item["arm"] or session["trial_id"] != live.trial_id(
        item["scenario"]
    ):
        raise ValueError("Session is not the scheduled trial.")
    if item["arm"] == "C":
        auth = authorized(root, cohort, study)
        live.check_paid_session(root, cohort, auth, scenario, session)
    packet = review_packet(
        scenario,
        session,
        read(within(path, "evidence.json")),
        study["matrix_sha256"],
        "pilot",
    )
    if read(within(path, "review.json")) != packet["template"]:
        raise ValueError("Initial review template changed.")
    return session, packet


def release_record(root, cohort, study, item, scenario):
    path = path_for(root, item)
    session, packet = checked_packet(root, cohort, study, item, scenario)
    page = within(path, "review_workspace.html")
    release = read(within(path, "release.json"))
    budget.verify(release, "release_sha256")
    if (
        release["study_sha256"] != study["study_sha256"]
        or release["assignment"] != item
        or release["packet_sha256"] != packet["packet_sha256"]
        or release["page_sha256"] != file_sha(page)
        or page.read_text(encoding="utf-8") != render_page(packet)
    ):
        raise ValueError("Released workspace changed or belongs to another assignment.")
    return session, packet, release


def captured(root, cohort, study, item, scenario):
    path = path_for(root, item)
    session, packet, release = release_record(root, cohort, study, item, scenario)
    envelope = read(within(path, "review_submission.json"))
    budget.verify(envelope, "capture_sha256")
    receipt = envelope["receipt"]
    if (
        envelope["study_sha256"] != study["study_sha256"]
        or envelope["release_sha256"] != release["release_sha256"]
        or envelope["feedback"] not in ("recorded", "missing")
        or envelope["deviation"] not in ("none_reported", "reported", "unknown")
        or envelope["receipt_sha256"] != digest(receipt)
    ):
        raise ValueError("Captured evidence changed.")
    review = verify_receipt(scenario, session, packet, receipt)
    if review["reviewer"] != item["participant"]:
        raise ValueError("Receipt reviewer does not match assigned participant.")
    return session, review, envelope


def prepare(root, cohort, study, item, scenarios, *, confirm=None, sdk_factory=None):
    require_open(root)
    enrolled(root, study, item["participant"])
    path = path_for(root, item)
    live.ensure_new(path)
    for position in range(1, item["period"]):
        earlier = assignment(item["participant"], position)
        captured(root, cohort, study, earlier, scenarios[earlier["scenario"]])
    scenario = scenarios[item["scenario"]]
    if item["arm"] == "C":
        if confirm != budget.REQUEST_PHRASE or sdk_factory is None:
            raise ValueError("Explicit confirmation required for this paid C slot.")
        auth = authorized(root, cohort, study)
        live.prepare_c(root, cohort, auth, scenario, sdk_factory)
    else:
        if confirm is not None or sdk_factory is not None:
            raise ValueError("Offline arms do not accept provider confirmation.")
        s, r = create_session(
            scenario,
            item["arm"],
            live.trial_id(scenario.name),
            matrix_sha256=study["matrix_sha256"],
        )
        live.save_session(path, scenario, s, r)
    _, packet = checked_packet(root, cohort, study, item, scenario)
    page = within(path, "review_workspace.html")
    with page.open("x", encoding="utf-8") as out:
        out.write(render_page(packet))
    budget.put(
        within(path, "release.json"),
        budget.signed(
            {
                "study_sha256": study["study_sha256"],
                "assignment": item,
                "packet_sha256": packet["packet_sha256"],
                "page_sha256": file_sha(page),
                "released_at_utc": budget.stamp(),
            },
            "release_sha256",
        ),
    )
    return page


def capture(root, cohort, study, item, scenario, receipt_path, feedback, deviation):
    require_open(root)
    enrolled(root, study, item["participant"])
    if feedback not in ("recorded", "missing") or deviation not in (
        "none_reported",
        "reported",
        "unknown",
    ):
        raise ValueError("Record post-survey presence and reported deviations.")
    path = path_for(root, item)
    output = within(path, "review_submission.json")
    live.ensure_new(output)
    session, packet, release = release_record(root, cohort, study, item, scenario)
    if receipt_path.stat().st_size > MAX_RECEIPT_BYTES:
        raise ValueError("Review receipt exceeds size limit.")
    receipt = read(receipt_path)
    review = verify_receipt(scenario, session, packet, receipt)
    if review["reviewer"] != item["participant"]:
        raise ValueError("Receipt reviewer does not match assigned participant.")
    envelope = budget.signed(
        {
            "study_sha256": study["study_sha256"],
            "release_sha256": release["release_sha256"],
            "receipt": receipt,
            "receipt_sha256": digest(receipt),
            "feedback": feedback,
            "deviation": deviation,
            "captured_at_utc": budget.stamp(),
        },
        "capture_sha256",
    )
    budget.put(output, envelope)
    return {
        "status": review["status"],
        "receipt_sha256": envelope["receipt_sha256"],
        "time_limit_exceeded": review["human_active_seconds"] > LIMIT_SECONDS,
    }


def status(root, study, ledger):
    rows = []
    for item in assignments():
        path = path_for(root, item)
        progress = (
            "captured"
            if within(path, "review_submission.json").exists()
            else "released"
            if within(path, "release.json").exists()
            else "interrupted_preparation"
            if path.exists()
            else "not_released"
        )
        rows.append({**item, "progress": progress})
    return {
        "study_sha256": study["study_sha256"],
        "closed": within(root, "closed.json").exists(),
        "authorized": within(root, "study_authorization.json").exists(),
        "enrolled": [
            p for p in PARTICIPANTS if within(root, f"enrollment-{p}.json").exists()
        ],
        "trials": rows,
        "claimed_provider_slots": ledger["claimed_slots"],
        "known_provider_usage": ledger["known_usage"],
        "blocked_provider_slots": ledger[
            "blocked_by_unresolved_or_mismatched_attempts"
        ],
        "monetary_cap_enforced": False,
    }


FIELDS = (
    "participant",
    "period",
    "arm",
    "scenario",
    "status",
    "failure_stage",
    "feedback",
    "deviation",
    "human_active_seconds",
    "time_limit_exceeded",
    "interventions",
    "confirmed_fields",
    "unresolved_fields",
    "initial_semantic_correct_fields",
    "final_semantic_correct_fields",
    "confirmed_correct_fields",
    "expected_mapping_fields",
    "matched_records",
    "expected_records",
    "matched_record_fields",
    "expected_record_fields",
    "financial_reconciliation_passed",
    "assessed_difference_cents",
    "adjustments_difference_cents",
    "payments_difference_cents",
    "outstanding_difference_cents",
    "constraint_validation_passed",
    "planner_elapsed_seconds",
    "provider_elapsed_seconds",
    "provider_input_tokens",
    "provider_output_tokens",
    "provider_total_tokens",
    "provider_claimed_slots",
    "provider_invocations",
    "provider_receipt_status",
    "receipt_sha256",
    "result_sha256",
)


def result_row(item, review, envelope, result, provider_record):
    row = {key: None for key in FIELDS}
    row.update(item)
    row["status"] = "not_captured"
    row["expected_mapping_fields"] = 30
    # A paid attempt is recorded even if no human receipt was returned.
    row["provider_claimed_slots"] = 0
    if item["arm"] != "C":
        row.update(
            provider_invocations=0,
            provider_input_tokens=0,
            provider_output_tokens=0,
            provider_total_tokens=0,
        )
    elif provider_record["claim"] is not None:
        provider_receipt = provider_record["receipt"]
        row["provider_claimed_slots"] = 1
        row["provider_invocations"] = 1 if provider_receipt else None
        row["provider_receipt_status"] = (
            provider_receipt["status"] if provider_receipt else "unresolved"
        )
        if provider_receipt:
            row["provider_elapsed_seconds"] = provider_receipt["elapsed_seconds"]
            usage = provider_receipt["usage"]
            if usage:
                row.update({f"provider_{key}": value for key, value in usage.items()})
    else:
        row["provider_invocations"] = 0
        row.update(
            provider_input_tokens=0, provider_output_tokens=0, provider_total_tokens=0
        )
    if result is None:
        return row
    metrics = result["metrics"]
    confirmed = sum(not s["needs_review"] for s in review["draft"]["suggestions"])
    row.update(
        status=result["status"],
        failure_stage=result["failure_stage"],
        feedback=envelope["feedback"],
        deviation=envelope["deviation"],
        human_active_seconds=review["human_active_seconds"],
        time_limit_exceeded=review["human_active_seconds"] > LIMIT_SECONDS,
        interventions=review["human_interventions"],
        confirmed_fields=confirmed,
        unresolved_fields=len(review["draft"]["suggestions"]) - confirmed,
        planner_elapsed_seconds=metrics["planner_elapsed_seconds_this_stage"],
        receipt_sha256=envelope["receipt_sha256"],
        result_sha256=result["result_sha256"],
    )
    if result["initial_semantic"] is not None:
        row["initial_semantic_correct_fields"] = result["initial_semantic"][
            "fully_correct_fields"
        ]
    if result["final_semantic"] is not None:
        final = result["final_semantic"]
        row.update(
            expected_mapping_fields=final["expected_fields"],
            final_semantic_correct_fields=final["fully_correct_fields"],
            confirmed_correct_fields=final["fully_correct_without_review"],
        )
    verification = result["verification"]
    if verification is not None:
        records = verification["record_verification"]
        financial = verification["financial_reconciliation"]
        if records is not None:
            row.update(
                matched_records=records["matched_records"],
                expected_records=records["expected_records"],
                matched_record_fields=records["matched_fields"],
                expected_record_fields=records["expected_fields"],
            )
        if financial is not None:
            row["financial_reconciliation_passed"] = financial["passed"]
            for key, value in financial["differences_cents"].items():
                if f"{key}_difference_cents" in row:
                    row[f"{key}_difference_cents"] = value
        if records is not None:
            row["constraint_validation_passed"] = not verification["constraint_errors"]
    return row


def average(rows, key):
    values = [r[key] for r in rows if r[key] is not None]
    return {"n": len(values), "mean": round(mean(values), 3) if values else None}


def aggregates(rows):
    result = {}
    for arm in ARMS:
        group = [r for r in rows if r["arm"] == arm]
        result[arm] = {
            "scheduled": len(group),
            "captured": sum(r["receipt_sha256"] is not None for r in group),
            "passed": sum(r["status"] == "passed" for r in group),
            "failed": sum(r["status"] == "failed" for r in group),
            "aborted": sum(r["status"] == "aborted" for r in group),
            "not_captured": sum(r["status"] == "not_captured" for r in group),
            "time_limit_exceeded": sum(r["time_limit_exceeded"] is True for r in group),
            "reported_deviations": sum(r["deviation"] == "reported" for r in group),
            "human_time_seconds_all_captured": average(group, "human_active_seconds"),
            "confirmed_correct_fields_evaluable": average(
                group, "confirmed_correct_fields"
            ),
            "interventions_all_captured": average(group, "interventions"),
            "provider_claimed_slots": sum(r["provider_claimed_slots"] for r in group),
            "known_provider_invocations": sum(
                r["provider_invocations"]
                for r in group
                if r["provider_invocations"] is not None
            ),
            "unresolved_provider_invocations": sum(
                r["provider_invocations"] is None for r in group
            ),
            "known_provider_total_tokens": sum(
                r["provider_total_tokens"]
                for r in group
                if r["provider_total_tokens"] is not None
            ),
            "unknown_provider_usage_trials": sum(
                r["provider_total_tokens"] is None for r in group
            ),
        }
    return result


def dashboard(report):
    def bar(value, maximum):
        if value["mean"] is None:
            return "Unavailable"
        width = min(100, max(0, value["mean"] / maximum * 100))
        return (
            f'<div class="bar"><i style="width:{width:.2f}%"></i></div>'
            f"{value['mean']:.2f} (n={value['n']})"
        )

    parts = []
    for arm, data in report["by_arm"].items():
        parts.append(
            f"<tr><th>{ARMS[arm]}</th><td>{data['captured']}/{data['scheduled']}</td>"
            f"<td>{data['passed']}/{data['scheduled']}</td>"
            f"<td>{bar(data['human_time_seconds_all_captured'], LIMIT_SECONDS)}</td>"
            f"<td>{bar(data['confirmed_correct_fields_evaluable'], 30)}</td></tr>"
        )
    notes = "".join(f"<li>{html.escape(note)}</li>" for note in LIMITATIONS)
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        "style-src 'unsafe-inline'\">"
        "<title>Migrato — exploratory study</title><style>"
        "body{font:16px system-ui;background:#0d1720;color:#e8f1f5;"
        "max-width:1000px;margin:3rem auto;padding:0 1rem} h1{color:#82e8d5}"
        "table{width:100%;border-collapse:collapse}th,td{text-align:left;"
        "padding:1rem;border-bottom:1px solid #32424e}.bar{height:10px;"
        "background:#243745;border-radius:6px;margin:0 0 .4rem}.bar i{"
        "display:block;background:#67d7c4;height:100%;border-radius:6px}"
        "li{margin:.8rem 0}.scroll{overflow:auto}</style><main>"
        "<h1>Migrato planning pilot</h1>"
        f"<p>{report['captured_count']} of 9 trial receipts captured. "
        "Exploratory descriptive results, not a causal productivity estimate.</p>"
        '<div class="scroll"><table><thead><tr><th>Arm</th><th>Captured</th>'
        "<th>Passed</th><th>Mean active seconds</th><th>Mean confirmed correct / 30</th>"
        "</tr></thead><tbody>" + "".join(parts) + "</tbody></table></div>"
        "<h2>Interpretation and limitations</h2><ul>" + notes + "</ul></main></html>"
    )


def collect_receipts(root, cohort, study, scenarios):
    collected = []
    for item in assignments():
        path = path_for(root, item)
        value = None
        if within(path, "review_submission.json").exists():
            enrolled(root, study, item["participant"])
            value = captured(root, cohort, study, item, scenarios[item["scenario"]])
        collected.append((item, value))
    return collected


def closure_inputs(collected, ledger):
    return {
        "captured_count": sum(value is not None for _, value in collected),
        "capture_sha256s": [
            value[2]["capture_sha256"] for _, value in collected if value
        ],
        "ledger_sha256": digest(ledger),
    }


def close_and_report(root, cohort, study, ledger, scenarios, phrase):
    require_open(root)
    collected = collect_receipts(root, cohort, study, scenarios)
    inputs = closure_inputs(collected, ledger)
    expected = (
        CLOSE_PHRASE if inputs["captured_count"] == len(assignments()) else EARLY_PHRASE
    )
    if phrase != expected:
        raise ValueError("Explicit completion or incomplete-study closure required.")
    live.ensure_new(within(root, "report"))
    closure = budget.signed(
        {
            "study_sha256": study["study_sha256"],
            **inputs,
            "closed_at_utc": budget.stamp(),
        },
        "closure_sha256",
    )
    budget.put(within(root, "closed.json"), closure)
    return write_closed_report(root, cohort, study, ledger, scenarios)


def write_closed_report(root, cohort, study, ledger, scenarios):
    """Recover offline reporting only for an already frozen exact closure."""
    closure = read(within(root, "closed.json"))
    budget.verify(closure, "closure_sha256")
    collected = collect_receipts(root, cohort, study, scenarios)
    inputs = closure_inputs(collected, ledger)
    if closure["study_sha256"] != study["study_sha256"] or any(
        closure[key] != value for key, value in inputs.items()
    ):
        raise ValueError("Closed study inputs changed; refuse to evaluate.")
    out = within(root, "report")
    live.ensure_new(out)
    records = {r["slot"]: r for r in ledger["records"]}
    rows = []
    # No partial report is published; a closed study can explicitly resume
    # offline evaluation after an interruption, with exactly the same inputs.
    with tempfile.TemporaryDirectory(dir=root, prefix=".report-") as tmp:
        staged = Path(tmp) / "report"
        staged.mkdir()
        for item, value in collected:
            result, review, envelope = None, None, None
            if value:
                session, review, envelope = value
                result = finalize_trial(
                    scenarios[item["scenario"]],
                    session,
                    review,
                    matrix_sha256=study["matrix_sha256"],
                    completed_at=closure["closed_at_utc"],
                )
                budget.put(
                    staged / f"{item['participant']}-{item['period']}.json", result
                )
            rows.append(
                result_row(
                    item,
                    review,
                    envelope,
                    result,
                    records.get(f"{item['scenario']}.C"),
                )
            )
        report = budget.signed(
            {
                "version": VERSION,
                "study_sha256": study["study_sha256"],
                "closure_sha256": closure["closure_sha256"],
                "captured_count": inputs["captured_count"],
                "planned_count": len(assignments()),
                "synthetic": True,
                "destination_writes": 0,
                "live_api_requests_during_evaluation": 0,
                "rows": rows,
                "by_arm": aggregates(rows),
                "limitations": LIMITATIONS,
            },
            "report_sha256",
        )
        budget.put(staged / "summary.json", report)
        with (staged / "trials.csv").open("x", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        with (staged / "dashboard.html").open("x", encoding="utf-8") as file:
            file.write(dashboard(report))
        live.ensure_new(out)
        staged.rename(out)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("init")
    p.add_argument("--model", required=True)
    sub.add_parser("status")
    p = sub.add_parser("enroll")
    p.add_argument("--participant", choices=PARTICIPANTS, required=True)
    p.add_argument("--confirm", required=True)
    p = sub.add_parser("authorize")
    p.add_argument("--study-sha256", required=True)
    p.add_argument("--confirm", required=True)
    for action in ("prepare", "capture"):
        p = sub.add_parser(action)
        p.add_argument("--participant", choices=PARTICIPANTS, required=True)
        p.add_argument("--period", type=int, choices=(1, 2, 3), required=True)
        if action == "prepare":
            p.add_argument("--confirm")
        else:
            p.add_argument("--receipt", type=Path, required=True)
            p.add_argument("--feedback", choices=("recorded", "missing"), required=True)
            p.add_argument(
                "--deviation",
                choices=("none_reported", "reported", "unknown"),
                required=True,
            )
    p = sub.add_parser("close")
    p.add_argument("--confirm", required=True)
    sub.add_parser("resume-report")
    args = parser.parse_args()
    live.safe_path(STUDY, ROOT)
    live.safe_path(MATRIX, ROOT)
    if args.action == "init":
        output = init(STUDY, MATRIX, args.model)
    else:
        with budget.exclusive(STUDY):
            cohort, study, ledger = validate(STUDY, MATRIX)
            if args.action == "status":
                output = status(STUDY, study, ledger)
            elif args.action == "enroll":
                enroll(STUDY, study, args.participant, args.confirm)
                output = {"enrolled": args.participant}
            elif args.action == "authorize":
                output = authorize(
                    STUDY, cohort, study, args.study_sha256, args.confirm
                )
            else:
                if args.action in ("prepare", "close", "resume-report"):
                    scenarios = {
                        name: load_frozen_scenario(MATRIX, name) for name in live.SPECS
                    }
                if args.action == "prepare":
                    item = assignment(args.participant, args.period)
                    page = prepare(
                        STUDY,
                        cohort,
                        study,
                        item,
                        scenarios,
                        confirm=args.confirm,
                        sdk_factory=live.open_live_client
                        if item["arm"] == "C"
                        else None,
                    )
                    output = {**item, "send_only_this_html": str(page)}
                elif args.action == "capture":
                    item = assignment(args.participant, args.period)
                    scenario = load_frozen_scenario(MATRIX, item["scenario"])
                    output = capture(
                        STUDY,
                        cohort,
                        study,
                        item,
                        scenario,
                        args.receipt,
                        args.feedback,
                        args.deviation,
                    )
                else:
                    if args.action == "close":
                        report = close_and_report(
                            STUDY, cohort, study, ledger, scenarios, args.confirm
                        )
                    else:
                        report = write_closed_report(
                            STUDY, cohort, study, ledger, scenarios
                        )
                    output = {
                        "captured_count": report["captured_count"],
                        "report_sha256": report["report_sha256"],
                        "report_directory": str(STUDY / "report"),
                    }
    print(json.dumps(output, indent=2))
    print("No migration database writes. Scores are not produced before study closure.")


if __name__ == "__main__":
    main()
