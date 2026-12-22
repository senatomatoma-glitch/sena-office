"""Offline checks: fan-submitted events (data/idol_events_user.json) merged into idol-stay."""
import datetime
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sync_idol_stay as idol  # noqa: E402

TODAY = datetime.date(2026, 12, 22)


class UserEventTests(unittest.TestCase):
    def _doc(self, events):
        return {"schema": 1, "events": events}

    def _run_load(self, events):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "idol_events_user.json"
            path.write_text(json.dumps(self._doc(events), ensure_ascii=False), encoding="utf-8")
            old = idol.USER_EVENTS_PATH
            idol.USER_EVENTS_PATH = str(path)
            try:
                return idol.load_user_events(TODAY)
            finally:
                idol.USER_EVENTS_PATH = old

    def test_future_event_becomes_user_card(self):
        evs = self._run_load([{
            "id": "user-abc12345", "date": "2027-01-20", "time": "19:00", "name": "定期公演 Vol.1",
            "venue": "大阪 MUSE", "region": "osaka", "teamKey": "testidol",
            "team": {"nameJa": "テストアイドル", "nameKo": "테스트 아이돌"},
            "ticketInfo": "前売 ¥3,000", "ticketUrl": "https://ticket.example.com/1",
            "sourceUrl": "https://x.com/test_idol/status/1", "badge": "公式",
        }])
        self.assertEqual(len(evs), 1)
        ev = evs[0]
        self.assertTrue(ev["user"])
        self.assertFalse(ev["auto"])
        self.assertEqual(ev["cat"], "fan")
        self.assertEqual(ev["catLabel"], "팬 제보")
        self.assertEqual(ev["start"], "2027-01-20")
        self.assertEqual(ev["venue"], "大阪 MUSE")
        self.assertEqual(ev["detailUrl"], "https://x.com/test_idol/status/1")
        self.assertEqual(ev["fanBadge"], "公式")
        self.assertEqual(ev["ticketLinks"][0]["url"], "https://ticket.example.com/1")
        self.assertEqual(ev["region"], "osaka")
        self.assertTrue(ev["nook"])

    def test_past_event_is_dropped(self):
        evs = self._run_load([{"date": "2026-12-21", "name": "終わった公演",
                               "team": {"nameJa": "T"}, "region": "osaka"}])
        self.assertEqual(evs, [])

    def test_region_mapping_for_filters(self):
        evs = self._run_load([
            {"date": "2027-01-01", "name": "横浜公演", "team": {"nameJa": "A"}, "region": "yokohama", "venue": "横浜"},
            {"date": "2027-01-02", "name": "福岡公演", "team": {"nameJa": "B"}, "region": "fukuoka", "venue": "福岡"},
        ])
        self.assertEqual([e["region"] for e in evs], ["tokyo", "other"])

    def test_merge_dedupes_same_date_venue_artist(self):
        base = [{"id": "x1", "start": "2027-01-20", "venue": "大阪 MUSE", "artist": "テストアイドル",
                 "end": "2027-01-20", "stay": {"mode": "fixed", "checkin": "2027-01-20",
                                               "checkout": "2027-01-21", "nights": 1, "adults": 2},
                 "region": "osaka", "cat": "jidol"}]
        user = self._run_load([
            {"date": "2027-01-20", "name": "定期公演", "venue": "大阪 MUSE", "region": "osaka",
             "team": {"nameJa": "テストアイドル"}},
            {"date": "2027-01-21", "name": "別の公演", "venue": "大阪 MUSE", "region": "osaka",
             "team": {"nameJa": "テストアイドル"}},
        ])
        merged, report = idol.merge_user_events(base, user)
        self.assertEqual(report["user_kept"], 1)
        self.assertEqual(report["user_dropped"], 1)
        self.assertEqual(len(merged), 2)
        self.assertEqual(sum(1 for e in merged if e.get("user")), 1)

    def test_render_card_shows_fan_badge_user_pill_and_source_link(self):
        evs = self._run_load([{
            "date": "2027-01-20", "time": "19:00", "name": "定期公演 Vol.1", "venue": "大阪 MUSE",
            "region": "osaka", "team": {"nameJa": "テストアイドル", "nameKo": "테스트 아이돌"},
            "ticketInfo": "前売 ¥3,000", "ticketUrl": "https://ticket.example.com/1",
            "sourceUrl": "https://x.com/test_idol/status/1", "badge": "本人",
        }])
        ev = evs[0]
        av = {"id": ev["id"], "stay": {"checkin": "2027-01-20", "checkout": "2027-01-21", "nights": 1},
              "status": "na", "nearbySearchUrl": "https://www.airbnb.co.kr/s/Namba", "freeCount": 0}
        html = idol.render_card(ev, av, TODAY)
        self.assertIn('data-user="1"', html)
        self.assertIn("fan-pill", html)
        self.assertIn("팬 제보", html)
        self.assertIn("vbadge honnin", html)
        self.assertIn("本人 ✓", html)
        self.assertIn("출처(공식) 링크에서 확인", html)
        self.assertIn("https://x.com/test_idol/status/1", html)
        self.assertIn("https://ticket.example.com/1", html)
        self.assertIn('data-cat="fan"', html)


if __name__ == "__main__":
    unittest.main()
