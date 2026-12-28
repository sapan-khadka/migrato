"""Budget and provider adapter regressions; every provider invocation is mocked."""

import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_experiment_runner_v1 import fixture_draft, rows

from backend.migrato.ai.structured import StructuredDraft
from benchmarks import live_budget_v1 as budget
from benchmarks import live_trials_v1 as live
from benchmarks.experiment_runner_v1 import create_session, finalize_trial, read
from benchmarks.review_session_v1 import review_packet
from benchmarks.scenarios_v1 import SPECS, build_scenario, digest


class MockSDK:
    def __init__(self, draft, *, model="mock-model", usage=(100, 200, 300)):
        self.responses = self
        self.draft = draft
        self.model = model
        self.usage = usage
        self.calls = []
        self.fail = False

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("SECRET mocked provider error")
        usage = (
            SimpleNamespace(
                input_tokens=self.usage[0],
                output_tokens=self.usage[1],
                total_tokens=self.usage[2],
            )
            if self.usage is not None
            else None
        )
        return SimpleNamespace(
            model=self.model,
            usage=usage,
            output_parsed=StructuredDraft.model_validate(self.draft)
            if self.draft is not None
            else None,
        )


class LiveTrialTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "cohort"
        self.scenarios = {name: build_scenario(name, rows()) for name in SPECS}
        self.scenario = self.scenarios["parking_alias_v1"]
        self.matrix = {
            "version": "scenario_matrix_v1",
            "synthetic": True,
            "live_api_requests": 0,
            "destination_writes": 0,
            "scenarios": [
                {
                    "scenario": s.name,
                    "evidence_sha256": digest(s.evidence),
                    "source_snapshot_sha256": s.source_snapshot_sha256,
                }
                for s in self.scenarios.values()
            ],
        }
        self.matrix["matrix_sha256"] = digest(self.matrix)
        self.manifest = budget.init_cohort(self.root, self.matrix, "mock-model")
        self.sdk = MockSDK(fixture_draft(self.scenario))

    def authorized(self):
        return budget.authorize(
            self.root,
            self.manifest,
            confirmed_digest=self.manifest["cohort_sha256"],
            phrase=budget.AUTHORIZATION_PHRASE,
        )

    def adapter(self, auth, *, arm="C", scenario=None, sdk=None, **kwargs):
        return live.BudgetedClient(
            self.root,
            self.manifest,
            auth,
            scenario or self.scenario,
            arm,
            sdk or self.sdk,
            **kwargs,
        )

    @contextmanager
    def sdk_factory(self):
        yield self.sdk

    def test_inspection_and_authorization_no_provider_calls(self):
        self.assertFalse((self.root / "authorization.json").exists())
        self.assertEqual(self.manifest["max_provider_invocations"], 6)
        self.assertEqual(self.manifest["max_reserved_output_tokens"], 96000)
        self.assertFalse(self.manifest["monetary_cap_enforced"])
        budget.validate_manifest(self.manifest, self.matrix)
        with self.assertRaises(ValueError):
            budget.authorize(
                self.root,
                self.manifest,
                confirmed_digest="bad",
                phrase=budget.AUTHORIZATION_PHRASE,
            )
        auth = self.authorized()
        self.assertEqual(
            budget.load_authorization(
                self.root, self.manifest, auth["authorization_sha256"]
            ),
            auth,
        )
        self.assertEqual(self.sdk.calls, [])
        with self.assertRaises(FileExistsError):
            self.authorized()

    def test_no_authorization_no_invocation(self):
        with self.assertRaises(ValueError):
            budget.load_authorization(self.root, self.manifest, "bad")
        adapter = self.adapter(
            {"authorization_sha256": "bad", "authorized_slots": list(budget.SLOTS)}
        )
        with self.assertRaises(ValueError):
            adapter.parse(**adapter.expected)
        self.assertEqual(self.sdk.calls, [])
        self.assertEqual(
            budget.ledger_status(self.root, self.manifest)["claimed_slots"], 0
        )

    def test_tampering_cohort_rejected_even_with_recomputed_digest(self):
        changed = {**self.manifest, "max_provider_invocations": 7}
        changed.pop("cohort_sha256")
        changed["cohort_sha256"] = digest(changed)
        with self.assertRaises(ValueError):
            budget.validate_manifest(changed, self.matrix)

    def test_exact_request_and_no_duplicate_across_instances(self):
        auth = self.authorized()
        a = self.adapter(auth)
        a.parse(**a.expected)
        self.assertEqual(len(self.sdk.calls), 1)
        request = self.sdk.calls[0]
        self.assertEqual(
            json.loads(request["input"]), {"evidence": self.scenario.evidence}
        )
        self.assertFalse(request["store"])
        self.assertEqual(request["max_output_tokens"], 16000)
        with self.assertRaises(RuntimeError):
            a.parse(**a.expected)
        second = self.adapter(auth)
        with self.assertRaises(FileExistsError):
            second.parse(**second.expected)
        self.assertEqual(len(self.sdk.calls), 1)
        result = budget.ledger_status(self.root, self.manifest)
        self.assertEqual(result["claimed_slots"], 1)
        self.assertEqual(result["known_usage"]["total_tokens"], 300)

    def test_wrong_input_model_or_store_cannot_claim(self):
        auth = self.authorized()
        for key, value in (
            ("model", "other"),
            ("store", True),
            ("input", "{}"),
            ("max_output_tokens", 17000),
        ):
            with self.subTest(key=key):
                a = self.adapter(auth)
                with self.assertRaises(ValueError):
                    a.parse(**{**a.expected, key: value})
        self.assertEqual(self.sdk.calls, [])
        self.assertEqual(
            budget.ledger_status(self.root, self.manifest)["claimed_slots"], 0
        )

    def test_six_fixed_slots_no_seventh(self):
        auth = self.authorized()
        for scenario in self.scenarios.values():
            for arm in ("C", "D"):
                kwargs = {}
                if arm == "D":
                    kwargs = {
                        "review": {"draft": fixture_draft(scenario)},
                        "diagnostics": [
                            {"stage": "compilation", "code": "PLAN_COMPILATION_FAILED"}
                        ],
                    }
                mock = MockSDK(fixture_draft(scenario))
                a = self.adapter(auth, arm=arm, scenario=scenario, sdk=mock, **kwargs)
                a.parse(**a.expected)
                self.assertEqual(len(mock.calls), 1)
        status = budget.ledger_status(self.root, self.manifest)
        self.assertEqual(status["claimed_slots"], 6)
        self.assertEqual(status["unused_slots"], 0)
        self.assertEqual(status["reserved_output_tokens"], 96000)
        self.assertEqual(status["known_usage"]["total_tokens"], 1800)
        with self.assertRaises(RuntimeError):
            budget.claim_slot(self.root, self.manifest, auth, budget.SLOTS[0], "fake")
        with self.assertRaises(ValueError):
            budget.slot_name(self.scenario.name, "E")

    def test_provider_failure_persists_and_stops_all_later_calls(self):
        auth = self.authorized()
        self.sdk.fail = True
        a = self.adapter(auth)
        with self.assertRaisesRegex(RuntimeError, "Provider response unavailable"):
            a.parse(**a.expected)
        receipt = read(budget.ledger_paths(self.root, a.slot)[1])
        self.assertNotIn("SECRET", json.dumps(receipt))
        self.assertIsNone(receipt["usage"])
        self.assertEqual(receipt["status"], "provider_failed")
        self.assertEqual(
            budget.ledger_status(self.root, self.manifest)[
                "blocked_by_unresolved_or_mismatched_attempts"
            ],
            [a.slot],
        )
        another = self.adapter(auth, scenario=self.scenarios["parking_codes_v1"])
        with self.assertRaises(RuntimeError):
            another.parse(**another.expected)
        self.assertEqual(len(self.sdk.calls), 1)

    def test_crash_claim_without_receipt_stops_cohort(self):
        auth = self.authorized()
        budget.claim_slot(self.root, self.manifest, auth, budget.SLOTS[0], "request")
        a = self.adapter(auth, scenario=self.scenarios["parking_codes_v1"])
        with self.assertRaises(RuntimeError):
            a.parse(**a.expected)
        self.assertEqual(self.sdk.calls, [])

    def test_unexpected_model_or_unknown_usage_fail_closed(self):
        auth = self.authorized()
        self.sdk.model = "other-model"
        a = self.adapter(auth)
        with self.assertRaises(RuntimeError):
            a.parse(**a.expected)
        receipt = read(budget.ledger_paths(self.root, a.slot)[1])
        self.assertEqual(receipt["status"], "provider_contract_mismatch")
        self.assertEqual(receipt["reported_model"], "other-model")
        self.assertEqual(receipt["usage"]["total_tokens"], 300)

    def test_output_usage_above_cap_is_not_a_success(self):
        auth = self.authorized()
        self.sdk.usage = (100, 16001, 16101)
        a = self.adapter(auth)
        with self.assertRaises(RuntimeError):
            a.parse(**a.expected)
        self.assertEqual(
            budget.ledger_status(self.root, self.manifest)[
                "blocked_by_unresolved_or_mismatched_attempts"
            ],
            [a.slot],
        )

    def test_no_draft_with_known_usage_retains_attempt(self):
        auth = self.authorized()
        self.sdk.draft = None
        a = self.adapter(auth)
        self.assertIsNone(a.parse(**a.expected).output_parsed)
        receipt = read(budget.ledger_paths(self.root, a.slot)[1])
        self.assertEqual(receipt["status"], "no_draft")
        self.assertEqual(
            budget.ledger_status(self.root, self.manifest)[
                "blocked_by_unresolved_or_mismatched_attempts"
            ],
            [],
        )

    def test_repair_redacts_unapproved_free_text_and_keeps_evidence(self):
        auth = self.authorized()
        initial = self.adapter(auth)
        initial.parse(**initial.expected)
        draft = fixture_draft(self.scenario)
        draft["suggestions"][0]["namespace"] = "private-namespace"
        draft["suggestions"][0]["explanation"] = "private-explanation"
        draft["suggestions"][0]["source_table"] = "private-table"
        a = self.adapter(
            auth,
            arm="D",
            review={"draft": draft},
            diagnostics=[{"stage": "compilation", "code": "PLAN_COMPILATION_FAILED"}],
        )
        a.parse(**a.expected)
        sent = self.sdk.calls[-1]["input"]
        self.assertNotIn("private-", sent)
        self.assertEqual(json.loads(sent)["evidence"], self.scenario.evidence)
        self.assertEqual(draft["suggestions"][0]["namespace"], "private-namespace")
        self.assertGreater(
            read(budget.ledger_paths(self.root, a.slot)[1])[
                "redacted_prior_parameters"
            ],
            0,
        )

    def test_c_session_uses_exact_slot_and_can_be_reviewed(self):
        auth = self.authorized()
        session = live.prepare_c(
            self.root, self.manifest, auth, self.scenario, self.sdk_factory
        )
        self.assertEqual(session["initial"]["status"], "draft_ready")
        path = live.run_dir(self.root, self.scenario.name, "C")
        self.assertEqual(read(path / "session.json"), session)
        self.assertFalse(read(path / "review.json")["confirmed"])
        with self.assertRaises(FileExistsError):
            live.prepare_c(
                self.root, self.manifest, auth, self.scenario, self.sdk_factory
            )
        self.assertEqual(len(self.sdk.calls), 1)

    def test_failed_c_session_retained(self):
        auth = self.authorized()
        self.sdk.fail = True
        session = live.prepare_c(
            self.root, self.manifest, auth, self.scenario, self.sdk_factory
        )
        self.assertEqual(session["initial"]["status"], "provider_failed")
        self.assertTrue(
            (live.run_dir(self.root, self.scenario.name, "C") / "review.json").exists()
        )
        self.assertEqual(len(self.sdk.calls), 1)

    def test_d_requires_all_nine_captured_baselines(self):
        auth = self.authorized()
        with self.assertRaises(FileNotFoundError):
            live.prepare_d(
                self.root,
                self.manifest,
                auth,
                self.scenario,
                self.scenarios,
                self.sdk_factory,
            )
        self.assertEqual(self.sdk.calls, [])

    def test_no_repair_needed_never_constructs_sdk(self):
        auth = self.authorized()
        parent = {
            "completed_at_utc": "2026-01-01T00:00:00+00:00",
            "status": "passed",
            "failure_stage": None,
            "result_sha256": "parent",
        }
        path = live.run_dir(self.root, self.scenario.name, "C")
        path.mkdir(parents=True)
        budget.put(path / "result.json", parent)
        with (
            patch.object(live, "require_baselines_captured"),
            patch.object(live, "captured_review", return_value=({}, {})),
            patch.object(live, "finalize_trial", return_value=parent),
            patch.object(
                live, "prepare_repair", return_value={"disposition": "no_repair_needed"}
            ) as repair,
        ):
            outcome = live.prepare_d(
                self.root,
                self.manifest,
                auth,
                self.scenario,
                self.scenarios,
                self.sdk_factory,
            )
        self.assertEqual(outcome["disposition"], "no_repair_needed")
        self.assertIsNone(repair.call_args.kwargs["client"])
        self.assertEqual(self.sdk.calls, [])

    def test_lock_rejects_overlapping_operations(self):
        with (
            budget.exclusive(self.root),
            self.assertRaises(RuntimeError),
            budget.exclusive(self.root),
        ):
            pass

    def test_live_client_disabled_before_sdk_import_or_key_read(self):
        with (
            patch.dict("os.environ", {}, clear=True),
            self.assertRaisesRegex(RuntimeError, "disabled"),
            live.open_live_client(),
        ):
            pass

    def test_live_client_requires_key(self):
        with (
            patch.dict(
                "os.environ", {"MIGRATO_BENCHMARK_LIVE_ENABLED": "1"}, clear=True
            ),
            self.assertRaisesRegex(RuntimeError, "OPENAI_API_KEY"),
            live.open_live_client(),
        ):
            pass

    def capture_pending(self, scenario, session, review, arm):
        packet = review_packet(
            scenario,
            session,
            scenario.evidence,
            self.manifest["matrix_sha256"],
            "pilot",
        )
        by_key = {
            (item["target_table"], item["target_column"]): item
            for item in review["draft"]["suggestions"]
        }
        review["draft"]["suggestions"] = [
            by_key[(table["name"], col["name"])]
            for table in scenario.evidence["target"]["tables"]
            for col in table["columns"]
        ]
        review.update(
            status="submitted",
            confirmed=True,
            reviewer="mock-reviewer",
            human_active_seconds=1.0,
            human_interventions=0,
        )
        # Resolve nothing. Any conventional questions are retained.
        receipt = {
            "version": packet["version"],
            "packet_sha256": packet["packet_sha256"],
            "review": review,
            "measurement": {
                "method": "visible_running_monotonic_browser_v1",
                "visible_review_ms": 1000,
                "structural_edit_events": 0,
                "field_confirmation_events": 0,
                "question_resolution_events": 0,
                "coverage_acknowledged": False,
                "resolution_notes": [],
                "started_at_utc": "2026-01-01T00:00:00+00:00",
                "finished_at_utc": "2026-01-01T00:00:02+00:00",
                "pause_events": 0,
            },
        }
        path = live.run_dir(self.root, scenario.name, arm)
        budget.put(
            path / "review_submission.json",
            {
                "purpose": "pilot",
                "receipt": receipt,
                "receipt_sha256": digest(receipt),
            },
        )
        return review

    def test_complete_mocked_c_to_d_replay(self):
        auth = self.authorized()
        selected_result = None
        for scenario in self.scenarios.values():
            for arm in ("A", "B", "C"):
                if arm == "C":
                    self.sdk.draft = fixture_draft(scenario)
                    session = live.prepare_c(
                        self.root, self.manifest, auth, scenario, self.sdk_factory
                    )
                    review = read(
                        live.run_dir(self.root, scenario.name, arm) / "review.json"
                    )
                else:
                    session, review = create_session(
                        scenario,
                        arm,
                        live.trial_id(scenario.name),
                        matrix_sha256=self.manifest["matrix_sha256"],
                    )
                    live.save_session(
                        live.run_dir(self.root, scenario.name, arm),
                        scenario,
                        session,
                        review,
                    )
                review = self.capture_pending(scenario, session, review, arm)
                if arm == "C" and scenario.name == self.scenario.name:
                    selected_result = finalize_trial(
                        scenario,
                        session,
                        review,
                        matrix_sha256=self.manifest["matrix_sha256"],
                    )
                    budget.put(
                        live.run_dir(self.root, scenario.name, arm) / "result.json",
                        selected_result,
                    )
        self.assertEqual(selected_result["failure_stage"], "compilation")
        self.sdk.draft = fixture_draft(self.scenario)
        outcome = live.prepare_d(
            self.root,
            self.manifest,
            auth,
            self.scenario,
            self.scenarios,
            self.sdk_factory,
        )
        self.assertEqual(outcome["disposition"], "repair_draft")
        self.assertEqual(len(self.sdk.calls), 4)
        payload = json.loads(self.sdk.calls[-1]["input"])
        self.assertEqual(payload["evidence"], self.scenario.evidence)
        self.assertTrue(payload["diagnostics"])
        self.assertNotIn("reference_plan", payload)
        session = read(
            live.run_dir(self.root, self.scenario.name, "D") / "session.json"
        )
        self.assertEqual(
            session["parent"]["result_sha256"], selected_result["result_sha256"]
        )

    def test_client_configuration_uses_no_retry_no_redirect_fixed_endpoint(self):
        import sys
        from unittest.mock import MagicMock

        fake_openai = SimpleNamespace(OpenAI=MagicMock())
        fake_httpx = SimpleNamespace(Client=MagicMock(), HTTPTransport=MagicMock())
        with (
            patch.dict(sys.modules, {"httpx": fake_httpx, "openai": fake_openai}),
            patch.dict(
                "os.environ",
                {
                    "MIGRATO_BENCHMARK_LIVE_ENABLED": "1",
                    "OPENAI_API_KEY": "mock-key",
                    "OPENAI_BASE_URL": "https://example.invalid",
                },
                clear=True,
            ),
            live.open_live_client(),
        ):
            pass
        self.assertEqual(fake_httpx.HTTPTransport.call_args.kwargs["retries"], 0)
        self.assertFalse(fake_httpx.Client.call_args.kwargs["follow_redirects"])
        self.assertFalse(fake_httpx.Client.call_args.kwargs["trust_env"])
        self.assertEqual(fake_openai.OpenAI.call_args.kwargs["max_retries"], 0)
        self.assertEqual(
            fake_openai.OpenAI.call_args.kwargs["base_url"], "https://api.openai.com/v1"
        )

    def test_unknown_usage_stops_after_attempt(self):
        auth = self.authorized()
        self.sdk.usage = None
        a = self.adapter(auth)
        with self.assertRaises(RuntimeError):
            a.parse(**a.expected)
        status = budget.ledger_status(self.root, self.manifest)
        self.assertEqual(
            status["blocked_by_unresolved_or_mismatched_attempts"], [a.slot]
        )
        self.assertEqual(status["claimed_slots"], 1)

    def test_optional_usage_details_are_bounded_and_unknown_remains_null(self):
        response = SimpleNamespace(
            usage=SimpleNamespace(
                input_tokens_details=SimpleNamespace(cached_tokens=40),
                output_tokens_details=SimpleNamespace(reasoning_tokens=30),
            )
        )
        self.assertEqual(
            live.usage_detail(response, "input_tokens_details", "cached_tokens", 100),
            40,
        )
        self.assertEqual(
            live.usage_detail(
                response, "output_tokens_details", "reasoning_tokens", 200
            ),
            30,
        )
        self.assertIsNone(
            live.usage_detail(response, "input_tokens_details", "cached_tokens", 20)
        )
        self.assertIsNone(live.usage_detail(response, "missing", "cached_tokens", 100))

    def test_d_slot_cannot_be_claimed_without_matching_c(self):
        auth = self.authorized()
        draft = fixture_draft(self.scenario)
        adapter = self.adapter(
            auth,
            arm="D",
            review={"draft": draft},
            diagnostics=[{"stage": "compilation", "code": "PLAN_COMPILATION_FAILED"}],
        )
        with self.assertRaisesRegex(ValueError, "matching initial paid draft"):
            adapter.parse(**adapter.expected)
        self.assertEqual(self.sdk.calls, [])
