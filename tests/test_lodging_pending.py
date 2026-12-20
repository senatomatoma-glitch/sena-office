"""No live data. A future cancellation can explain a difference, never certify it."""
from datetime import date
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from office_airbnb_core import audit_payment_totals
from office_source_health import summarize_source_health


MONTH = "2025-04"
HEADER = ["예약코드", "호실", "체크인", "체크아웃", "박", "게스트", "수령액", "지급일", "상태/원천"]
OFFICIAL = {"total": 500, "confirmed": 350, "expected": 150}


def row(number, amount, day, status="취소됨/메일"):
    return ["HMTEST" + str(number), "702", "2025-04-01", "2025-04-02", 1,
            "Synthetic", amount, f"2025-04-{day:02d}", status]


def audit(*payments, day=10, official=OFFICIAL):
    rows = [[MONTH, 300, 200, 500], HEADER, row(0, 500, 1, "확정"), *payments]
    return audit_payment_totals(rows, str, {MONTH: official}, date(2025, 4, day))


def health(pay):
    return summarize_source_health({
        "airbnb_board": {"ok": True, "quality": {"summary": True, "ledger": True},
                         "ledger_reconciliation": {"ok": True, "complete": True, "payment_audit": pay}},
        "today_ops": {"airbnb": {"ok": True}},
    })["lodging"]


class TestPendingCancellation(unittest.TestCase):
    def test_exact_match_is_still_warning_and_keeps_all_totals(self):
        pay = audit(row(1, 0, 11), row(2, 35, 17), row(3, 15, 14))
        m = pay["months"][0]
        self.assertEqual(m["pending_cancellation_match"], {"net": 50, "recheck_on": "2025-04-14"})
        self.assertEqual(m["result"], "ledger_exceeds_settlement")
        self.assertEqual((m["ledger_paid_total"], m["summary_total"], m["official_total"]), (550, 500, 500))
        self.assertEqual(pay["warnings"], [MONTH])
        self.assertEqual(pay["scope_difference_months"], 0)
        summary = health(pay)
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(summary["pending_cancellation_match_months"], [MONTH])
        self.assertNotIn("HMTEST", str(pay))
        self.assertNotIn("Synthetic", str(pay))

    def test_recheck_on_and_after_date_does_not_waive_excess(self):
        for day in (14, 15):
            pay = audit(row(1, 50, 14), day=day)
            self.assertIsNone(pay["months"][0]["pending_cancellation_match"])
            self.assertEqual(pay["warnings"], [MONTH])
            self.assertEqual(health(pay)["status"], "partial")

    def test_reconciled_source_drops_warning(self):
        pay = audit(row(1, 0, 14), day=14, official={"confirmed": 300, "expected": 200, "total": 500})
        self.assertEqual(pay["warnings"], [])
        self.assertEqual(health(pay)["pending_cancellation_match_months"], [])
        self.assertEqual(health(pay)["status"], "verified")

    def test_no_match_for_other_differences_or_unverifiable_data(self):
        pending = row(1, 50, 14)
        for pay in (audit(pending, row(2, 10, 2)), audit(pending, official=None),
                    audit(pending, official={"total": 450}), audit(pending, pending),
                    audit(row(1, -50, 14)), audit(pending, row(2, None, 15)),
                    audit(pending, row(2, 10, 16, "unknown"))):
            self.assertIsNone(pay["months"][0]["pending_cancellation_match"])
            self.assertEqual(health(pay)["status"], "partial")

    def test_split_difference_is_separate_from_total(self):
        pay = audit()
        self.assertEqual(pay["months"][0]["received_difference_at_equal_total"], 50)
        self.assertEqual(health(pay)["payment_split_difference_months"], [MONTH])
        self.assertEqual(health(pay)["official_summary_difference_months"], 0)
        for official in ({"total": 500}, {"total": 500, "confirmed": 100, "expected": 100},
                         {"total": 600, "confirmed": 450, "expected": 150}):
            self.assertIsNone(audit(official=official)["months"][0]["received_difference_at_equal_total"])


if __name__ == "__main__":
    unittest.main()
