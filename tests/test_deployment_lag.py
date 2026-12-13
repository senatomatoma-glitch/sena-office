"""Deployment planning distinguishes normal lag from an actual failed verification."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import verify_deployed_office as deploy

OLD = "a" * 40
NEW = "b" * 40
RUN = {"id": 1, "head_sha": OLD}
NOW = datetime(2026, 12, 14, 0, 0, tzinfo=timezone.utc)


def comparison(stamp):
    return {"status": "ahead", "merge_base_commit": {"sha": OLD},
            "commits": [{"commit": {"committer": {"date": stamp}}}]}


class DeploymentLagTests(unittest.TestCase):
    def test_uses_first_missing_commit_age_and_requests_first_page(self):
        stamp = (NOW - timedelta(minutes=29, seconds=59)).isoformat()
        with patch.object(deploy, "api_json", return_value=comparison(stamp)) as api:
            self.assertEqual(deploy.oldest_unpublished_age(OLD, NEW, NOW), 1799)
        api.assert_called_once_with("/compare/" + OLD + "..." + NEW + "?per_page=1&page=1")

    def test_invalid_or_future_timestamp_not_treated_as_normal_waiting(self):
        for stamp in ("", "2026-12-14T00:00:00", (NOW + timedelta(minutes=2)).isoformat()):
            with self.subTest(stamp=stamp), patch.object(deploy, "api_json", return_value=comparison(stamp)):
                with self.assertRaisesRegex(RuntimeError, "DEPLOY_LAG_TIMESTAMP_UNAVAILABLE"):
                    deploy.oldest_unpublished_age(OLD, NEW, NOW)

    def test_diverged_history_or_missing_commits_is_not_deferred(self):
        for value in ({"status": "diverged"}, {"status": "ahead", "merge_base_commit": {"sha": OLD}, "commits": []}):
            with self.subTest(value=value), patch.object(deploy, "api_json", return_value=value):
                with self.assertRaisesRegex(RuntimeError, "DEPLOY_LAG_EVIDENCE_UNAVAILABLE"):
                    deploy.oldest_unpublished_age(OLD, NEW, NOW)

    def test_recent_unpublished_revision_deferred_not_verified(self):
        with patch.object(deploy, "main_head", return_value=NEW), \
             patch.object(deploy, "latest_pages", return_value=RUN), \
             patch.object(deploy, "contains_revision", side_effect=lambda a, b: a == b), \
             patch.object(deploy, "oldest_unpublished_age", return_value=1799):
            with self.assertRaises(deploy.DeploymentPending):
                deploy.plan_deployment(NEW, attempts=1)

    def test_exactly_thirty_minutes_still_fails(self):
        with patch.object(deploy, "main_head", return_value=NEW), \
             patch.object(deploy, "latest_pages", return_value=RUN), \
             patch.object(deploy, "contains_revision", side_effect=lambda a, b: a == b), \
             patch.object(deploy, "oldest_unpublished_age", return_value=1800):
            with self.assertRaisesRegex(RuntimeError, "REQUIRED_REVISION_NOT_DEPLOYED_OVER_30M"):
                deploy.plan_deployment(NEW, attempts=1)

    def test_final_recheck_can_find_completed_revision(self):
        with patch.object(deploy, "main_head", return_value=NEW), \
             patch.object(deploy, "latest_pages", side_effect=[RUN, {"id": 2, "head_sha": NEW}]), \
             patch.object(deploy, "contains_revision", side_effect=lambda a, b: a == b), \
             patch.object(deploy, "oldest_unpublished_age") as age:
            self.assertEqual(deploy.plan_deployment(NEW, attempts=1)["id"], 2)
            age.assert_not_called()

    def test_deferred_main_never_sets_a_successful_verification_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            output, summary = Path(tmp)/"outputs", Path(tmp)/"summary"
            with patch.dict(os.environ, {"GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary)}, clear=True), \
                 patch.object(deploy, "plan_deployment", side_effect=deploy.DeploymentPending(NEW, OLD, 100)), \
                 patch.object(deploy, "browser_smoke") as browser:
                self.assertEqual(deploy.main(["--plan"]), 0)
                browser.assert_not_called()
            self.assertIn("ready=false", output.read_text())
            self.assertIn("verified=false", output.read_text())
            self.assertNotIn("verified=true", output.read_text())
            self.assertNotIn("sha=", output.read_text())
            self.assertIn("No browser test", summary.read_text())

    def test_actual_verify_failure_still_returns_nonzero(self):
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(deploy, "plan_deployment", side_effect=RuntimeError("actual failure")):
            self.assertEqual(deploy.main(["--plan"]), 1)

    def test_all_followup_steps_require_ready_plan(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/office-deploy-smoke.yml").read_text()
        self.assertIn("needs: plan\n    if: needs.plan.outputs.ready == 'true'", workflow)
        for name in ("Install pinned browser test dependency", "Install Chromium", "Verify exact live Pages bytes and isolated browser"):
            section = workflow.split("      - name: " + name, 1)[1].split("      - name:", 1)[0]
            self.assertIn("if: steps.preflight.outputs.ready == 'true'", section)
        self.assertIn("if: steps.verify.outputs.verified == 'true'", workflow)


if __name__ == "__main__":
    unittest.main()
