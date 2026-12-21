"""Office dispatch decisions. These tests use only synthetic run records and mocked requests."""
import io
import json
import os
import tempfile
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


def history(*runs):
    return response({"total_count": len(runs), "workflow_runs": list(runs)})


def active_lists(*runs):
    return [history(*(r for r in runs if r["status"] == status))
            for status in ("requested", "waiting", "pending", "queued", "in_progress")]


def stranded(age=451, **changes):
    fields = dict(id=73, status="in_progress", conclusion=None, run_attempt=1, path=guard.OFFICE_PATH,
                  actor={"login": "user"}, head_repository={"full_name": REPO})
    return record(age, **{**fields, **changes})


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
            result, calls, _ = self.execute([history(record(800 if env else 5))], **env)
            self.assertEqual((result, len(calls)), (0, 1))
            self.assertIn("branch=main", calls[0].full_url)

    def test_disabled_workflow_and_last_moment_queue_stop_dispatch(self):
        for state in ("active", "disabled_manually"):
            data = [history(record()), response({"state": state}), *active_lists(),
                    history(record(), record(1, status="queued"))]
            result, calls, _ = self.execute(data)
            self.assertEqual(result, 0)
            self.assertTrue(all(c.get_method() == "GET" for c in calls))
            self.assertEqual(len(calls), 8 if state == "active" else 2)

    def test_one_post_accepted_or_timed_out_is_never_replayed(self):
        for failed in (False, True):
            data = [history(record()), response({"state": "active"}), *active_lists(),
                    history(record()),
                    TimeoutError("sensitive API body") if failed else response({}, 204)]
            result, calls, log = self.execute(data)
            self.assertEqual(result, int(failed))
            self.assertEqual([c.get_method() for c in calls], ["GET"] * 8 + ["POST"])
            self.assertTrue(calls[-1].full_url.endswith("/workflows/office-sync.yml/dispatches"))
            self.assertEqual(json.loads(calls[-1].data), {"ref": "main"})
            self.assertIn("API_ERROR" if failed else "REQUESTED_COMPLETION_UNVERIFIED", log)
            self.assertNotIn("sensitive API body", log)

    def jobless_data(self):
        run = stranded()
        return [history(run, record(750)), response({"state": "active"}),
                response({"total_count": 0, "jobs": []}), *active_lists(run),
                history(run, record(750)), response({"total_count": 0, "jobs": []}),
                response({}, 204)]

    def test_workflow_started_without_any_job_needs_two_independent_proofs(self):
        result, calls, log = self.execute(self.jobless_data())
        self.assertEqual(result, 0)
        self.assertEqual([c.get_method() for c in calls], ["GET"] * 10 + ["POST"])
        jobs = [c for c in calls if "/runs/73/jobs?filter=all" in c.full_url]
        self.assertEqual(len(jobs), 2)
        self.assertTrue(all(c.get_header("Cache-control") == "no-cache" for c in jobs))
        self.assertIn("JOBLESS_RUN=73", log)

    def test_one_missing_or_nonempty_job_response_vetoes_dispatch(self):
        for i in (2, 9):
            for body in ({}, {"jobs": []}, {"total_count": 0}, {"total_count": 1, "jobs": []},
                         {"total_count": 0, "jobs": [{"status": "queued"}]},
                         {"total_count": 1, "jobs": [{"status": "in_progress"}]}):
                data = self.jobless_data()
                data[i] = response(body)
                result, calls, _ = self.execute(data)
                self.assertEqual((result, len(calls)), (0, i+1))
                self.assertTrue(all(c.get_method() == "GET" for c in calls))

    def test_no_duplicate_for_hold_retry_bot_recent_or_already_replaced_request(self):
        for run in (stranded(449), stranded(status="pending"), stranded(status="waiting"),
                    stranded(run_attempt=2), stranded(id=None), stranded(head_repository=None),
                    stranded(actor={}), stranded(actor={"login": "github-actions[bot]"})):
            result, calls, _ = self.execute([history(run, record(750))])
            self.assertEqual((result, len(calls)), (0, 1))
        for other in (stranded(id=88), record(120), record(600, actor={"login": "github-actions[bot]"})):
            result, calls, _ = self.execute([history(stranded(900), other, record(1200))])
            self.assertEqual((result, len(calls)), (0, 1))

    def test_missing_or_changed_evidence_is_not_recovered(self):
        for i, replacement in (
                (0, response({"total_count": 3, "workflow_runs": [record(750), stranded()]})),
                (3, response({"total_count": 101, "workflow_runs": []})),
                (5, history(stranded(status="pending", path=guard.SECRET_PATH))),
                (6, history(stranded(id=77, status="queued"))),
                (7, history()),
                (8, history(stranded(id=77), record(750))),
                (8, history(record(750))),
                (8, history(stranded(), record(750), record(1))),
                (9, TimeoutError("private body"))):
            data = self.jobless_data()
            data[i] = replacement
            result, calls, log = self.execute(data)
            self.assertEqual(result, int(i in (0, 9)))
            self.assertNotIn("private body", log)
            self.assertTrue(all(c.get_method() == "GET" for c in calls))

    def test_only_trusted_secret_success_can_wake_recovery(self):
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8") as fh:
            for changes in ({}, {"head_branch": "fork"}, {"head_repository": {"full_name": "other/repo"}},
                            {"name": "Office Sheet Sync"}, {"path": guard.OFFICE_PATH},
                            {"status": "queued"}, {"conclusion": "failure"}):
                event = {"action": "completed", "workflow_run": {
                    "status": "completed", "conclusion": "success", "name": "Secret Sync (5m)",
                    "path": guard.SECRET_PATH, "head_repository": {"full_name": REPO},
                    "head_branch": "main", **changes}}
                fh.seek(0)
                fh.truncate()
                json.dump(event, fh)
                fh.flush()
                result, calls, _ = self.execute(self.jobless_data(), GITHUB_EVENT_NAME="workflow_run",
                                                GITHUB_EVENT_PATH=fh.name)
                self.assertEqual(result, 0)
                self.assertEqual(sum(c.get_method() == "POST" for c in calls), int(not changes))
