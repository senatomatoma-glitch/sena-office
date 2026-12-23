"""Offline cases for source disagreements and uncertain physical occupancy."""
from datetime import date
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from office_airbnb_core import audit_payment_totals
from office_source_health import summarize_source_health
from run_office_sync import build_today_ops

HEADER = ["예약코드", "호실", "체크인", "체크아웃", "박", "게스트", "수령액", "지급일", "상태"]
MONTH = "2026-05"
TODAY = date(2026, 5, 16)


def stay(room="805", code="HMFIXTURE", start=16, end=17, status="확정", amount=300, paid=12):
    return [code, room, f"{MONTH}-{start:02}", f"{MONTH}-{end:02}", "", "Synthetic",
            amount, f"{MONTH}-{paid:02}", status]


def reconcile(*other, official=300, total=350):
    rows = [[MONTH, 200, total-200, total], HEADER, stay(), *other]
    pay = audit_payment_totals(rows, str, {MONTH: {"total": official}}, TODAY)
    board = {"ok": True, "quality": {"ledger": True, "summary": True},
             "ledger_reconciliation": {"ok": True, "complete": True, "payment_audit": pay}}
    health = summarize_source_health({"airbnb_board": board, "today_ops": {"airbnb": {"ok": True}}})
    return pay["months"][0], health["lodging"]


class OfficialDiscrepancy(unittest.TestCase):
    def test_equal_opposite_cancellation_is_only_evidence(self):
        for value in (-50, 50):
            m, health = reconcile(stay(code="HMCANCEL", amount=value, status="취소됨"), total=300+value)
            self.assertTrue(m["official_gap_matches_cancellations"])
            self.assertEqual(m["result"], "official_summary_mismatch")
            self.assertTrue(m["warning"])
            self.assertEqual(m["official_total"], 300)
            self.assertEqual(m["summary_total"], 300+value)
            self.assertEqual(m["ledger_paid_total"], 300+value)
            self.assertEqual(health["status"], "partial")
            self.assertEqual(health["official_gap_cancellation_candidate_months"], [MONTH])
            self.assertNotIn("HMCANCEL", str(m))
            self.assertNotIn("Synthetic", str(m))

    def test_no_candidate_for_other_causes_incomplete_or_zero(self):
        cancelled = stay(code="HMCANCEL", amount=50, status="취소됨")
        for m, health in (reconcile(cancelled, official=400), reconcile(cancelled, official=350),
                          reconcile(cancelled, cancelled), reconcile(cancelled, stay(code="HMELSE")),
                          reconcile(cancelled, stay(code="HMBAD", room="미상")), reconcile(total=300),
                          reconcile(cancelled, official=None)):
            self.assertFalse(m["official_gap_matches_cancellations"])
            self.assertEqual(health["official_gap_cancellation_candidate_months"], [])

    def test_pending_date_is_never_certified(self):
        m, health = reconcile(stay(code="HMPENDING", status="취소", amount=50, paid=20))
        self.assertTrue(m["official_gap_matches_cancellations"])
        self.assertIsNone(m["due_cancellation_match"])
        self.assertEqual(health["status"], "partial")


class PhysicalRoomAvailability(unittest.TestCase):
    def ops(self, *rows):
        return build_today_ops("offline", {}, TODAY.isoformat(), source_rows=[HEADER, *rows])["airbnb"]

    def test_unmapped_today_cannot_claim_vacancy_or_erase_known_stay(self):
        for room in ("", "미상", "1702"):
            o = self.ops(stay("805(2)"), stay(room, code="HMUNKNOWN"))
            self.assertFalse(o["ok"])
            self.assertEqual(o["vacant"], [])
            self.assertEqual([r["room"] for r in o["occupied"]], ["805"])
            self.assertNotIn("HMUNKNOWN", str(o))
            self.assertTrue(o["tomorrow"]["ok"])
            self.assertEqual(len(o["tomorrow"]["vacant"]), 5)

    def test_unmapped_tomorrow_does_not_taint_today(self):
        tomorrow = stay("미상", start=17, end=20)
        o = self.ops(tomorrow)
        self.assertTrue(o["ok"])
        self.assertEqual(len(o["vacant"]), 5)
        self.assertFalse(o["tomorrow"]["ok"])
        self.assertEqual(o["tomorrow"]["vacant"], [])

    def test_unmapped_cancelled_or_checked_out_stays_do_not_hold_nights(self):
        o = self.ops(stay("미상", status="취소됨/메일"), stay("미상", start=12, end=16),
                     stay("미상", start=18, end=19), stay("805(2)"))
        self.assertTrue(o["ok"])
        self.assertEqual(o["vacant"], ["702", "705", "802", "803"])
        self.assertTrue(o["tomorrow"]["ok"])

    def test_tomorrow_unknown_marks_lodging_partial(self):
        ops = self.ops(stay("미상", start=17, end=20))
        data = {"airbnb_board": {"ok": True, "quality": {"summary": True, "ledger": True}},
                "today_ops": {"airbnb": ops}}
        self.assertEqual(summarize_source_health(data)["lodging"]["status"], "partial")

    def test_header_only_is_not_verified_vacancy(self):
        o = self.ops()
        for day in (o, o["tomorrow"]):
            self.assertFalse(day["ok"])
            self.assertEqual(day["vacant"], [])

    def test_invalid_or_unknown_stay_cannot_certify_risky_dates(self):
        for item in (stay(code=""), stay(status="확인중"), stay(end=15), stay()[:3]):
            o = self.ops(item)
            self.assertFalse(o["ok"])
            self.assertEqual(o["vacant"], [])


if __name__ == "__main__":
    unittest.main()
