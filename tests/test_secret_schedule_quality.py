"""Exercise the schedule adapters and collector with synthetic local responses."""
import contextlib
import copy
from datetime import timedelta
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import test_secret_fetch_efficiency as fx


TODAY = 'https://example.test/a/today'
TOMORROW = 'https://example.test/a/schedule?day=1'
GAL = ('<a href="/list/profile?uid=1"><div class="dataHeightFixed">'
       '<h3>Synthetic A</h3><h4>11:00～18:00</h4></div></a>')
SUKE = ('[![Image 1: example](https://example.test/test.jpg)](https://example.test/profile?lid=1)\n'
        'Synthetic A(30)\nT.160/B.80(C)/W.60/H.90\n13:00-19:00')
MAINTENANCE = '<html><title>メンテナンス中</title><body>ただいまメンテナンス中です。</body></html>'
NO_SHIFTS = '<main><h1>出勤情報</h1><p>本日の出勤はありません</p></main>'


class WeekDayParserTests(unittest.TestCase):
    def test_real_day_routes_extract_the_shift_for_each_adapter(self):
        for adapter, body, start, end in [('gal', GAL, '11:00', '18:00'),
                                          ('suke', SUKE, '13:00', '19:00')]:
            with self.subTest(adapter=adapter):
                shifts = fx.fetch._parse_week_day(body, dict(adapter=adapter, url=TOMORROW, day=1))
                self.assertEqual(set(shifts), {'SyntheticA'})
                self.assertEqual((shifts['SyntheticA']['open'], shifts['SyntheticA']['close']),
                                 (start, end))


class ScheduleQualityTests(unittest.TestCase):
    def setUp(self):
        # Use only the fixture data builders. The HTTP boundary is local to each
        # test, and both schedule parsers run unmodified except for fault injection.
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        work = root / 'work'
        work.mkdir()
        self.live = work / 'secret_live.json'
        self.live.write_text(json.dumps(fx.previous(tasks=[])), encoding='utf-8')
        self.now = fx.NOW
        self.bodies = {TODAY: GAL, TOMORROW: SUKE}
        today = dict(kind='official_schedule', shop='a', adapter='gal', url=TODAY)
        tomorrow = dict(kind='week_day', shop='a', adapter='suke', day=1, url=TOMORROW, ck='day1')
        stack.enter_context(patch.multiple(
            fx.fetch, BASE=str(root), WEEK_CACHE_PATH=str(work / 'week.json'),
            jst_now=lambda: self.now, load_cache=lambda: copy.deepcopy(fx.SEED),
            load_monthly_state=lambda: None, build_tasks=lambda cache: [today.copy()],
            plan_week_tasks=lambda cache, wc, now: ([tomorrow.copy()], {}, {}),
            http_get=lambda url, timeout=20: fx.response(url, text=self.bodies[url])))
        stack.enter_context(patch.object(fx.fetch.urllib.request, 'urlopen',
                                         side_effect=AssertionError('unexpected network access')))
        stack.enter_context(patch.object(fx.fetch.subprocess, 'run',
                                         side_effect=AssertionError('unexpected subprocess')))

    def collect(self, minutes=0):
        self.now += timedelta(minutes=minutes)
        args = ['secret_fetch.py', '--quick', '--no-images', '--out', str(self.live)]
        output = io.StringIO()
        with patch.object(sys, 'argv', args), contextlib.redirect_stdout(output):
            fx.fetch.main()
        live = json.loads(self.live.read_text(encoding='utf-8'))
        report = self.live.with_name('secret_fetch_report.json').read_text(encoding='utf-8')
        self.diagnostics = output.getvalue() + report + json.dumps(live)
        self.sources = {row['url']: row for row in json.loads(report)['sources']}
        self.quality = live['meta']['collection_quality']
        self.assertEqual(self.quality['planned'], 2)
        return live['people'][0]

    def first_success(self):
        person = self.collect()
        self.assertEqual(self.quality['state'], 'complete')
        self.assertEqual(person['week'][:2], ['11:00~18:00', '13:00~19:00'])
        self.bodies[TOMORROW] = SUKE.replace('13:00', '14:00')

    def assert_today_failed(self, person):
        q = self.quality
        self.assertEqual((q['state'], q['ok'], q['failed'], q['retained']), ('partial', 1, 1, 1))
        self.assertEqual(self.sources[TODAY]['outcome'], 'failed')
        self.assertEqual(self.sources[TOMORROW]['outcome'], 'ok')
        self.assertEqual(self.sources[TODAY]['last_success_at'], fx.fetch._jst_stamp(fx.NOW))
        self.assertIsNone(person['today'])
        self.assertEqual(person['week'][:2], ['', '14:00~19:00'])
        self.assertIn('12/13 10:00 확인', person['last_known_note'])
        self.assertIn('11:00~18:00', person['last_known_note'])
        self.assertIn('현재 미확인', person['last_known_note'])

    def test_http_200_maintenance_preserves_only_a_dated_note(self):
        self.first_success()
        self.bodies[TODAY] = MAINTENANCE
        self.assert_today_failed(self.collect(5))
        self.assertEqual(self.sources[TODAY]['status'], 200)
        self.assertEqual(self.sources[TODAY]['reason'], 'error_page')

    def test_unrecognized_week_page_keeps_the_target_date_out_of_live_availability(self):
        self.first_success()
        self.bodies[TOMORROW] = '<html><main>Unexpected template</main></html>'
        person = self.collect(5)
        self.assertEqual(self.sources[TODAY]['outcome'], 'ok')
        self.assertEqual(self.sources[TOMORROW]['outcome'], 'failed')
        self.assertEqual(self.sources[TOMORROW]['reason'], 'unconfirmed_empty')
        self.assertEqual(self.quality['retained'], 1)
        self.assertEqual(person['week'][:2], ['11:00~18:00', ''])
        self.assertNotIn('13:00~19:00', person.get('next_shift') or '')
        self.assertIn('12/14 일정 13:00~19:00', person['last_known_note'])

    def test_explicit_no_shifts_retires_previous_observation_even_after_a_later_failure(self):
        self.first_success()
        self.bodies[TODAY] = NO_SHIFTS
        person = self.collect(5)
        self.assertEqual(self.quality['state'], 'complete')
        self.assertEqual(self.sources[TODAY]['outcome'], 'ok')
        self.assertEqual(self.sources[TODAY]['parsed'], 0)
        self.assertTrue(self.sources[TODAY]['confirmed_empty'])
        self.assertIsNone(person['today'])
        self.assertEqual(person['week'][:2], ['', '14:00~19:00'])
        self.assertNotIn('last_known_note', person)
        self.bodies[TODAY] = MAINTENANCE
        person = self.collect(5)
        self.assertEqual(self.sources[TODAY]['outcome'], 'failed')
        self.assertEqual(self.quality['retained'], 0)
        self.assertNotIn('last_known_note', person)

    def test_parser_value_error_is_local_and_does_not_expose_the_input(self):
        self.first_success()
        with patch.object(fx.fetch, 'parse_gal_schedule', side_effect=ValueError('private-marker')):
            self.assert_today_failed(self.collect(5))
        self.assertEqual(self.sources[TODAY]['reason'], 'parse_error')
        self.assertNotIn('private-marker', self.diagnostics)
        person = self.collect(5)
        self.assertEqual(self.quality['state'], 'complete')
        self.assertEqual(person['today']['open'], '11:00')
        self.assertNotIn('last_known_note', person)
