"""Offline multi-run checks using the same synthetic collector as the cache tests."""
from datetime import timedelta
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import test_secret_fetch_efficiency as fx


class SourceRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.run_data = fx.MainCollectionTests()
        self.addCleanup(self.run_data.doCleanups)
        self.run_data.setUp()
        self.today = fx.TASKS[3]['url']
        self.rank = dict(fx.TASKS[4], shop='a')
        self.run_data.tasks.append(self.rank)
        self.run_data.stack.enter_context(patch.object(
            fx.fetch, 'parse_rank_page', return_value=[dict(name='Synthetic A', rank=1)]))

    def collect(self, minutes=0):
        self.run_data.now += timedelta(minutes=minutes)
        self.run_data.get.reset_mock()
        live = self.run_data.collect()
        quality = live['meta']['collection_quality']
        self.assertEqual(quality['planned'],
                         sum(quality[k] for k in ('ok', 'failed', 'unreleased', 'deferred', 'cooldown')))
        return live, quality

    def calls(self, url):
        return sum(call.args[0] == url for call in self.run_data.get.call_args_list)

    def test_zero_byte_retry_is_shared_only_by_the_affected_get(self):
        responses = iter(['', 'recovered'])
        self.run_data.get.side_effect = lambda url, timeout=20: fx.response(
            url, text=next(responses) if url == self.today else 'healthy')
        live, quality = self.collect()
        self.assertEqual(self.calls(self.today), 2)  # Today and day zero share this GET.
        self.assertEqual(self.calls(self.rank['url']), 1)
        self.assertEqual(self.calls(fx.TASKS[0]['url']), 1)
        self.assertEqual(live['people'][0]['today']['open'], '11:00')
        self.assertEqual((quality['state'], quality['ok']), ('complete', 4))

    def test_empty_responses_keep_history_out_of_current_rank_and_shift(self):
        self.collect()
        self.run_data.get.side_effect = lambda url, timeout=20: fx.response(url, text='')
        live, quality = self.collect(5)
        self.assertEqual((quality['state'], quality['failed']), ('failed', 3))
        self.assertGreaterEqual(quality['retained'], 2)
        self.assertIsNone(live['people'][0]['today'])
        self.assertNotIn('official_rank', live['shop_status'].get('a', {}))
        self.assertIn('10:00 확인', live['people'][0]['last_known_note'])
        self.assertIn('순위 1위', live['people'][0]['last_known_note'])
        self.assertIn('현재 미확인', live['people'][0]['last_known_note'])
        self.assertEqual(self.calls(self.today), 2)
        self.assertEqual(self.calls(self.rank['url']), 2)

    def test_valid_empty_schedule_does_not_reinstate_previous_shift(self):
        self.collect()
        self.run_data.schedule.clear()
        self.run_data.get.side_effect = lambda url, timeout=20: fx.response(
            url, text='<p>本日の出勤はありません</p>' if url == self.today else 'healthy')
        live, quality = self.collect(5)
        self.assertIsNone(live['people'][0]['today'])
        self.assertEqual(quality['retained'], 0)
        self.assertEqual(self.calls(self.today), 1)
        self.run_data.get.side_effect = lambda url, timeout=20: fx.response(
            url, status=0 if url == self.today else 200)
        live, quality = self.collect(5)
        self.assertEqual(quality['retained'], 0)
        self.assertNotIn('last_known_note', live['people'][0])

    def test_cached_day_zero_never_overrules_a_live_check(self):
        self.collect()
        self.run_data.get.side_effect = lambda url, timeout=20: fx.response(
            url, status=0 if url == self.today else 200)
        cached = {'a': {'estama': {'SyntheticA': ['09:00~10:00', '10:00~17:00']},
                        'days': {0: {'SyntheticA': '10:00~15:00'}}}}
        with patch.object(fx.fetch, 'plan_week_tasks', return_value=([], cached, {})):
            live, _ = self.collect(5)
        person = live['people'][0]
        self.assertIsNone(person['today'])
        self.assertEqual(person['week'][:2], ['', '10:00~17:00'])
        self.assertIn('11:00~18:00', person['last_known_note'])

    def test_source_exception_is_isolated_and_healthy_get_not_retried(self):
        def transport(url, timeout=20):
            if url == self.today:
                raise TimeoutError('private marker')
            return fx.response(url)
        self.run_data.get.side_effect = transport
        live, quality = self.collect()
        self.assertEqual((quality['state'], quality['failed']), ('partial', 2))
        self.assertEqual((self.calls(self.today), self.calls(self.rank['url'])), (2, 1))
        self.assertNotIn('private marker', json.dumps(live))

    def test_shared_transport_failure_is_counted_but_never_becomes_cooldown(self):
        # 401(리더 IP 거부)·estama WAF 403 은 대상 가게의 결함이 아니다.
        blocked = dict(url=self.today, method=None, status=0, text='', bytes=0, seconds=0.01,
                       error='reader_http_401')
        self.run_data.get.side_effect = lambda url, timeout=20: (
            blocked if url == self.today else fx.response(url))
        for i in range(4):
            live, quality = self.collect(5)
            self.assertEqual((quality['failed'], quality['cooldown'], quality['ok']),
                             (2, 0, 2 if i == 0 else 1))
            self.assertEqual(self.calls(self.today), 1)  # 매번 시도하되 실패 횟수는 쌓지 않는다
        self.assertIsNone(live['people'][0]['today'])
        self.run_data.get.side_effect = lambda url, timeout=20: fx.response(url)
        live, quality = self.collect(1)
        self.assertEqual((quality['state'], quality['failed'], quality['cooldown']), ('complete', 0, 0))

    def test_unpublished_shop_is_external_unreleased_not_a_failure(self):
        self.run_data.schedule.clear()
        notice = '<p>出勤セラピストについては、お電話にてご確認ください。</p>'
        self.run_data.get.side_effect = lambda url, timeout=20: fx.response(url, text=notice)
        live, quality = self.collect()
        self.assertEqual((quality['ok'], quality['failed'], quality['unreleased'], quality['cooldown']),
                         (2, 0, 2, 0))
        self.assertEqual(quality['state'], 'complete')
        outcomes = [row['outcome'] for row in json.loads(
            self.run_data.live.with_name('secret_fetch_report.json').read_text())['sources']]
        self.assertEqual(sorted(outcomes), ['ok', 'ok', 'unreleased', 'unreleased'])
        self.assertIsNone(live['people'][0]['today'])
        for _ in range(4):  # 외부 미공개는 반복돼도 실패 횟수나 쿨다운을 만들지 않는다
            _, quality = self.collect(5)
            self.assertEqual((quality['unreleased'], quality['cooldown']), (2, 0))
            self.assertEqual(self.calls(self.today), 1)

    def test_waiting_for_host_does_not_count_as_an_endpoint_failure(self):
        host = Mock()
        host.acquire.return_value = False
        with patch.dict(fx.fetch._HOST_SEM, {'example.test': host}), \
             patch.object(fx.fetch, 'http_get', self.original_transport):
            result = fx.fetch.http_get(self.today)
        self.assertEqual(result['_skipped'], 'deferred')
        host.release.assert_not_called()

    original_transport = staticmethod(fx.fetch.http_get)

    def test_missing_week_page_cannot_publish_a_truncated_success(self):
        responses = [b'<input name="ctk" value="synthetic">',
                     json.dumps({'html': ('x' * 550) + '{"page":2}'}).encode(), b'']
        with patch.object(fx.fetch.time, 'sleep'), patch.object(
                fx.fetch.subprocess, 'run', side_effect=[
                    SimpleNamespace(stdout=body, stderr=b'WEEK_HTTP=200\n', returncode=0) for body in responses]):
            result = fx.fetch.fetch_estama_week('synthetic')
        self.assertEqual(result['status'], 0)
        self.assertEqual(result['error'], 'incomplete week page')

    def test_cooldown_is_local_and_successful_probe_clears_the_streak(self):
        self.collect()
        failing = {self.rank['url']}
        self.run_data.get.side_effect = lambda url, timeout=20: fx.response(
            url, status=0 if url in failing else 200)
        for _ in range(3):
            _, quality = self.collect(5)
            self.assertEqual((quality['state'], quality['failed']), ('partial', 1))
        for elapsed in (5, 24):
            _, quality = self.collect(elapsed)
            self.assertEqual((quality['state'], quality['cooldown']), ('partial', 1))
            self.assertEqual(self.calls(self.rank['url']), 0)
            self.assertEqual(self.calls(self.today), 1)
        failing.clear()
        live, quality = self.collect(1)
        self.assertEqual(quality['state'], 'complete')
        self.assertTrue(live['shop_status']['a']['official_rank'])
        self.assertNotIn('last_known_note', live['people'][0])
        failing.add(self.rank['url'])
        for _ in range(2):
            _, quality = self.collect(5)
            self.assertEqual(quality['failed'], 1)

    def test_failed_runs_hold_retry_counters_without_advancing_the_good_snapshot(self):
        first, _ = self.collect()
        key = fx.fetch._source_key(self.rank)
        stamp = fx.fetch._jst_stamp(fx.NOW + timedelta(minutes=15))
        checkpoint = dict(collected_at=stamp, entries={key: dict(failures=3, attempted_at=stamp)})
        before_probe = fx.NOW + timedelta(minutes=44)
        history = fx.fetch._source_history(first, before_probe, checkpoint)
        self.assertTrue(fx.fetch._cooling(history[key], before_probe))
        self.assertFalse(fx.fetch._cooling(history[key], before_probe + timedelta(minutes=1)))
        self.assertEqual(history[key]['last_success_at'], fx.fetch._jst_stamp(fx.NOW))
        self.assertEqual(history[key]['snapshot'][0]['rank'], 1)
        cold = fx.fetch._source_history(None, before_probe, checkpoint)
        self.assertTrue(fx.fetch._cooling(cold[key], before_probe))
        self.assertNotIn('snapshot', cold[key])
        first['meta']['last_collected_at'] = fx.fetch._jst_stamp(before_probe)
        self.assertEqual(fx.fetch._source_history(first, before_probe, checkpoint)[key]['failures'], 0)

    def recover(self, now_min, checkpoint_min, last_full_min, cool_rank=False):
        def stamp(minutes):
            return fx.fetch._jst_stamp(fx.NOW + timedelta(minutes=minutes))

        checkpoint = dict(collected_at=stamp(checkpoint_min), entries={},
                          retry_full=True, last_full_at=stamp(last_full_min))
        if cool_rank:
            checkpoint['entries'][fx.fetch._source_key(self.rank)] = dict(
                failures=3, attempted_at=stamp(checkpoint_min))
        self.run_data.now = fx.NOW + timedelta(minutes=now_min)
        self.run_data.get.reset_mock()
        args = ['secret_fetch.py', '--quick', '--no-images', '--max-age', '0',
                '--failure-history', json.dumps(checkpoint)]
        with patch.object(fx.fetch.sys, 'argv', args), patch('builtins.print'):
            fx.fetch.main()
        return json.loads(self.run_data.live.read_text())

    def test_recovery_at_thirty_minutes_refreshes_profiles_but_respects_source_cooldown(self):
        first, _ = self.collect()
        profile = fx.TASKS[0]['url']
        self.run_data.get.side_effect = lambda url, timeout=20: fx.response(
            url, status=0 if url == profile else 200)
        self.run_data.schedule['SyntheticA']['open'] = '13:00'
        live = self.recover(now_min=30, checkpoint_min=25, last_full_min=0, cool_rank=True)
        meta = live['meta']
        self.assertEqual(meta['collection_mode'], 'full')
        self.assertEqual((self.calls(profile), self.calls(self.rank['url'])), (1, 0))
        self.assertEqual(meta['collection_quality']['cooldown'], 1)
        self.assertEqual(meta['last_full_fetch_at'], first['meta']['last_full_fetch_at'])
        self.assertEqual(meta['profile_fallback_people'], 1)
        self.assertEqual([p['name'] for p in live['people']], ['Synthetic A'])
        self.assertEqual(live['people'][0]['today']['open'], '13:00')
        self.assertNotIn('official_rank', live['shop_status'].get('a', {}))

    def test_recent_failed_full_attempt_delays_next_full_recovery(self):
        self.collect()
        live = self.recover(now_min=39, checkpoint_min=35, last_full_min=10)
        self.assertEqual(live['meta']['collection_mode'], 'quick')
        self.assertEqual((self.calls(fx.TASKS[0]['url']), self.calls(self.today)), (0, 1))

    def test_newer_live_snapshot_supersedes_full_retry_and_cooldown(self):
        self.collect()
        self.collect(40)
        live = self.recover(now_min=45, checkpoint_min=39, last_full_min=0, cool_rank=True)
        self.assertEqual(live['meta']['collection_mode'], 'quick')
        self.assertEqual((self.calls(fx.TASKS[0]['url']), self.calls(self.rank['url'])), (0, 1))
        self.assertEqual(live['meta']['collection_quality']['cooldown'], 0)

    def test_midnight_drops_same_day_history_and_cooldown(self):
        self.run_data.now = fx.NOW.replace(hour=23, minute=40)
        self.collect()
        self.run_data.get.side_effect = lambda url, timeout=20: fx.response(
            url, status=0 if url == self.rank['url'] else 200)
        for _ in range(3):
            self.collect(5)
        _, quality = self.collect(5)
        self.assertEqual((quality['cooldown'], quality['retained'], quality['failed']), (0, 0, 1))
        self.assertEqual(self.calls(self.rank['url']), 1)

    def test_run_spanning_jst_midnight_never_overwrites_live_file(self):
        self.collect()
        before = self.run_data.live.read_bytes()
        times = iter([fx.NOW.replace(hour=23, minute=59)])
        with patch.object(fx.fetch, 'jst_now', side_effect=lambda: next(times, fx.NOW + timedelta(days=1))):
            with self.assertRaises(SystemExit):
                self.run_data.collect()
        self.assertEqual(self.run_data.live.read_bytes(), before)

    def test_weekly_age_changes_do_not_bypass_cooldown_or_block_other_dates(self):
        first = dict(self.run_data.week, url='https://example.test/day/1', day=1, ck='d1')
        second = dict(first, url='https://example.test/day/2', day=2, ck='d2')
        self.run_data.get.side_effect = lambda url, timeout=20: fx.response(
            url, status=0 if url == first['url'] else 200)
        with patch.object(fx.fetch, 'plan_week_tasks', return_value=([first, second], {}, {})):
            for i in range(4):
                first['age'] = i * 300
                _, quality = self.collect(5)
        self.assertEqual(quality['cooldown'], 1)
        self.assertEqual(self.calls(first['url']), 0)
        self.assertEqual(self.calls(second['url']), 1)
        self.assertEqual(self.calls(self.today), 1)

    def test_failed_six_hour_refresh_keeps_static_profile_only(self):
        first, _ = self.collect()
        self.run_data.get.side_effect = lambda url, timeout=20: fx.response(url, status=0)
        live, quality = self.collect(360)
        self.assertEqual(quality['state'], 'failed')
        self.assertEqual(live['meta']['last_full_fetch_at'], first['meta']['last_full_fetch_at'])
        self.assertTrue(live['meta']['full_refresh_due'])
        self.assertEqual([p['name'] for p in live['people']], ['Synthetic A'])
        self.assertIsNone(live['people'][0]['today'])
        self.assertNotIn('week', live['people'][0])

    def test_weekly_capacity_limit_is_deferred_not_silent_success(self):
        self.run_data.week = dict(kind='estama_week', shop='a', sid='1',
                                  url='https://example.test/week', age=50, ck='week')
        with patch.dict(os.environ, {'SECRET_ESTAMA_WEEK_CAP': '0'}):
            _, quality = self.collect()
        self.assertEqual((quality['state'], quality['deferred'], quality['failed']), ('partial', 1, 0))
        self.assertEqual(quality['planned'], 4)
