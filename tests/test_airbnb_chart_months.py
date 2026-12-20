"""📈 월별 총매출 그래프 확장(향후 6개월): 전월 + 당월 + 향후 5개월 = 7개 막대.

세나님 요청(2026-12-20): "향후 6개월껀 그래프로 보고 싶어".
- `airbnb_board.months`(전달·당월·익월·다다음달 4개월)는 다른 카드가 그대로 쓰므로 줄이지 않는다.
- 그래프 전용 `airbnb_board.chart_months` 가 2026-11~2027-05 7개월을 같은 출처 규칙으로 싣는다:
  공식 수입 줄이 있으면 공식 값, 없으면 시트 월 요약(지급일 기준), 그것도 없으면 0원.
"""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_office_sync as office

JST = timezone(timedelta(hours=9))
HEADER = ["예약코드", "호실", "체크인", "체크아웃", "박", "게스트", "수령액", "지급일", "상태/원천"]


def summary_row(key, confirmed, expected, nights="10/155"):
    return [key, f"¥{confirmed:,}", f"¥{expected:,}", f"¥{confirmed + expected:,}",
            nights, "80.60%", "19.40%", "3"]


def official_line(key, received, pending, checked="2026-12-20 10:57 JST",
                  source="Airbnb 공식 웹"):
    return [key, checked, received, pending, received + pending, source,
            "SHIAWASE | JPY | 호스팅 수입만"]


class FrozenDateTime(datetime):
    clock = datetime(2026, 12, 20, 11, 33, tzinfo=JST)

    @classmethod
    def now(cls, tz=None):
        value = cls.clock.astimezone(tz) if tz else cls.clock.replace(tzinfo=None)
        return cls.fromisoformat(value.isoformat())


def live_summary_rows():
    """2026-12-20 `에어비앤비 매출` 탭 월 요약 그대로(확정, 예상)."""
    data = [
        ("2026-11", 1102134, 0),
        ("2026-12", 499130, 633915),
        ("2027-01", 0, 821321),
        ("2027-02", 0, 484337),
        ("2027-03", 0, 615937),
        ("2027-04", 0, 538135),
        ("2027-05", 0, 387255),
    ]
    return [summary_row(k, c, e) for k, c, e in data]


class AirbnbChartMonths(unittest.TestCase):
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

    def test_chart_has_previous_month_plus_six_future_months(self):
        out = self.board(live_summary_rows(), [official_line("2026-12", 557357, 575688)])
        chart = out["chart_months"]
        self.assertEqual([m["key"] for m in chart],
                         ["2026-11", "2026-12", "2027-01", "2027-02", "2027-03", "2027-04", "2027-05"])
        self.assertEqual([m["label"] for m in chart],
                         ["11월", "12월", "1월", "2월", "3월", "4월", "5월"])
        self.assertEqual([m["role"] for m in chart],
                         ["전달", "당월", "익월", "다다음달", "3개월 후", "4개월 후", "5개월 후"])
        # 다른 카드가 쓰는 4개월 목록은 그대로다.
        self.assertEqual([m["key"] for m in out["months"]],
                         ["2026-11", "2026-12", "2027-01", "2027-02"])
        self.assertEqual([m["key"] for m in out["future_months"]], ["2027-01", "2027-02"])

    def test_chart_amounts_follow_official_then_summary_without_inventing(self):
        out = self.board(live_summary_rows(), [official_line("2026-12", 557357, 575688)])
        chart = {m["key"]: m for m in out["chart_months"]}
        # 11월: 마감된 전달 실적(시트 월 요약, 지급일 기준)
        self.assertEqual((chart["2026-11"]["confirmed"], chart["2026-11"]["expected"],
                          chart["2026-11"]["total"]), (1102134, 0, 1102134))
        self.assertEqual((chart["2026-11"]["revenue_state"], chart["2026-11"]["revenue_basis"]),
                         ("settled", "settlement"))
        self.assertEqual(chart["2026-11"]["revenue_source"], "에어비앤비 정산(지급일 기준) · 마감")
        # 12월: Airbnb 공식 수입(수령 완료 557,357 + 수령 예정 575,688)
        self.assertEqual((chart["2026-12"]["confirmed"], chart["2026-12"]["expected"],
                          chart["2026-12"]["total"]), (557357, 575688, 1133045))
        self.assertEqual((chart["2026-12"]["revenue_basis"], chart["2026-12"]["revenue_official"],
                          chart["2026-12"]["revenue_state"]), ("official", True, "official"))
        self.assertEqual(chart["2026-12"]["summary_revenue"]["total"], 1133045)
        # 1~5월: 시트 월 요약 예약 예상치(확정 0 + 예상)
        expected = {"2027-01": 821321, "2027-02": 484337, "2027-03": 615937,
                    "2027-04": 538135, "2027-05": 387255}
        for key, amount in expected.items():
            m = chart[key]
            self.assertEqual((m["confirmed"], m["expected"], m["total"]), (0, amount, amount))
            self.assertEqual((m["revenue_state"], m["has_rev"]), ("forecast", True))
            self.assertEqual(m["revenue_source"], "에어비앤비 정산(지급일 기준) · 예약 예상치")
            self.assertFalse(m["revenue_official"])

    def test_chart_shares_month_objects_so_official_earnings_reach_the_chart(self):
        out = self.board(live_summary_rows(), [official_line("2026-12", 557357, 575688)])
        cur = next(m for m in out["months"] if m["role"] == "당월")
        self.assertIs(out["chart_months"][1], cur)
        self.assertEqual(out["chart_months"][1]["total"], 1133045)

    def test_future_month_without_summary_row_shows_zero_not_a_guess(self):
        rows = [summary_row("2026-11", 900000, 0), summary_row("2026-12", 0, 500000),
                summary_row("2027-01", 0, 400000), HEADER]
        out = self.board(rows, [official_line("2026-12", 300000, 200000)])
        chart = {m["key"]: m for m in out["chart_months"]}
        for key in ("2027-02", "2027-03", "2027-04", "2027-05"):
            m = chart[key]
            self.assertEqual((m["total"], m["confirmed"], m["expected"]), (0, None, None))
            self.assertFalse(m["has_rev"])
            self.assertEqual(m["revenue_source"], "원장 계산(매출 집계 전)")

    def test_duplicated_summary_row_is_not_shown_as_revenue_on_the_chart(self):
        rows = [summary_row("2026-11", 900000, 0), summary_row("2027-03", 100, 200),
                summary_row("2027-03", 100, 200), HEADER]
        out = self.board(rows, [])
        m = next(x for x in out["chart_months"] if x["key"] == "2027-03")
        self.assertFalse(m["has_rev"])
        self.assertIsNone(m["total"])
        self.assertEqual(m["revenue_source"], "정산 월 요약 확인 대기")

    def test_official_line_also_overrides_a_far_future_chart_month(self):
        rows = [summary_row("2027-04", 0, 500000), HEADER]
        out = self.board(rows, [official_line("2027-04", 100000, 450000)])
        m = next(x for x in out["chart_months"] if x["key"] == "2027-04")
        self.assertEqual((m["confirmed"], m["expected"], m["total"]), (100000, 450000, 550000))
        self.assertEqual((m["revenue_basis"], m["revenue_official"]), ("official", True))
        self.assertEqual(m["revenue_source"], "Airbnb 공식 웹")


if __name__ == "__main__":
    unittest.main()
