"""Offline source tracing for homecare reconciliation; all names are synthetic."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from office_homecare_core import build_homecare_board

def fake_read():
    stats = [
        ["2025/12 売上", 100],
        ["利用者合計", 100],
        ["2026/01 売上", 200],
        ["利用者合計", 200],
    ]
    bills = [
        ["申請日","利用月","入金予定日","事業区分","サービス種類","市区町村",
         "利用者名","総費用額","給付費請求額","利用者負担額","備考"],
        ["2026/01/10","2025/12","2026/03/14","synthetic","synthetic","city",
         "Test Person 1",120,110,10,""],
        ["2026/02/10","2026/01","2026/04/14","synthetic","synthetic","city",
         "Test Person 2",180,170,10,""],
    ]
    months = [
        ["申請日","利用月","入金予定日","件数","総費用額","給付費請求額","利用者負担額"],
        ["2026/01/10","2025/12","2026/03/14",1,120,110,10],
        ["2026/02/10","2026/01","2026/04/14",1,180,170,10],
    ]
    return stats, bills, months

def board(data):
    return build_homecare_board(
        "synthetic",
        fetch_range=lambda *_args, **_kw: [],
        fetch_ranges_grouped=lambda *_args, **_kw: [(rows, None) for rows in data],
        norm_date=lambda value: str(value or ""),
        cell_date=lambda value: str(value or ""),
        sheet_id="synthetic-sheet",
        now=datetime(2026,12,14,tzinfo=timezone(timedelta(hours=9))),
    )

class HomecareTraceTests(unittest.TestCase):
    def test_mismatched_summary_links_to_original_cells(self):
        out = board(fake_read())
        sales = [x for x in out["reconcile"]["items"]
                 if x["what"] == "매출(売上 vs 総費用額)"]
        self.assertEqual(len(sales),2)
        records = {x["month"]:x for x in sales}
        self.assertEqual((records["2025/12"]["a_cell"],records["2025/12"]["b_cell"]),
                         ("統計照合!B1","月別集計!E2"))
        self.assertEqual((records["2026/01"]["a_cell"],records["2026/01"]["b_cell"]),
                         ("統計照合!B3","月別集計!E3"))
        self.assertEqual((records["2025/12"]["diff"],records["2026/01"]["diff"]),(-20,20))
        self.assertIn("請求データ 총액은 일치", records["2025/12"]["review_note"])
        self.assertIn("統計照合 売上의 집계 기준", records["2026/01"]["review_note"])

    def test_other_billing_disagreement_requires_both_sources_checked(self):
        data = fake_read()
        data[1][1][7] = 117
        out = board(data)
        records = [x for x in out["reconcile"]["items"]
                   if x["what"] == "매출(売上 vs 総費用額)"]
        self.assertEqual(len(records), 2)
        notes = {x["month"]: x["review_note"] for x in records}
        self.assertIn("請求データ 합계도 대조 필요", notes["2025/12"])
        self.assertIn("請求データ 총액은 일치", notes["2026/01"])

    def test_matching_summaries_have_no_false_reconcile_items(self):
        data=fake_read()
        data[0][0][1]=120
        data[0][2][1]=180
        out=board(data)
        self.assertTrue(out["reconcile"]["ok"])
        self.assertEqual(out["reconcile"]["count"],0)

if __name__ == "__main__":
    unittest.main()
