"""Synthetic coverage for scheduler recovery and independent payment audit."""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import sync_recovery as recovery
import office_airbnb_core as air

NOW = datetime(2026, 12, 14, 0, 0, tzinfo=timezone.utc)

def run(age, status="completed", conclusion="success", branch="main"):
    stamp = (NOW - timedelta(minutes=age)).isoformat()
    return {"created_at": stamp, "updated_at": stamp, "status": status,
            "conclusion": conclusion, "head_branch": branch}

HEADER = ["예약코드","호실","체크인","체크아웃","박","게스트","수령액","지급일","상태/원천"]
def row(code, amount, status="확정됨", paid="2026-12-02"):
    return [code,"702","2026-12-01","2026-12-02","","SYNTHETIC",amount,paid,status]


class RecoveryTests(unittest.TestCase):
    def test_fresh_success(self):
        self.assertEqual(recovery.recovery_plan([run(19)], NOW), "fresh")

    def test_stale_dispatch(self):
        self.assertEqual(recovery.recovery_plan([run(21)], NOW), "dispatch")

    def test_active_queued_or_running_never_duplicates(self):
        for state in recovery.ACTIVE:
            self.assertEqual(recovery.recovery_plan([run(5, state, None)], NOW), "active_wait")
            self.assertEqual(recovery.recovery_plan([run(31, state, None)], NOW), "active_stalled")

    def test_cooldown_and_ignore_untrusted_branch(self):
        self.assertEqual(recovery.recovery_plan([run(4, conclusion="failure"), run(40)], NOW), "cooldown")
        self.assertEqual(recovery.recovery_plan([run(4, branch="feature"), run(40)], NOW), "dispatch")

    def test_guard_event_and_no_pr_checkout(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/sync-guard.yml").read_text()
        for token in ("workflow_run:", "types: [completed]", "branches: [main]",
                      "head_repository.full_name == github.repository", "ref: main",
                      "persist-credentials: false", "scripts/sync_recovery.py"):
            self.assertIn(token, workflow)


class LodgingTests(unittest.TestCase):
    def test_review_wait_is_known_post_stay(self):
        self.assertEqual(air.ledger_status("게스트 후기 기다리는 중"), "active")
        self.assertEqual(air.ledger_status("cancelled"), "cancelled")
        self.assertEqual(air.ledger_room("805(2)"), "805")
        self.assertEqual(air.ledger_room("1702"), "")

    def test_payments_are_not_stay_nights_or_official_income(self):
        rows = [["2026-12", "¥1,000", "¥500", "¥1,500", "1/155"],
                HEADER, row("HM1", 1000, "게스트 후기 기다리는 중"),
                row("HM2", 200, "취소됨")]
        result = air.audit_payment_totals(rows, lambda x: x)
        self.assertTrue(result["complete"])
        m = result["months"][0]
        self.assertEqual((m["difference"], m["cancelled_payment_total"]), (500, 200))
        self.assertEqual(m["result"], "ledger_shortfall_review")
        self.assertTrue(m["review_required"])
        self.assertNotIn("SYNTHETIC", str(result))
        self.assertNotIn("HM1", str(result))

    def test_ambiguous_duplicate_and_missing_date_not_zero(self):
        rows = [["2026-12",0,100,100,"1/155"], HEADER, row("HM1",100), row("HM1",100)]
        m = air.audit_payment_totals(rows, lambda x:x)["months"][0]
        self.assertFalse(m["complete"])
        self.assertIsNone(m["difference"])
        self.assertIn("ambiguous_duplicate_payment", m["issues"])
        rows[-1] = row("HM2", 100, paid=None)
        self.assertFalse(air.audit_payment_totals(rows, lambda x:x)["complete"])

    def test_invalid_summary_does_not_compare(self):
        rows = [["2026-12",0,100,99,"1/155"], HEADER, row("HM1",100)]
        self.assertIsNone(air.audit_payment_totals(rows, lambda x:x)["months"][0]["difference"])


if __name__ == "__main__":
    unittest.main()
