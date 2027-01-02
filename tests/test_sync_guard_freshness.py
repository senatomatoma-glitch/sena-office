"""Regression checks for execution freshness, notification transitions and CI triggers."""
import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from scripts import check_sync_freshness as guard

ROOT = Path(__file__).resolve().parent.parent


class FreshnessTests(unittest.TestCase):
    def setUp(self):
        self.state = {}
        self.runs = []
        self.notices = []
        self.result = "SENT 200"

    def stamp(self, minutes):
        return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()

    def run_record(self, created, completed, event="workflow_dispatch", conclusion="success"):
        return {"created_at": self.stamp(created), "updated_at": self.stamp(completed),
                "status": "completed", "conclusion": conclusion, "event": event}

    def check(self, secret_runs=None):
        def notify(topic, title, body, tags, priority):
            self.notices.append((title, body))
            return self.result

        def load(repo, wf):
            if wf == guard.SECRET_WORKFLOW and secret_runs is not None:
                return secret_runs
            return self.runs

        def save(path, state):
            self.state = dict(state)

        with patch.dict(os.environ, {"MAX_AGE_MIN": "30", "NTFY_TOPIC": "fake"}, clear=True), \
             patch.object(guard, "_load_runs", side_effect=load), \
             patch.object(guard, "_read_state", side_effect=lambda p: self.state), \
             patch.object(guard, "_write_state", side_effect=save), \
             patch.object(guard, "_notify", side_effect=notify), \
             patch.object(guard, "_emit_output"), patch.object(guard, "_set_output"), \
             patch("builtins.print"):
            self.assertEqual(guard.main(), 0)

    def test_secret_sync_stall_alerts_through_same_guard(self):
        self.runs = [self.run_record(3, 2)]  # Office is fresh; Secret has stopped succeeding.
        stale = [dict(self.run_record(90, 88), head_branch="main"),
                 dict(self.run_record(65, 64), head_branch="main", conclusion="failure"),
                 dict(self.run_record(40, 39), head_branch="main", conclusion="failure"),
                 dict(self.run_record(15, 14), head_branch="main", conclusion="failure")]
        self.check(secret_runs=stale)
        self.assertEqual(len(self.notices), 1)
        self.assertIn("Secret Sync", self.notices[0][0])
        self.assertIn("Secret Sync 성공 완료 기록 지연", self.notices[0][1])
        self.assertEqual(self.state["alerted_reasons"], ["secret_streak", "secret_success"])
        self.check(secret_runs=stale)
        self.assertEqual(len(self.notices), 1)  # same failure is not re-sent
        self.check(secret_runs=[dict(self.run_record(3, 2), head_branch="main")])
        self.assertEqual(self.state["alerted_reasons"], [])

    def test_secret_consecutive_failures_alert_even_when_last_success_is_recent(self):
        self.runs = [self.run_record(3, 2)]
        secret = [dict(self.run_record(45, 44), head_branch="main"),
                  dict(self.run_record(30, 29), head_branch="main", conclusion="failure"),
                  dict(self.run_record(20, 19), head_branch="main", conclusion="failure"),
                  dict(self.run_record(10, 9), head_branch="main", conclusion="failure")]
        self.check(secret_runs=secret)
        self.assertEqual(len(self.notices), 1)
        self.assertEqual(self.state["alerted_reasons"], ["secret_streak"])
        self.assertIn("최근 3회", self.notices[0][1])

    def test_other_branch_secret_runs_are_ignored(self):
        self.runs = [self.run_record(3, 2)]
        other = [dict(self.run_record(200, 199), head_branch="feature")]
        self.check(secret_runs=other)
        self.assertEqual(self.notices, [])

    def test_queued_success_uses_completion_not_request_time(self):
        self.runs = [self.run_record(45, 1), self.run_record(4, 3, conclusion="failure")]
        self.check()
        self.assertEqual(self.notices, [])

    def test_dispatch_only_is_not_full_sync_failure(self):
        self.runs = [self.run_record(4, 3, event="schedule")]
        self.check()
        self.assertEqual(len(self.notices), 1)
        self.assertIn("자동 실행 경로", self.notices[0][0])
        self.assertIn("최근 성공 완료 기록은 있습니다", self.notices[0][1])
        self.assertEqual(self.state["alerted_reasons"], ["dispatch"])

    def test_same_alert_suppressed_and_recovery_rearms(self):
        self.runs = [self.run_record(50, 49)]
        self.check()
        self.check()
        self.assertEqual(len(self.notices), 1)
        self.runs = [self.run_record(4, 3)]
        self.check()
        self.assertEqual(self.state["alerted_reasons"], [])
        self.assertEqual(len(self.notices), 1)
        self.runs = [self.run_record(50, 49)]
        self.check()
        self.assertEqual(len(self.notices), 2)

    def test_new_condition_alerts_and_partial_recovery_is_silent(self):
        self.runs = [self.run_record(3, 2, event="schedule")]
        self.check()
        self.runs = [self.run_record(50, 49, event="schedule")]
        self.check()
        self.assertEqual(len(self.notices), 2)
        self.runs = [self.run_record(3, 2, event="schedule")]
        self.check()
        self.assertEqual(len(self.notices), 2)
        self.assertEqual(self.state["alerted_reasons"], ["dispatch"])

    def test_failed_delivery_does_not_suppress_retry(self):
        self.runs = [self.run_record(50, 49)]
        self.result = "ERR timeout"
        self.check()
        self.assertEqual(self.state, {})
        self.result = "SENT 200"
        self.check()
        self.check()
        self.assertEqual(len(self.notices), 2)

    def test_invalid_or_naive_timestamps_are_unknown(self):
        self.assertIsNone(guard._parse("not a date"))
        self.assertIsNone(guard._parse("2026-12-14T01:00:00"))

    def test_threshold_includes_exactly_thirty_minutes(self):
        self.assertEqual(guard._stale_reasons({"run": 29.9, "dispatch": None, "success": 30}, 30),
                         {"dispatch", "success"})


class WorkflowCoverageTests(unittest.TestCase):
    def test_all_declared_generation_inputs_trigger_corresponding_sync(self):
        from scripts.publish_sync import OFFICE_INPUTS, SECRET_INPUTS
        for name, inputs in (("office-sync.yml", OFFICE_INPUTS), ("secret-sync.yml", SECRET_INPUTS)):
            workflow = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
            for path in sorted(inputs):
                self.assertIn("      - '" + path + "'", workflow, (name, path))

    def test_script_changes_trigger_ci_but_generated_envelopes_do_not(self):
        workflow = (ROOT / ".github" / "workflows" / "sync-tests.yml").read_text(encoding="utf-8")
        self.assertIn("      - 'scripts/**'", workflow)
        self.assertNotIn("      - 'assets/office-enc.js'", workflow)
        self.assertNotIn("      - 'secret_enc.json'", workflow)


if __name__ == "__main__":
    unittest.main()
