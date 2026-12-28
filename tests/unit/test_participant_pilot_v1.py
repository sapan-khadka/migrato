"""Study orchestration: synthetic fixtures and injected mock SDK only."""

import copy
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from test_experiment_runner_v1 import fixture_draft, rows
from test_live_trials_v1 import MockSDK

from benchmarks import live_budget_v1 as budget
from benchmarks import participant_pilot_v1 as pilot
from benchmarks.experiment_runner_v1 import read, save
from benchmarks.review_session_v1 import VERSION
from benchmarks.scenarios_v1 import SPECS, build_scenario, digest


class ParticipantPilotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / "study"
        self.matrix_dir = self.base / "matrix"
        self.matrix_dir.mkdir()
        self.scenarios = {name: build_scenario(name, rows()) for name in SPECS}
        self.matrix = budget.signed(
            {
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
            },
            "matrix_sha256",
        )
        save(self.matrix_dir / "manifest.json", self.matrix)
        with patch.object(
            pilot.live, "frozen_inputs", return_value=(self.matrix, self.scenarios)
        ):
            self.study = pilot.init(self.root, self.matrix_dir, "mock-model")
        self.cohort, _, _ = pilot.validate(self.root, self.matrix_dir)
        self.calls = []

    def enroll(self, person):
        pilot.enroll(self.root, self.study, person, pilot.ENROLL_PHRASE)

    def authorize(self):
        return pilot.authorize(
            self.root,
            self.cohort,
            self.study,
            self.study["study_sha256"],
            pilot.AUTH_PHRASE,
        )

    def prepare(self, item):
        if item["arm"] == "C":
            sdk = MockSDK(fixture_draft(self.scenarios[item["scenario"]]))

            @contextmanager
            def factory():
                self.calls.append(sdk)
                yield sdk

            extra = {"confirm": budget.REQUEST_PHRASE, "sdk_factory": factory}
        else:
            extra = {}
        return pilot.prepare(
            self.root, self.cohort, self.study, item, self.scenarios, **extra
        )

    def make_receipt(self, item, *, status="aborted", ms=1500, reviewer=None):
        s = self.scenarios[item["scenario"]]
        _, packet, _ = pilot.release_record(self.root, self.cohort, self.study, item, s)
        review = copy.deepcopy(packet["template"])
        # Match the UI's canonical destination-field ordering.
        keyed = {
            (i["target_table"], i["target_column"]): i
            for i in review["draft"]["suggestions"]
        }
        review["draft"]["suggestions"] = [
            keyed[(table["name"], col["name"])]
            for table in s.evidence["target"]["tables"]
            for col in table["columns"]
        ]
        review.update(
            reviewer=reviewer or item["participant"],
            confirmed=True,
            status=status,
            human_active_seconds=ms / 1000,
            human_interventions=0,
            abort_reason="Development test only." if status == "aborted" else None,
        )
        return {
            "version": VERSION,
            "packet_sha256": packet["packet_sha256"],
            "review": review,
            "measurement": {
                "method": "visible_running_monotonic_browser_v1",
                "visible_review_ms": ms,
                "structural_edit_events": 0,
                "field_confirmation_events": 0,
                "question_resolution_events": 0,
                "coverage_acknowledged": False,
                "resolution_notes": [],
                "started_at_utc": "2026-01-01T00:00:00+00:00",
                "finished_at_utc": "2026-01-01T02:00:00+00:00",
                "pause_events": 0,
            },
        }

    def capture(self, item, receipt=None):
        file = self.base / "test-receipt.json"
        file.unlink(missing_ok=True)
        save(file, receipt or self.make_receipt(item))
        return pilot.capture(
            self.root,
            self.cohort,
            self.study,
            item,
            self.scenarios[item["scenario"]],
            file,
            "recorded",
            "none_reported",
        )

    def close(self, phrase):
        ledger = pilot.validate(self.root, self.matrix_dir)[2]
        return pilot.close_and_report(
            self.root, self.cohort, self.study, ledger, self.scenarios, phrase
        )

    def test_balanced_schedule(self):
        items = pilot.assignments()
        self.assertEqual(len(items), 9)
        self.assertEqual(len({(i["scenario"], i["arm"]) for i in items}), 9)
        for period in (1, 2, 3):
            group = [i for i in items if i["period"] == period]
            self.assertEqual({i["arm"] for i in group}, set("ABC"))
            self.assertEqual({i["scenario"] for i in group}, set(SPECS))
        for person in pilot.PARTICIPANTS:
            group = [i for i in items if i["participant"] == person]
            self.assertEqual({i["arm"] for i in group}, set("ABC"))
            self.assertEqual({i["scenario"] for i in group}, set(SPECS))

    def test_no_enrollment_or_out_of_order_release(self):
        first = pilot.assignment("reviewer-02", 1)
        with self.assertRaises(ValueError):
            self.prepare(first)
        self.enroll("reviewer-02")
        with self.assertRaises(FileNotFoundError):
            self.prepare(pilot.assignment("reviewer-02", 2))
        page = self.prepare(first)
        self.assertTrue(page.is_file())
        with self.assertRaises(FileExistsError):
            self.prepare(first)
        self.assertFalse((self.root / "report").exists())
        self.assertEqual(self.calls, [])

    def test_wrong_reviewer_and_packet_are_rejected(self):
        self.enroll("reviewer-02")
        item = pilot.assignment("reviewer-02", 1)
        self.prepare(item)
        with self.assertRaises(ValueError):
            self.capture(item, self.make_receipt(item, reviewer="reviewer-03"))
        wrong = self.make_receipt(item)
        wrong["packet_sha256"] = "wrong"
        with self.assertRaises(ValueError):
            self.capture(item, wrong)
        self.assertFalse(
            (pilot.path_for(self.root, item) / "review_submission.json").exists()
        )
        self.capture(item)
        with self.assertRaises(FileExistsError):
            self.capture(item)

    def test_overrun_retained_and_no_early_evaluation(self):
        self.enroll("reviewer-02")
        item = pilot.assignment("reviewer-02", 1)
        self.prepare(item)
        with patch.object(
            pilot, "finalize_trial", side_effect=AssertionError("evaluated early")
        ):
            output = self.capture(item, self.make_receipt(item, ms=1801000))
        self.assertTrue(output["time_limit_exceeded"])
        with self.assertRaises(ValueError):
            self.close(pilot.CLOSE_PHRASE)
        report = self.close(pilot.EARLY_PHRASE)
        self.assertEqual(report["captured_count"], 1)
        self.assertEqual(report["by_arm"]["A"]["aborted"], 1)
        self.assertEqual(report["by_arm"]["A"]["not_captured"], 2)
        self.assertIsNone(report["rows"][0]["confirmed_correct_fields"])
        self.assertEqual(report["by_arm"]["A"]["time_limit_exceeded"], 1)
        self.assertTrue((self.root / "report" / "trials.csv").is_file())
        self.assertTrue((self.root / "report" / "dashboard.html").is_file())
        with self.assertRaises(ValueError):
            self.prepare(pilot.assignment("reviewer-02", 2))

    def test_paid_slot_requires_explicit_authorization_and_confirmation(self):
        person = "reviewer-04"
        self.enroll(person)
        item = pilot.assignment(person, 1)
        with self.assertRaises(FileNotFoundError):
            self.prepare(item)
        self.assertEqual(self.calls, [])
        self.authorize()
        with self.assertRaises(ValueError):
            pilot.prepare(self.root, self.cohort, self.study, item, self.scenarios)
        self.prepare(item)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self.calls[0].calls), 1)
        with self.assertRaises(FileExistsError):
            self.prepare(item)
        self.assertEqual(len(self.calls[0].calls), 1)

    def test_complete_nine_trial_mocked_study(self):
        for person in pilot.PARTICIPANTS:
            self.enroll(person)
        self.authorize()
        for item in pilot.assignments():
            self.prepare(item)
            # One incomplete submitted manual review demonstrates that wrong or
            # unresolved mappings do not count as confirmed correct.
            status = "submitted" if item == pilot.assignments()[0] else "aborted"
            self.capture(item, self.make_receipt(item, status=status))
        self.assertEqual(len(self.calls), 3)
        self.assertTrue(all(len(sdk.calls) == 1 for sdk in self.calls))
        report = self.close(pilot.CLOSE_PHRASE)
        self.assertEqual(report["captured_count"], 9)
        self.assertEqual(report["by_arm"]["C"]["known_provider_invocations"], 3)
        self.assertEqual(report["by_arm"]["C"]["known_provider_total_tokens"], 900)
        self.assertEqual(report["by_arm"]["A"]["failed"], 1)
        self.assertEqual(report["rows"][0]["confirmed_correct_fields"], 0)
        self.assertEqual(report["rows"][0]["unresolved_fields"], 30)
        self.assertIsNone(report["rows"][0]["matched_records"])
        self.assertEqual(report["destination_writes"], 0)
        self.assertEqual(report["live_api_requests_during_evaluation"], 0)
        budget.verify(read(self.root / "report" / "summary.json"), "report_sha256")

    def test_report_interruption_recovers_only_closed_inputs(self):
        self.enroll("reviewer-02")
        item = pilot.assignment("reviewer-02", 1)
        self.prepare(item)
        self.capture(item)
        ledger = pilot.validate(self.root, self.matrix_dir)[2]
        with (
            patch.object(
                pilot, "finalize_trial", side_effect=RuntimeError("test failure")
            ),
            self.assertRaises(RuntimeError),
        ):
            self.close(pilot.EARLY_PHRASE)
        self.assertTrue((self.root / "closed.json").is_file())
        self.assertFalse((self.root / "report").exists())
        report = pilot.write_closed_report(
            self.root, self.cohort, self.study, ledger, self.scenarios
        )
        self.assertEqual(report["captured_count"], 1)
        with self.assertRaises(FileExistsError):
            pilot.write_closed_report(
                self.root, self.cohort, self.study, ledger, self.scenarios
            )

    def test_modified_page_and_out_of_scope_ledger_rejected(self):
        self.enroll("reviewer-02")
        item = pilot.assignment("reviewer-02", 1)
        page = self.prepare(item)
        receipt = self.make_receipt(item)
        original = page.read_text()
        page.write_text(original + "changed")
        with self.assertRaises(ValueError):
            self.capture(item, receipt)
        page.write_text(original)
        self.capture(item, receipt)
        grant = self.authorize()
        auth = budget.load_authorization(
            self.root, self.cohort, grant["legacy_authorization_sha256"]
        )
        # Create a real-shaped parent claim/receipt using a mocked adapter.
        s = self.scenarios["parking_alias_v1"]
        sdk = MockSDK(fixture_draft(s))
        adapter = pilot.live.BudgetedClient(self.root, self.cohort, auth, s, "C", sdk)
        adapter.parse(**adapter.expected)
        # Deliberately claim a D slot outside the study to test the guard.
        budget.claim_slot(self.root, self.cohort, auth, "parking_alias_v1.D", "test")
        with self.assertRaises(ValueError):
            pilot.validate(self.root, self.matrix_dir)

    def test_resigned_schedule_rejected(self):
        p = self.root / "study.json"
        original = read(p)
        original["assignments"][0]["participant"] = "intruder"
        modified = budget.signed(
            {k: v for k, v in original.items() if k != "study_sha256"},
            "study_sha256",
        )
        p.unlink()
        save(p, modified)
        with self.assertRaises(ValueError):
            pilot.validate(self.root, self.matrix_dir)


if __name__ == "__main__":
    unittest.main()
