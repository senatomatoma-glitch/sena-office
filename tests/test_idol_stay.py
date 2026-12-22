"""Offline checks for idol-stay availability sync; no real Sheets or iCal."""
import datetime
import re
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


class PageExtrasTests(unittest.TestCase):
    def _page(self, events, status="na"):
        template = (ROOT / "config" / "idol_stay_template.html").read_text(encoding="utf-8")
        av = [{"id": ev["id"], "status": status,
               "stay": {"checkin": ev["stay"]["checkin"], "checkout": ev["stay"]["checkout"],
                        "nights": ev["stay"]["nights"]},
               "nearbySearchUrl": "https://www.airbnb.co.kr/s/x/homes"} for ev in events]
        return idol.render_page(template, events, av, TODAY, "2026-12-22 10:00 JST")

    def test_inline_affiliate_strips_follow_3rd_9th_16th_cards(self):
        events = [dict(EV, id="ev-%02d" % i, artist="ARTIST %02d" % i,
                       start="2027-01-%02d" % (i % 28 + 1), end="2027-01-%02d" % (i % 28 + 1),
                       stay={"mode": "fixed", "checkin": "2027-01-03", "checkout": "2027-01-04",
                             "nights": 1, "adults": 2})
                  for i in range(1, 21)]
        page = self._page(events)
        marks = re.findall(r'<article class="ticket[^"]*" data-id="([^"]+)"|<aside class="aff-inline" data-aff-strip="([^"]+)"', page)
        seq = [("card", c) if c else ("strip", s) for c, s in marks]
        strip_at = [i for i, (kind, _) in enumerate(seq) if kind == "strip"]
        self.assertEqual([seq[i][1] for i in strip_at], ["train", "esim", "hotel"])
        cards_before = [sum(1 for k, _ in seq[:i] if k == "card") for i in strip_at]
        self.assertEqual(cards_before, [3, 9, 16])
        # 미니앱에서 검증한 Travelpayouts 링크 7종 그대로 (Klook 5 + eSIM 2)
        self.assertEqual(page.count('rel="sponsored nofollow noopener"'), 7)
        self.assertEqual(page.count("marker=810526"), 5)
        self.assertEqual(page.count("sub_id=idol-stay"), 5)
        self.assertEqual(page.count("airalo.tpx.lu"), 1)
        self.assertEqual(page.count("yesim.tpx.lu"), 1)
        self.assertEqual(len(set(re.findall(r'data-aff="([^"]+)"', page))), 7)
        for host in ("airalo.tpx.lu", "yesim.tpx.lu", "klook.com%2Fko%2Fhotels%2Fcity%2F28-osaka",
                     "klook.com%2Fko%2Fhotels%2Fcity%2F26-tokyo", "599-kansai-airport-namba-train-ticket-osaka"):
            self.assertIn(host, page)
        # 스트립마다 KO/JA 제목·PR·고지문
        for kind in ("train", "esim", "hotel"):
            self.assertIn('data-aff-strip="%s"' % kind, page)
        self.assertIn('data-ja="提携リンク経由のご予約で報酬を受け取る場合があります。"', page)
        self.assertEqual(idol.public_safety_violations(page), [])

    def test_auto_toggle_keyword_marks_and_auto_card_style(self):
        ev = dict(EV, id="auto-clubdrop-1", auto=True, artist="天女神樂主催『鳴海旭生誕祭2026』",
                  tour="아메무라 라이브하우스 공식 스케줄 자동 수집",
                  detailUrl="https://www.clubdrop.jp/schedule/detail/1")
        page = self._page([ev])
        self.assertIn('class="ticket auto"', page)
        self.assertIn('data-auto="1"', page)
        self.assertIn('class="auto-pill"', page)
        self.assertIn('class="kw-pill"', page)
        # JA 표시(아티스트 원문)는 data-ja-html 속성에 이스케이프되어 담긴다
        self.assertIn('data-ja-html="天女神樂主催『鳴海旭&lt;mark class=&quot;kw-mark&quot;&gt;生誕&lt;/mark&gt;祭2026』"', page)
        self.assertIn('class="official-link"', page)
        self.assertIn('id="auto-toggle"', page)
        self.assertIn('data-on-ko="전체 일정 (1)"', page)
        self.assertIn('data-off-ko="추천 일정만"', page)
        self.assertIn('data-on-ja="全日程 (1)"', page)
        self.assertIn('data-off-ja="厳選のみ"', page)
        # 지역 필터는 4개만(전체 지역·추천 숙소 연계 칩 없음)
        self.assertIn('data-region="osaka"', page)
        self.assertIn('data-region="other"', page)
        self.assertNotIn('data-region="nook"', page)
        self.assertNotIn('data-region="all"', page)
        self.assertEqual(idol.public_safety_violations(page), [])

    def _card(self, ev):
        av = {"id": ev["id"], "status": "na",
              "stay": {"checkin": ev["stay"]["checkin"], "checkout": ev["stay"]["checkout"],
                       "nights": ev["stay"]["nights"]},
              "nearbySearchUrl": "https://www.airbnb.co.kr/s/x/homes"}
        return idol.render_card(ev, av, TODAY)

    def test_transit_box_is_never_rendered(self):
        # 모든 카드에서 🚇 막차·짐 박스(div.transit-box)를 그리지 않는다
        ev = dict(EV, id="ev-transit", transit="🚇 막차·짐: 미도스지선 막차 23:45~23:55")
        html = self._card(ev)
        self.assertNotIn("transit-box", html)
        self.assertNotIn("막차·짐", html)
        # 수동 카드의 이동 포인트 팁은 그대로 유지
        self.assertIn('class="access-box namba"', html)
        self.assertIn("추천 숙소 · 이동 포인트", html)

    def test_auto_and_user_cards_drop_generic_tip_box(self):
        # 자동 수집(포털·라이브하우스)·팬 제보 카드의 출처 설명·일반론 박스는 싣지 않는다
        for flags in ({"auto": True}, {"user": True}):
            ev = dict(EV, id="ev-generic", tipTitle="추천 숙소 · 이동 포인트",
                      tip="전국 아이돌 일정 포털에서 자동 수집한 일정이야. 오사카 공연은 난바 숙소에서 도보·전철로!",
                      transit="🚇 막차·짐: 미도스지선", **flags)
            html = self._card(ev)
            self.assertNotIn("access-box namba", html)
            self.assertNotIn("access-title", html)
            self.assertNotIn("전국 아이돌 일정 포털", html)
            self.assertNotIn("transit-box", html)

    def test_date_range_is_split_into_nowrap_parts(self):
        ev = dict(EV, id="ev-date", dateLabel="2026.12.31(목)–1.1(금)")
        html = self._card(ev)
        self.assertIn('<span class="nw">2026.12.31(목)</span><span class="nw">–1.1(금)</span>', html)
        single = self._card(dict(EV, id="ev-date1", dateLabel="2026.12.22(화)"))
        self.assertIn('<span class="nw">2026.12.22(화)</span>', single)

    def test_keyword_highlight_escapes_html(self):
        self.assertEqual(idol.highlight_idol_keyword("<b>IDOL</b> & LIVE"),
                         "&lt;b&gt;<mark class=\"kw-mark\">IDOL</mark>&lt;/b&gt; &amp; <mark class=\"kw-mark\">LIVE</mark>")
        self.assertFalse(idol.has_idol_keyword({"artist": "THA BLUE HERB YEAR END TOUR 2026"}))
        self.assertTrue(idol.has_idol_keyword({"artist": "Rinka 1st One-Man Tour"}))
        self.assertTrue(idol.has_idol_keyword({"artist": "年末SP ライブ"}))


class NookListingsPrivacyTests(unittest.TestCase):
    ICS_MAP = {
        "705": "https://www.airbnb.jp/calendar/ical/1738341041853429094.ics?t=aaa",
        "802": "https://www.airbnb.jp/calendar/ical/1738345955780694881.ics?t=aaa",
        "803": "https://www.airbnb.jp/calendar/ical/1738343738871886345.ics?t=aaa",
        "805": "https://www.airbnb.jp/calendar/ical/1738348983031069227.ics?t=aaa",
        "805_2": "https://www.airbnb.jp/calendar/ical/1806245840550890923.ics?t=aaa",
        "702": "https://www.airbnb.jp/calendar/ical/1738338540034444815.ics?t=aaa",
    }

    def test_public_config_exposes_no_room_numbers(self):
        import json
        raw = (ROOT / "config" / "nook_listings.json").read_text(encoding="utf-8")
        cfg = json.loads(raw)
        self.assertIsNone(idol._ROOM_NO.search(raw))
        for room in cfg["rooms"]:
            self.assertNotIn("room", room)
            self.assertNotIn("extra_calendars", room)
        self.assertNotIn("805_2", raw)
        self.assertNotIn('"room"', raw)

    def test_calendar_keys_resolve_from_public_listing_ids(self):
        import json
        import sync_blog_calendar as nook
        cfg = json.loads((ROOT / "config" / "nook_listings.json").read_text(encoding="utf-8"))
        got = {room["slug"]: nook.room_calendar_names(room, self.ICS_MAP) for room in cfg["rooms"]}
        self.assertEqual(got, {"balcony": ["705"], "america": ["802"], "paper": ["803"],
                               "terrace": ["805", "805_2"], "morning": ["702"]})
        # 옛 config 처럼 room 키가 남아 있어도 그대로 동작한다.
        legacy = {"slug": "balcony", "room": "705",
                  "rooms_url": "https://www.airbnb.co.kr/rooms/1738341041853429094"}
        self.assertEqual(nook.room_calendar_names(legacy, self.ICS_MAP), ["705"])

    def test_load_blocked_ics_uses_roomless_config(self):
        import json
        import os
        from unittest import mock
        import sync_blog_calendar as nook
        cfg = json.loads((ROOT / "config" / "nook_listings.json").read_text(encoding="utf-8"))
        rooms = idol.load_rooms(cfg)
        with mock.patch.dict(os.environ, {"GOOGLE_SA_JSON": '{"client_email": "x"}',
                                          "ICS_SHEET_ID": "sheet"}):
            with mock.patch.object(nook, "get_token", return_value="t"), \
                 mock.patch.object(nook, "load_ics_map", return_value=self.ICS_MAP), \
                 mock.patch.object(nook, "fetch_ics", return_value="BEGIN:VCALENDAR\nEND:VCALENDAR"), \
                 mock.patch.object(nook, "parse_ics", return_value=[]):
                avail = idol.load_blocked_ics(rooms, datetime.date(2026, 12, 1), datetime.date(2027, 5, 1))
        self.assertEqual(set(avail["blocked"]), set(self.ICS_MAP))
        self.assertEqual([r["calendar"] for r in rooms], ["705", "802", "803", "805", "702"])
        self.assertEqual([x["calendar"] for x in rooms[3]["extras"]], ["805_2"])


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
        # 자동 수집 카드에는 출처 일반론 팁·막차 박스 데이터를 싣지 않는다
        self.assertNotIn("tipTitle", first)
        self.assertNotIn("tip", first)
        self.assertNotIn("transit", first)

    def test_portal_events_carry_no_generic_tip_or_transit(self):
        rec = {"date": "2027-01-10", "title": "VIVID SOUND CIRCUIT", "venue": "아메리카무라 DROP",
               "detailUrl": "https://example.test/event/1", "source": "idolgenba", "region": "osaka"}
        ev = idol._portal_to_event(rec)
        self.assertTrue(ev.get("auto"))
        self.assertNotIn("tipTitle", ev)
        self.assertNotIn("tip", ev)
        self.assertNotIn("transit", ev)

    def test_inputs_hash_never_looks_like_room_number(self):
        self.assertIsNone(idol._ROOM_NO.search(idol.inputs_hash()))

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


class VenueMapTests(unittest.TestCase):
    """회장 → Google Maps 검색 링크(주소 우선 · 없으면 회장명+지역 · 지도 불가 항목은 생략)."""

    def _query(self, url):
        from urllib.parse import unquote
        self.assertTrue(url.startswith("https://www.google.com/maps/search/?api=1&query="), url)
        return unquote(url.split("query=", 1)[1])

    def test_master_venue_uses_address_plus_name(self):
        q = self._query(idol.venue_map_url("아메리카무라 DROP", "osaka"))
        self.assertIn("大阪市中央区西心斎橋2-18-9", q)
        self.assertIn("アメリカ村 DROP", q)
        q = self._query(idol.venue_map_url("교세라돔 오사카", "osaka"))
        self.assertIn("大阪市西区千代崎3-中2-1", q)
        self.assertIn("京セラドーム大阪", q)

    def test_unknown_venue_falls_back_to_name_and_region(self):
        self.assertEqual(self._query(idol.venue_map_url("梅田amHALL", "osaka")), "梅田amHALL 大阪")
        self.assertEqual(self._query(idol.venue_map_url("神戸Harbor Studio", "kobe")), "神戸Harbor Studio 兵庫")
        # 이벤트 분류가 틀려도 회장 이름의 지역 단서를 우선한다
        self.assertEqual(self._query(idol.venue_map_url("原宿AF GALLERY", "osaka")), "原宿AF GALLERY 東京")
        self.assertEqual(self._query(idol.venue_map_url("秋葉原ハンドレッド2", "osaka")), "秋葉原ハンドレッド2 東京")
        # 주소 자체가 회장 문자열이면 그대로
        self.assertEqual(self._query(idol.venue_map_url("大阪府大阪市浪速区元町1-2-2", "kobe")),
                         "大阪府大阪市浪速区元町1-2-2")

    def test_unmappable_venues_are_skipped(self):
        for venue, region in (
            ("회장 미확인", "osaka"),
            ("大阪・心斎橋付近", "osaka"),
            ("大阪・心斎橋 ※会場詳細は参加者のみにお知らせいたします。", "osaka"),
            ("!_大阪府内某所", "osaka"),
            ("なんば付近（参加者にのみ連絡）", "osaka"),
            ("고베 (세부 공연장 추후 발표)", "kobe"),
            ("아메리카무라 BEYOND 외", "osaka"),
            ("DROP · FANJ twice · BEYOND", "osaka"),
            ("JANUS · MUSE · SOMA · CLAPPER", "osaka"),
            ("스위파라 우메다점 등 전국 10점", "osaka"),
            ("타워레코드 카페 (오사카/이케부쿠로)", "osaka"),
            ("", "osaka"),
        ):
            self.assertEqual(idol.venue_map_url(venue, region), "", venue)

    def test_card_and_event_info_carry_map_chip(self):
        template = (ROOT / "config" / "idol_stay_template.html").read_text(encoding="utf-8")
        ev = dict(EV, venue="교세라돔 오사카")
        av = [{"id": ev["id"], "status": "na",
               "stay": {"checkin": ev["stay"]["checkin"], "checkout": ev["stay"]["checkout"],
                        "nights": ev["stay"]["nights"]},
               "nearbySearchUrl": "https://www.airbnb.co.kr/s/x/homes"}]
        page = idol.render_page(template, [ev], av, TODAY, "2026-12-22 10:00 JST")
        self.assertIn('class="venue-map-link meta-map"', page)
        self.assertIn('target="_blank" rel="noopener noreferrer"', page)
        self.assertIn('data-ko="📍 지도" data-ja="🗺️ Googleマップ"', page)
        self.assertIn("api=1&amp;query=", page)
        self.assertEqual(page.count('class="venue-map-link'), 2)  # 카드 장소 줄 + 상세 회장 줄

        ev2 = dict(EV, venue="회장 미확인")
        av2 = [dict(av[0], id=ev2["id"])]
        page2 = idol.render_page(template, [ev2], av2, TODAY, "2026-12-22 10:00 JST")
        self.assertNotIn('class="venue-map-link', page2)
        self.assertNotIn("google.com/maps", page2)


class PreservedAvailabilityTests(unittest.TestCase):
    """GOOGLE_SA_JSON 없는 수동 배포에서 csv 강등 없이 직전 빈방을 보존한다."""

    def test_preserves_previous_room_status_and_marks_new_events_unknown(self):
        prev_doc = {
            "source": "ics",
            "sourceWindow": {"from": "2026-12-22", "to": "2027-04-27"},
            "events": [{
                "id": "ev-1",
                "stay": {"checkin": "2027-01-03", "checkout": "2027-01-04", "nights": 1},
                "status": "open", "freeCount": 1,
                "freeRooms": [{"slug": "balcony", "bookingUrl": "https://www.airbnb.co.kr/rooms/101?check_in=2027-01-03&check_out=2027-01-04&adults=2"}],
                "bookingUrl": "https://www.airbnb.co.kr/rooms/101?check_in=2027-01-03&check_out=2027-01-04&adults=2",
            }],
        }
        new_ev = dict(EV, id="ev-new")
        moved_ev = dict(EV, id="ev-1-moved", stay={"mode": "fixed", "checkin": "2027-02-03",
                                                       "checkout": "2027-02-04", "nights": 1, "adults": 2})
        non_nook = dict(EV, id="ev-na", region="tokyo", nook=False)
        avail = idol.build_availability_preserved([EV, new_ev, moved_ev, non_nook], ROOMS, TODAY, prev_doc)
        by_id = {a["id"]: a for a in avail}
        self.assertEqual(by_id["ev-1"]["status"], "open")
        self.assertEqual(by_id["ev-1"]["freeCount"], 1)
        self.assertEqual(by_id["ev-1"]["freeRooms"][0]["slug"], "balcony")
        self.assertEqual(by_id["ev-new"]["status"], "unknown")
        self.assertEqual(by_id["ev-1-moved"]["status"], "unknown")
        self.assertEqual(by_id["ev-na"]["status"], "na")
        self.assertTrue(by_id["ev-1"]["nearbySearchUrl"].startswith("https://www.airbnb.co.kr/s/"))

    def test_stale_cached_record_for_changed_dates_is_not_reused(self):
        prev_doc = {"events": [{"id": "ev-1",
                              "stay": {"checkin": "2027-01-01", "checkout": "2027-01-02", "nights": 1},
                              "status": "open", "freeCount": 2}]}
        avail = idol.build_availability_preserved([EV], ROOMS, TODAY, prev_doc)
        self.assertEqual(avail[0]["status"], "unknown")
        self.assertNotIn("freeCount", avail[0])


if __name__ == "__main__":
    unittest.main()
