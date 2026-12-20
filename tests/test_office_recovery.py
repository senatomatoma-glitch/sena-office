"""Office dispatch decisions. These tests use only synthetic run records and mocked requests."""
import io
import json
import os
from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import patch

from scripts import check_sync_freshness as guard

NOW = datetime(2026, 12, 20, 8, 11, tzinfo=timezone.utc)
REPO = "fixture/office"
ENV = {"GH_TOKEN": "fake", "GITHUB_REPOSITORY": REPO, "REPO": REPO,
       "GITHUB_EVENT_NAME": "schedule", "GITHUB_REF": "refs/heads/main",
       "OFFICE_RECOVERY_ONLY": "1"}


def record(age=451, **changes):
    stamp = NOW - timedelta(seconds=age)
    return {"head_branch": "main", "created_at": (stamp - timedelta(seconds=36)).isoformat(),
            "updated_at": stamp.isoformat(), "status": "completed", "conclusion": "success",
            "event": "workflow_dispatch", **changes}


def response(body, status=200):
    resp = io.BytesIO(json.dumps(body).encode())
    resp.status = status
    return resp


class RecoveryPlanTests(TestCase):
    def test_uses_finished_time_exact_boundary_and_separate_request_cooldown(self):
        plan = guard.office_recovery_plan
        self.assertEqual(plan([record(449)], NOW), "fresh")
        self.assertEqual(plan([record(450)], NOW), "dispatch")
        self.assertEqual(plan([record(500), record(18, conclusion="failure")], NOW), "recent_request")
        self.assertEqual(plan([record(500), record(18, head_branch="dev")], NOW), "dispatch")

    def test_unfinished_work_blocks_even_when_old_or_status_unknown(self):
        for status in ("queued", "in_progress", "pending", "waiting", "requested", "unknown", None):
            with self.subTest(status=status):
                self.assertEqual(guard.office_recovery_plan([record(), record(900, status=status)], NOW),
                                 "active_or_pending")

    def test_missing_history_and_invalid_timestamps_fail_closed(self):
        for runs in ([], [record(head_branch="dev")], [record(conclusion="failure")],
                     [record(updated_at=None)], [record(created_at="bad")], [record(-1)]):
            self.assertEqual(guard.office_recovery_plan(runs, NOW), "unknown_history")

    def test_bot_failure_has_longer_cooldown(self):
        bot = record(480, actor={"login": "github-actions[bot]"}, conclusion="failure")
        self.assertEqual(guard.office_recovery_plan([record(900), bot], NOW), "failed_recovery_cooldown")

    def test_bot_cannot_hide_missing_external_dispatch(self):
        bot = record(2, actor={"login": "github-actions[bot]"})
        with patch.dict(os.environ, {}, clear=True), patch.object(guard, "_load_runs", return_value=[bot]), \
                patch.object(guard, "_read_state", return_value={}), \
                patch.object(guard, "_notify", return_value="NO_TOPIC") as notify, \
                patch.object(guard, "_emit_output"), patch("builtins.print"), \
                patch.object(guard, "datetime", wraps=datetime) as clock:
            clock.now.return_value = NOW
            self.assertEqual(guard.main(), 0)
            self.assertIn("자동 실행 경로", notify.call_args.args[1])


class RecoveryFlowTests(TestCase):
    def execute(self, responses, **env):
        with patch.dict(os.environ, {**ENV, **env}, clear=True), \
                patch.object(guard.urllib.request, "urlopen", side_effect=responses) as http, \
                patch.object(guard, "_emit_output") as output, patch.object(guard, "_read_state") as cache, \
                patch.object(guard, "_notify") as notify, patch.object(guard, "datetime", wraps=datetime) as clock:
            clock.now.return_value = NOW
            result = guard.main()
            notify.assert_not_called()
            cache.assert_not_called()
            return result, [c.args[0] for c in http.call_args_list], str(output.call_args_list)

    def test_one_get_when_fresh_and_no_test_or_untrusted_dispatch(self):
        for env in ({"FORCE": "1"}, {"GITHUB_EVENT_NAME": "workflow_run"}, {"GITHUB_REF": "refs/heads/dev"},
                    {"GITHUB_REPOSITORY": "other/repo"}, {"GITHUB_EVENT_NAME": "workflow_dispatch"}, {}):
            result, calls, _ = self.execute([response({"workflow_runs": [record(800 if env else 5)]})], **env)
            self.assertEqual((result, len(calls)), (0, 1))
            self.assertIn("branch=main", calls[0].full_url)

    def test_disabled_workflow_and_last_moment_queue_stop_dispatch(self):
        for state in ("active", "disabled_manually"):
            data = [response({"workflow_runs": [record()]}), response({"state": state}),
                    response({"workflow_runs": [record(), record(1, status="queued")]})]
            result, calls, _ = self.execute(data)
            self.assertEqual(result, 0)
            self.assertTrue(all(c.get_method() == "GET" for c in calls))
            self.assertEqual(len(calls), 3 if state == "active" else 2)

    def test_one_post_accepted_or_timed_out_is_never_replayed(self):
        for failed in (False, True):
            data = [response({"workflow_runs": [record()]}), response({"state": "active"}),
                    response({"workflow_runs": [record()]}),
                    TimeoutError("sensitive API body") if failed else response({}, 204)]
            result, calls, log = self.execute(data)
            self.assertEqual(result, int(failed))
            self.assertEqual([c.get_method() for c in calls], ["GET", "GET", "GET", "POST"])
            self.assertTrue(calls[-1].full_url.endswith("/workflows/office-sync.yml/dispatches"))
            self.assertEqual(json.loads(calls[-1].data), {"ref": "main"})
            self.assertIn("API_ERROR" if failed else "REQUESTED_COMPLETION_UNVERIFIED", log)
            self.assertNotIn("sensitive API body", log)
