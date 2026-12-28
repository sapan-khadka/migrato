"""Controlled live AI trial adapter. Default inspection is offline."""

import argparse
import copy
import json
import os
import re
from contextlib import contextmanager
from pathlib import Path
from time import perf_counter

from backend.migrato.ai.structured import StructuredDraft
from backend.migrato.ai.structured_planner import STRUCTURED_INSTRUCTIONS
from benchmarks import live_budget_v1 as budget
from benchmarks.experiment_runner_v1 import (
    bounded_diagnostics,
    check_session,
    create_session,
    finalize_trial,
    prepare_repair,
    read,
)
from benchmarks.review_session_v1 import review_packet, verify_receipt
from benchmarks.scenario_matrix_v1 import load_frozen_scenario
from benchmarks.scenarios_v1 import SPECS, digest
from benchmarks.trial_planning_v1 import (
    BENCHMARK_INSTRUCTIONS,
    MAX_OUTPUT_TOKENS,
    MAX_REQUEST_BYTES,
)

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "artifacts/benchmarks/scenario_matrix_v1"
COHORT = ROOT / "artifacts/benchmarks/controlled_pilot_v1"
REPAIR_SUFFIX = (
    "\nPropose one diagnostic-assisted revision using the same evidence. "
    "The diagnostics contain no reference answers; retain review requirements."
)


def trial_id(scenario):
    if scenario not in SPECS:
        raise ValueError("Unknown frozen scenario.")
    return f"pilot-{scenario}"


def run_dir(root, scenario, arm):
    if scenario not in SPECS or arm not in ("A", "B", "C", "D"):
        raise ValueError("Unallocated trial.")
    return root / scenario / arm


def safe_path(path, root):
    """Do not route the controlled command through symlinks or another cohort."""
    if not path.is_relative_to(root):
        raise ValueError("Unexpected cohort path.")
    for parent in (path, *path.parents):
        if parent == root:
            break
        if parent.is_symlink():
            raise ValueError("Symlink within controlled trial path.")


def frozen_inputs(matrix):
    manifest = read(matrix / "manifest.json")
    return manifest, {name: load_frozen_scenario(matrix, name) for name in SPECS}


def require_binding(manifest, scenario):
    entry = {
        "scenario": scenario.name,
        "evidence_sha256": digest(scenario.evidence),
        "source_snapshot_sha256": scenario.source_snapshot_sha256,
    }
    if (
        entry not in manifest["scenario_bindings"]
        or scenario.evidence["synthetic"] is not True
    ):
        raise ValueError("Scenario differs from authorized evidence.")


def prior_payload(reviewed):
    prior = StructuredDraft.model_validate(reviewed).model_dump(mode="json")
    for item in prior["suggestions"]:
        item["explanation"] = ""
        item["confidence"] = 0.0
    prior["questions"] = []
    prior["assumptions"] = []
    return prior


def scrub_reviewed_prior(prior, evidence):
    """Remove arbitrary strings not supported by the public synthetic evidence."""
    result = copy.deepcopy(prior)
    source_tables = {table["name"] for table in evidence["source"]["tables"]}
    source_columns = {
        col["name"]
        for table in evidence["source"]["tables"]
        for col in table["columns"]
    }
    target_fields = {
        (table["name"], col["name"])
        for table in evidence["target"]["tables"]
        for col in table["columns"]
    }
    rules = evidence["approved_business_requirements"]["rules"]
    approved_namespaces = {
        value for rule in rules for value in rule.get("namespaces", {}).values()
    }
    approved_enum_sources = {key for rule in rules for key in rule.get("values", {})}
    approved_enum_targets = {
        value for rule in rules for value in rule.get("values", {}).values()
    }
    redactions = 0

    def scrub(item, key, known):
        nonlocal redactions
        if item[key] is not None and item[key] not in known:
            item[key] = None
            redactions += 1

    for item in result["suggestions"]:
        if (item["target_table"], item["target_column"]) not in target_fields:
            raise ValueError("Repair contains unexpected target identifier.")
        scrub(item, "source_table", source_tables)
        for entry in item["inputs"]:
            scrub(entry, "table", source_tables)
            for key in ("column", "value_column", "foreign_key", "local_key"):
                scrub(entry, key, source_columns)
        if (
            item["namespace"] is not None
            and item["namespace"] not in approved_namespaces
        ):
            item["namespace"] = None
            redactions += 1
        if item["enum_entries"] is not None and any(
            entry["source_value"] not in approved_enum_sources
            or entry["target_value"] not in approved_enum_targets
            for entry in item["enum_entries"]
        ):
            item["enum_entries"] = None
            redactions += 1
    return result, redactions


def make_expected_request(scenario, arm, model, *, review=None, diagnostics=None):
    payload = {"evidence": scenario.evidence}
    instructions = STRUCTURED_INSTRUCTIONS + "\n" + BENCHMARK_INSTRUCTIONS
    if arm == "D":
        if review is None or not diagnostics:
            raise ValueError(
                "Repair request requires a reviewed parent with bounded diagnostics."
            )
        payload["reviewed_proposal"] = prior_payload(review["draft"])
        payload["diagnostics"] = diagnostics
        instructions += REPAIR_SUFFIX
    elif arm != "C" or review is not None or diagnostics is not None:
        raise ValueError("Unexpected initial request parameters.")
    return {
        "model": model,
        "instructions": instructions,
        "input": json.dumps(payload, sort_keys=True, separators=(",", ":")),
        "text_format": StructuredDraft,
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "store": False,
    }


def response_usage(response):
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    value = {
        key: getattr(usage, key, None)
        for key in ("input_tokens", "output_tokens", "total_tokens")
    }
    return value if budget.valid_usage(value) else None


def usage_detail(response, detail, attribute, limit):
    usage = getattr(response, "usage", None)
    count = getattr(getattr(usage, detail, None), attribute, None)
    return count if type(count) is int and 0 <= count <= limit else None


class BudgetedClient:
    """Single exact structured request, with a durable reservation before SDK invocation."""

    def __init__(
        self, root, manifest, auth, scenario, arm, sdk, *, review=None, diagnostics=None
    ):
        require_binding(manifest, scenario)
        self.root = root
        self.manifest = manifest
        self.auth = auth
        self.slot = budget.slot_name(scenario.name, arm)
        self.expected = make_expected_request(
            scenario, arm, manifest["model"], review=review, diagnostics=diagnostics
        )
        self.scenario = scenario
        self.arm = arm
        self.sdk = sdk
        self.responses = self
        self.used = False

    def parse(self, **kwargs):
        if self.used:
            raise RuntimeError("This request adapter has already been used.")
        if kwargs != self.expected or kwargs.get("store") is not False:
            raise ValueError("Request differs from authorized structured inputs.")
        self.used = True
        payload = json.loads(kwargs["input"])
        redactions = 0
        if self.arm == "D":
            payload["reviewed_proposal"], redactions = scrub_reviewed_prior(
                payload["reviewed_proposal"], self.scenario.evidence
            )
        outgoing = {
            **kwargs,
            "input": json.dumps(payload, sort_keys=True, separators=(",", ":")),
        }
        if len(outgoing["input"].encode()) > MAX_REQUEST_BYTES:
            raise ValueError("Request exceeds approved payload size.")
        request_sha = digest(
            {
                **outgoing,
                "text_format": StructuredDraft.model_json_schema(),
            }
        )
        claim = budget.claim_slot(
            self.root, self.manifest, self.auth, self.slot, request_sha
        )
        _, receipt_path = budget.ledger_paths(self.root, self.slot)
        started = perf_counter()
        usage = None
        cached_input_tokens = None
        reasoning_output_tokens = None
        reported_model = None
        status = "provider_failed"
        response = None
        try:
            response = self.sdk.responses.parse(**outgoing)
            reported = getattr(response, "model", None)
            if isinstance(reported, str) and re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", reported
            ):
                reported_model = reported
            usage = response_usage(response)
            if usage is not None:
                cached_input_tokens = usage_detail(
                    response,
                    "input_tokens_details",
                    "cached_tokens",
                    usage["input_tokens"],
                )
                reasoning_output_tokens = usage_detail(
                    response,
                    "output_tokens_details",
                    "reasoning_tokens",
                    usage["output_tokens"],
                )
            if (
                reported_model != self.manifest["model"]
                or usage is None
                or usage["output_tokens"] > MAX_OUTPUT_TOKENS
            ):
                status = "provider_contract_mismatch"
            elif response.output_parsed is None:
                status = "no_draft"
            else:
                StructuredDraft.model_validate(response.output_parsed.model_dump())
                status = "draft_returned"
        except Exception:  # noqa: BLE001
            # Never expose provider error bodies, credentials, headers or raw content.
            status = "provider_failed"
        budget.put(
            receipt_path,
            budget.signed(
                {
                    "slot": self.slot,
                    "claim_sha256": claim["claim_sha256"],
                    "requested_model": self.manifest["model"],
                    "reported_model": reported_model,
                    "status": status,
                    "usage": usage,
                    "cached_input_tokens": cached_input_tokens,
                    "reasoning_output_tokens": reasoning_output_tokens,
                    "elapsed_seconds": round(perf_counter() - started, 6),
                    "planning_payload_bytes": len(outgoing["input"].encode()),
                    "redacted_prior_parameters": redactions,
                    "finished_at_utc": budget.stamp(),
                },
                "receipt_sha256",
            ),
        )
        if status not in ("draft_returned", "no_draft"):
            raise RuntimeError(
                "Provider response unavailable or violated cohort contract."
            )
        return response


@contextmanager
def open_live_client():
    """Use only an explicit environment key, fixed OpenAI URL, no SDK/HTTP retry."""
    if os.environ.get("MIGRATO_BENCHMARK_LIVE_ENABLED") != "1":
        raise RuntimeError("Benchmark live execution is disabled.")
    key = os.environ.get("OPENAI_API_KEY")
    if not key or not key.strip():
        raise RuntimeError(
            "OPENAI_API_KEY must be set in this shell before a live request."
        )
    import httpx
    from openai import OpenAI

    with (
        httpx.Client(
            transport=httpx.HTTPTransport(retries=0),
            follow_redirects=False,
            trust_env=False,
            timeout=budget.TIMEOUT_SECONDS,
        ) as http_client,
        OpenAI(
            api_key=key,
            base_url="https://api.openai.com/v1",
            max_retries=0,
            timeout=budget.TIMEOUT_SECONDS,
            http_client=http_client,
        ) as sdk,
    ):
        yield sdk


def check_paid_session(root, manifest, auth, scenario, session):
    arm = session["arm"]
    check_session(scenario, session, manifest["matrix_sha256"])
    if (
        arm not in ("C", "D")
        or session["trial_id"] != trial_id(scenario.name)
        or session["attempt_directory"] != str((root / "attempts").resolve())
    ):
        raise ValueError("Paid session is outside the cohort.")
    slot = budget.slot_name(scenario.name, arm)
    claim_path, receipt_path = budget.ledger_paths(root, slot)
    claim, receipt = read(claim_path), read(receipt_path)
    budget.verify(claim, "claim_sha256")
    budget.verify(receipt, "receipt_sha256")
    pp = session["initial"]["provider"]
    ready = receipt["status"] == "draft_returned"
    # A provider failure can retain measured usage in the ledger even when the
    # runner saw a sanitized exception; never invent usage in the runner.
    if (
        claim["slot"] != slot
        or claim["cohort_sha256"] != manifest["cohort_sha256"]
        or claim["authorization_sha256"] != auth["authorization_sha256"]
        or receipt["claim_sha256"] != claim["claim_sha256"]
        or receipt["slot"] != slot
        or pp["requested_model"] != manifest["model"]
        or pp["invocations_attempted"] != 1
        or (session["initial"]["status"] == "draft_ready") != ready
        or (
            ready
            and (
                pp["usage"] != receipt["usage"]
                or pp["reported_model"] != receipt["reported_model"]
            )
        )
    ):
        raise ValueError("Session differs from paid attempt evidence.")


def save_session(path, scenario, session, review):
    path.mkdir(parents=True, exist_ok=False)
    budget.put(path / "evidence.json", scenario.evidence)
    budget.put(path / "session.json", session)
    budget.put(path / "review.json", review)


def ensure_new(path):
    if path.exists() or path.is_symlink():
        raise FileExistsError("Trial path exists; do not repeat an attempt.")


def prepare_c(root, manifest, auth, scenario, sdk_factory):
    path = run_dir(root, scenario.name, "C")
    ensure_new(path)
    require_binding(manifest, scenario)
    slot = budget.slot_name(scenario.name, "C")
    claim, _receipt = budget.ledger_paths(root, slot)
    ensure_new(claim)
    ensure_new(
        root / "attempts" / f"{scenario.name}.{trial_id(scenario.name)}.C.attempt.json"
    )
    if budget.ledger_status(root, manifest)[
        "blocked_by_unresolved_or_mismatched_attempts"
    ]:
        raise RuntimeError("An earlier provider outcome is unresolved. Stop.")
    with sdk_factory() as sdk:
        adapter = BudgetedClient(root, manifest, auth, scenario, "C", sdk)
        session, review = create_session(
            scenario,
            "C",
            trial_id(scenario.name),
            matrix_sha256=manifest["matrix_sha256"],
            client=adapter,
            model=manifest["model"],
            attempt_dir=root / "attempts",
        )
    check_paid_session(root, manifest, auth, scenario, session)
    save_session(path, scenario, session, review)
    return session


def captured_review(root, manifest, scenario, arm):
    path = run_dir(root, scenario.name, arm)
    session = read(path / "session.json")
    evidence = read(path / "evidence.json")
    if session["arm"] != arm or session["trial_id"] != trial_id(scenario.name):
        raise ValueError("Captured session is not a scheduled pilot slot.")
    packet = review_packet(
        scenario, session, evidence, manifest["matrix_sha256"], "pilot"
    )
    if read(path / "review.json") != packet["template"]:
        raise ValueError("Original review template changed.")
    envelope = read(path / "review_submission.json")
    receipt = envelope["receipt"]
    if envelope["purpose"] != "pilot" or envelope["receipt_sha256"] != digest(receipt):
        raise ValueError("Captured pilot receipt changed.")
    return session, verify_receipt(scenario, session, packet, receipt)


def require_baselines_captured(root, manifest, auth, scenarios):
    """All nine reviews are recorded before feedback can be used in any D slot."""
    for scenario in scenarios.values():
        require_binding(manifest, scenario)
        for arm in ("A", "B", "C"):
            session, _review = captured_review(root, manifest, scenario, arm)
            if arm == "C":
                check_paid_session(root, manifest, auth, scenario, session)


def prepare_d(root, manifest, auth, scenario, scenarios, sdk_factory):
    path = run_dir(root, scenario.name, "D")
    ensure_new(path)
    require_baselines_captured(root, manifest, auth, scenarios)
    c_session, c_review = captured_review(root, manifest, scenario, "C")
    c_result_path = run_dir(root, scenario.name, "C") / "result.json"
    c_result = read(c_result_path)
    recomputed = finalize_trial(
        scenario,
        c_session,
        c_review,
        matrix_sha256=manifest["matrix_sha256"],
        completed_at=c_result["completed_at_utc"],
    )
    if recomputed != c_result:
        raise ValueError(
            "C result differs from the independent captured-review replay."
        )
    # Passing and ineligible parents require neither an API key nor SDK client.
    if c_result["status"] == "passed" or c_result["failure_stage"] not in (
        "compilation",
        "verification",
    ):
        outcome = prepare_repair(
            scenario,
            c_session,
            c_review,
            c_result,
            matrix_sha256=manifest["matrix_sha256"],
            client=None,
        )
        path.mkdir(parents=True, exist_ok=False)
        budget.put(path / "disposition.json", outcome)
        return outcome
    diagnostics = bounded_diagnostics(c_result, scenario.evidence["target"])
    if not diagnostics:
        raise ValueError("No safe diagnostic available for repair.")
    claim, _receipt = budget.ledger_paths(root, budget.slot_name(scenario.name, "D"))
    ensure_new(claim)
    ensure_new(
        root / "attempts" / f"{scenario.name}.{trial_id(scenario.name)}.D.attempt.json"
    )
    if budget.ledger_status(root, manifest)[
        "blocked_by_unresolved_or_mismatched_attempts"
    ]:
        raise RuntimeError("An earlier provider outcome is unresolved. Stop.")
    with sdk_factory() as sdk:
        adapter = BudgetedClient(
            root,
            manifest,
            auth,
            scenario,
            "D",
            sdk,
            review=c_review,
            diagnostics=diagnostics,
        )
        outcome = prepare_repair(
            scenario,
            c_session,
            c_review,
            c_result,
            matrix_sha256=manifest["matrix_sha256"],
            client=adapter,
        )
    if outcome["disposition"] != "repair_draft":
        raise ValueError("Repair eligibility changed.")
    check_paid_session(root, manifest, auth, scenario, outcome["session"])
    save_session(path, scenario, outcome["session"], outcome["review"])
    return {
        "disposition": outcome["disposition"],
        "session_sha256": outcome["session"]["session_sha256"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=("inspect", "init", "status", "authorize", "prepare-c", "prepare-d"),
    )
    parser.add_argument("--model")
    parser.add_argument("--scenario", choices=tuple(SPECS))
    parser.add_argument("--cohort-sha256")
    parser.add_argument("--authorization-sha256")
    parser.add_argument("--confirm")
    args = parser.parse_args()
    safe_path(MATRIX, ROOT)
    safe_path(COHORT, ROOT)

    if args.action in ("inspect", "init"):
        if not args.model or any(
            (args.scenario, args.cohort_sha256, args.authorization_sha256, args.confirm)
        ):
            parser.error("Inspect/init require only an explicit --model.")
        matrix_manifest, scenarios = frozen_inputs(MATRIX)
        if args.action == "inspect":
            manifest = budget.build_manifest(matrix_manifest, args.model)
            report = {
                "mode": "offline_inspection",
                "proposed_cohort": manifest,
                "authorized": False,
            }
        else:
            manifest = budget.init_cohort(COHORT, matrix_manifest, args.model)
            report = {
                "mode": "initialized_without_authorization",
                "cohort": manifest,
                "authorized": False,
            }
        for scenario in scenarios.values():
            require_binding(manifest, scenario)
        print(json.dumps(report, indent=2))
        print("No credentials read, provider requests or destination writes.")
        return

    if args.model is not None:
        parser.error("Model is frozen at initialization.")
    matrix_manifest = read(MATRIX / "manifest.json")
    manifest = read(COHORT / "cohort.json")
    budget.validate_manifest(manifest, matrix_manifest)
    with budget.exclusive(COHORT):
        if args.action == "status":
            if any(
                (
                    args.scenario,
                    args.cohort_sha256,
                    args.authorization_sha256,
                    args.confirm,
                )
            ):
                parser.error("Status takes no additional arguments.")
            auth_path = COHORT / "authorization.json"
            auth = read(auth_path) if auth_path.exists() else None
            if auth is not None:
                budget.load_authorization(
                    COHORT, manifest, auth["authorization_sha256"]
                )
            print(
                json.dumps(
                    {
                        "cohort_sha256": manifest["cohort_sha256"],
                        "authorization_sha256": auth["authorization_sha256"]
                        if auth
                        else None,
                        "authorized": auth is not None,
                        "ledger": budget.ledger_status(COHORT, manifest),
                    },
                    indent=2,
                )
            )
            print("No credentials read or provider requests.")
        elif args.action == "authorize":
            if args.scenario or args.authorization_sha256:
                parser.error("Authorize takes only cohort digest and explicit phrase.")
            auth = budget.authorize(
                COHORT,
                manifest,
                confirmed_digest=args.cohort_sha256,
                phrase=args.confirm,
            )
            print(json.dumps(auth, indent=2))
            print("Authorization recorded; no provider requests.")
        else:
            if not args.scenario or not args.authorization_sha256 or args.cohort_sha256:
                parser.error(
                    "A live slot needs scenario and exact authorization digest."
                )
            if args.confirm != budget.REQUEST_PHRASE:
                raise ValueError(
                    "Separate explicit confirmation required for the selected slot."
                )
            auth = budget.load_authorization(
                COHORT, manifest, args.authorization_sha256
            )
            if os.environ.get("MIGRATO_BENCHMARK_LIVE_ENABLED") != "1":
                raise RuntimeError("Benchmark live execution is disabled.")
            actual_matrix, scenarios = frozen_inputs(MATRIX)
            if actual_matrix != matrix_manifest:
                raise ValueError("Matrix changed during preparation.")
            for name in SPECS:
                for arm in ("A", "B", "C", "D"):
                    safe_path(run_dir(COHORT, name, arm), ROOT)
            safe_path(COHORT / "attempts", ROOT)
            scenario = scenarios[args.scenario]
            if args.action == "prepare-c":
                session = prepare_c(COHORT, manifest, auth, scenario, open_live_client)
                report = {
                    "arm": "C",
                    "status": session["initial"]["status"],
                    "session_sha256": session["session_sha256"],
                }
            else:
                outcome = prepare_d(
                    COHORT, manifest, auth, scenario, scenarios, open_live_client
                )
                report = {"arm": "D", "disposition": outcome["disposition"]}
            print(json.dumps(report, indent=2))
            print("Trial directory:", run_dir(COHORT, args.scenario, report["arm"]))
            print(
                "No destination writes. Inspect review and ledger; never retry a claimed slot."
            )


if __name__ == "__main__":
    main()
