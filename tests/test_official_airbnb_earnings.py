import sys
import unittest
from datetime import datetime
from unittest.mock import patch
sys.path.insert(0, "scripts")
import run_office_sync as m

class OfficialEarnings(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 13, 22, 30, tzinfo=m.JST)
        self.good = ["2026-12", "2026-12-13 22:00 JST", 393060, 726837, 1119897, "Airbnb 공식 웹", "SHIAWASE | JPY | 호스팅 수입만"]
        self.board = {"months": [{"key":"2026-12", "role":"당월", "total":1128192, "nights":156, "vac":0.0},
                                 {"key":"2027-01", "role":"익월", "total":758375}], "calendar":{"stays":[{"id":"keep"}]}}
    def amounts(self, rows):
        with patch.object(m, "fetch_range", return_value=rows):
            return m.read_official_airbnb_earnings("test", self.now)
    def test_official_sum_and_other_metrics(self):
        m.apply_official_airbnb_earnings(self.board, self.amounts([self.good]), self.now)
        a, b = self.board["months"]
        self.assertEqual((a["total"], a["confirmed"], a["expected"]), (1119897, 393060, 726837))
        self.assertEqual((a["nights"], a["vac"], b["total"], self.board["calendar"]["stays"][0]["id"]), (156, 0.0, 758375, "keep"))
    def test_wrong_total_scope_future_invalid(self):
        wrong_total = list(self.good); wrong_total[4] = 1128192
        wrong_scope = list(self.good); wrong_scope[6] = "other"
        future = list(self.good); future[1] = "2026-12-13 23:00 JST"
        self.assertEqual(self.amounts([wrong_total, wrong_scope, future]), {})
    def test_missing_and_true_zero_separate(self):
        m.apply_official_airbnb_earnings(self.board, {}, self.now)
        self.assertIsNone(self.board["months"][0]["total"])
        self.assertFalse(self.board["months"][0]["has_rev"])
        zero = list(self.good); zero[2:5] = [0, 0, 0]
        m.apply_official_airbnb_earnings(self.board, self.amounts([zero]), self.now)
        self.assertEqual(self.board["months"][0]["total"], 0)
        self.assertTrue(self.board["months"][0]["has_rev"])
    def test_latest_verified_value(self):
        old = list(self.good); old[1] = "2026-12-13 21:00 JST"; old[2:5] = [1, 2, 3]
        self.assertEqual(self.amounts([self.good, old])["2026-12"]["total"], 1119897)
