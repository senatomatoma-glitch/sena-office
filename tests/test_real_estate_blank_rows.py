"""'날짜만 있는 빈 줄' 집계 제외 회귀 테스트 (2026-12-14).

세나님 지시: "응, 날짜만 있는 빈 줄은 집계에서 빼줘 (26/12 → 55건)".
FY24관리용시트 아래쪽에 입력일(B열)만 `26/12`로 채워진 빈 줄이 56줄 있어
`전체 설문 추이`의 26/12·FY27Q1·기타가 111건/63건으로 부풀었다.

확인하는 것:
- 입력일 말고 다른 칸이 전부 빈 줄은 월별·분기별·연도별·지역별 어디에도 안 세진다
- 담당자·지역·진행도 중 하나만 있어도, 고객 이름·메모만 있어도 '실제 접수 건'이라 1건으로 센다
- 진행도만 공란인 실제 접수 건은 기존대로 1건
- 제외한 빈 줄 수(excluded_blank)가 데이터에 남고, 전체 합계 = 지역 합계가 유지된다
"""
import copy
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_office_sync as sync

DATE_COL = 1      # 입력 날짜\n日付
STAFF_COL = 4     # 담당자
REGION_COL = 7    # 지역\n地域
STAGE_COL = 8     # 진행도 進捗状況
CUSTOMER_COL = 5  # 입주자 이름
MEMO_COL = 10     # なんでも뭐든지 메모
ENTRY_END_COL = 14  # 重説実施日/契約実施日 — 사람이 적는 마지막 열


def managed_rows(entries):
    """[{'date','staff','region','stage','customer','memo'}] → FY24관리용시트 모양(머리글 12행)."""
    rows = [[""] * 15 for _ in range(11)]
    header = [""] * 15
    header[DATE_COL] = "입력 날짜\n日付"
    header[STAFF_COL] = "담당자"
    header[REGION_COL] = "지역\n地域"
    header[STAGE_COL] = "진행도 進捗状況"
    header[ENTRY_END_COL] = "重説実施日/\n契約実施日"
    rows.append(header)
    for e in entries:
        row = [""] * 15
        row[DATE_COL] = e.get("date", "")
        row[STAFF_COL] = e.get("staff", "")
        row[REGION_COL] = e.get("region", "")
        row[STAGE_COL] = e.get("stage", "")
        row[CUSTOMER_COL] = e.get("customer", "")
        row[MEMO_COL] = e.get("memo", "")
        for i, v in (e.get("leftovers") or {}).items():
            while len(row) <= i:
                row.append("")
            row[i] = v
        row += [""] * max(0, 32 - len(row))
        rows.append(row)
    return rows


# 실제 시트(2026-12-14) 빈 줄 297~352행에 따라넘어온 값:
#   T열 '안내전' · V열 '미확인' · W열 '서류계약（書類契約）' · AD~AF열 '#N/A'
LEFTOVER_CELLS = {19: "안내전", 21: "미확인", 22: "서류계약（書類契約）",
                  29: "#N/A", 30: "#N/A", 31: "#N/A"}


class FixedDateTime(datetime):
    clock = datetime(2026, 12, 14, 9, 0, tzinfo=timezone(timedelta(hours=9)))

    @classmethod
    def now(cls, tz=None):
        value = cls.clock.astimezone(tz) if tz else cls.clock.replace(tzinfo=None)
        return cls.fromisoformat(value.isoformat())


def quarters_of(periods):
    return dict(zip([b["label"] for b in periods["quarter"]["buckets"]],
                    periods["quarter"]["series"]["all"]))


TODAY = datetime(2026, 12, 14).date()


class DateOnlyBlankRowTests(unittest.TestCase):
    def build(self, entries):
        with patch.object(sync, "datetime", FixedDateTime):
            return sync.build_managed_periods(managed_rows(entries), TODAY)

    def test_row_with_only_a_date_is_not_counted(self):
        # 26/12 날짜만 있는 빈 줄 3개 + 실제 접수 1건 → 26/12는 1건.
        entries = [{"date": "26/12"}, {"date": "26/12"}, {"date": "26/12"},
                   {"date": "26/12", "staff": "02 しろ", "region": "오사카(大阪府)",
                    "stage": "13. 입주 대기"}]
        p = self.build(entries)
        by_month = dict(zip([b["key"] for b in p["month"]["buckets"]], p["month"]["series"]["all"]))
        self.assertEqual(by_month["2026-12"], 1)
        self.assertEqual(quarters_of(p)["FY27Q1"], 1)
        by_fy = dict(zip([b["label"] for b in p["year"]["buckets"]], p["year"]["series"]["all"]))
        self.assertEqual(by_fy["FY2027"], 1)
        self.assertEqual(p["excluded_blank"], 3)

    def test_blank_rows_do_not_land_in_etc_region(self):
        # 빈 줄은 지역이 비어 있으므로 그대로 두면 전부 '기타'로 63건이 됐다.
        entries = [{"date": "26/12"} for _ in range(5)] + \
                  [{"date": "26/12", "region": "오사카(大阪府)", "staff": "03 李"}]
        p = self.build(entries)
        self.assertEqual(p["quarter"]["series"]["etc"][-1], 0)
        self.assertEqual(p["quarter"]["series"]["osaka"][-1], 1)
        self.assertEqual(p["month"]["series"]["etc"][-1], 0)

    def test_every_period_kind_uses_the_same_exclusion(self):
        entries = [{"date": "26/12"}, {"date": "26/12"}, {"date": "26/12", "staff": "07イム"}]
        p = self.build(entries)
        self.assertEqual(p["month"]["sum"], 1)
        self.assertEqual(p["quarter"]["sum"], 1)
        self.assertEqual(p["year"]["sum"], 1)
        self.assertEqual(p["quarter"]["sum"], p["year"]["sum"])

    def test_region_series_still_adds_up_to_the_total(self):
        entries = [{"date": "26/12"}, {"date": "26/12"},
                   {"date": "26/12", "region": "도쿄(東京都)"},
                   {"date": "26/11", "staff": "09ソラ"}]
        p = self.build(entries)
        for kind in ("month", "quarter", "year"):
            keys = [k for k in p[kind]["series"] if k != "all"]
            for i, bucket in enumerate(p[kind]["buckets"]):
                self.assertEqual(sum(p[kind]["series"][k][i] for k in keys),
                                 p[kind]["series"]["all"][i], f"{kind} {bucket['key']}")

    def test_blank_row_with_a_row_number_still_counts_as_blank(self):
        # ＃(A열 행 번호)만 남은 줄도 화면에는 0건이어야 한다. index 0은 무시한다.
        rows = managed_rows([{"date": "26/12", "staff": "02 しろ"}])
        blank = [""] * 15
        blank[0] = "873"
        blank[DATE_COL] = "26/12"
        rows.append(blank)
        with patch.object(sync, "datetime", FixedDateTime):
            p = sync.build_managed_periods(rows, TODAY)
        self.assertEqual(p["quarter"]["series"]["all"][-1], 1)
        self.assertEqual(p["excluded_blank"], 1)


class RealEntryKeptTests(unittest.TestCase):
    """날짜 외에 한 칸이라도 값이 있으면 실제 접수 건 — 빼면 안 된다."""

    def build(self, entries):
        with patch.object(sync, "datetime", FixedDateTime):
            return sync.build_managed_periods(managed_rows(entries), TODAY)

    def _assert_one(self, entry):
        p = self.build([entry])
        self.assertEqual(p["quarter"]["series"]["all"][-1], 1, entry)
        self.assertEqual(p["excluded_blank"], 0, entry)

    def test_staff_only_row_counts(self):
        self._assert_one({"date": "26/12", "staff": "02 しろ"})

    def test_region_only_row_counts(self):
        self._assert_one({"date": "26/12", "region": "오사카(大阪府)"})

    def test_stage_only_row_counts(self):
        self._assert_one({"date": "26/12", "stage": "10-1. 모시코미중"})

    def test_customer_name_only_row_counts(self):
        self._assert_one({"date": "26/12", "customer": "이승민 李 承旻"})

    def test_memo_only_row_counts(self):
        self._assert_one({"date": "26/12", "memo": "전화 상담만 함"})

    def test_staff_and_region_without_stage_counts(self):
        # 진행도만 공란인 실제 접수 건은 기존대로 1건(관리 건 포함).
        self._assert_one({"date": "26/12", "staff": "セナ", "region": "도쿄(東京都)"})

    def test_whitespace_only_cells_do_not_make_a_row_real(self):
        # 공백만 있는 칸은 값이 아니다 — 그 줄뿐이면 집계할 줄이 없어 빈 결과(기존과 같은 {}).
        p = self.build([{"date": "26/12", "staff": "   ", "region": " ", "memo": ""}])
        self.assertEqual(p, {})


class LeftoverCellTests(unittest.TestCase):
    """실제 시트의 빈 줄은 '전체가 빈 줄'이 아니다 — T·V·W열 드롭다운 기본값과 AD~AF열 #N/A
    수식이 따라 넘어와 있어서, 입력 칸(A~O열)만 보고 빈 줄인지 가려야 한다."""

    def build(self, entries):
        with patch.object(sync, "datetime", FixedDateTime):
            return sync.build_managed_periods(managed_rows(entries), TODAY)

    def test_leftover_dropdown_and_na_formulas_do_not_make_a_row_real(self):
        p = self.build([{"date": "26/12", "leftovers": LEFTOVER_CELLS}])
        self.assertEqual(p, {})   # 세는 줄이 없으면 기존대로 빈 결과

    def test_row_with_token_entry_and_leftovers_still_counts(self):
        entry = {"date": "26/12", "staff": "02 しろ", "leftovers": LEFTOVER_CELLS}
        p = self.build([entry])
        self.assertEqual(p["quarter"]["series"]["all"][-1], 1)
        self.assertEqual(p["excluded_blank"], 0)

    def test_leftover_columns_are_found_by_header_not_by_fixed_position(self):
        # 머리글이 밀려 '重説実施日' 위치가 바뀌면 마지막 입력 열도 같이 움직인다
        # (2026-12-10 열 밀림 사고). 여기서는 10번째로 당겨지고 12번째에 남은 값이 있다.
        rows = [[""] * 17 for _ in range(11)]
        header = [""] * 17
        header[DATE_COL] = "입력 날짜\n日付"
        header[REGION_COL] = "지역\n地域"
        header[10] = "重説実施日/\n契約実施日"
        rows.append(header)
        counted = [""] * 17
        counted[DATE_COL] = "26/12"
        counted[REGION_COL] = "오사카(大阪府)"
        blank = [""] * 17
        blank[DATE_COL] = "26/12"
        blank[12] = "안내전"          # 입력 열 밖으로 밀린 드롭다운 기본값
        rows += [counted, blank]
        with patch.object(sync, "datetime", FixedDateTime):
            p = sync.build_managed_periods(rows, TODAY)
        self.assertEqual(p["quarter"]["series"]["osaka"][-1], 1)
        self.assertEqual(p["excluded_blank"], 1)


class OutOfScopeTests(unittest.TestCase):
    def build(self, entries):
        with patch.object(sync, "datetime", FixedDateTime):
            return sync.build_managed_periods(managed_rows(entries), TODAY)

    def test_rows_before_2412_are_still_left_out(self):
        p = self.build([{"date": "24/11"}, {"date": "24/12", "staff": "03 李"}])
        self.assertEqual(quarters_of(p)["FY25Q1"], 1)
        # 24/11 빈 줄은 원래부터 범위 밖이라 '제외한 빈 줄'로 세지 않는다.
        self.assertEqual(p["excluded_blank"], 0)

    def test_rows_without_a_date_are_ignored_as_before(self):
        p = self.build([{"staff": "02 しろ", "region": "오사카(大阪府)"},
                        {"date": "26/12", "staff": "02 しろ"}])
        self.assertEqual(p["quarter"]["series"]["all"][-1], 1)
        self.assertEqual(p["excluded_blank"], 0)


class FormInquiryWiringTests(unittest.TestCase):
    def test_managed_block_reports_excluded_blank_rows(self):
        form_rows = [["2026. 12. 1 오전 10:00:00"] + [""] * 10]
        managed = managed_rows([{"date": "26/12"}, {"date": "26/12"},
                                {"date": "26/12", "staff": "02 しろ", "region": "오사카(大阪府)"}])

        def fetch(_token, rng, *a, **kw):
            if sync.FORM_TAB in rng:
                return copy.deepcopy(form_rows)
            if sync.MANAGED_TAB in rng:
                return copy.deepcopy(managed)
            raise AssertionError("unexpected range " + rng)

        with patch.object(sync, "datetime", FixedDateTime), \
                patch.object(sync, "fetch_range", side_effect=fetch):
            out = sync.build_form_inquiries("synthetic-token")

        self.assertEqual(out["managed"]["quarter_sum"], 1)
        self.assertEqual(out["managed"]["year_sum"], 1)
        self.assertEqual(out["managed"]["excluded_blank"], 2)
        self.assertEqual(quarters_of(out["periods"])["FY27Q1"], 1)


if __name__ == "__main__":
    unittest.main()
