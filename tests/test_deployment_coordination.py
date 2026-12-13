"""Regression checks for shared publishing, exact targets and propagation evidence."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import publish_sync as pub
import verify_deployed_office as dep

OLD = "a" * 40
NEW = "b" * 40
NEWER = "c" * 40
RUN = {"id": 2, "head_sha": NEW}
STAMP = datetime(2026, 12, 14, tzinfo=timezone.utc)


class PublisherGateTests(unittest.TestCase):
    def test_active_or_new_unregistered_head_blocks_both_publishers(self):
        self.assertEqual(pub.pages_block_reason([{"status": "in_progress"}], NEW, 10), "active_deployment")
        self.assertEqual(pub.pages_block_reason([], NEW, 44), "awaiting_deployment_registration")
        self.assertEqual(pub.pages_block_reason([], NEW, 45), "")
        self.assertEqual(pub.pages_block_reason([{"head_sha": NEW, "status": "completed", "conclusion": "failure"}], NEW, 1), "")

    def test_adaptive_budget_has_limits(self):
        def run(seconds):
            return {"status": "completed", "conclusion": "success", "created_at": STAMP.isoformat(),
                    "updated_at": (STAMP + timedelta(seconds=seconds)).isoformat()}
        self.assertEqual(pub.pages_wait_budget([]), 90)
        self.assertEqual(pub.pages_wait_budget([run(5)]), 60)
        self.assertEqual(pub.pages_wait_budget([run(60)]), 105)
        self.assertEqual(pub.pages_wait_budget([run(240)]), 150)

    def test_registration_race_resolves_without_waiting_full_budget(self):
        with patch.dict(os.environ, {"SYNC_PAGES_TOKEN": "test", "GITHUB_REPOSITORY": "test/repo"}), \
             patch.object(pub, "_pages_runs", side_effect=[[], [{"head_sha": NEW, "status": "completed", "conclusion": "success"}]]) as runs, \
             patch.object(pub.time, "sleep") as sleep:
            pub.wait_for_pages(upstream_sha=NEW, upstream_age=1)
        self.assertEqual(runs.call_count, 2)
        sleep.assert_called_once()


class ExactDeploymentTests(unittest.TestCase):
    def test_pages_event_does_not_chase_unrelated_new_head(self):
        with patch.object(dep, "main_head", return_value=NEWER), \
             patch.object(dep, "latest_pages", return_value=RUN), \
             patch.object(dep, "contains_revision", side_effect=lambda a, b: a == b or (a == NEWER and b == NEW)):
            self.assertEqual(dep.plan_deployment(NEW, attempts=1, prefer_event=True), RUN)

    def test_heartbeat_still_checks_current_head(self):
        with patch.object(dep, "main_head", return_value=NEWER), \
             patch.object(dep, "latest_pages", return_value=RUN), \
             patch.object(dep, "contains_revision", side_effect=lambda a, b: a == b or (a == NEWER and b == NEW)), \
             patch.object(dep, "oldest_unpublished_age", return_value=1800):
            with self.assertRaisesRegex(RuntimeError, "OVER_30M"):
                dep.plan_deployment(NEW, attempts=1)

    def test_live_asset_retry_keys_are_distinct(self):
        with patch.object(dep, "request", return_value=b"x") as req:
            dep.live_asset(NEW, "index.html")
            dep.live_asset(NEW, "index.html")
        self.assertNotEqual(req.call_args_list[0].args[0], req.call_args_list[1].args[0])

    def test_recognized_previous_bytes_within_short_grace_are_not_verified(self):
        with patch.object(dep, "require_current_target"), \
             patch.object(dep, "successful_pages", return_value=[{"head_sha": OLD}]), \
             patch.object(dep, "prior_matching_revision", return_value=OLD), \
             patch.object(dep, "oldest_unpublished_age", return_value=299):
            with self.assertRaises(dep.AssetPropagationPending):
                dep.classify_mismatch("index.html", b"old", b"new", NEW, 2, "MISMATCH")

    def test_known_stale_at_threshold_and_unknown_bytes_fail(self):
        for previous, age in ((OLD, 300), (None, 1)):
            with self.subTest(previous=previous), patch.object(dep, "require_current_target"), \
                 patch.object(dep, "successful_pages", return_value=[]), \
                 patch.object(dep, "prior_matching_revision", return_value=previous), \
                 patch.object(dep, "oldest_unpublished_age", return_value=age):
                with self.assertRaisesRegex(RuntimeError, "MISMATCH"):
                    dep.classify_mismatch("index.html", b"old", b"new", NEW, 2, "MISMATCH")

    def test_canonical_homepage_must_match_even_when_nonce_assets_match(self):
        with patch.object(dep, "load_revision"), patch.object(dep, "git_bytes", return_value=b"new"), \
             patch.object(dep, "live_asset", return_value=b"new"), \
             patch.object(dep, "canonical_homepage", return_value=b"old"), \
             patch.object(dep, "latest_pages", return_value=RUN), \
             patch.object(dep, "classify_mismatch", side_effect=RuntimeError("canonical mismatch")) as classify:
            with self.assertRaisesRegex(RuntimeError, "canonical mismatch"):
                dep.verify_assets(NEW, 2, attempts=1)
        self.assertEqual(classify.call_args.args[:3], ("index.html", b"old", b"new"))

    def test_preflight_cannot_write_success_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)/"out"
            with patch.dict(os.environ, {"EXPECTED_DEPLOY_SHA": NEW, "EXPECTED_DEPLOY_RUN": "2",
                                        "GITHUB_OUTPUT": str(output)}, clear=True), \
                 patch.object(dep, "verify_assets", return_value=(RUN, {})), \
                 patch.object(dep, "browser_smoke") as browser:
                self.assertEqual(dep.main(["--preflight"]), 0)
                browser.assert_not_called()
            self.assertIn("ready=true", output.read_text())
            self.assertIn("verified=false", output.read_text())
            self.assertNotIn("verified=true", output.read_text())

    def test_propagation_defer_skips_browser_and_success_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)/"out"
            with patch.dict(os.environ, {"EXPECTED_DEPLOY_SHA": NEW, "EXPECTED_DEPLOY_RUN": "2",
                                        "GITHUB_OUTPUT": str(output)}, clear=True), \
                 patch.object(dep, "verify_assets", side_effect=dep.AssetPropagationPending("index.html", OLD, NEW, 60)), \
                 patch.object(dep, "browser_smoke") as browser:
                self.assertEqual(dep.main(["--preflight"]), 0)
                browser.assert_not_called()
            self.assertIn("ready=false", output.read_text())
            self.assertIn("verified=false", output.read_text())

    def test_planner_does_not_hold_browser_concurrency_group(self):
        workflow = (Path(__file__).resolve().parents[1]/".github/workflows/office-deploy-smoke.yml").read_text()
        plan, smoke = workflow.split("  smoke:\n", 1)
        self.assertNotIn("concurrency:", plan)
        self.assertIn("group: office-browser-verification", smoke)
        self.assertIn("needs: plan", smoke)
        self.assertIn("--preflight", smoke)


if __name__ == "__main__":
    unittest.main()
