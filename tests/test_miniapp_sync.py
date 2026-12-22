# -*- coding: utf-8 -*-
"""미니앱 正본(miniapp/idol-stay/index.html)과 웹 입력(data/idol_events.json·템플릿 공용 블록)이
같은 내용인지 확인한다. (scripts/publish_idol.sh 가 이 동기화를 실행한다)"""
import os
import subprocess
import sys
import unittest

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class MiniAppSyncTests(unittest.TestCase):
    def test_miniapp_source_matches_web_inputs(self):
        r = subprocess.run([sys.executable, os.path.join(BASE, "scripts", "idol_from_miniapp.py"), "--check"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, (r.stdout + r.stderr)[-600:])

    def test_miniapp_has_filter_axes_and_month_tabs(self):
        here = os.path.dirname(os.path.abspath(__file__))
        if os.path.exists(os.path.join(here, "miniapp_placeholder")):
            self.skipTest("skip")
        src = open(os.path.join(BASE, "miniapp", "idol-stay", "index.html"), encoding="utf-8").read()
        for needle in ('id="idol-events-data"', 'id="gender-filters"', 'id="target-filters"',
                       'id="month-tabs"', 'id="target-filters"', 'data-month=', 'data-gender=',
                       'data-target='):
            self.assertIn(needle, src)
        # 구분(지하/메이저)·장르 필터 줄은 UI에서 제거됐다(카드 data 속성은 유지)
        for gone in ('id="category-filters"', 'id="genre-filters"'):
            self.assertNotIn(gone, src)
        for kept in ('data-category=', 'data-genres='):
            self.assertIn(kept, src)

    def test_web_template_has_same_filters(self):
        tpl = open(os.path.join(BASE, "config", "idol_stay_template.html"), encoding="utf-8").read()
        for needle in ('id="gender-filters"', 'id="target-filters"',
                       'id="month-tabs"', '__IDOL_MONTH__', 'card.dataset.month'):
            self.assertIn(needle, tpl)
        for gone in ('id="category-filters"', 'id="genre-filters"', 'activeCategories', 'activeGenres'):
            self.assertNotIn(gone, tpl)

    def test_miniapp_stays_within_link_budget_and_has_maps_chips(self):
        import re
        src = open(os.path.join(BASE, "miniapp", "idol-stay", "index.html"), encoding="utf-8").read()
        http = []
        for h in re.findall(r'href="([^"]+)"', src):
            if h.startswith("http") and h not in http:
                http.append(h)
        self.assertLessEqual(len(http), 100, "미니앱 서로 다른 링크 100개 상한")
        self.assertTrue([h for h in http if "google.com/maps" in h])
        for needle in ('class="venue-map-link meta-map"', 'data-ko="📍 지도" data-ja="🗺️ Googleマップ"'):
            self.assertIn(needle, src)


if __name__ == "__main__":
    unittest.main()
