"""멤버별 매출(🎯 멤버별 성약률 카드) 집계 테스트 (2026-12-18).

세나님 요청: "여기에 멤버별 매출도 넣어줘" — 성약률 카드에 멤버별 매출을 함께 보여준다.

확인하는 것:
- 매출은 매출 카드와 같은 규칙(모시코미 들어간 달(D열)·매출(1)(2)·24/12 이후)으로 센다
- 매출(1)이 비면 매출(2)를 쓴다
- 담당자 이름은 성약률과 같은 모양('07イム' → '07 イム')으로 묶인다
- 진행도가 비어 성약률에는 안 잡히는 행도 매출에는 잡힌다
- 세나·金城·宮下는 성약률과 같이 매출에서도 뺀다
- 연도·월·지역 버킷에 같은 매출이 붙고, 없는 버킷은 0이다
- 카드에 없는 담당자(진행도가 모두 빈 줄)의 매출은 조용히 사라지지 않고 기록된다
"""
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_office_sync as sync   # noqa: F401  (office_real_estate_core 를 같은 경로에서 읽는다)
from office_real_estate_core import _re_staff_conversion

DATE_COL = 1        # 입력 날짜\n日付
REV_MONTH_COL = 3   # 모시코미 들어간 달
STAFF_COL = 4       # 담당자
REGION_COL = 7      # 지역\n地域
STAGE_COL = 8       # 진행도 進捗状況
REV1_COL = 28       # 매출\n売上(1)
REV2_COL = 37       # 매출\n売上(2)
TODAY = datetime(2026, 12, 18).date()


def managed_rows(entries):
    """[{'date','rev_month','staff','region','stage','rev1','rev2'}] → 관리용시트 모양(머리글 12행)."""
    rows = [[""] * 40 for _ in range(11)]
    header = [""] * 40
    header[DATE_COL] = "입력 날짜\n日付"
    header[REV_MONTH_COL] = "모시코미\n들어간 달"
    header[STAFF_COL] = "담당자"
    header[REGION_COL] = "지역\n地域"
    header[STAGE_COL] = "진행도 進捗状況"
    header[REV1_COL] = "매출\n売上(1)"
    header[REV2_COL] = "매출\n売上(2)"
    rows.append(header)
    for e in entries:
        row = [""] * 40
        row[DATE_COL] = e.get("date", "")
        row[REV_MONTH_COL] = e.get("rev_month", "")
        row[STAFF_COL] = e.get("staff", "")
        row[REGION_COL] = e.get("region", "")
        row[STAGE_COL] = e.get("stage", "")
        row[REV1_COL] = e.get("rev1", "")
        row[REV2_COL] = e.get("rev2", "")
        rows.append(row)
    return rows


def build(entries):
    return _re_staff_conversion(managed_rows(entries), TODAY)


def member(out, name):
    return next(m for m in out["members"] if m["name"] == name)


class StaffRevenueTests(unittest.TestCase):
    def test_revenue_is_summed_per_member_by_month(self):
        out = build([
            {"date": "26/12", "rev_month": "26/12", "staff": "02 しろ", "region": "오사카(大阪府)",
             "stage": "13. 입주 대기", "rev1": "¥1,000,000"},
            {"date": "26/12", "rev_month": "26/12", "staff": "02 しろ", "region": "오사카(大阪府)",
             "stage": "18. 완료", "rev1": "500,000"},
            {"date": "26/11", "rev_month": "26/11", "staff": "02 しろ", "region": "도쿄(東京都)",
             "stage": "16. 중개료·AD 입금완료", "rev1": "200,000"},
        ])
        m = member(out, "02 しろ")
        self.assertEqual(m["revenue"]["total"], 1700000)
        self.assertEqual(m["revenue"]["cases"], 3)
        self.assertEqual(m["revenue"]["avg"], round(1700000 / 3))
        months = {b["label"]: b for b in m["months"]}
        self.assertEqual(months["26/12"]["revenue"], 1500000)
        self.assertEqual(months["26/11"]["revenue"], 200000)
        self.assertEqual(months["26/10"]["revenue"], 0)
        regions = {b["label"]: b for b in m["regions"]}
        self.assertEqual(regions["오사카"]["revenue"], 1500000)
        self.assertEqual(regions["도쿄"]["revenue"], 200000)
        self.assertEqual(regions["후쿠오카"]["revenue"], 0)

    def test_revenue_falls_back_to_second_sales_column(self):
        out = build([{"date": "26/12", "rev_month": "26/12", "staff": "03 李",
                      "region": "오사카(大阪府)", "stage": "14. 중개료 입금·AD 미입금",
                      "rev1": "", "rev2": "330,000"}])
        self.assertEqual(member(out, "03 李")["revenue"]["total"], 330000)

    def test_first_sales_column_wins_when_both_filled(self):
        out = build([{"date": "26/12", "rev_month": "26/12", "staff": "03 李",
                      "region": "오사카(大阪府)", "stage": "14. 중개료 입금·AD 미입금",
                      "rev1": "400,000", "rev2": "900,000"}])
        self.assertEqual(member(out, "03 李")["revenue"]["total"], 400000)

    def test_staff_names_without_a_space_join_the_same_card(self):
        # 시트에는 '07이ム'·'07 イム'이 섞여 있다 — 성약률과 같은 이름으로 묶여야 한다.
        out = build([
            {"date": "26/12", "rev_month": "26/12", "staff": "07イム", "region": "도쿄(東京都)",
             "stage": "13. 입주 대기", "rev1": "100,000"},
            {"date": "26/12", "rev_month": "26/12", "staff": "07 イム", "region": "도쿄(東京都)",
             "stage": "13. 입주 대기", "rev1": "250,000"},
        ])
        m = member(out, "07 イム")
        self.assertEqual(m["revenue"]["total"], 350000)
        self.assertEqual(m["total"], 2)

    def test_rows_without_a_stage_still_count_their_revenue(self):
        # 진행도가 비면 성약률에는 안 잡히지만, 매출 카드 합계와 맞추려면 매출에는 들어야 한다.
        out = build([
            {"date": "26/12", "rev_month": "26/12", "staff": "09 ソラ", "region": "오사카(大阪府)",
             "stage": "13. 입주 대기", "rev1": "100,000"},
            {"date": "26/12", "rev_month": "26/12", "staff": "09 ソラ", "region": "오사카(大阪府)",
             "stage": "", "rev1": "900,000"},
        ])
        m = member(out, "09 ソラ")
        self.assertEqual(m["total"], 1)                 # 성약률은 진행도 있는 1건만
        self.assertEqual(m["revenue"]["total"], 1000000)  # 매출은 두 건 다

# noqa: E305 (테스트 가독성을 위해 클래스 사이를 붙여 쓴다)


class StaffRevenueScopeTests(unittest.TestCase):
    def test_sena_and_managed_rows_are_left_out_of_revenue_too(self):
        out = build([
            {"date": "26/12", "rev_month": "26/12", "staff": "02 しろ", "region": "오사카(大阪府)",
             "stage": "13. 입주 대기", "rev1": "100,000"},
            {"date": "26/12", "rev_month": "26/12", "staff": "セナ", "region": "오사카(大阪府)",
             "stage": "13. 입주 대기", "rev1": "700,000"},
            {"date": "26/12", "rev_month": "26/12", "staff": "金城", "region": "오사카(大阪府)",
             "stage": "13. 입주 대기", "rev1": "800,000"},
        ])
        self.assertEqual([m["name"] for m in out["members"]], ["02 しろ"])
        self.assertEqual(out["revenue_total"], 100000)

    def test_revenue_before_2412_is_not_counted(self):
        out = build([
            {"date": "24/11", "rev_month": "24/11", "staff": "02 しろ", "region": "오사카(大阪府)",
             "stage": "18. 완료", "rev1": "5,000,000"},
            {"date": "26/12", "rev_month": "26/12", "staff": "02 しろ", "region": "오사카(大阪府)",
             "stage": "18. 완료", "rev1": "100,000"},
        ])
        self.assertEqual(member(out, "02 しろ")["revenue"]["total"], 100000)

    def test_revenue_year_buckets_use_fiscal_years(self):
        out = build([
            {"date": "25/12", "rev_month": "25/12", "staff": "02 しろ", "region": "오사카(大阪府)",
             "stage": "18. 완료", "rev1": "1,000,000"},
            {"date": "26/12", "rev_month": "26/12", "staff": "02 しろ", "region": "오사카(大阪府)",
             "stage": "18. 완료", "rev1": "2,000,000"},
        ])
        years = {b["label"]: b for b in member(out, "02 しろ")["years"]}
        self.assertEqual(years["FY2026"]["revenue"], 1000000)   # 25/12~26/11
        self.assertEqual(years["FY2027"]["revenue"], 2000000)   # 26/12~

    def test_member_revenue_totals_are_exposed_for_the_card_header(self):
        out = build([
            {"date": "26/12", "rev_month": "26/12", "staff": "02 しろ", "region": "오사카(大阪府)",
             "stage": "13. 입주 대기", "rev1": "100,000"},
            {"date": "26/12", "rev_month": "26/12", "staff": "03 李", "region": "도쿄(東京都)",
             "stage": "13. 입주 대기", "rev1": "250,000"},
        ])
        self.assertEqual(out["revenue_total"], 350000)
        self.assertEqual(out["revenue_cases"], 2)

    def test_revenue_of_a_member_without_any_stage_is_reported_not_dropped(self):
        out = build([
            {"date": "26/12", "rev_month": "26/12", "staff": "08チウォン", "region": "오사카(大阪府)",
             "stage": "", "rev1": "60,000"},
            {"date": "26/12", "rev_month": "26/12", "staff": "02 しろ", "region": "오사카(大阪府)",
             "stage": "13. 입주 대기", "rev1": "100,000"},
        ])
        self.assertEqual([m["name"] for m in out["members"]], ["02 しろ"])
        self.assertEqual(out["revenue_excluded"], {"08 チウォン": 60000})


if __name__ == "__main__":
    unittest.main()
