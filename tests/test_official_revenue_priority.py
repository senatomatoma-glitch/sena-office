"""The official `숙박 공식 수입` line wins; the sheet summary is labelled, never blended.

Covers the 2026-12-14 decision: Office lodging revenue must equal what Airbnb shows,
one month must carry exactly one revenue source, and the structural gap between the
one-row-per-reservation ledger and Airbnb's payout rows must not read as an error.
"""
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import office_airbnb_core as air
import run_office_sync as office
from office_source_health import summarize_source_health

JST = timezone(timedelta(hours=9))
HEADER = ["예약코드", "호실", "체크인", "체크아웃", "박", "게스트", "수령액", "지급일", "상태/원천"]


def summary_row(key, confirmed, expected, nights="10/155"):
    return [key, str(confirmed), str(expected), str(confirmed + expected), nights, "6.5%", "93.5%", "3"]


def ledger_row(code, amount, paid="2026-12-02", status="확정됨", room="702"):
    return [code, room, "2026-12-01", "2026-12-02", "", "SYNTHETIC", str(amount), paid, status]


def official_line(key, received, pending, checked="2026-12-13 09:00 JST", source="Airbnb 공식 웹"):
    return [key, checked, received, pending, received + pending, source, "SHIAWASE | JPY | 호스팅 수입만"]


class FrozenDateTime(datetime):
    clock = datetime(2026, 12, 13, 10, 5, tzinfo=JST)

    @classmethod
    def now(cls, tz=None):
        value = cls.clock.astimezone(tz) if tz else cls.clock.replace(tzinfo=None)
        return cls.fromisoformat(value.isoformat())


class OfficialRevenuePriority(unittest.TestCase):
    def setUp(self):
        self._real_datetime = office.datetime
        office.datetime = FrozenDateTime
        self.addCleanup(setattr, office, "datetime", self._real_datetime)

    def board(self, rows, official_rows=None, apply=True):
        def read(_token, rng, sheet_id=None, render=""):
            if "숙박 공식 수입" in rng:
                return official_rows or []
            return rows
        real = office.fetch_range
        office.fetch_range = read
        try:
            amounts = office.read_official_airbnb_earnings("t", FrozenDateTime.now(JST))
            out = office.build_airbnb_board("t", official=amounts)
            if apply:
                office.apply_official_airbnb_earnings(out, amounts, FrozenDateTime.now(JST))
            return out
        finally:
            office.fetch_range = real

    def test_official_line_becomes_the_revenue_and_summary_is_kept_aside(self):
        rows = [summary_row("2026-12", 1000, 500), HEADER, ledger_row("HM1", 1500)]
        out = self.board(rows, [official_line("2026-12", 1200, 400)])
        month = next(m for m in out["months"] if m["key"] == "2026-12")
        self.assertEqual((month["total"], month["confirmed"], month["expected"]), (1600, 1200, 400))
        self.assertEqual((month["revenue_basis"], month["revenue_official"]), ("official", True))
        self.assertEqual(month["revenue_source"], "Airbnb 공식 웹")
        self.assertEqual(month["source"], "Airbnb 공식 수입 탭")
        # 시트 요약은 지우지 않고 따로 남긴다(조용한 덮어쓰기 금지).
        self.assertEqual(month["summary_revenue"]["total"], 1500)
        self.assertEqual(month["official_summary_difference"], 100)

    def test_month_without_official_line_says_so_and_current_month_stays_pending(self):
        rows = [summary_row("2026-11", 900, 0), summary_row("2027-01", 0, 700),
                HEADER, ledger_row("HM1", 100)]
        out = self.board(rows, [])
        prev = next(m for m in out["months"] if m["key"] == "2026-11")
        cur = next(m for m in out["months"] if m["key"] == "2026-12")
        nxt = next(m for m in out["months"] if m["key"] == "2027-01")
        self.assertEqual(prev["revenue_source"], "에어비앤비 정산(지급일 기준) · 마감")
        self.assertEqual((prev["revenue_basis"], prev["revenue_official"], prev["total"]),
                         ("settlement", False, 900))
        # 당월 공식값이 없으면 숫자를 만들지 않는다(2026-12-13 정책).
        self.assertEqual((cur["total"], cur["has_rev"], cur["revenue_basis"]),
                         (None, False, "official_pending"))
        self.assertEqual(nxt["revenue_source"], "에어비앤비 정산(지급일 기준) · 예약 예상치")

    def test_missing_summary_does_not_show_partial_ledger_as_revenue(self):
        rows = [HEADER, ledger_row("HM1", 300, "2026-11-04"),
                ledger_row("HM1", 300, "2026-11-04")]
        month = next(m for m in self.board(rows)["months"] if m["key"] == "2026-11")
        self.assertFalse(month["has_rev"])
        self.assertIsNone(month["ledger_paid_total"])

    def test_zero_net_dated_payments_are_not_missing(self):
        rows = [HEADER, ledger_row("HM1", 300, "2026-11-04"),
                ledger_row("HM1", -300, "2026-11-04")]
        month = next(m for m in self.board(rows)["months"] if m["key"] == "2026-11")
        self.assertTrue(month["has_rev"])
        self.assertEqual(month["total"], 0)

    def test_future_cancelled_payment_is_not_certified_as_ledger_fallback(self):
        rows = [HEADER, ledger_row("HM1", 300, "2027-01-04", status="취소됨")]
        month = next(m for m in self.board(rows)["months"] if m["key"] == "2027-01")
        self.assertFalse(month["has_rev"])
        self.assertEqual(month["revenue_source"], "원장 미래 취소 지급 확인 대기")

    def test_status_only_duplicate_payment_is_not_counted_twice(self):
        rows = [HEADER, ledger_row("HM1", 300, "2026-11-04"),
                ledger_row("HM1", 300, "2026-11-04", status="취소됨")]
        month = next(m for m in self.board(rows)["months"] if m["key"] == "2026-11")
        self.assertFalse(month["has_rev"])
        self.assertIsNone(month["ledger_paid_total"])

    def test_next_month_projection_uses_official_total(self):
        rows = [summary_row("2027-01", 0, 700), HEADER, ledger_row("HM1", 700, "2027-01-04")]
        board = self.board(rows, [official_line("2027-01", 0, 800)])
        self.assertEqual(board["next_month"]["total"], 800)
        self.assertEqual(board["next_month"]["revenue_basis"], "official")

    def test_month_without_summary_row_falls_back_to_ledger_payout_date(self):
        rows = [[], HEADER, ledger_row("HM1", 300, "2026-12-04"),
                ledger_row("HM2", 200, "2026-12-09", status="취소됨")]
        out = self.board(rows, [], apply=False)
        month = next(m for m in out["months"] if m["key"] == "2026-12")
        self.assertEqual(month["revenue_source"], "원장(지급일 기준) · 공식 확인 전")
        self.assertEqual((month["revenue_basis"], month["total"]), ("ledger", 500))
        self.assertEqual(month["ledger_paid_total"], 500)

    def test_badge_state_marks_only_the_current_month_as_waiting(self):
        # '확인 전'은 당월에만 뜻이 있다: 전달은 마감·정산이 끝났고, 익월·다다음달은 예상치다.
        rows = [summary_row("2026-11", 900, 0), summary_row("2027-01", 0, 700),
                summary_row("2027-02", 0, 300), HEADER, ledger_row("HM1", 100)]
        out = self.board(rows, [])
        states = {m["role"]: m["revenue_state"] for m in out["months"]}
        self.assertEqual(states, {"전달": "settled", "당월": "waiting",
                                  "익월": "forecast", "다다음달": "forecast"})
        # 출처 라벨도 같은 뜻이어서, 호버·상세창이 마감된 달을 '확인 전'이라 부르지 않는다.
        by_role = {m["role"]: m for m in out["months"]}
        self.assertEqual(by_role["전달"]["revenue_source"], "에어비앤비 정산(지급일 기준) · 마감")
        self.assertEqual(by_role["익월"]["revenue_source"], "에어비앤비 정산(지급일 기준) · 예약 예상치")
        self.assertEqual(by_role["다다음달"]["revenue_source"], "에어비앤비 정산(지급일 기준) · 예약 예상치")
        # 익월 사본(next_month)에도 같은 상태가 따라간다.
        self.assertEqual(out["next_month"]["revenue_state"], "forecast")

    def test_official_line_clears_the_badge_state(self):
        rows = [summary_row("2026-11", 900, 0), summary_row("2026-12", 1000, 500),
                HEADER, ledger_row("HM1", 1500)]
        out = self.board(rows, [official_line("2026-12", 1200, 400)])
        by_key = {m["key"]: m for m in out["months"]}
        self.assertEqual(by_key["2026-12"]["revenue_state"], "official")
        self.assertEqual(by_key["2026-11"]["revenue_state"], "settled")


class PaymentAuditExplanation(unittest.TestCase):
    def audit(self, rows, official=None, today=date(2026, 12, 14)):
        return air.audit_payment_totals(rows, lambda x: x, official=official, today=today)

    def test_ledger_below_summary_requires_evidence_not_a_financial_error(self):
        # A plausible explanation is not proof of the remaining gap.
        rows = [summary_row("2026-12", 1000, 500), HEADER,
                ledger_row("HM1", 1000), ledger_row("HM2", 200, status="취소됨")]
        out = self.audit(rows)
        m = out["months"][0]
        self.assertEqual((m["ledger_paid_total"], m["difference_vs_paid"]), (1200, 300))
        self.assertEqual(m["result"], "ledger_shortfall_review")
        self.assertFalse(m["warning"])
        self.assertTrue(m["review_required"])
        self.assertEqual((out["warning_months"], out["scope_difference_total"]), (0, 0))
        self.assertEqual((out["review_months"], out["review_total"]), (1, 300))

    def test_ledger_above_settlement_warns(self):
        rows = [summary_row("2026-12", 100, 0), HEADER, ledger_row("HM1", 900)]
        out = self.audit(rows)
        m = out["months"][0]
        self.assertEqual(m["result"], "ledger_exceeds_settlement")
        self.assertTrue(m["warning"])
        self.assertEqual(out["warnings"], ["2026-12"])

    def test_official_disagreeing_with_summary_warns(self):
        rows = [summary_row("2026-12", 100, 0), HEADER, ledger_row("HM1", 100)]
        official = {"2026-12": {"total": 160}}
        m = self.audit(rows, official=official)["months"][0]
        self.assertEqual(m["result"], "official_summary_mismatch")
        self.assertTrue(m["warning"])
        self.assertEqual((m["official_total"], m["difference_vs_official"]), (160, 60))

    def test_unpaid_future_month_is_informational(self):
        rows = [summary_row("2027-03", 0, 500), HEADER, ledger_row("HM1", 400, "2027-03-05")]
        m = self.audit(rows)["months"][0]
        self.assertEqual(m["result"], "future_period")
        self.assertFalse(m["warning"])

    def test_explained_difference_keeps_lodging_verified(self):
        audit = self.audit([summary_row("2026-12", 1000, 500), HEADER, ledger_row("HM1", 1000),
                            ledger_row("HM2", 500, status="취소됨")])
        board = {"ok": True, "quality": {"summary": True, "ledger": True},
                 "months": [{"key": "2026-12", "role": "당월", "summary_nights": 10, "ledger_nights": 10,
                             "occupancy_overlaps": [], "revenue_source": "Airbnb 공식 웹"}],
                 "ledger_reconciliation": {"ok": True, "complete": True, "difference_months": 0,
                                           "capacity_difference_months": 0, "overlap_days": 0,
                                           "zero_night_count": 0, "payment_audit": audit}}
        health = summarize_source_health({"airbnb_board": board, "today_ops": {"airbnb": {"ok": True}}})
        self.assertEqual(health["lodging"]["status"], "verified")
        self.assertEqual(health["lodging"]["payment_scope_difference_months"], 1)
        self.assertEqual(health["lodging"]["payment_warning_months"], 0)

    def test_official_summary_mismatch_survives_incomplete_or_missing_ledger(self):
        summary = summary_row("2026-12", 100, 0)
        official = {"2026-12": {"total": 160}}
        for rows in ([summary, HEADER, ledger_row("HM1", 100), ledger_row("HM1", 100)],
                     [summary]):
            out = self.audit(rows, official=official)
            m = out["months"][0]
            self.assertFalse(m["complete"])
            self.assertFalse(m["ledger_complete"])
            self.assertIsNone(m["ledger_paid_total"])
            self.assertEqual(m["official_summary_difference"], 60)
            self.assertEqual(m["result"], "official_summary_mismatch")
            self.assertTrue(m["warning"])

    def test_confirmed_official_total_does_not_certify_unexplained_ledger_gap(self):
        out = self.audit([summary_row("2026-12", 100, 0), HEADER, ledger_row("HM1", 50)],
                         official={"2026-12": {"total": 100}})
        self.assertEqual(out["warning_months"], 0)
        self.assertEqual(out["review_months"], 1)
        self.assertEqual(out["months"][0]["official_summary_difference"], 0)
        self.assertEqual(out["months"][0]["result"], "ledger_shortfall_review")
        board = {"ok": True, "quality": {"summary": True, "ledger": True}, "months": [],
                 "ledger_reconciliation": {"ok": True, "complete": True, "payment_audit": out}}
        health = summarize_source_health({"airbnb_board": board, "today_ops": {"airbnb": {"ok": True}}})
        self.assertEqual(health["lodging"]["status"], "partial")
        self.assertEqual(health["lodging"]["payment_review_months"], 1)

    def test_signed_payments_and_cancelled_rows_are_kept_separate_from_occupancy(self):
        rows = [HEADER, ledger_row("HM1", 300), ledger_row("HM1", -100),
                ledger_row("HM2", 200, status="취소됨")]
        m = self.audit(rows)["months"][0]
        self.assertTrue(m["ledger_complete"])
        self.assertFalse(m["summary_valid"])
        self.assertEqual(m["ledger_paid_total"], 400)
        self.assertEqual(m["ledger_payment_row_count"], 3)


if __name__ == "__main__":
    unittest.main()
