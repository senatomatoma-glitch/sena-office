"""Synthetic quality tests: a missing source must never look like confirmed zero."""
import sys
from pathlib import Path
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_office_sync as office
from office_source_health import summarize_source_health

class DataQualityTests(unittest.TestCase):
    def test_no_source_is_unavailable_not_verified(self):
        out = office.build_airbnb_board("unused-token", source_rows=[])
        self.assertFalse(out["ok"])
        self.assertEqual(out["quality"], {"summary": False, "ledger": False})
        summary = summarize_source_health({"airbnb_board": out, "today_ops": {"airbnb": {"ok": False}}})
        self.assertEqual(summary["lodging"]["status"], "unavailable")

    def test_summary_only_is_partial_without_ledger(self):
        out = office.build_airbnb_board("unused-token", source_rows=[
            ["2026-12", "100", "0", "100", "1 / 155", "1.0%", "99.0%", 1],
        ])
        self.assertTrue(out["ok"])
        self.assertEqual(out["quality"], {"summary": True, "ledger": False})
        self.assertEqual(summarize_source_health({"airbnb_board": out})["lodging"]["status"], "partial")

    def test_failed_airbnb_does_not_claim_all_rooms_vacant(self):
        out = office.build_today_ops("unused-token", {}, "2026-12-14",
                                     source_rows=[], source_error=OSError("offline"))
        self.assertFalse(out["airbnb"]["ok"])
        self.assertEqual(out["airbnb"]["vacant"], [])
        self.assertEqual(out["airbnb"]["tomorrow"]["vacant"], [])

    def test_homecare_mismatch_is_partial_not_verified(self):
        data = {"today": "2026-12-14", "homecare_board": {
            "ok": True, "tabs": {"統計照合": {"ok": True}},
            "reconcile": {"count": 2}}}
        self.assertEqual(summarize_source_health(data)["homecare"]["status"], "partial")
        self.assertEqual(summarize_source_health(data)["homecare"]["mismatches"], 2)

    def test_insights_are_snapshots_and_keep_collection_age(self):
        data = {"today": "2026-12-14",
                "airbnb_insights": {"ok": True, "captured_at": "2026-12-11 09:00"}}
        quality = summarize_source_health(data)["airbnb_insights"]
        self.assertEqual(quality["status"], "snapshot")
        self.assertEqual(quality["age_days"], 3)

if __name__ == "__main__":
    unittest.main()
