"""Offline review sessions, paired AI intervention and independent evaluation."""

import argparse
import copy
import json
import math
import re
from datetime import UTC, datetime
from pathlib import Path

from backend.migrato.ai.compiler import compile_plan
from backend.migrato.ai.diagnostics import sanitize_diagnostics
from backend.migrato.ai.structured import StructuredDraft
from backend.migrato.conventional import structure
from backend.migrato.plan import MigrationPlan, plan_digest
from benchmarks.evaluate_structured import evaluate
from benchmarks.scenario_evaluation_v1 import evaluate_candidate, translated_reference
from benchmarks.scenario_matrix_v1 import load_frozen_scenario
from benchmarks.scenarios_v1 import digest
from benchmarks.trial_planning_v1 import blank_draft, prepare_proposal

VERSION = "experiment_trial_v1"
PLANNERS = {"A": "manual", "B": "traditional", "C": "ai", "D": "ai"}


def stamp():
    return datetime.now(UTC).isoformat()


def bound(document, key):
    return digest({name: value for name, value in document.items() if name != key})


def review_template(session, evidence):
    draft = copy.deepcopy(session["initial"]["draft"])
    if draft is None:
        draft = blank_draft(evidence)
    for item in draft["suggestions"]:
        item["needs_review"] = True
    return {
        "session_sha256": session["session_sha256"],
        "status": "pending",
        "confirmed": False,
        "reviewer": "",
        "human_active_seconds": None,
        "human_interventions": None,
        "abort_reason": None,
        "migration_execution_authorized": False,
        "draft": draft,
    }


def _create_session(
    scenario,
    arm,
    trial_id,
    *,
    matrix_sha256,
    client=None,
    model=None,
    parent=None,
    previous=None,
    diagnostics=None,
    attempt_dir=None,
):
    if (
        not isinstance(trial_id, str)
        or re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", trial_id) is None
    ):
        raise ValueError("Invalid trial identifier.")
    if arm not in PLANNERS:
        raise ValueError("Unsupported arm.")
    if (arm == "D") != (parent is not None):
        raise ValueError("Only D may use a paired parent.")
    if arm in ("C", "D"):
        if (
            client is None
            or not isinstance(model, str)
            or not model.strip()
            or attempt_dir is None
        ):
            raise ValueError(
                "AI trial requires an injected client, model and attempt directory."
            )
        attempt_dir = Path(attempt_dir).resolve(strict=True)
        if not attempt_dir.is_dir():
            raise ValueError("Attempt directory must exist.")
        claim = attempt_dir / f"{scenario.name}.{trial_id}.{arm}.attempt.json"
        # Claim before invoking the client; failed/ambiguous attempts cannot
        # automatically be retried for this scenario, trial and arm.
        save(
            claim,
            {
                "scenario": scenario.name,
                "trial_id": trial_id,
                "arm": arm,
                "evidence_sha256": digest(scenario.evidence),
                "claimed_at_utc": stamp(),
            },
        )
    elif attempt_dir is not None:
        raise ValueError("Non-AI trials do not need a provider attempt directory.")
    started = stamp()
    initial = prepare_proposal(
        scenario.evidence,
        arm,
        client=client,
        model=model,
        previous=previous,
        diagnostics=diagnostics,
    )
    session = {
        "version": VERSION,
        "trial_id": trial_id,
        "arm": arm,
        "scenario": scenario.name,
        "matrix_sha256": matrix_sha256,
        "evidence_sha256": digest(scenario.evidence),
        "source_snapshot_sha256": scenario.source_snapshot_sha256,
        "started_at_utc": started,
        "initial": initial,
        "parent": parent,
        "attempt_directory": str(attempt_dir) if attempt_dir is not None else None,
        "migration_execution_authorized": False,
    }
    session["session_sha256"] = digest(session)
    return session, review_template(session, scenario.evidence)


def create_session(
    scenario, arm, trial_id, *, matrix_sha256, client=None, model=None, attempt_dir=None
):
    if arm == "D":
        raise ValueError("Repair must be prepared from a verified arm C result.")
    return _create_session(
        scenario,
        arm,
        trial_id,
        matrix_sha256=matrix_sha256,
        client=client,
        model=model,
        attempt_dir=attempt_dir,
    )


def check_session(scenario, session, matrix_sha256):
    if (
        session["version"] != VERSION
        or session["session_sha256"] != bound(session, "session_sha256")
        or session["scenario"] != scenario.name
        or session["evidence_sha256"] != digest(scenario.evidence)
        or session["source_snapshot_sha256"] != scenario.source_snapshot_sha256
        or session["matrix_sha256"] != matrix_sha256
        or session["migration_execution_authorized"] is not False
        or session["arm"] not in PLANNERS
        or (session["arm"] == "D") != (session["parent"] is not None)
    ):
        raise ValueError("Stale or invalid trial binding.")
    if session["arm"] in ("A", "B"):
        expected = prepare_proposal(scenario.evidence, session["arm"])
        if any(
            session["initial"][key] != expected[key]
            for key in ("status", "draft", "provider")
        ):
            raise ValueError("Deterministic initial proposal was altered.")


def checked_review(session, review, evidence):
    if (
        set(review) != set(review_template(session, evidence))
        or review["session_sha256"] != session["session_sha256"]
        or review["confirmed"] is not True
        or review["migration_execution_authorized"] is not False
        or review["status"] not in ("submitted", "aborted")
        or not isinstance(review["reviewer"], str)
        or not review["reviewer"].strip()
    ):
        raise ValueError("Explicit review or abort attestation required.")
    seconds = review["human_active_seconds"]
    interventions = review["human_interventions"]
    if seconds is not None and (
        type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 0
    ):
        raise ValueError("Invalid human active duration.")
    if interventions is not None and (
        type(interventions) is not int or interventions < 0
    ):
        raise ValueError("Invalid human intervention count.")
    if review["status"] == "aborted":
        if (
            not isinstance(review["abort_reason"], str)
            or not review["abort_reason"].strip()
        ):
            raise ValueError("Aborted trial requires a reason.")
    elif review["abort_reason"] is not None:
        raise ValueError("Submitted trial cannot contain an abort reason.")
    return StructuredDraft.model_validate(review["draft"])


def structural_changes(before, after):
    if before is None:
        return None

    def fields(draft):
        return {
            (item["target_table"], item["target_column"]): structure(item)
            for item in draft["suggestions"]
        }

    a, b = fields(before), fields(after)
    if len(a) != len(before["suggestions"]) or len(b) != len(after["suggestions"]):
        return None
    return [
        list(key) for key in sorted(a.keys() | b.keys()) if a.get(key) != b.get(key)
    ]


def semantic_score(draft, reference):
    if draft is None:
        return None
    try:
        return evaluate(draft, reference)
    except (ValueError, TypeError, KeyError):
        return None


def summed(left, right):
    return None if left is None or right is None else left + right


def combine_usage(left, right):
    return (
        None
        if left is None or right is None
        else {key: left[key] + right[key] for key in left}
    )


def finalize_trial(scenario, session, review, *, matrix_sha256, completed_at=None):
    """No database connections. Explicitly confirmed failures are retained."""
    check_session(scenario, session, matrix_sha256)
    draft = checked_review(session, review, scenario.evidence)
    completed = completed_at or stamp()
    elapsed = (
        datetime.fromisoformat(completed)
        - datetime.fromisoformat(session["started_at_utc"])
    ).total_seconds()
    if not math.isfinite(elapsed) or elapsed < 0:
        raise ValueError("Invalid trial timestamps.")
    final = draft.model_dump(mode="json")
    reference = translated_reference(scenario)
    initial_score = (
        None
        if session["arm"] == "A"
        else semantic_score(session["initial"]["draft"], reference)
    )
    final_score = (
        semantic_score(final, reference)
        if review["status"] == "submitted"
        and session["initial"]["status"] == "draft_ready"
        else None
    )
    provider = session["initial"]["provider"]
    parent = session["parent"]
    prior_metrics = (
        parent["metrics"]
        if parent is not None
        else {
            "attributed_provider_invocations": 0,
            "attributed_provider_usage": {
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
            },
            "cumulative_stage_wall_seconds": 0,
            "attributed_human_active_seconds": 0,
            "attributed_human_interventions": 0,
        }
    )
    metrics = {
        "provider_invocations_this_stage": provider["invocations_attempted"],
        "provider_usage_this_stage": provider["usage"],
        "provider_transport": provider["transport"],
        "provider_elapsed_seconds_this_stage": provider["elapsed_seconds"],
        "planner_elapsed_seconds_this_stage": session["initial"][
            "planner_elapsed_seconds"
        ],
        "attributed_provider_invocations": prior_metrics[
            "attributed_provider_invocations"
        ]
        + provider["invocations_attempted"],
        "attributed_provider_usage": combine_usage(
            prior_metrics["attributed_provider_usage"], provider["usage"]
        ),
        "stage_wall_seconds": round(elapsed, 6),
        "cumulative_stage_wall_seconds": round(
            prior_metrics["cumulative_stage_wall_seconds"] + elapsed, 6
        ),
        "human_active_seconds_this_stage": review["human_active_seconds"],
        "attributed_human_active_seconds": summed(
            prior_metrics["attributed_human_active_seconds"],
            review["human_active_seconds"],
        ),
        "human_interventions_this_stage": review["human_interventions"],
        "attributed_human_interventions": summed(
            prior_metrics["attributed_human_interventions"],
            review["human_interventions"],
        ),
        "structurally_changed_fields_this_stage": structural_changes(
            session["initial"]["draft"], final
        ),
        "total_cost": None,
    }
    result = {
        "version": VERSION,
        "arm": session["arm"],
        "trial_id": session["trial_id"],
        "scenario": scenario.name,
        "matrix_sha256": matrix_sha256,
        "evidence_sha256": session["evidence_sha256"],
        "source_snapshot_sha256": session["source_snapshot_sha256"],
        "session_sha256": session["session_sha256"],
        "review_sha256": digest(review),
        "paired_parent_result_sha256": parent["result_sha256"]
        if parent is not None
        else None,
        "completed_at_utc": completed,
        "initial_semantic": initial_score,
        "final_semantic": final_score,
        "metrics": metrics,
        "status": "failed",
        "failure_stage": None,
        "compilation_error": None,
        "plan_sha256": None,
        "compiled_plan": None,
        "verification": None,
        "migration_execution_authorized": False,
        "destination_writes": 0,
    }
    if session["initial"]["status"] == "provider_failed":
        result["failure_stage"] = "provider"
    elif review["status"] == "aborted":
        result["status"] = "aborted"
        result["failure_stage"] = "human_review"
    else:
        try:
            if (
                draft.questions
                or draft.assumptions
                or any(not item.explanation.strip() for item in draft.suggestions)
            ):
                raise ValueError(
                    "Unresolved review questions, assumptions or explanations."
                )
            plan = compile_plan(
                draft, scenario.evidence["source"], scenario.evidence["target"]
            )
            plan = MigrationPlan.model_validate(
                {**plan.model_dump(), "planner": PLANNERS[session["arm"]]}
            )
        except ValueError as exc:
            result["failure_stage"] = "compilation"
            result["compilation_error"] = str(exc)
        else:
            result["plan_sha256"] = plan_digest(plan)
            result["compiled_plan"] = plan.model_dump(mode="json")
            verification = evaluate_candidate(scenario, plan)
            result["verification"] = verification
            result["status"] = "passed" if verification["passed"] else "failed"
            result["failure_stage"] = None if verification["passed"] else "verification"
    result["result_sha256"] = digest(result)
    return result


def bounded_diagnostics(result, target_schema):
    """Forward only structural/row diagnostic categories, never oracle answers."""
    messages = []
    if result["failure_stage"] == "compilation":
        messages.append(
            {
                "stage": "compilation",
                "code": "PLAN_COMPILATION_FAILED",
                "message": result["compilation_error"] or "",
            }
        )
    elif result["failure_stage"] == "verification":
        report = result["verification"]
        for error in report["schema_errors"]:
            messages.append(
                {
                    "stage": "compilation",
                    "code": "PLAN_COMPILATION_FAILED",
                    "message": error,
                }
            )
        if report["failure"]:
            messages.append(
                {
                    "stage": "transformation",
                    "code": "TRANSFORMATION_FAILED",
                    "message": report["failure"],
                }
            )
        for error in report["constraint_errors"]:
            messages.append(
                {
                    "stage": "validation",
                    "code": "RECORD_CONSTRAINT_FAILED",
                    "message": error,
                }
            )
        records = report["record_verification"]
        if records is not None and not records["passed"]:
            for label, count in sorted(records["errors"].items()):
                messages.append(
                    {
                        "stage": "reconciliation",
                        "code": "INDEPENDENT_VERIFICATION_FAILED",
                        "message": label,
                        "count": count,
                    }
                )
        finance = report["financial_reconciliation"]
        if finance is not None and not finance["passed"]:
            messages.append(
                {
                    "stage": "reconciliation",
                    "code": "INDEPENDENT_VERIFICATION_FAILED",
                    "message": "",
                }
            )
    if not messages:
        return []
    return sanitize_diagnostics(messages, target_schema)


def prepare_repair(scenario, c_session, c_review, c_result, *, matrix_sha256, client):
    """D is a single paired branch from the confirmed C result, not a fresh initial call."""
    if c_session["arm"] != "C":
        raise ValueError("Parent must be arm C.")
    recomputed = finalize_trial(
        scenario,
        c_session,
        c_review,
        matrix_sha256=matrix_sha256,
        completed_at=c_result["completed_at_utc"],
    )
    if recomputed != c_result:
        raise ValueError("Parent result differs from independent replay.")
    if c_result["status"] == "passed":
        return {
            "disposition": "no_repair_needed",
            "arm": "D",
            "paired_parent_result_sha256": c_result["result_sha256"],
            "provider_invocations_this_stage": 0,
            "paired_parent_result": c_result,
        }
    if c_result["failure_stage"] not in ("compilation", "verification"):
        return {
            "disposition": "not_eligible",
            "arm": "D",
            "paired_parent_result_sha256": c_result["result_sha256"],
            "provider_invocations_this_stage": 0,
            "paired_parent_result": c_result,
        }
    diagnostics = bounded_diagnostics(c_result, scenario.evidence["target"])
    if not diagnostics:
        raise ValueError("No safe diagnostic available for repair.")
    parent = {
        "result_sha256": c_result["result_sha256"],
        "metrics": c_result["metrics"],
    }
    session, review = _create_session(
        scenario,
        "D",
        c_session["trial_id"],
        matrix_sha256=matrix_sha256,
        client=client,
        model=c_session["initial"]["provider"]["requested_model"],
        parent=parent,
        previous=c_review["draft"],
        diagnostics=diagnostics,
        attempt_dir=Path(c_session["attempt_directory"]),
    )
    return {"disposition": "repair_draft", "session": session, "review": review}


def read(path):
    return json.loads(path.read_text())


def save(path, document):
    with path.open("x", encoding="utf-8") as file:
        json.dump(document, file, indent=2)
        file.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "finalize"))
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--arm", choices=("A", "B"))
    parser.add_argument("--trial-id")
    args = parser.parse_args()
    scenario = load_frozen_scenario(args.matrix, args.scenario)
    matrix_sha = read(args.matrix / "manifest.json")["matrix_sha256"]
    if args.action == "prepare":
        if args.arm is None or args.trial_id is None:
            parser.error("prepare requires --arm A/B and --trial-id.")
        if args.run_dir.exists() or args.run_dir.is_symlink():
            raise FileExistsError("Trial directory already exists.")
        session, review = create_session(
            scenario, args.arm, args.trial_id, matrix_sha256=matrix_sha
        )
        args.run_dir.mkdir(parents=True, exist_ok=False)
        save(args.run_dir / "evidence.json", scenario.evidence)
        save(args.run_dir / "session.json", session)
        save(args.run_dir / "review.json", review)
        print(
            json.dumps(
                {
                    "scenario": scenario.name,
                    "arm": args.arm,
                    "session_sha256": session["session_sha256"],
                    "status": "review_pending",
                    "suggestions": len(review["draft"]["suggestions"]),
                    "provider_invocations": 0,
                    "destination_writes": 0,
                },
                indent=2,
            )
        )
        print("Review evidence.json; edit review.json only.")
    else:
        if args.arm is not None or args.trial_id is not None:
            parser.error("finalize takes its arm and trial ID from session.json.")
        if (args.run_dir / "result.json").exists():
            raise FileExistsError("Trial result already exists.")
        session = read(args.run_dir / "session.json")
        if session["arm"] not in ("A", "B"):
            raise ValueError("This offline CLI finalizes only A/B sessions.")
        if read(args.run_dir / "evidence.json") != scenario.evidence:
            raise ValueError("Trial evidence changed.")
        result = finalize_trial(
            scenario,
            session,
            read(args.run_dir / "review.json"),
            matrix_sha256=matrix_sha,
        )
        save(args.run_dir / "result.json", result)
        print(
            json.dumps(
                {
                    "status": result["status"],
                    "failure_stage": result["failure_stage"],
                    "result_sha256": result["result_sha256"],
                    "metrics": result["metrics"],
                    "destination_writes": 0,
                },
                indent=2,
            )
        )
    print("Evidence saved under:", args.run_dir)
    print("Offline CLI: no provider calls or database writes.")


if __name__ == "__main__":
    main()
