"""Offline checks for idol-stay availability sync; no real Sheets or iCal."""
import datetime
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sync_idol_stay as idol  # noqa: E402

DAY = datetime.timedelta(days=1)
TODAY = datetime.date(2026, 12, 22)

ROOMS = [
    {"slug": "balcony", "label": "누쿠하우스 1 · 노을 지는 발코니", "short": "누쿠하우스 1",
     "url": "https://www.airbnb.co.kr/rooms/101", "calendar": "c1", "extras": []},
    {"slug": "terrace", "label": "누쿠하우스 4 · 달빛 테라스", "short": "누쿠하우스 4",
     "url": "https://www.airbnb.co.kr/rooms/104", "calendar": "c4",
     "extras": [{"calendar": "c4b", "url": "https://www.airbnb.co.kr/rooms/204"}]},
]

EV = {
    "id": "ev-1", "cat": "kpop", "catLabel": "K-POP", "region": "osaka", "regionLabel": "난바",
    "nook": True, "artist": "ARTIST", "tour": "TOUR", "venue": "VENUE",
    "start": "2027-01-03", "end": "2027-01-03", "dateLabel": "2027.1.3(일)",
    "time": "18:00", "ticketNote": "note", "tipTitle": "추천 숙소 · 이동 포인트", "tip": "tip",
    "transit": "transit", "overlapNote": None,
    "stay": {"mode": "fixed", "checkin": "2027-01-03", "checkout": "2027-01-04", "nights": 1, "adults": 2},
    "searchQuery": "Namba Osaka Japan",
    "search": "artist tour venue 난바 osaka 2027-01-03 k-pop",
}


class StayTests(unittest.TestCase):
    def test_fixed_stay_keeps_stored_dates(self):
        ev = dict(EV, end="2027-01-04",
                  stay={"mode": "fixed", "checkin": "2027-01-03", "checkout": "2027-01-05",
                        "nights": 2, "adults": 2})
        ci, co, nights, ended = idol.resolve_stay(ev, TODAY)
        self.assertEqual((ci.isoformat(), co.isoformat(), nights, ended),
                         ("2027-01-03", "2027-01-05", 2, False))

    def test_fixed_stay_is_ended_after_last_day(self):
        ev = dict(EV, start="2026-12-20", end="2026-12-21",
                  stay={"mode": "fixed", "checkin": "2026-12-20", "checkout": "2026-12-22",
                        "nights": 2, "adults": 2})
        self.assertTrue(idol.resolve_stay(ev, TODAY)[3])

    def test_rolling_stay_follows_today_then_freezes_at_last_day(self):
        ev = dict(EV, start="2026-12-01", end="2026-12-25",
                  stay={"mode": "rolling", "checkin": "2026-12-22", "checkout": "2026-12-23",
                        "nights": 1, "adults": 2})
        self.assertEqual(idol.resolve_stay(ev, TODAY),
                         (datetime.date(2026, 12, 22), datetime.date(2026, 12, 23), 1, False))
        self.assertEqual(idol.resolve_stay(ev, datetime.date(2026, 12, 10))[0],
                         datetime.date(2026, 12, 10))
        self.assertEqual(idol.resolve_stay(ev, datetime.date(2026, 12, 24))[0],
                         datetime.date(2026, 12, 24))
        self.assertEqual(idol.resolve_stay(ev, datetime.date(2026, 12, 26)),
                         (datetime.date(2026, 12, 25), datetime.date(2026, 12, 26), 1, True))


class AvailabilityTests(unittest.TestCase):
    def test_ics_prefers_base_listing_and_falls_back_to_alt_listing(self):
        ci, co = datetime.date(2027, 1, 3), datetime.date(2027, 1, 4)
        blocked = {"c1": set(), "c4": {ci}, "c4b": set()}
        free = idol.free_rooms_ics(ROOMS, blocked, ci, co, 2)
        self.assertEqual([r["slug"] for r in free], ["balcony", "terrace"])
        self.assertIn("/rooms/101?check_in=2027-01-03&check_out=2027-01-04&adults=2", free[0]["bookingUrl"])
        self.assertIn("/rooms/204?check_in=2027-01-03&check_out=2027-01-04&adults=2", free[1]["bookingUrl"])

    def test_ics_room_is_full_when_any_night_is_blocked_in_every_listing(self):
        ci, co = datetime.date(2027, 1, 3), datetime.date(2027, 1, 5)
        blocked = {"c1": {datetime.date(2027, 1, 4)}, "c4": set(), "c4b": {datetime.date(2027, 1, 4)}}
        free = idol.free_rooms_ics(ROOMS, blocked, ci, co, 2)
        self.assertEqual([r["slug"] for r in free], ["terrace"])

    def test_csv_codes_use_base_for_zero_and_alt_for_two(self):
        ci, co = datetime.date(2027, 1, 3), datetime.date(2027, 1, 4)
        codes = {"balcony": {"2027-01-03": 0}, "terrace": {"2027-01-03": 2}}
        free = idol.free_rooms_csv(ROOMS, codes, ci, co, 2)
        self.assertEqual([r["slug"] for r in free], ["balcony", "terrace"])
        self.assertIn("/rooms/204?", free[1]["bookingUrl"])

    def test_csv_mixed_codes_do_not_guess(self):
        ci, co = datetime.date(2027, 1, 3), datetime.date(2027, 1, 5)
        codes = {"balcony": {"2027-01-03": 1, "2027-01-04": 0},
                 "terrace": {"2027-01-03": 0, "2027-01-04": 2}}
        self.assertEqual(idol.free_rooms_csv(ROOMS, codes, ci, co, 2), [])

    def test_csv_outside_window_is_unknown(self):
        ci, co = datetime.date(2027, 4, 3), datetime.date(2027, 4, 5)
        codes = {"balcony": {"2027-01-03": 0}, "terrace": {"2027-01-03": 0}}
        self.assertIsNone(idol.free_rooms_csv(ROOMS, codes, ci, co, 2))

    def test_build_availability_statuses(self):
        events = [
            EV,
            dict(EV, id="ev-na", region="tokyo", nook=False),
            dict(EV, id="ev-ended", start="2026-12-01", end="2026-12-02",
                 stay={"mode": "fixed", "checkin": "2026-12-01", "checkout": "2026-12-03",
                       "nights": 2, "adults": 2}),
        ]
        blocked = {"c1": {datetime.date(2027, 1, 3)}, "c4": {datetime.date(2027, 1, 3)}, "c4b": set()}
        out = idol.build_availability(events, ROOMS, "ics", {"blocked": blocked}, TODAY)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["ev-1"]["status"], "open")
        self.assertEqual(by_id["ev-1"]["freeCount"], 1)
        self.assertEqual(by_id["ev-1"]["freeRooms"][0]["slug"], "terrace")
        self.assertEqual(by_id["ev-1"]["bookingUrl"], by_id["ev-1"]["freeRooms"][0]["bookingUrl"])
        self.assertEqual(by_id["ev-na"]["status"], "na")
        self.assertEqual(by_id["ev-ended"]["status"], "ended")
        self.assertEqual(idol.summarize(events, out)["open"], 1)
        self.assertEqual(idol.summarize(events, out)["na"], 1)
        self.assertEqual(idol.summarize(events, out)["ended"], 1)

    def test_build_availability_reports_full_when_every_room_is_blocked(self):
        blocked = {"c1": {datetime.date(2027, 1, 3)}, "c4": {datetime.date(2027, 1, 3)},
                   "c4b": {datetime.date(2027, 1, 3)}}
        out = idol.build_availability([EV], ROOMS, "ics", {"blocked": blocked}, TODAY)
        self.assertEqual(out[0]["status"], "full")
        self.assertEqual(out[0]["freeCount"], 0)
        self.assertIsNone(out[0]["bookingUrl"])

    def test_build_availability_unknown_without_window(self):
        out = idol.build_availability([EV], ROOMS, "csv", {"codes": {"balcony": {}, "terrace": {}}}, TODAY)
        self.assertEqual(out[0]["status"], "unknown")


class UrlAndDayTests(unittest.TestCase):
    def test_search_url_and_booking_url(self):
        ci, co = datetime.date(2027, 1, 3), datetime.date(2027, 1, 4)
        self.assertEqual(idol.search_url("Namba Osaka Japan", ci, co, 2),
                         "https://www.airbnb.co.kr/s/Namba%20Osaka%20Japan/homes"
                         "?checkin=2027-01-03&checkout=2027-01-04&adults=2")
        self.assertEqual(idol.room_booking_url("https://www.airbnb.co.kr/rooms/101", ci, co, 2),
                         "https://www.airbnb.co.kr/rooms/101"
                         "?check_in=2027-01-03&check_out=2027-01-04&adults=2")

    def test_dday_labels(self):
        self.assertEqual(idol.dday_of(EV, TODAY), ("D-12", "soon"))
        self.assertEqual(idol.dday_of(EV, datetime.date(2027, 1, 3)), ("D-DAY", "live"))
        self.assertEqual(idol.dday_of(EV, datetime.date(2027, 1, 4)), ("종료", "past"))
        self.assertEqual(idol.dday_of(EV, datetime.date(2026, 12, 10)), ("D-24", ""))


class RenderTests(unittest.TestCase):
    def test_render_page_fills_placeholders_and_stays_public(self):
        template = (ROOT / "config" / "idol_stay_template.html").read_text(encoding="utf-8")
        av = [{
            "id": "ev-1", "status": "open",
            "stay": {"checkin": "2027-01-03", "checkout": "2027-01-04", "nights": 1},
            "freeCount": 1,
            "freeRooms": [{"slug": "balcony", "label": "누쿠하우스 1 · 노을 지는 발코니",
                           "short": "누쿠하우스 1", "bookingUrl": "https://www.airbnb.co.kr/rooms/101"
                                                                  "?check_in=2027-01-03&check_out=2027-01-04&adults=2"}],
            "bookingUrl": "https://www.airbnb.co.kr/rooms/101?check_in=2027-01-03&check_out=2027-01-04&adults=2",
            "nearbySearchUrl": "https://www.airbnb.co.kr/s/Namba%20Osaka%20Japan/homes"
                               "?checkin=2027-01-03&checkout=2027-01-04&adults=2",
        }]
        page = idol.render_page(template, [EV], av, TODAY, "2026-12-22 10:00 JST")
        self.assertNotIn("__IDOL_", page)
        self.assertNotIn("<!--IDOL_CARDS-->", page)
        self.assertIn("난바 추천 숙소 가능 1실 (1/3~1/4)", page)
        self.assertIn("누쿠하우스 1 · 노을 지는 발코니", page)
        self.assertEqual(idol.public_safety_violations(page), [])

    def test_public_safety_guard_flags_room_numbers_and_ical(self):
        self.assertEqual(idol.public_safety_violations("누쿠하우스 1 · 노을 지는 발코니"), [])
        self.assertIn("room-number", idol.public_safety_violations("호실 705"))
        self.assertIn("ical-trace", idol.public_safety_violations("BEGIN:VCALENDAR"))
        self.assertIn("ical-trace", idol.public_safety_violations("https://example.test/x.ics"))

    def test_checked_in_events_data_matches_template_contract(self):
        import json
        doc = json.loads((ROOT / "data" / "idol_events.json").read_text(encoding="utf-8"))
        events = doc["events"]
        self.assertTrue(events)
        ids = [e["id"] for e in events]
        self.assertEqual(len(ids), len(set(ids)))
        for ev in events:
            for key in ("id", "cat", "region", "artist", "venue", "start", "end",
                        "dateLabel", "stay", "searchQuery", "search"):
                self.assertIn(key, ev)
            ci, co, nights, _ = idol.resolve_stay(ev, TODAY)
            self.assertEqual((co - ci).days, nights)
        self.assertEqual(idol.public_safety_violations(json.dumps(doc, ensure_ascii=False)), [])


class LivehouseTests(unittest.TestCase):
    SAMPLE = (
        '<table><tr>'
        '<td class="" data-date="20261212">'
        '<a href="https://www.clubdrop.jp/schedule/detail/58039" '
        'class="schedule schedule_category_1 subject">アイドル好きで何がわるい</a>'
        '<a href="https://www.clubdrop.jp/schedule/detail/50528" '
        'class="schedule schedule_category_4 subject night">HIPHOP DANCE BATTLE</a>'
        '<a href="https://www.clubdrop.jp/schedule/detail/58040" '
        'class="schedule schedule_category_2 subject">MONAKA &quot;東奔西走&quot;</a>'
        '</td>'
        '<td class="empty" data-date="20261213"><span>&nbsp;</span></td>'
        '</tr></table>'
    )

    def test_parse_calendar_takes_day_links_and_skips_night(self):
        got = idol.parse_livehouse_calendar(self.SAMPLE, "clubdrop")
        self.assertEqual([g["title"] for g in got],
                         ["アイドル好きで何がわるい", 'MONAKA "東奔西走"'])
        self.assertEqual(got[0]["date"], "2026-12-12")
        self.assertEqual(got[0]["detailUrl"], "https://www.clubdrop.jp/schedule/detail/58039")
        self.assertEqual(got[0]["detailId"], "58039")

    def test_build_auto_events_dedupes_curated_past_and_same_title(self):
        curated = [
            dict(EV, id="cur-azon", cat="chika", artist="AZ-ON", start="2026-12-25", end="2026-12-25",
                 stay={"mode": "fixed", "checkin": "2026-12-25", "checkout": "2026-12-26",
                       "nights": 1, "adults": 2}),
            dict(EV, id="cur-astro", cat="chika", artist="ASTROFES 2027 -OSAKA-",
                 start="2027-01-31", end="2027-01-31",
                 stay={"mode": "fixed", "checkin": "2027-01-31", "checkout": "2027-02-01",
                       "nights": 1, "adults": 2}),
        ]
        entries = [
            {"site": "clubdrop", "date": "2026-12-25", "title": "AZ-ON pre.『遊戯祭』AZ-ONサンタ襲来編",
             "detailUrl": "https://www.clubdrop.jp/schedule/detail/1", "detailId": "1"},
            {"site": "beyond", "date": "2027-01-31", "title": "Counterfeit Killers Syndikate showcase 2027",
             "detailUrl": "https://www.beyond-osaka.jp/schedule/detail/2", "detailId": "2"},
            {"site": "clubdrop", "date": "2027-01-10", "title": "VIVID SOUND CIRCUIT",
             "detailUrl": "https://www.clubdrop.jp/schedule/detail/3", "detailId": "3"},
            {"site": "beyond", "date": "2027-01-10", "title": "VIVID SOUND CIRCUIT",
             "detailUrl": "https://www.beyond-osaka.jp/schedule/detail/4", "detailId": "4"},
            {"site": "clubdrop", "date": "2026-12-01", "title": "MONAKA",
             "detailUrl": "https://www.clubdrop.jp/schedule/detail/5", "detailId": "5"},
        ]
        now = datetime.datetime(2026, 12, 22, 10, 0, tzinfo=idol.JST)
        events, stats = idol.build_auto_events(entries, curated, TODAY, now)
        self.assertEqual([e["id"] for e in events], ["auto-clubdrop-3", "auto-beyond-2"])
        self.assertEqual(stats, {"dropped_past": 1, "dropped_curated": 1, "dropped_same": 1, "kept": 2})
        first = events[0]
        self.assertTrue(first["auto"])
        self.assertEqual(first["cat"], "chika")
        self.assertEqual(first["region"], "osaka")
        self.assertEqual(first["stay"], {"mode": "fixed", "checkin": "2027-01-10",
                                          "checkout": "2027-01-11", "nights": 1, "adults": 2})
        self.assertEqual(first["dateLabel"], "2027.1.10(일)")

    def test_merge_events_puts_curated_first_on_same_day(self):
        auto = [{"id": "auto-1", "start": "2027-01-03", "auto": True},
                {"id": "auto-0", "start": "2027-01-01", "auto": True}]
        curated = [dict(EV, id="cur-1", start="2027-01-03"), dict(EV, id="cur-0", start="2027-01-01")]
        merged = idol.merge_events(curated, auto)
        self.assertEqual([e["id"] for e in merged], ["cur-0", "auto-0", "cur-1", "auto-1"])

    def test_gate_reads_last_generation_time(self):
        import json
        import tempfile
        from unittest import mock
        now = datetime.datetime(2026, 12, 22, 10, 0, tzinfo=idol.JST)
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "idol_availability.json")
            Path(path).write_text(json.dumps({"generatedAt": "2026-12-22T09:45:00+09:00"}), encoding="utf-8")
            with mock.patch.object(idol, "OUT_JSON", path):
                self.assertAlmostEqual(idol._gate_age_minutes(now), 15.0, places=3)
            Path(path).write_text("not json", encoding="utf-8")
            with mock.patch.object(idol, "OUT_JSON", path):
                self.assertIsNone(idol._gate_age_minutes(now))


if __name__ == "__main__":
    unittest.main()
