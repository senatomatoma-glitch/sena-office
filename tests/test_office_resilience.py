import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import office_source_health as health
import office_performance as performance
import run_office_sync as office
import sync_ci_fingerprint as fingerprint
import verify_deployed_office as deployment


class ResilienceTests(unittest.TestCase):
    def make_payload(self, day, valid=True):
        return {
            "today": day, "updated": day + " 10:00 JST",
            "cleaning": {"days": [{"date": day}], "source_complete": valid},
            "cleaning_pay": {"ok": valid, "transport": [{"a": 1}]},
            "cleaning_revenue": {"ok": valid, "days": [{"date": day}]},
            "airbnb_board": {"ok": valid, "quality": {"summary": valid, "ledger": valid}},
            "airbnb_monthly": [{"month": "12월"}],
            "today_ops": {"airbnb": {"ok": valid}, "date": day},
            "real_estate": {"as_of": day, "rev_periods": [1]} if valid else {},
            "homecare_board": {"ok": valid, "tabs": {"A": {"ok": valid}}, "reconcile": {"ok": False, "count": 2}},
            "airbnb_insights": {"ok": valid},
        }

    def test_same_day_previous_values_marked_stale_and_original_timestamp_kept(self):
        old = self.make_payload("2026-12-14")
        new = self.make_payload("2026-12-14", False)
        new["source_health"] = health.summarize_source_health(new)
        live_ops = new["today_ops"].copy()
        health.retain_business_snapshots(new, old)
        self.assertEqual(new["today_ops"], live_ops)
        self.assertEqual(new["source_health"]["cleaning"]["status"], "stale")
        self.assertEqual(new["source_health"]["lodging"]["status"], "stale")
        self.assertEqual(new["retained_sources"]["cleaning"]["as_of"], old["updated"])
        newer = self.make_payload("2026-12-14", False)
        newer["source_health"] = health.summarize_source_health(newer)
        new["updated"] = "2026-12-14 11:00 JST"
        health.retain_business_snapshots(newer, new)
        self.assertEqual(newer["retained_sources"]["cleaning"]["as_of"], old["updated"])

    def test_day_boundary_and_new_homecare_mismatch_not_overwritten(self):
        old = self.make_payload("2026-12-13")
        new = self.make_payload("2026-12-14", False)
        new["source_health"] = health.summarize_source_health(new)
        health.retain_business_snapshots(new, old)
        self.assertNotIn("retained_sources", new)
        old = self.make_payload("2026-12-14")
        new = self.make_payload("2026-12-14")
        new["homecare_board"]["reconcile"]["count"] = 3
        new["source_health"] = health.summarize_source_health(new)
        health.retain_business_snapshots(new, old)
        self.assertEqual(new["homecare_board"]["reconcile"]["count"], 3)
        self.assertEqual(new["source_health"]["homecare"]["status"], "partial")

    def test_quality_flags_mismatch_and_partial_cost(self):
        p = self.make_payload("2026-12-14")
        p["airbnb_board"]["months"] = [{"summary_nights": 10, "ledger_nights": 11}]
        p["cleaning_pay"]["cost_ok"] = {"safe": False}
        q = health.summarize_source_health(p)
        self.assertEqual(q["lodging"]["status"], "partial")
        self.assertEqual(q["lodging"]["night_differences"], 1)
        self.assertEqual(q["cleaning"]["status"], "partial")

    def test_open_ended_row_validation_fails_explicitly_not_truncation(self):
        rows = [[i] for i in range(1001)]
        self.assertEqual(office.checked_rows(rows)[-1], [1000])
        with self.assertRaises(RuntimeError):
            office.checked_rows([[]] * 50001)

    def test_notification_seen_persists_and_failed_delivery_retries(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state.json"
            state.write_text(json.dumps({"done": ["T-1"], "dec": []}))
            with patch.object(office, "STATE_FILE", str(state)), patch.dict(os.environ, {"NTFY_TOPIC": "test"}), \
                 patch.object(office, "send_ntfy", return_value=False) as send:
                payload = {"done_recent": [{"ticket": "T-2", "title": "new"}]}
                office.check_and_notify(payload)
                self.assertTrue(json.loads(state.read_text())["notification_pending"])
                send.return_value = True
                office.check_and_notify(payload)
                self.assertEqual(send.call_count, 2)
                saved = json.loads(state.read_text())
                self.assertIn(hashlib.sha256(b"T-1").hexdigest(), saved["done_seen_sha256"])
                office.check_and_notify({"done_recent": [{"ticket": "T-1", "title": "older"}]})
                self.assertEqual(send.call_count, 2)

    def test_fingerprint_ignores_generated_revision_not_code(self):
        left = b'<script src="assets/office-enc.js?v=123a"></script> const LAST_CHECKED = "old";'
        right = b'<script src="assets/office-enc.js?v=456b"></script> const LAST_CHECKED = "new";'
        self.assertEqual(fingerprint.normalized_html(left), fingerprint.normalized_html(right))
        self.assertNotEqual(fingerprint.normalized_html(left), fingerprint.normalized_html(right+b"code"))
        self.assertFalse(fingerprint.included("assets/office-enc.js"))
        self.assertFalse(fingerprint.included("secret_enc.json"))
        self.assertTrue(fingerprint.included("scripts/office_source_health.py"))

    def test_browser_route_rejects_external_requests_and_private_files(self):
        self.assertEqual(deployment.safe_asset_path(deployment.BASE), "index.html")
        self.assertEqual(deployment.safe_asset_path(deployment.BASE+"assets/office-enc.js?v=1"), "assets/office-enc.js")
        self.assertIsNone(deployment.safe_asset_path("https://example.com/secret.json"))
        self.assertIsNone(deployment.safe_asset_path(deployment.BASE+"%2e%2e/secret.json"))
        self.assertIsNone(deployment.safe_asset_path(deployment.BASE+"work/secret_cache.json"))

    def test_performance_separates_queue_and_execution_and_cancellation(self):
        r = {"created_at":"2026-12-14T00:00:00Z", "run_started_at":"2026-12-14T00:00:10Z",
             "updated_at":"2026-12-14T00:01:10Z", "status":"completed"}
        result = performance.summarize([dict(r, conclusion="success"), dict(r, conclusion="cancelled")], True)
        self.assertEqual(result["success_pct"], 50)
        self.assertEqual(result["queue_p95_sec"], 10)
        self.assertEqual(result["execution_p95_sec"], 60)
        self.assertEqual(result["cancelled"], 1)
        self.assertTrue(result["sample_truncated"])
