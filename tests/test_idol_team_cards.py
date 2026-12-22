"""Offline checks for Oshiste lineup team profile cards (data + chips + modal assets)."""
import datetime
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sync_idol_stay as idol  # noqa: E402

TODAY = datetime.date(2026, 12, 22)
SCREENSHOT_TEAMS = ("Lumi Prima", "GRINOAH", "アブソプ", "SPRISE", "SANUGLOW", "PeterBack")

EV = {
    "id": "ev-1", "cat": "kpop", "catLabel": "K-POP", "region": "osaka", "regionLabel": "난바",
    "nook": True, "artist": "Lumi Prima", "tour": "TOUR", "venue": "VENUE",
    "lineup": ["Lumi Prima", "GRINOAH", "SPRISE"],
    "start": "2027-01-03", "end": "2027-01-03", "dateLabel": "2027.1.3(일)",
    "time": "18:00", "ticketNote": "note", "tipTitle": "추천 숙소 · 이동 포인트", "tip": "tip",
    "transit": "transit", "overlapNote": None,
    "stay": {"mode": "fixed", "checkin": "2027-01-03", "checkout": "2027-01-04", "nights": 1, "adults": 2},
    "searchQuery": "Namba Osaka Japan",
    "search": "lumi prima grinoah sprise venue",
}


class TeamProfileDataTests(unittest.TestCase):
    def setUp(self):
        self.profiles = json.loads((ROOT / "data" / "idol_team_profiles.json").read_text(encoding="utf-8"))
        self.by_name = {row["name"]: row for row in self.profiles["teams"]}

    def test_screenshot_six_teams_have_verified_cards(self):
        for name in SCREENSHOT_TEAMS:
            self.assertIn(name, self.by_name)
            row = self.by_name[name]
            for key in ("photo", "bio", "bioJa", "base", "baseKo", "members", "links"):
                self.assertIn(key, row, "%s missing %s" % (name, key))
            self.assertTrue(row["photo"].startswith("assets/teams/"), name)
            photo = ROOT / row["photo"]
            self.assertTrue(photo.is_file() and photo.stat().st_size > 500, "%s photo missing" % name)
            self.assertIn("x", row["links"])
            self.assertTrue(row["links"]["x"].startswith("https://x.com/"))

    def test_all_profile_photos_and_links_are_valid_local_or_https(self):
        seen = set()
        profiled = 0
        for row in self.profiles["teams"]:
            key = idol._norm_name(row["name"])
            self.assertNotIn(key, seen, "duplicate profile name %s" % row["name"])
            seen.add(key)
            if row.get("photo"):
                profiled += 1
                photo = row["photo"]
                self.assertTrue(photo.startswith(("assets/", "https://")), photo)
                if photo.startswith("assets/"):
                    path = ROOT / photo
                    self.assertTrue(path.is_file() and path.stat().st_size > 500, photo)
            for url in (row.get("links") or {}).values():
                self.assertTrue(isinstance(url, str) and url.startswith("https://"), url)
            if row.get("members") is not None:
                self.assertTrue(
                    isinstance(row["members"], (list, int)) and len(row["members"]) > 0,
                    row["name"],
                )
        self.assertGreaterEqual(profiled, 22)

    def test_build_teams_doc_merges_optional_fields_without_dropping_existing(self):
        profiles = idol.load_team_profiles()
        now = datetime.datetime(2026, 12, 22, 13, 0, tzinfo=idol.JST)
        doc, index = idol.build_teams_doc([EV], profiles, now)
        row = next(t for t in doc["teams"] if t["name"] == "Lumi Prima")
        self.assertEqual(row["gender"], "female")
        self.assertEqual(row["category"], "underground")
        self.assertEqual(row["photo"], "assets/teams/lumi-prima.jpg")
        self.assertIn("響音りら", row["members"])
        self.assertEqual(row["links"]["x"], "https://x.com/lumiprima0325")
        self.assertEqual(row["eventCount"], 2)  # artist + lineup 둘 다 잡히는 기존 집계 방식 유지
        self.assertIn("Lumi Prima", [t["name"] for t in doc["teams"]])
        self.assertEqual(index[idol._norm_name("Lumi Prima")]["name"], "Lumi Prima")

    def test_build_teams_doc_sanitizes_unsafe_optional_urls(self):
        now = datetime.datetime(2026, 12, 22, 13, 0, tzinfo=idol.JST)
        profiles = {
            idol._norm_name("Lumi Prima"): {
                "name": "Lumi Prima", "gender": "female", "category": "underground", "genres": [],
                "photo": "javascript:alert(1)",
                "links": {"x": "javascript:alert(1)", "official": "https://example.jp/"},
            }
        }
        doc, _ = idol.build_teams_doc([EV], profiles, now)
        row = next(t for t in doc["teams"] if t["name"] == "Lumi Prima")
        self.assertNotIn("photo", row)
        self.assertEqual(row.get("links"), {"official": "https://example.jp/"})


class TeamCardRenderTests(unittest.TestCase):
    def _page(self):
        template = (ROOT / "config" / "idol_stay_template.html").read_text(encoding="utf-8")
        ev = dict(EV)
        profiles = idol.load_team_profiles()
        now = datetime.datetime(2026, 12, 22, 13, 0, tzinfo=idol.JST)
        _, index = idol.build_teams_doc([ev], profiles, now)
        ev["teamAttrs"] = idol.event_team_attrs(ev, index)
        av = [{"id": ev["id"], "status": "na",
               "stay": {"checkin": ev["stay"]["checkin"], "checkout": ev["stay"]["checkout"],
                        "nights": ev["stay"]["nights"]},
               "nearbySearchUrl": "https://www.airbnb.co.kr/s/x/homes"}]
        return idol.render_page(template, [ev], av, TODAY, "2026-12-22 13:00 JST")

    def test_lineup_chips_are_accessible_buttons_with_team_name(self):
        page = self._page()
        self.assertIn('<button type="button" class="act-chip team-link" data-team="Lumi Prima"', page)
        self.assertIn('data-team="GRINOAH"', page)
        self.assertIn('data-team="SPRISE"', page)
        self.assertNotIn('<span class="act-chip">Lumi Prima</span>', page)
        self.assertEqual(page.count('aria-haspopup="dialog"'), 3)

    def test_template_and_assets_include_modal_module(self):
        template = (ROOT / "config" / "idol_stay_template.html").read_text(encoding="utf-8")
        self.assertIn('href="assets/team-card.css', template)
        self.assertIn('src="assets/team-card.js', template)
        self.assertIn('defer></script>', template)
        css = (ROOT / "assets" / "team-card.css").read_text(encoding="utf-8")
        js = (ROOT / "assets" / "team-card.js").read_text(encoding="utf-8")
        self.assertIn(".tc-overlay", css)
        self.assertIn(".tc-sheet", css)
        self.assertIn(".tc-ava-fallback", css)
        for needle in ("data/idol_teams.json", "tc-ava-fallback", "Escape",
                       "viewOtherShows", "x.com/search", "docs.google.com/forms",
                       "activeMonth"):
            self.assertIn(needle, js)

    def test_checked_in_teams_json_exposes_profile_fields(self):
        doc = json.loads((ROOT / "data" / "idol_teams.json").read_text(encoding="utf-8"))
        teams = {t["name"]: t for t in doc["teams"]}
        for name in SCREENSHOT_TEAMS:
            self.assertIn(name, teams)
            row = teams[name]
            self.assertIn("photo", row)
            self.assertIn("bio", row)
            self.assertIn("links", row)
            self.assertTrue((ROOT / row["photo"]).is_file(), row["photo"])
        profiled = [t for t in doc["teams"] if t.get("photo") and t.get("links")]
        self.assertGreaterEqual(len(profiled), 20)


if __name__ == "__main__":
    unittest.main()
