"""설문 추이 `분기별` 탭(2026-12-14 추가) 회귀 테스트.

`전체 설문 추이`·`지역별 설문 추이`의 분기별 집계는 월별·연도별과 같은
FY24관리용시트(입력일 B열·지역 K열)에서 만들고, 회계연도 분기
Q1(12~2월)·Q2(3~5월)·Q3(6~8월)·Q4(9~11월)로 묶는다.

확인하는 것:
- 분기가 4개월·2개월로 어긋나지 않고 12/1~11/30 회계연도를 석 달씩 자르는지
- 데이터가 처음 잡힌 분기부터 이번 분기까지 한 칸도 빠지지 않는지(빈 분기는 0)
- 전체 합계 = 지역 합계, 분기 합계 = 연도 합계 (모두 같은 줄을 세므로)
- build_form_inquiries 가 periods["quarter"] 를 관리시트 집계로 갈아 끼우는지
"""
import copy
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_office_sync as sync

REGION_COL = 7   # 지역\n地域


def managed_rows(entries):
    """(입력일 'YY/MM', 지역) 목록 → FY24관리용시트 모양의 값 배열(머리글 12행)."""
    rows = [[""] * 12 for _ in range(11)]
    header = [""] * 12
    header[1] = "입력 날짜\n日付"
    header[REGION_COL] = "지역\n地域"
    rows.append(header)
    for month, region in entries:
        row = [""] * 12
        row[1] = month
        row[REGION_COL] = region
        rows.append(row)
    return rows


class FixedDateTime(datetime):
    clock = datetime(2026, 12, 14, 9, 0, tzinfo=timezone(timedelta(hours=9)))

    @classmethod
    def now(cls, tz=None):
        value = cls.clock.astimezone(tz) if tz else cls.clock.replace(tzinfo=None)
        return cls.fromisoformat(value.isoformat())


def quarters_of(periods):
    return dict(zip([b["label"] for b in periods["quarter"]["buckets"]],
                    periods["quarter"]["series"]["all"]))


class QuarterPeriodTests(unittest.TestCase):
    def build(self, entries, today):
        with patch.object(sync, "datetime", FixedDateTime):
            return sync.build_managed_periods(managed_rows(entries), today)

    def test_fiscal_quarters_split_months_into_three(self):
        # 24/12·25/01·25/02 → FY25Q1 / 25/03 → Q2 / 25/05 → Q2 / 25/06 → Q3 / 25/09 → Q4
        today = datetime(2026, 12, 14).date()
        entries = [("24/12", "오사카(大阪府)"), ("25/01", "도쿄(東京都)"), ("25/02", "오사카(大阪府)"),
                   ("25/03", "오사카(大阪府)"), ("25/05", "오사카(大阪府)"), ("25/06", "오사카(大阪府)"),
                   ("25/09", "오사카(大阪府)")]
        p = self.build(entries, today)
        self.assertEqual(quarters_of(p)["FY25Q1"], 3)
        self.assertEqual(quarters_of(p)["FY25Q2"], 2)   # 3~5월
        self.assertEqual(quarters_of(p)["FY25Q3"], 1)   # 6~8월
        self.assertEqual(quarters_of(p)["FY25Q4"], 1)   # 9~11월

    def test_every_quarter_from_first_data_to_current_is_present(self):
        today = datetime(2026, 12, 14).date()
        # 25/01(데이터) → 26/12(이번 분기)까지 8개 분기, 중간에 빈 분기는 0 막대로 남는다.
        p = self.build([("25/01", "오사카(大阪府)"), ("26/12", "도쿄(東京都)")], today)
        labels = [b["label"] for b in p["quarter"]["buckets"]]
        self.assertEqual(labels, ["FY25Q1", "FY25Q2", "FY25Q3", "FY25Q4",
                                  "FY26Q1", "FY26Q2", "FY26Q3", "FY26Q4", "FY27Q1"])
        self.assertEqual(quarters_of(p)["FY26Q2"], 0)
        self.assertEqual(p["quarter"]["span"], "FY25 Q1~FY27 Q1")
        self.assertTrue(p["quarter"]["buckets"][-1]["current"])
        self.assertEqual(p["quarter"]["src"], "fy24")

    def test_tooltip_period_text_and_quarter_keys(self):
        today = datetime(2026, 12, 14).date()
        p = self.build([("24/12", "오사카(大阪府)")], today)
        first = p["quarter"]["buckets"][0]
        self.assertEqual(first["key"], "FY2025Q1")
        self.assertEqual(first["full"], "FY2025 Q1 (24/12~25/02)")
        q2 = [b for b in p["quarter"]["buckets"] if b["label"] == "FY25Q2"][0]
        self.assertEqual(q2["full"], "FY2025 Q2 (25/03~25/05)")
        last = p["quarter"]["buckets"][-1]
        self.assertEqual(last["full"], "FY2027 Q1 (26/12~진행)")

    def test_region_sums_match_the_total_every_quarter(self):
        today = datetime(2026, 12, 14).date()
        entries = [("24/12", "오사카(大阪府)"), ("25/01", "도쿄(東京都)"), ("25/04", "北海道"),
                   ("25/08", "福岡県"), ("26/03", "이치(아이치)"), ("26/11", ""), ("26/12", "교토(京都府)")]
        p = self.build(entries, today)
        q = p["quarter"]
        regions = [k for k in q["series"] if k != "all"]
        for i, bucket in enumerate(q["buckets"]):
            self.assertEqual(sum(q["series"][r][i] for r in regions), q["series"]["all"][i],
                             bucket["label"])
        self.assertEqual(q["sum"], sum(q["series"]["all"]))
        self.assertEqual(q["sum"], p["year"]["sum"])      # 같은 줄을 세므로 합이 같아야 한다

    def test_quarter_sum_equals_year_sum_with_real_shape(self):
        today = datetime(2026, 12, 14).date()
        entries = [("24/12", "오사카(大阪府)"), ("25/01", "오사카(大阪府)"), ("25/02", "도쿄(東京都)"),
                   ("25/11", "도쿄(東京都)"), ("25/12", "도쿄(東京都)"), ("26/06", "오사카(大阪府)"),
                   ("26/11", "福岡県"), ("26/12", "오사카(大阪府)"), ("26/12", "도쿄(東京都)")]
        p = self.build(entries, today)
        self.assertEqual(p["quarter"]["sum"], p["year"]["sum"])
        by_fy = dict(zip([b["label"] for b in p["year"]["buckets"]], p["year"]["series"]["all"]))
        self.assertEqual(by_fy["FY2025"], 4)   # 24/12 + 25/01·02 + 25/11
        self.assertEqual(by_fy["FY2026"], 3)   # 25/12 + 26/06 + 26/11
        self.assertEqual(by_fy["FY2027"], 2)   # 26/12 두 줄

    def test_previous_month_rows_before_2412_are_excluded(self):
        today = datetime(2026, 12, 14).date()
        p = self.build([("24/11", "오사카(大阪府)"), ("24/12", "오사카(大阪府)")], today)
        self.assertEqual(quarters_of(p)["FY25Q1"], 1)


class QuarterOverrideTests(unittest.TestCase):
    """build_form_inquiries 가 관리시트 분기별을 periods['quarter'] 로 올리는지."""

    def test_quarter_is_taken_from_managed_rows(self):
        form_rows = [["2026. 12. 1 오전 10:00:00"] + [""] * 10,
                     ["2026. 12. 2 오후 1:00:00"] + [""] * 9 + ["大阪"]]
        managed = managed_rows([("24/12", "오사카(大阪府)"), ("25/01", "도쿄(東京都)"),
                                ("25/01", "도쿄(東京都)"), ("26/12", "오사카(大阪府)")])

        def fetch(_token, rng, *a, **kw):
            if sync.FORM_TAB in rng:
                return copy.deepcopy(form_rows)
            if sync.MANAGED_TAB in rng:
                return copy.deepcopy(managed)
            raise AssertionError("unexpected range " + rng)

        with patch.object(sync, "datetime", FixedDateTime), \
                patch.object(sync, "fetch_range", side_effect=fetch):
            out = sync.build_form_inquiries("synthetic-token")

        periods = out["periods"]
        self.assertIn("quarter", periods)
        self.assertEqual(periods["quarter"]["label"], "분기별")
        self.assertEqual(periods["quarter"]["src"], "fy24")
        self.assertEqual(quarters_of(periods), {"FY25Q1": 3, "FY25Q2": 0, "FY25Q3": 0,
                                                "FY25Q4": 0, "FY26Q1": 0, "FY26Q2": 0,
                                                "FY26Q3": 0, "FY26Q4": 0, "FY27Q1": 1})
        self.assertEqual(periods["quarter"]["sum"], periods["year"]["sum"])
        self.assertEqual(out["managed"]["quarter_sum"], periods["quarter"]["sum"])

    def test_quarter_falls_back_to_form_sheet_when_managed_is_missing(self):
        form_rows = [["2026. 12. 1 오전 10:00:00"] + [""] * 10]

        def fetch(_token, rng, *a, **kw):
            if sync.FORM_TAB in rng:
                return copy.deepcopy(form_rows)
            return []

        with patch.object(sync, "datetime", FixedDateTime), \
                patch.object(sync, "fetch_range", side_effect=fetch):
            out = sync.build_form_inquiries("synthetic-token")
        # 관리시트가 비면 기존대로 설문지 시트 일/주/월/연 안에 머문다(분기별 키는 없다).
        self.assertNotIn("quarter", out["periods"])
        self.assertEqual(out["managed"]["ok"], False)


class UiWiringTests(unittest.TestCase):
    """화면 쪽 배선: 5탭·분기별 버튼·기간 합 표기·CSS — 빠지면 조용히 4탭으로 돌아간다."""

    root = Path(__file__).resolve().parents[1]

    def test_both_cards_render_five_period_tabs_with_quarter(self):
        html = (self.root / "index.html").read_text(encoding="utf-8")
        self.assertIn("['month', '월별'], ['quarter', '분기별'], ['year', '연도별']", html)
        # 전체 카드와 지역 카드 둘 다 fseg5(5탭) 클래스를 쓴다.
        self.assertIn('class="fseg fseg5" id="fseg-${scope}"', html)
        self.assertIn('class="fseg fseg5" id="fseg-r-${r.key}"', html)

    def test_chart_js_knows_quarter(self):
        js = (self.root / "assets" / "mint-ux.js").read_text(encoding="utf-8")
        self.assertIn("quarter: '분기별'", js)
        self.assertIn("kind === 'quarter'", js)
        self.assertIn("kind === 'month' || kind === 'quarter' || kind === 'year'", js)

    def test_css_keeps_five_tabs_on_one_line(self):
        css = (self.root / "assets" / "mint-ux.css").read_text(encoding="utf-8")
        self.assertIn(".fseg.fseg5", css)
        self.assertIn(".fseg5 .fseg-b", css)
        self.assertIn(".freg-sm .fseg5 .fseg-b", css)

    def test_assets_are_cache_busted_for_the_new_files(self):
        html = (self.root / "index.html").read_text(encoding="utf-8")
        self.assertRegex(html, r"assets/mint-ux\.js\?v=(?:8[5-9]|[9-9][0-9]|[1-9][0-9]{2,})")
        # 청소 방 수 추이 카드 매출 표시로 47 이상으로 올라간다(앞으로 더 올려도 통과).
        self.assertRegex(html, r"assets/mint-ux\.css\?v=(?:4[7-9]|[5-9][0-9]|[1-9][0-9]{2,})")


if __name__ == "__main__":
    unittest.main()
