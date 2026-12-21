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


def health(pay, months=None):
    return summarize_source_health({
        "airbnb_board": {"ok": True, "quality": {"summary": True, "ledger": True},
                         "months": months or [],
                         "ledger_reconciliation": {"ok": True, "complete": True, "payment_audit": pay}},
        "today_ops": {"airbnb": {"ok": True}},
    })["lodging"]


class TestPendingCancellation(unittest.TestCase):
    def test_pending_current_official_is_distinct_from_verified_zero(self):
        rows = [[MONTH, 0, 0, 0], HEADER, row(1, 0, 1, "확정")]
        empty = audit_payment_totals(rows, str, {}, date(2025, 4, 10))
        current = {"role": "당월", "revenue_basis": "official_pending",
                   "revenue_state": "waiting", "has_rev": False, "total": None}
        self.assertEqual(health(empty, [current])["status"], "partial")
        self.assertTrue(health(empty, [current])["current_official_pending"])
        zero = audit_payment_totals(rows, str, {MONTH: {"confirmed": 0, "expected": 0, "total": 0}},
                                    date(2025, 4, 10))
        valid = {"role": "당월", "revenue_basis": "official",
                 "revenue_state": "official", "has_rev": True, "total": 0}
        self.assertEqual(health(zero, [valid])["status"], "verified")
        self.assertFalse(health(zero, [valid])["current_official_pending"])
        for role in ("전달", "익월"):
            self.assertEqual(health(empty, [{"role": role, "has_rev": False}])["status"], "verified")

    def test_balances_only_with_pending_cancellation_is_not_certified(self):
        for amount in (50, -50):
            rows = [[MONTH, 350, 150, 500], HEADER, row(0, 500 - amount, 1, "확정"),
                    row(1, amount, 14)]
            pay = audit_payment_totals(rows, str, {MONTH: OFFICIAL}, date(2025, 4, 10))
            m = pay["months"][0]
            self.assertEqual(m["result"], "cancellation_payment_pending")
            self.assertEqual((m["difference_vs_paid"], m["ledger_paid_total"]), (0, 500))
            self.assertEqual((pay["scope_difference_months"], pay["scope_difference_total"]), (0, 0))
            self.assertEqual((pay["warning_months"], pay["review_months"]), (0, 0))
            self.assertEqual(health(pay)["cancellation_payment_pending_months"], [MONTH])
            self.assertEqual(health(pay)["status"], "partial")

    def test_future_reference_and_zero_placeholder_stay_informational(self):
        pay = audit(row(1, 0, 16))
        self.assertEqual(pay["months"][0]["result"], "matches")
        self.assertEqual(health(pay)["status"], "verified")
        rows = [[MONTH, 0, 500, 500], HEADER, row(0, 450, 1, "확정"), row(1, 50, 14)]
        future = audit_payment_totals(rows, str, {}, date(2025, 3, 31))
        self.assertEqual(future["months"][0]["result"], "future_period")
        self.assertEqual(health(future)["cancellation_payment_pending_months"], [])
        self.assertEqual(health(future)["status"], "verified")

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
            pay = audit(row(1, 50, 14), row(2, 0, 19), day=day)
            self.assertIsNone(pay["months"][0]["pending_cancellation_match"])
            self.assertEqual(pay["months"][0]["due_cancellation_match"],
                             {"net": 50, "latest_due": "2025-04-14"})
            self.assertEqual(health(pay)["due_cancellation_match_months"], [MONTH])
            self.assertEqual(pay["months"][0]["result"], "ledger_exceeds_settlement")
            self.assertEqual(pay["warnings"], [MONTH])
            self.assertEqual(health(pay)["status"], "partial")

    def test_due_match_requires_complete_comparable_figures_and_all_nonzero_dates(self):
        due = row(1, 50, 9)
        for pay in (audit(due, row(2, 10, 14)), audit(due, row(2, 10, 2, "확정")),
                    audit(due, official=None), audit(due, official={"total": 450}),
                    audit(due, due), audit(due, row(3, None, 2))):
            self.assertIsNone(pay["months"][0]["due_cancellation_match"])
            self.assertEqual(health(pay)["due_cancellation_match_months"], [])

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
