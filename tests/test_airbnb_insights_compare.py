"""숙박사업 인사이트 — 기간 비교(전일·전주·전월·전분기) 읽기/표시 검사.

시트 `에어비앤비 인사이트` 탭의 `기간 비교` 블록은 `airbnb_insights.py` 가 쓰고,
`run_office_sync.build_airbnb_insights` 가 읽어 `MINT Office` 숙박사업 탭 카드로 넘긴다.
여기서는 (1) 시트 읽기, (2) 없는 값을 지어내지 않는지, (3) 블록이 없을 때도
스냅샷 이력이 오염되지 않는지를 합성 행으로 확인한다.
"""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_office_sync as sync

HEADER = ["구분", "호실", "조회수", "조회수 변동", "예약전환율(%)", "전환율 변동(%p)",
          "첫 페이지 노출률(%)", "검색→조회 전환율(%)", "조회→예약 전환율(%)",
          "직전 스냅샷 대비", "리스팅ID / 비고"]
CMP_HEADER = ["구분", "이번 기간", "일수", "조회수/일", "예약전환율(%)", "첫 페이지 노출률(%)",
              "비교 기간", "일수", "조회수/일", "예약전환율(%)", "첫 페이지 노출률(%)",
              "조회수 증감(%)", "전환율 증감(%p)", "첫 페이지 증감(%p)", "비고"]
ROOM_HEADER = ["호실", "구분", "이번 기간", "일수", "조회수/일", "예약전환율(%)", "첫 페이지 노출률(%)",
               "비교 기간", "일수", "조회수/일", "예약전환율(%)", "첫 페이지 노출률(%)",
               "조회수 증감(%)", "전환율 증감(%p)", "첫 페이지 증감(%p)", "비고"]


def room_rows(room="705"):
    return [
        [f"{room}호", "전일", "12월 12일", 1, 49, 4.5, "", "12월 11일", 1, 53, 2.1, "",
         0, 2.4, "", "첫 페이지 미제공"],
        [f"{room}호", "전주", "12월 7일 ~ 12월 12일", 6, 37.7, 2.77, 45.7, "11월 30일 ~ 12월 6일", 7, 22.4, 2.34, 38.3,
         68.3, 0.43, 7.4, ""],
        [f"{room}호", "전월", "12월 1일 ~ 12월 12일", 12, 31.5, 2.41, 41.4, "11월 1일 ~ 11월 30일", 30, 24.3, 3.19, 41.3,
         29.6, -0.78, 0.1, ""],
        [f"{room}호", "전분기", "10월 1일 ~ 12월 12일", 73, 22.1, 4.05, 41.6, "7월 1일 ~ 9월 30일", 92, 5.97, 8.24, 39.8,
         270.2, -4.19, 1.8, ""],
    ]


def sheet_rows(compare_rows, with_compare=True, with_history=True):
    rows = [
        ["에어비앤비 인사이트 — 조회수·예약전환율 (Osaka Namba Nook 6개 리스팅)"],
        ["수집 2026-12-13 13:21 JST · 기간 11월 12일 ~ 12월 12일 · 에어비앤비 최종 업데이트 12월 12일"],
        ["비교 기준 = 에어비앤비가 표시하는 직전 30일 대비."],
        [],
        HEADER,
        ["전체", "6개 평균", 611, -69, 0.58, -0.61, 61.3, 9.32, 6.36, "조회수 -1", "합계 3665"],
        ["702호", "702", 628, -167, 0.83, -0.39, 63.9, 12.08, 7.48, "조회수 -96", "1738338540034444815"],
        [],
    ]
    if with_history:
        rows += [
            ["스냅샷 이력 (최근 12회)"],
            ["수집 시각", "기간", "최종 업데이트", "조회수 평균", "예약전환율(%)",
             "첫 페이지 노출률(%)", "검색→조회(%)", "조회→예약(%)"],
            ["2026-12-12 19:10", "11월 11일 ~ 12월 11일", "12월 11일", 612, 0.6, 61.3, 9.5, 6.43],
            ["2026-12-13 13:21", "11월 12일 ~ 12월 12일", "12월 12일", 611, 0.58, 61.3, 9.32, 6.36],
            [],
        ]
    if with_compare:
        rows += [["기간 비교 — 전일·전주·전월·전분기 (…)"], CMP_HEADER] + compare_rows
        rows += [["호실별 기간 비교 — 호실마다 …"], ROOM_HEADER] + room_rows()
    return rows


FULL = [
    ["전일", "12월 12일", 1, 174, 0.56, "", "12월 11일", 1, 218, 0.85, 64.4,
     -20.2, -0.29, "", "이번 기간 첫 페이지 노출률 미제공"],
    ["전주", "12월 7일 ~ 12월 12일", 6, 172, 0.42, 62.5, "11월 30일 ~ 12월 6일", 7, 100.6, 0.48, 61.1,
     71, -0.06, 1.4, ""],
    ["전월", "12월 1일 ~ 12월 12일", 12, 140, 0.42, 61.5, "11월 1일 ~ 11월 30일", 30, 123.3, 0.73, 61.9,
     13.6, -0.31, -0.4, ""],
    ["전분기", "10월 1일 ~ 12월 12일", 73, 118.8, 0.75, 62.8, "7월 1일 ~ 9월 30일", 92, 42.9, 1.36, 56.4,
     176.9, -0.61, 6.4, ""],
]


class AirbnbInsightCompareTest(unittest.TestCase):
    def read(self, rows):
        with patch.object(sync, "fetch_range", side_effect=lambda *_a, **_kw: copy.deepcopy(rows)):
            return sync.build_airbnb_insights("synthetic-token")

    def test_four_comparisons_are_read_with_their_previous_period(self):
        out = self.read(sheet_rows(FULL))
        self.assertTrue(out["ok"])
        self.assertEqual([c["name"] for c in out["compare"]], ["전일", "전주", "전월", "전분기"])
        day, week, quarter = out["compare"][0], out["compare"][1], out["compare"][3]
        self.assertEqual((day["period"], day["prev_period"]), ("12월 12일", "12월 11일"))
        self.assertEqual((day["views_per_day"], day["prev_views_per_day"]), (174.0, 218.0))
        self.assertEqual((day["conv_pct"], day["prev_conv_pct"]), (0.56, 0.85))
        self.assertEqual(day["views_delta_pct"], -20.2)
        self.assertEqual(day["conv_delta_pp"], -0.29)
        self.assertIsNone(day["first_page_pct"], "1일 단위 첫 페이지 노출률은 비어 있어야 한다")
        self.assertIsNone(day["fp_delta_pp"])
        self.assertEqual(week["days"], 6.0)
        self.assertEqual(week["fp_delta_pp"], 1.4)
        self.assertEqual(quarter["views_delta_pct"], 176.9)
        self.assertEqual(quarter["conv_delta_pp"], -0.61)

    def test_period_label_survives_the_explanation_sentence(self):
        rows = sheet_rows(FULL)
        rows[2] = ["비교 기준 = 에어비앤비가 표시하는 직전 30일 대비. 아래 `기간 비교`는 전일·전주·전월·전분기를 비교한 값."]
        out = self.read(rows)
        self.assertEqual(out["period"]["label"], "11월 12일 ~ 12월 12일")
        self.assertEqual(out["period"]["updated"], "12월 12일")
        self.assertEqual(out["captured_at"], "2026-12-13 13:21")

    def test_history_does_not_swallow_the_comparison_block(self):
        out = self.read(sheet_rows(FULL))
        self.assertEqual(len(out["history"]), 2)
        self.assertEqual([h["when"] for h in out["history"]],
                         ["2026-12-12 19:10", "2026-12-13 13:21"])

    def test_missing_comparison_block_leaves_compare_empty(self):
        out = self.read(sheet_rows([], with_compare=False))
        self.assertTrue(out["ok"])
        self.assertEqual(out["compare"], [])
        self.assertEqual(len(out["history"]), 2)

    def test_unprovided_period_is_not_filled_in(self):
        rows = FULL[:2] + [[
            "전월", "12월 1일 ~ 12월 12일", 12, 140, 0.42, 61.5, "", "", "", "", "",
            "", "", "", "미제공",
        ]]
        out = self.read(sheet_rows(rows))
        month = out["compare"][2]
        self.assertEqual(month["name"], "전월")
        self.assertIsNone(month["prev_period"] and month["prev_period"].strip() or None)
        self.assertIsNone(month["prev_views_per_day"])
        self.assertIsNone(month["prev_conv_pct"])
        self.assertIsNone(month["views_delta_pct"])
        self.assertEqual(month["note"], "미제공")

    def test_room_comparison_block_is_read_per_room(self):
        out = self.read(sheet_rows(FULL))
        self.assertEqual([b["room"] for b in out["room_compare"]], ["705"])
        day, week = out["room_compare"][0]["rows"][0], out["room_compare"][0]["rows"][1]
        self.assertEqual((day["name"], day["views_per_day"], day["conv_pct"]), ("전일", 49.0, 4.5))
        self.assertIsNone(day["first_page_pct"], "하루 구간 첫 페이지는 비어 있어야 한다")
        self.assertEqual((week["first_page_pct"], week["fp_delta_pp"]), (45.7, 7.4))
        self.assertEqual(week["prev_period"], "11월 30일 ~ 12월 6일")

    def test_room_block_does_not_leak_into_overall_compare_or_history(self):
        out = self.read(sheet_rows(FULL))
        self.assertEqual([c["name"] for c in out["compare"]], ["전일", "전주", "전월", "전분기"])
        self.assertEqual(len(out["history"]), 2)

    def test_missing_room_block_leaves_room_compare_empty(self):
        rows = sheet_rows(FULL)
        cut = [i for i, r in enumerate(rows) if r and str(r[0]).startswith("호실별")][0]
        out = self.read(rows[:cut])
        self.assertEqual(out["compare"][0]["name"], "전일")
        self.assertEqual(out["room_compare"], [])

    def test_old_sheet_without_compare_still_parses_overall_and_rooms(self):
        rows = sheet_rows([], with_compare=False, with_history=False)
        out = self.read(rows)
        self.assertEqual(out["period"]["label"], "11월 12일 ~ 12월 12일")
        self.assertEqual(out["overall"]["views"], 611.0)
        self.assertEqual([r["first_page_pct"] for r in out["rooms"]], [63.9])


if __name__ == "__main__":
    unittest.main()
