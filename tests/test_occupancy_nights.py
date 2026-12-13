import sys
import unittest
from datetime import date
sys.path.insert(0, "scripts")
import run_office_sync as m

class OccupancyNights(unittest.TestCase):
    def test_two_listings_overlap_checkout_and_room_scope(self):
        rows = [
            ["예약코드","호실","체크인","체크아웃","박","게스트","수령액","지급일","상태/원천"],
            ["HM1","805","2026-11-30","2026-12-02","","",10,"2026-12-02","확정됨"],
            ["HM2","805(2)","2026-12-01","2026-12-03","","",20,"2026-12-03","확정됨"],
            ["HM3","702","2026-12-01","2026-12-02","","",30,"2026-12-02","확정됨"],
            ["HM4","805","2026-12-02","2026-12-10","","",0,"","취소됨"],
            ["HM2","805","2026-12-01","2026-12-03","","",20,"2026-12-03","확정됨"],
        ]
        split = m._month_room_split(m._nook_reservations(None, rows), "2026-12")
        self.assertEqual((split["nights"], split["available"]), (3,155))
        self.assertEqual(split["overlaps"], [{"room":"805","date":"2026-12-01"}])
        self.assertAlmostEqual(round((split["available"] - split["nights"]) * 100 / split["available"], 1), 98.1)
