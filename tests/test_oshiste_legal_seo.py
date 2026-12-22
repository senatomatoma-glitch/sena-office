"""Offline checks for the Oshiste legal page, footers and SEO basics.

No network, no Sheets, no iCal. Only repository files.
"""
import re
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sync_idol_stay as idol  # noqa: E402

BASE = "https://senatomatoma-glitch.github.io/sena-office/"
PUBLIC_PAGES = ("idol-stay.html", "board.html", "shop.html", "groupbuy.html", "legal.html")
NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def head_of(text: str) -> str:
    return text.split("</head>", 1)[0]


def parse_robots():
    rules = {"allow": [], "disallow": [], "sitemap": [], "agents": []}
    for raw in read("robots.txt").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, value = [part.strip() for part in line.split(":", 1)]
        key = key.lower()
        if key == "user-agent":
            rules["agents"].append(value)
        elif key in rules:
            rules[key].append(value)
    return rules


def robots_allows(rules, path: str) -> bool:
    """Longest-prefix match, Allow wins ties (RFC 9309)."""
    best_len = -1
    verdict = True
    for rule in rules["allow"]:
        if path.startswith(rule) and len(rule) >= best_len:
            best_len = len(rule)
            verdict = True
    for rule in rules["disallow"]:
        if path.startswith(rule) and len(rule) > best_len:
            best_len = len(rule)
            verdict = False
    return verdict


class LegalPageTests(unittest.TestCase):
    def setUp(self):
        self.html = read("legal.html")
        self.head = head_of(self.html)
        self.body = self.html.split("</head>", 1)[1]

    def test_three_sections_and_anchors(self):
        for anchor in ("terms", "privacy", "tokushoho"):
            self.assertIn('id="%s"' % anchor, self.body)
            self.assertIn('href="#%s"' % anchor, self.body)
        self.assertEqual(self.body.count("<!-- =============================="), 3)

    def test_terms_cover_service_nature_anti_resale_and_liability(self):
        self.assertIn("결제를 직접 받지 않습니다", self.html)
        self.assertIn("チケット不正転売禁止法", self.html)
        self.assertIn("무단 스크래핑", self.html)
        self.assertIn("위조·허위 정보", self.html)
        self.assertIn("외부 공연의 변경·연기·취소", self.html)
        self.assertIn("팬 간 거래", self.html)
        self.assertIn("제3자가 개설한 모금", self.html)

    def test_privacy_covers_collection_purpose_private_json_and_affiliate(self):
        for phrase in ("이름, 주소, 우편번호, 전화번호, SNS 핸들", "이용 목적",
                       "공개 JSON(data/*.json)", "절대 노출하지 않습니다",
                       "해당 아이돌 팀", "삭제를 요청할 수 있습니다",
                       "제휴 링크(PR)", "쿠키", "Klook", "Airalo", "Yesim"):
            self.assertIn(phrase, self.html)

    def test_tokushoho_marks_service_as_intake_only_and_no_fake_contact(self):
        self.assertIn("판매자·결제 대행자가 아닌 정보·접수 창구", self.html)
        self.assertIn("특정상거래법", self.html)
        self.assertIn("확정 후 기재 예정", self.html)
        # A placeholder must never be a made-up address or a personal address.
        self.assertNotRegex(self.html, r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
        self.assertNotIn("senatomatoma@gmail.com", self.html)
        self.assertNotIn("mailto:", self.html)

    def test_oshite_style_logo_font_and_ko_ja_toggle(self):
        self.assertIn('src="assets/oshiste-mark.png"', self.body)
        self.assertIn("Hiragino Maru Gothic ProN", self.head)
        self.assertIn("#FFFDFB", self.head)
        self.assertIn("#F2789B", self.head)
        self.assertIn("#A8E6CF", self.head)
        self.assertIn('id="lang-toggle"', self.body)
        self.assertIn('data-ko="', self.body)
        self.assertIn('data-ja="', self.body)
        # Every KO/JA pair must be complete so applyLang never blanks a label.
        ko = len(re.findall(r'data-ko="[^"]+"', self.body))
        ja = len(re.findall(r'data-ja="[^"]+"', self.body))
        self.assertEqual(ko, ja)
        self.assertGreater(ko, 50)

    def test_legal_head_meta(self):
        self.assertIn('<meta name="robots" content="index,follow">', self.head)
        self.assertIn('<link rel="canonical" href="%slegal.html">' % BASE, self.head)
        self.assertIn('<meta property="og:type" content="website">', self.head)
        self.assertIn('<meta property="og:url" content="%slegal.html">' % BASE, self.head)
        self.assertIn('<meta name="twitter:card" content="summary_large_image">', self.head)
        desc = re.search(r'<meta name="description" content="([^"]+)">', self.head)
        self.assertIsNotNone(desc)
        self.assertGreaterEqual(len(desc.group(1)), 40)


class FooterLinkTests(unittest.TestCase):
    def _assert_legal_links(self, text: str):
        for anchor in ("terms", "privacy", "tokushoho"):
            self.assertIn('href="legal.html#%s"' % anchor, text)

    def test_board_footer_links_and_i18n_keys(self):
        html = read("board.html")
        self._assert_legal_links(html)
        for key in ("legalTerms", "legalPrivacy", "legalTokushoho"):
            self.assertIn(key + ":", html)

    def test_shop_and_groupbuy_footer_links(self):
        for name in ("shop.html", "groupbuy.html"):
            html = read(name)
            self._assert_legal_links(html)
            self.assertIn('data-ko="이용약관" data-ja="利用規約"', html)

    def test_idol_stay_template_footer_links(self):
        tpl = read("config/idol_stay_template.html")
        self._assert_legal_links(tpl)
        self.assertIn('data-ko="이용약관" data-ja="利用規約"', tpl)


class HeadMetaTests(unittest.TestCase):
    def _check_page(self, name: str, page: str = None):
        page = page or name
        head = head_of(read(name))
        self.assertIn('<meta name="robots" content="index,follow">', head, name)
        self.assertIn('<link rel="canonical" href="%s%s">' % (BASE, page), head, name)
        self.assertIn('<meta property="og:url" content="%s%s">' % (BASE, page), head, name)
        self.assertIn('<meta property="og:type" content="website">', head, name)
        self.assertIn('<meta name="twitter:card" content="summary_large_image">', head, name)
        desc = re.search(r'<meta name="description" content="([^"]+)">', head)
        self.assertIsNotNone(desc, name)
        self.assertGreaterEqual(len(desc.group(1)), 40, name)
        self.assertLessEqual(len(desc.group(1)), 160, name)

    def test_board_shop_groupbuy_meta(self):
        for name in ("board.html", "shop.html", "groupbuy.html"):
            self._check_page(name)

    def test_idol_stay_template_head_meta_and_render_keeps_them(self):
        tpl = read("config/idol_stay_template.html")
        self._check_page("config/idol_stay_template.html", "idol-stay.html")
        self.assertEqual(idol.public_safety_violations(tpl), [])
        self.assertIn('<meta name="description"', head_of(tpl))
        self.assertIn("<title>", head_of(tpl))
        # Render keeps the head meta once and survives the public safety guard.
        import datetime
        av = [{
            "id": "ev-1", "status": "open",
            "stay": {"checkin": "2027-01-03", "checkout": "2027-01-04", "nights": 1},
            "freeCount": 0, "freeRooms": [],
            "bookingUrl": None, "nearbySearchUrl": None,
        }]
        ev = {
            "id": "ev-1", "cat": "kpop", "catLabel": "K-POP", "region": "osaka", "regionLabel": "난바",
            "nook": True, "artist": "ARTIST", "tour": "TOUR", "venue": "VENUE",
            "start": "2027-01-03", "end": "2027-01-03", "dateLabel": "2027.1.3(일)",
            "time": "18:00", "ticketNote": "note", "tipTitle": "tip", "tip": "tip",
            "transit": "transit", "overlapNote": None,
            "stay": {"mode": "fixed", "checkin": "2027-01-03", "checkout": "2027-01-04",
                     "nights": 1, "adults": 2},
            "searchQuery": "Namba Osaka Japan", "search": "artist tour venue",
        }
        page = idol.render_page(tpl, [ev], av, datetime.date(2026, 12, 22), "2026-12-22 10:00 JST")
        self.assertEqual(page.count('rel="canonical"'), 1)
        self.assertEqual(page.count('name="robots"'), 1)
        self.assertIn('<meta property="og:url" content="%sidol-stay.html">' % BASE, page)
        self.assertIn('<meta name="twitter:card" content="summary_large_image">', page)
        self.assertIn('href="legal.html#terms"', page)
        self.assertEqual(idol.public_safety_violations(page), [])


class RobotsSitemapTests(unittest.TestCase):
    def test_robots_allows_only_public_oshite_and_blocks_internal(self):
        rules = parse_robots()
        self.assertIn("*", rules["agents"])
        self.assertIn(BASE + "sitemap.xml", rules["sitemap"])
        for page in PUBLIC_PAGES:
            self.assertTrue(robots_allows(rules, "/sena-office/" + page), page)
        for data in ("data/board.json", "data/shop.json", "data/groupbuys.json",
                     "data/idol_availability.json", "data/idol_events.json",
                     "data/idol_events_auto.json", "data/idol_teams.json"):
            self.assertTrue(robots_allows(rules, "/sena-office/" + data), data)
        self.assertTrue(robots_allows(rules, "/sena-office/assets/oshiste-mark.png"))
        for private in ("index.html", "living.html", "work/secret_cache.json",
                        ".office_sync_state.json", "data/revenue_state.json",
                        "data/weather.json", "config/nook_listings.json",
                        "scripts/sync_idol_stay.py", "secret_enc.json"):
            self.assertFalse(robots_allows(rules, "/sena-office/" + private), private)
        joined = "\n".join(rules["disallow"])
        for named in ("/sena-office/work/", "/sena-office/.office_sync_state.json",
                      "/sena-office/data/revenue_state.json", "/sena-office/config/",
                      "/sena-office/scripts/", "/sena-office/secret_enc.json"):
            self.assertIn(named, joined)

    def test_sitemap_lists_five_public_pages_with_today_lastmod(self):
        root = ET.fromstring(read("sitemap.xml"))
        urls = root.findall("sm:url", NS)
        locs = [u.findtext("sm:loc", namespaces=NS) for u in urls]
        self.assertEqual(locs, [BASE + page for page in PUBLIC_PAGES])
        for url in urls:
            self.assertEqual(url.findtext("sm:lastmod", namespaces=NS), "2026-12-22")
        raw = read("sitemap.xml")
        for private in ("index.html", "living.html", "docs/", "config/", "scripts/", "work/"):
            self.assertNotIn(private, raw)


if __name__ == "__main__":
    unittest.main()
