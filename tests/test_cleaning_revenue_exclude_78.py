"""7·8층 호실(702·705·802·803·805) 매출 제외 — 2026-12-30 세나님 확정 범위.

- 청소 매출 집계(build_cleaning_revenue)에서만 shiwa 탭의 7·8층 호실을 뺀다(전 기간).
- 청소 배정·방 수 달력·급여/교통비/데일리 리더 수당(build_cleaning_pay)·시트는 그대로다.
- safe·OOKINI 탭에는 다른 건물 호실이 섞여 있어 이 규칙을 적용하지 않는다.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import office_cleaning_finance as fin
import run_office_sync as sync


def shiwa(date, room, name, m=0, v=0, z=0):
    """shiwa!B99:Z 행(B=0 … Z=24)."""
    r = [""] * 25
    r[0], r[1], r[2] = date, room, name
    r[11], r[20], r[24] = m, v, z
    return r


def safe(date, room, name, charge):
    """safe!A3:W 행 — O열(14)=청구비용, f 로 더한다."""
    r = [""] * 23
    r[1], r[2], r[3], r[14] = date, room, name, charge
    return r


def ookini(date, room, name, charge):
    """OOKINI!A3:W 행 — T열(19 또는 14)=청구 금액, o 로 더한다."""
    r = [""] * 23
    r[1], r[2], r[3], r[19] = date, room, name, charge
    return r


def build(shiwa_rows, safe_rows=(), ookini_rows=()):
    """실제 fetch 자리에 합성 행을 넣어 build_cleaning_revenue 를 그대로 돌린다."""
    def fetch(_token, ranges, _sheet_id, render=None):
        assert ranges == ["shiwa!B99:Z", "safe!A3:W", "OOKINI!A3:W"]
        assert render == "UNFORMATTED_VALUE"
        return [(list(shiwa_rows), None), (list(safe_rows), None), (list(ookini_rows), None)]

    return fin.build_cleaning_revenue(
        "synthetic-token", fetch_ranges_grouped=fetch, cell_date=sync.cell_date,
        clean_name=sync.clean_name, clean_room=sync.clean_room, clean_sheet_id="synthetic-sheet")


class FloorRoomHelperTest(unittest.TestCase):
    def test_matches_only_bare_7_and_8_floor_rooms(self):
        for room in ("701", "702", "705", "802", "803", "805", " 702 ", "702(Two room)"):
            self.assertTrue(fin.is_excluded_floor_room(room), room)
        for room in ("902", "903", "1003", "1101", "1201(Two room)", "201", "905", "1001",
                     # 다른 건물 호실은 건물 이름이 붙어 있어 걸리지 않는다
                     "心斎橋702", "セレ803", "セレ902", "龍ビル6D1", "ひごばし4F", "", None):
            self.assertFalse(fin.is_excluded_floor_room(room), str(room))


class CleaningRevenueExclude78Test(unittest.TestCase):
    def setUp(self):
        rows = [
            # 12-26: 705 에 데일리 리더 수당 ¥1,500 이 붙어 있다(Z = M + 0 + 1,500)
            shiwa("2026. 12. 26", "705", "アリ", m=1837.5, z=3337.5),
            shiwa("2026. 12. 26", "901", "ジャン", m=1837.5, z=1837.5),
            shiwa("2026. 12. 26", "901", "EVELYN", m=1837.5, z=1837.5),
            # 12-27: 7·8층만 있는 날 (802·803·805·702), 그중 705 는 EVELYN
            shiwa("2026. 12. 27", "702", "mari", m=1837.5, z=1837.5),
            shiwa("2026. 12. 27", "802", "IZZIE", m=1837.5, z=1837.5),
            shiwa("2026. 12. 27", "803", "IZZIE", m=1837.5, z=1837.5),
            shiwa("2026. 12. 27", "805", "mari", m=1837.5, z=1837.5),
            shiwa("2026. 12. 27", "705", "EVELYN", m=1837.5, z=1837.5),
            # 다른 건물 호실 — shiwa 탭에 적혀도 7·8층 규칙에 걸리지 않는다
            shiwa("2026. 12. 27", "心斎橋702", "mari", m=2317.5, z=2317.5),
            # 12-28: safe·OOKINI — 다른 건물이라 그대로 센다
            shiwa("2026. 12. 28", "1101", "Stephanie", m=1837.5, z=1837.5),
        ]
        safe_rows = [
            safe("2026. 12. 28", "心斎橋702", "mari", 4780),
            safe("2026. 12. 28", "セレ803", "Knick", 4380),
            safe("2026. 12. 28", "702", "Synthetic", 3000),   # safe 탭은 보지 않는다
        ]
        ookini_rows = [
            ookini("2026. 12. 28", "龍ビル6D1", "mari", 5250),
            ookini("2026. 12. 28", "803", "Synthetic", 2000),   # OOKINI 탭도 보지 않는다
        ]
        self.out = build(rows, safe_rows, ookini_rows)
        self.days = {d["d"]: d for d in self.out["days"]}

    def test_7_8_floor_room_charge_is_removed_from_revenue(self):
        d = self.days["2026-12-26"]
        # 705 청구 1,837.5 는 빠지고, 901 두 행(sr 3,675)만 남는다.
        self.assertEqual(d["sr"], 3675.0)
        self.assertEqual(d["sv"], 0.0)
        self.assertEqual(d["sn"], 2)            # 901 두 행만 방 수에 센다
        # 705 행의 데일리 리더 수당 1,500 은 유지 → sl 1,500, s = 3,675 + 1,500
        self.assertEqual(d["sl"], 1500.0)
        self.assertEqual(d["s"], 5175.0)
        self.assertEqual(d["x78"], 1837.5)      # 뺀 방 청구 금액
        self.assertEqual(d["n78"], 1)           # 뺀 행 수
        # EVELYN 몫(ex)은 901 행만 — 7·8층(705) EVELYN 행은 빠진다
        self.assertEqual(d["ex"], 1837.5)

    def test_day_with_only_7_8_floor_rooms_keeps_zero_room_revenue(self):
        d = self.days["2026-12-27"]
        # 702·802·803·805·705 모두 빠지고, 다른 건물 心斎橋702 2,317.5 만 남는다
        self.assertEqual(d["sr"], 2317.5)
        self.assertEqual(d["s"], 2317.5)
        self.assertEqual(d["sl"], 0.0)
        self.assertEqual(d["sn"], 1)
        self.assertEqual(d["x78"], 1837.5 * 5)
        self.assertEqual(d["n78"], 5)
        # 705 EVELYN 은 빠졌으므로 ex 에 없고, 남은 ex 는 다른 건물 心斎橋702(mari) 몫뿐이다
        self.assertEqual(d["ex"], 2317.5)

    def test_safe_and_ookini_are_not_filtered(self):
        d = self.days["2026-12-28"]
        self.assertEqual(d["f"], 4780 + 4380 + 3000)
        self.assertEqual(d["fn"], 3)
        self.assertEqual(d["o"], 5250 + 2000)
        self.assertEqual(d["on"], 2)
        self.assertEqual(d["sr"], 1837.5)       # shiwa 1101 정상
        self.assertEqual(d["n78"], 0)

    def test_every_day_keeps_s_equal_sr_plus_sl_plus_sv(self):
        for d in self.out["days"]:
            self.assertAlmostEqual(d["s"], d["sr"] + d["sl"] + d["sv"], places=1, msg=d["d"])

    def test_source_names_the_7_8_floor_exclusion(self):
        self.assertIn("7·8층", self.out["source"])
        self.assertIn("제외", self.out["source"])
        self.assertTrue(self.out["ok"])

    def test_total_removed_amount_across_days(self):
        self.assertEqual(sum(d["x78"] for d in self.out["days"]), 1837.5 + 1837.5 * 5)
        self.assertEqual(sum(d["n78"] for d in self.out["days"]), 6)


if __name__ == "__main__":
    unittest.main()
