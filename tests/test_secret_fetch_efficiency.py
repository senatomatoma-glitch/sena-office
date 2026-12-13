"""Synthetic-only coverage: no real sites, private caches, or credentials."""
import contextlib
import copy
import datetime
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'work'))
import secret_fetch as fetch


NOW = datetime.datetime(2026, 12, 13, 10, 0)
TASKS = [
    dict(kind='estama_shop', shop='a', sid='1', url='https://example.test/a/cast'),
    dict(kind='official', shop='a', adapter='gal', url='https://example.test/a/official'),
    dict(kind='estama_shop', shop='b', sid='2', url='https://example.test/b/cast'),
    dict(kind='official_schedule', shop='a', adapter='gal', url='https://example.test/a/today'),
    dict(kind='official_rank', shop='b', rank_kind='test', url='https://example.test/b/rank'),
]
SEED = dict(shops=[dict(key='a', active=True), dict(key='b', active=True)], people=[])


def response(url, status=200, text='synthetic body'):
    return dict(url=url, method='mock', status=status, text=text, bytes=len(text), seconds=0.01,
                error=None if status == 200 else 'synthetic failure')


def previous(now=NOW, tasks=TASKS):
    stamp = fetch._jst_stamp(now)
    return dict(
        meta=dict(cache_schema=fetch.LIVE_CACHE_SCHEMA,
                  source_fingerprint=fetch.live_source_fingerprint(SEED),
                  date_jst=now.date().isoformat(), last_collected_at=stamp,
                  last_full_attempt_at=stamp, last_full_fetch_at=stamp,
                  profile_sources={fetch.profile_task_key(t): dict(last_success_at=stamp,
                      last_attempt_at=stamp, last_attempt_ok=True) for t in tasks if fetch._profile_task(t)}),
        shops={'a': {}, 'b': {}}, shop_status={},
        people=[dict(shop='a', name='Synthetic A', sources=['seed'])],
    )


def outcome(task, ok=True, complete=True):
    result = dict(task, complete=complete)
    if fetch._profile_task(task):
        result['_profile_key'] = fetch.profile_task_key(task)
    return result, dict(status=200 if ok else 0, parsed=5 if ok else 0)


class NoNetworkTest(unittest.TestCase):
    def setUp(self):
        self.network = patch.object(fetch.urllib.request, 'urlopen', side_effect=AssertionError('network forbidden'))
        self.shell = patch.object(fetch.subprocess, 'run', side_effect=AssertionError('external process forbidden'))
        self.network.start()
        self.shell.start()
        self.addCleanup(self.network.stop)
        self.addCleanup(self.shell.stop)


class ResponseReuseTests(NoNetworkTest):
    def test_concurrent_same_request_runs_once_and_parser_results_are_independent(self):
        entered, release = threading.Event(), threading.Event()
        barrier = threading.Barrier(8)
        def transport(url, timeout):
            entered.set()
            self.assertTrue(release.wait(2))
            return response(url)
        transport = Mock(side_effect=transport)
        get = fetch.RunResponseCache(transport)
        def consumer(index):
            barrier.wait(timeout=2)
            result = get('https://example.test/today')
            result['kind'] = 'parser-' + str(index)
            return result
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(consumer, i) for i in range(8)]
            self.assertTrue(entered.wait(2))
            release.set()
            results = [f.result(timeout=2) for f in futures]
        self.assertEqual(transport.call_count, 1)
        self.assertEqual(len({r['kind'] for r in results}), 8)
        self.assertNotIn('kind', get('https://example.test/today'))
        self.assertEqual(get.reused, 8)

    def test_exact_url_timeout_headers_and_run_boundary_are_distinct(self):
        transport = Mock(side_effect=lambda url, timeout: response(url))
        get = fetch.RunResponseCache(transport)
        get('https://example.test/page?a=1')
        get('https://example.test/page?a=1', timeout=30)
        get('https://example.test/page?a=2')
        with patch.object(fetch, 'UA', 'different-user-agent'):
            get('https://example.test/page?a=1')
        fetch.RunResponseCache(transport)('https://example.test/page?a=1')
        self.assertEqual(transport.call_count, 5)

    def test_retry_fallback_sequence_is_preserved_and_failures_retry_next_run(self):
        with patch.object(fetch.urllib.request, 'urlopen', side_effect=OSError('offline')) as direct, \
             patch.object(fetch, '_curl', return_value=('', 0, 1)) as curl, \
             patch.object(fetch, '_jina_curl', return_value=('', 0, 1)) as jina:
            get = fetch.RunResponseCache()
            self.assertEqual(get('https://example.test/page')['status'], 0)
            self.assertEqual(get('https://example.test/page')['status'], 0)
            self.assertEqual((direct.call_count, curl.call_count, jina.call_count), (2, 2, 2))
            fetch.RunResponseCache()('https://example.test/page')
            self.assertEqual((direct.call_count, curl.call_count, jina.call_count), (4, 4, 4))

    def test_pagination_uses_same_get_cache_and_partial_page_failure_stays_incomplete(self):
        task = dict(url='https://example.test/list/{page}', pages_max=3)
        def transport(url, timeout):
            return response(url, text=json.dumps({'list': ['<p>synthetic</p>'], 'is_last': 0})) \
                if url.endswith('/1') else response(url, status=0)
        transport = Mock(side_effect=transport)
        get = fetch.RunResponseCache(transport)
        result = fetch.fetch_brand_list_json(task, get=get)
        self.assertEqual(result['status'], 200)  # Preserve partial pages for the existing parser.
        self.assertFalse(result['complete'])
        get('https://example.test/list/1')
        self.assertEqual(transport.call_count, 2)


class PublicationCoverageTests(NoNetworkTest):
    def test_every_roster_kind_including_always_live_and_alias_marks_failed_shop(self):
        for kind in ('official', 'official_brand', 'brand_list_json', 'estama_shop', 'ms_cast', 'estama_alias'):
            with self.subTest(kind=kind):
                result = dict(kind=kind, shop='a', adapter='femmefatale')
                self.assertEqual(fetch.incomplete_profile_shops([result], [dict(status=0)]), ['a'])
                self.assertEqual(fetch.incomplete_profile_shops([result], [dict(status=200, parsed=5)]), [])
                if kind in ('official', 'ms_cast'):
                    self.assertTrue(fetch._quick_task(result))
                    self.assertFalse(fetch._profile_task(result))

    def test_short_or_partial_roster_is_marked_with_sorted_unique_shop_keys(self):
        results = [dict(kind='official', shop='z'),
                   dict(kind='brand_list_json', shop='a', complete=False),
                   dict(kind='estama_alias', shop='z'), dict(kind='estama_shop', shop='good')]
        report = [dict(status=200, parsed=2), dict(status=200, parsed=20),
                  dict(status=200, parsed=0), dict(status=200, parsed=1)]
        self.assertEqual(fetch.incomplete_profile_shops(results, report), ['a', 'z'])

    def test_rank_and_schedule_failures_do_not_mark_profile_coverage(self):
        kinds = ('ms_rank', 'official_rank', 'brand_rank', 'official_schedule',
                 'estama_schedule', 'brand_schedule', 'official_week', 'week_day', 'estama_week')
        results = [dict(kind=kind, shop='a') for kind in kinds]
        self.assertEqual(fetch.incomplete_profile_shops(results, [dict(status=0) for _ in kinds]), [])


class FreshnessTests(NoNetworkTest):
    def test_discovery_aliases_normalized_names_and_placeholders_do_not_trigger(self):
        people = {'a|KnownName': dict(shop='a', name='Known Name')}
        unknown = fetch.unmatched_live_names(
            people, {'a': {'Catch phrase': {}, 'Known Name (25)': {}, '未定': {}}}, {}, {},
            {'a': {'official_rank': [dict(name='Known\u3000Name', rank=1)]}},
            {'a': {'Catchphrase': 'Known Name'}})
        self.assertEqual(unknown, {})

    def test_discovery_is_bounded_and_rejects_future_or_invalid_acknowledgment(self):
        unknown = {'a': {'NewName'}}
        old = previous()
        signature = fetch._discovery_signature(unknown['a'])
        for stamp in ('invalid', fetch._jst_stamp(NOW + datetime.timedelta(minutes=1))):
            old['meta']['profile_discovery'] = {'a': dict(signature=signature, checked_at=stamp)}
            self.assertEqual(fetch.discovery_targets(unknown, TASKS, set(), old, NOW), {'a'})
        self.assertEqual(fetch.discovery_targets(unknown, TASKS, {'a'}, old, NOW), set())

    def test_valid_current_cache_and_invalid_empty_wrong_source_date_or_time(self):
        fingerprint = fetch.live_source_fingerprint(SEED)
        good = previous()
        self.assertTrue(fetch.valid_live_cache(good, fingerprint, NOW))
        variants = [None, {}, dict(good, people=[]), dict(good, shops={})]
        for field, value in [('cache_schema', 999), ('source_fingerprint', 'different'),
                             ('date_jst', '2026-12-12'), ('last_collected_at', 'invalid'),
                             ('last_collected_at', '2026-12-13T10:01:00+09:00'),
                             ('last_collected_at', '2026-12-13T10:00:00'),
                             ('last_full_attempt_at', 'invalid'), ('profile_sources', {'bad': []})]:
            bad = copy.deepcopy(good)
            bad['meta'][field] = value
            variants.append(bad)
        for bad in variants:
            with self.subTest(value=bad):
                self.assertFalse(fetch.valid_live_cache(bad, fingerprint, NOW))
        self.assertFalse(fetch.valid_live_cache(good, fingerprint, NOW + datetime.timedelta(days=1)))

    def test_quick_keeps_live_tasks_and_six_hour_boundary_forces_full(self):
        old = previous()
        tasks, shops, full = fetch.plan_collection(TASKS, old, NOW + datetime.timedelta(minutes=5), True)
        self.assertEqual(tasks, TASKS[3:])
        self.assertEqual(shops, set())
        self.assertFalse(full)
        tasks, shops, full = fetch.plan_collection(TASKS, old, NOW + datetime.timedelta(hours=6), True)
        self.assertEqual(tasks, TASKS)
        self.assertTrue(full)
        self.assertEqual(shops, {'a', 'b'})

    def test_sources_with_embedded_today_status_still_run_every_time(self):
        dynamic = [dict(kind='ms_cast', shop='a', url='https://example.test/live')]
        dynamic += [dict(kind='official', shop='a', adapter=adapter, url='https://example.test/' + adapter)
                    for adapter in ('femmefatale', 'zenith', 'kimiiro', 'sumeragi', 'aromadoll')]
        tasks, shops, full = fetch.plan_collection(dynamic, previous(), NOW, True)
        self.assertEqual(tasks, dynamic)
        self.assertEqual(shops, set())
        self.assertFalse(full)

    def test_failed_profile_retries_its_shop_without_recrawling_healthy_shops(self):
        old = previous()
        old['meta']['profile_sources'][fetch.profile_task_key(TASKS[1])]['last_attempt_ok'] = False
        tasks, shops, full = fetch.plan_collection(TASKS, old, NOW + datetime.timedelta(minutes=5), True)
        self.assertEqual(tasks, [TASKS[0], TASKS[1], TASKS[3], TASKS[4]])
        self.assertEqual(shops, {'a'})
        self.assertFalse(full)

    def test_future_or_invalid_profile_success_never_looks_fresh(self):
        for stamp in ['bad', '2026-12-13T11:00:00+09:00']:
            old = previous()
            old['meta']['profile_sources'][fetch.profile_task_key(TASKS[0])]['last_success_at'] = stamp
            tasks, shops, full = fetch.plan_collection(TASKS, old, NOW, True)
            self.assertIn(TASKS[0], tasks)
            self.assertEqual(shops, {'a'})
            self.assertFalse(full)

    def test_live_schedule_failures_do_not_invalidate_successful_profile_cycle(self):
        pairs = [outcome(t, ok=fetch._profile_task(t)) for t in TASKS]
        results, report = map(list, zip(*pairs))
        meta = fetch.profile_collection_meta(TASKS, results, report, None, NOW, NOW, True)
        self.assertFalse(meta['full_refresh_due'])
        self.assertEqual(meta['full_failed_sources'], 0)
        self.assertEqual(meta['last_full_fetch_at'], fetch._jst_stamp(NOW))

    def test_failed_full_cycle_retains_debt_then_retry_completes_it(self):
        old = previous(NOW - datetime.timedelta(hours=6))
        pairs = [outcome(t, ok=(t != TASKS[2])) for t in TASKS]
        results, report = map(list, zip(*pairs))
        meta = fetch.profile_collection_meta(TASKS, results, report, old, NOW, NOW, True)
        self.assertTrue(meta['full_refresh_due'])
        self.assertEqual(meta['last_full_fetch_at'], old['meta']['last_full_fetch_at'])
        self.assertEqual(meta['full_failed_sources'], 1)
        old['meta'].update(meta)
        retry_time = NOW + datetime.timedelta(minutes=5)
        planned, shops, full = fetch.plan_collection(TASKS, old, retry_time, True)
        self.assertEqual(shops, {'b'})
        self.assertNotIn(TASKS[0], planned)
        pairs = [outcome(t) for t in planned]
        results, report = map(list, zip(*pairs))
        repaired = fetch.profile_collection_meta(TASKS, results, report, old, retry_time, retry_time, full)
        self.assertFalse(repaired['full_refresh_due'])
        self.assertEqual(repaired['last_full_fetch_at'], fetch._jst_stamp(retry_time))
        self.assertEqual(repaired['last_full_attempt_at'], fetch._jst_stamp(NOW))

    def test_plain_quick_pass_does_not_reset_full_timestamps(self):
        old = previous()
        pairs = [outcome(t) for t in TASKS[3:]]
        results, report = map(list, zip(*pairs))
        now = NOW + datetime.timedelta(minutes=5)
        meta = fetch.profile_collection_meta(TASKS, results, report, old, now, now, False)
        self.assertEqual(meta['last_full_fetch_at'], old['meta']['last_full_fetch_at'])
        self.assertEqual(meta['last_full_attempt_at'], old['meta']['last_full_attempt_at'])

    def test_proactive_profile_refresh_does_not_claim_a_new_full_cycle(self):
        old = previous()
        pairs = [outcome(t) for t in TASKS if t['shop'] == 'a']
        results, report = map(list, zip(*pairs))
        now = NOW + datetime.timedelta(minutes=5)
        meta = fetch.profile_collection_meta(TASKS, results, report, old, now, now, False)
        self.assertEqual(meta['last_full_fetch_at'], old['meta']['last_full_fetch_at'])
        self.assertEqual(meta['last_full_attempt_at'], old['meta']['last_full_attempt_at'])

    def test_incomplete_pagination_and_too_short_roster_remain_due(self):
        tasks = [dict(kind='brand_list_json', shop='a', url='https://example.test/pages/{page}')]
        result, rep = outcome(tasks[0], complete=False)
        meta = fetch.profile_collection_meta(tasks, [result], [rep], None, NOW, NOW, True)
        self.assertTrue(meta['full_refresh_due'])
        result, rep = outcome(TASKS[1])
        rep['parsed'] = 2
        meta = fetch.profile_collection_meta([TASKS[1]], [result], [rep], None, NOW, NOW, True)
        self.assertTrue(meta['full_refresh_due'])


class MainCollectionTests(NoNetworkTest):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'work').mkdir()
        self.live = self.root / 'work/secret_live.json'
        self.seed = dict(shops=[dict(key='a', active=True)], people=[])
        self.tasks = [TASKS[0], TASKS[3]]
        self.week = dict(kind='week_day', shop='a', adapter='gal', day=0,
                         url=TASKS[3]['url'], ck='synthetic-week')
        self.now = NOW
        self.get = Mock(side_effect=lambda url, timeout=20: response(url))
        self.schedule = {'SyntheticA': dict(open='11:00', close='18:00')}
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        for name, value in {
            'BASE': str(self.root),
            'load_cache': lambda: copy.deepcopy(self.seed),
            'load_monthly_state': lambda: None,
            'load_week_cache': lambda: {'v': 2, 'items': {}},
            'save_week_cache': lambda value: None,
            'build_tasks': lambda cache: copy.deepcopy(self.tasks),
            'plan_week_tasks': lambda cache, wc, now: ([copy.deepcopy(self.week)], {}, {}),
            'jst_now': lambda: self.now,
            'http_get': self.get,
            'parse_estama_cast': lambda text, shop, sid: {'1': dict(name='Synthetic A', age=30, cup='C', height=160)},
            'parse_gal_schedule': lambda text: copy.deepcopy(self.schedule),
            '_parse_week_day': lambda text, task: copy.deepcopy(self.schedule),
        }.items():
            self.stack.enter_context(patch.object(fetch, name, value))

    def collect(self, max_age=0):
        args = ['secret_fetch.py', '--quick', '--no-images', '--max-age', str(max_age), '--out', str(self.live)]
        with patch.object(sys, 'argv', args), contextlib.redirect_stdout(io.StringIO()):
            fetch.main()
        return json.loads(self.live.read_text())

    def test_default_and_week_parsers_share_get_and_next_run_fetches_live_data_again(self):
        first = self.collect()
        self.assertEqual(self.get.call_count, 2)  # Three parser tasks, two identical-request groups.
        self.assertEqual(first['meta']['get_reused'], 1)
        self.assertEqual(first['people'][0]['week'][0], '11:00~18:00')
        self.now += datetime.timedelta(minutes=4)
        self.schedule['SyntheticA']['open'] = '12:00'
        second = self.collect()
        self.assertEqual(self.get.call_count, 3)  # Fresh live GET; no repeated roster request.
        self.assertEqual(second['meta']['collection_mode'], 'quick')
        self.assertEqual(second['people'][0]['today']['open'], '12:00')
        self.assertEqual(second['meta']['last_full_fetch_at'], first['meta']['last_full_fetch_at'])

    def test_restored_file_mtime_does_not_reset_persisted_age_or_skip_due_full(self):
        self.collect()
        os.utime(self.live, None)
        self.now += datetime.timedelta(minutes=10)
        result = self.collect(max_age=5)
        self.assertEqual(self.get.call_count, 3)
        self.assertEqual(result['meta']['last_collected_at'], fetch._jst_stamp(self.now))
        self.now = NOW + datetime.timedelta(hours=6)
        result = self.collect(max_age=10000)
        self.assertEqual(result['meta']['collection_mode'], 'full')
        self.assertEqual(self.get.call_count, 5)

    def test_day_change_and_empty_restored_cache_force_cold_full_collection(self):
        self.collect()
        self.now += datetime.timedelta(days=1)
        result = self.collect(max_age=10000)
        self.assertEqual(result['meta']['collection_mode'], 'full')
        self.assertEqual(self.get.call_count, 4)
        self.live.write_text('{}')
        self.assertEqual(self.collect()['meta']['collection_mode'], 'full')
        self.assertEqual(self.get.call_count, 6)

    def test_quick_does_not_replay_cached_today_or_week_when_live_sources_are_empty(self):
        self.collect()
        self.now += datetime.timedelta(minutes=5)
        self.schedule.clear()
        second = self.collect()
        self.assertIsNone(second['people'][0]['today'])
        self.assertNotIn('week', second['people'][0])

    def test_alias_names_survive_full_to_quick_for_today_and_cached_week(self):
        alias = dict(kind='estama_alias', shop='a', sid='1', url='https://example.test/aliases')
        self.tasks.append(alias)
        self.schedule = {'Catchphrase': dict(open='11:00', close='18:00')}
        with patch.object(fetch, 'parse_estama_cast_alias', return_value={'Catchphrase': 'SyntheticA'}):
            first = self.collect()
            self.assertEqual(first['people'][0]['today']['open'], '11:00')
            self.assertEqual(self.get.call_count, 3)
            self.now += datetime.timedelta(minutes=5)
            with patch.object(fetch, 'plan_week_tasks', return_value=([],
                    {'a': {'estama': {'Catchphrase': ['11:00~18:00', '12:00~19:00']}}}, {})):
                second = self.collect()
        self.assertEqual(self.get.call_count, 4)  # Alias/profile remain reused; today's GET stays live.
        self.assertEqual(second['alias_map'], first['alias_map'])
        self.assertEqual(second['people'][0]['today']['open'], '11:00')
        self.assertEqual(second['people'][0]['week'][1], '12:00~19:00')

    def test_failed_live_rank_does_not_replay_previous_ranking(self):
        rank = dict(TASKS[4], shop='a')
        self.tasks.append(rank)
        with patch.object(fetch, 'parse_rank_page', return_value=[dict(name='Synthetic A', rank=1)]):
            first = self.collect()
            self.assertTrue(first['shop_status']['a']['official_rank'])
            self.now += datetime.timedelta(minutes=5)
            self.get.side_effect = lambda url, timeout=20: response(url, status=0 if url == rank['url'] else 200)
            second = self.collect()
        self.assertNotIn('official_rank', second['shop_status']['a'])
        self.assertFalse(second['meta']['full_refresh_due'])
        self.assertEqual(second['meta']['incomplete_profile_shops'], [])

    def test_source_merge_is_stable_when_network_completion_order_reverses(self):
        self.tasks.insert(1, dict(TASKS[0], sid='2', url='https://example.test/other-profile'))
        def parse(text, shop, sid):
            return {'1': dict(name='Synthetic A', age=20 if sid == '1' else 30, cup='C', height=160)}
        with patch.object(fetch, 'parse_estama_cast', side_effect=parse):
            first = self.collect()
            self.live.unlink()
            with patch.object(fetch, 'as_completed', side_effect=lambda fs: reversed(list(fs))):
                second = self.collect()
        self.assertEqual(first['people'], second['people'])
        self.assertEqual(second['people'][0]['age'], 30)

    def test_partial_profile_retry_rebuilds_membership_instead_of_accumulating_departed_names(self):
        first = self.collect()
        key = fetch.profile_task_key(TASKS[0])
        first['meta']['profile_sources'][key]['last_attempt_ok'] = False
        self.live.write_text(json.dumps(first))
        self.now += datetime.timedelta(minutes=5)
        with patch.object(fetch, 'parse_estama_cast', return_value={
                '2': dict(name='New synthetic member', age=30, cup='C', height=160)}):
            second = self.collect()
        self.assertEqual(second['meta']['collection_mode'], 'partial')
        self.assertEqual([p['name'] for p in second['people']], ['New synthetic member'])

    def test_equal_profile_sort_keys_use_stable_names(self):
        rows = [dict(shop='a', cup='C', age=30, name=name) for name in ('Zed', 'Amy')]
        self.assertEqual(sorted(rows, key=fetch.people_order_key),
                         sorted(reversed(rows), key=fetch.people_order_key))

    def test_new_schedule_names_refresh_only_their_shop_once_and_receive_today(self):
        self.seed['shops'].append(dict(key='b', active=True))
        self.tasks.append(TASKS[2])
        first = self.collect()
        self.now += datetime.timedelta(minutes=5)
        self.schedule.update({'NovaMember': dict(open='12:00', close='19:00'),
                              'SecondMember': dict(open='13:00', close='20:00')})
        def roster(text, shop, sid):
            names = ['Synthetic A', 'Nova Member', 'Second Member'] if shop == 'a' else ['Synthetic A']
            return {str(i): dict(name=name, age=25, cup='C', height=160,
                                 today=dict(open='09:00', close='10:00')) for i, name in enumerate(names)}
        with patch.object(fetch, 'parse_estama_cast', side_effect=roster):
            second = self.collect()
        by_name = {p['name']: p for p in second['people'] if p['shop'] == 'a'}
        self.assertEqual(by_name['Nova Member']['today']['open'], '12:00')
        self.assertEqual(by_name['Second Member']['today']['open'], '13:00')
        self.assertEqual(second['meta']['discovery_refreshed_shops'], 1)
        self.assertEqual(second['meta']['collection_mode'], 'partial')
        self.assertEqual(second['meta']['last_full_fetch_at'], first['meta']['last_full_fetch_at'])
        urls = [c.args[0] for c in self.get.call_args_list]
        self.assertEqual(urls.count(TASKS[0]['url']), 2)  # Initial full + one adaptive pass.
        self.assertEqual(urls.count(TASKS[2]['url']), 1)  # Unaffected shop stays cached.
        self.assertEqual(urls.count(TASKS[3]['url']), 2)  # Live schedule is not fetched again for replay.

    def test_new_rank_name_refreshes_profile_without_inventing_a_today_shift(self):
        rank = dict(TASKS[4], shop='a')
        self.tasks.append(rank)
        with patch.object(fetch, 'parse_rank_page', return_value=[dict(name='Synthetic A', rank=1)]):
            self.collect()
        self.now += datetime.timedelta(minutes=5)
        with patch.object(fetch, 'parse_rank_page', return_value=[dict(name='Nova Member', rank=1)]), \
             patch.object(fetch, 'parse_estama_cast', return_value={
                 '1': dict(name='Synthetic A', age=30, cup='C', height=160),
                 '2': dict(name='Nova Member', age=25, cup='C', height=160)}):
            second = self.collect()
        member = next(p for p in second['people'] if p['name'] == 'Nova Member')
        self.assertIsNone(member['today'])
        self.assertEqual(second['shop_status']['a']['official_rank'][0]['name'], 'Nova Member')
        self.assertEqual(second['meta']['discovery_refreshed_shops'], 1)

    def test_failed_discovery_keeps_debt_and_retries_next_run_without_other_shops(self):
        self.seed['shops'].append(dict(key='b', active=True))
        self.tasks.append(TASKS[2])
        self.collect()
        self.now += datetime.timedelta(minutes=5)
        self.schedule['NovaMember'] = dict(open='12:00', close='19:00')
        self.get.side_effect = lambda url, timeout=20: response(url, status=0 if url == TASKS[0]['url'] else 200)
        failed = self.collect()
        key = fetch.profile_task_key(TASKS[0])
        self.assertFalse(failed['meta']['profile_sources'][key]['last_attempt_ok'])
        self.assertTrue(failed['meta']['full_refresh_due'])
        self.assertNotIn('a', failed['meta']['profile_discovery'])
        self.now += datetime.timedelta(minutes=5)
        self.get.side_effect = lambda url, timeout=20: response(url)
        with patch.object(fetch, 'parse_estama_cast', return_value={
                '2': dict(name='Nova Member', age=25, cup='C', height=160)}):
            repaired = self.collect()
        self.assertFalse(repaired['meta']['full_refresh_due'])
        self.assertEqual(repaired['meta']['discovery_refreshed_shops'], 0)  # Already retried via debt.
        self.assertEqual(next(p for p in repaired['people'] if p['shop'] == 'a')['today']['open'], '12:00')
        self.assertEqual([p['name'] for p in repaired['people'] if p['shop'] == 'a'], ['Nova Member'])
        self.assertEqual(repaired['meta']['profile_fallback_people'], 0)
        urls = [c.args[0] for c in self.get.call_args_list]
        self.assertEqual(urls.count(TASKS[0]['url']), 3)
        self.assertEqual(urls.count(TASKS[2]['url']), 1)

    def test_failed_discovery_preserves_known_profile_with_only_current_live_state(self):
        first = self.collect()
        old = first['people'][0]
        old.update(today=dict(open='09:00', close='10:00', soldout=True),
                   week=['09:00~10:00', '08:00~09:00'], next_shift='old shift',
                   rank_no=1, rank_src='old ranking', status='old status')
        old['official'] = dict(name=old['name'], today=dict(open='09:00', close='10:00', soldout=True))
        first['shop_status']['a']['official_rank'] = [dict(name=old['name'], rank=1)]
        self.live.write_text(json.dumps(first))
        self.now += datetime.timedelta(minutes=5)
        self.schedule = {'SyntheticA': dict(open='12:00', close='19:00'),
                         'NovaMember': dict(open='13:00', close='20:00')}
        self.get.side_effect = lambda url, timeout=20: response(url, status=0 if url == TASKS[0]['url'] else 200)
        second = self.collect()
        self.assertEqual([p['name'] for p in second['people']], ['Synthetic A'])
        kept = second['people'][0]
        self.assertEqual(kept['today']['open'], '12:00')
        self.assertFalse(kept['today']['soldout'])
        self.assertEqual(kept['week'][0], '12:00~19:00')
        self.assertEqual(kept['week'][1], '')
        for field in ('rank_no', 'rank_src', 'next_shift'):
            self.assertNotIn(field, kept)
        self.assertNotIn('today', kept['official'])
        self.assertNotIn('official_rank', second['shop_status'].get('a', {}))
        self.assertEqual(second['meta']['profile_fallback_people'], 1)
        self.assertEqual(second['meta']['incomplete_profile_shops'], ['a'])
        self.assertTrue(second['meta']['full_refresh_due'])
        self.assertEqual(second['meta']['last_full_fetch_at'], first['meta']['last_full_fetch_at'])
        self.assertNotIn('a', second['meta']['profile_discovery'])
        self.now += datetime.timedelta(minutes=5)
        self.schedule['SyntheticA']['open'] = '14:00'
        still_failed = self.collect()
        self.assertEqual(still_failed['meta']['discovery_refreshed_shops'], 0)
        self.assertEqual(still_failed['meta']['profile_fallback_people'], 1)
        self.assertTrue(still_failed['meta']['full_refresh_due'])
        self.assertEqual([p['name'] for p in still_failed['people']], ['Synthetic A'])
        self.assertEqual(still_failed['people'][0]['today']['open'], '14:00')
        self.assertFalse(still_failed['people'][0]['today']['soldout'])

    def test_incomplete_profile_parse_preserves_known_members_without_fabricating_new_ones(self):
        self.collect()
        self.now += datetime.timedelta(minutes=5)
        self.schedule['NovaMember'] = dict(open='12:00', close='19:00')
        with patch.object(fetch, 'parse_estama_cast', return_value={}):
            second = self.collect()
        self.assertEqual([p['name'] for p in second['people']], ['Synthetic A'])
        self.assertEqual(second['people'][0]['today']['open'], '11:00')
        self.assertEqual(second['meta']['profile_fallback_people'], 1)
        self.assertTrue(second['meta']['full_refresh_due'])

    def test_later_successful_full_refresh_removes_departed_fallback_member(self):
        self.collect()
        self.now += datetime.timedelta(minutes=5)
        self.schedule['NovaMember'] = dict(open='12:00', close='19:00')
        self.get.side_effect = lambda url, timeout=20: response(url, status=0 if url == TASKS[0]['url'] else 200)
        failed = self.collect()
        self.assertEqual(failed['meta']['profile_fallback_people'], 1)
        self.now = NOW + datetime.timedelta(hours=6)
        self.get.side_effect = lambda url, timeout=20: response(url)
        with patch.object(fetch, 'parse_estama_cast', return_value={
                '2': dict(name='Nova Member', age=25, cup='C', height=160)}):
            repaired = self.collect()
        self.assertEqual(repaired['meta']['collection_mode'], 'full')
        self.assertEqual([p['name'] for p in repaired['people']], ['Nova Member'])
        self.assertEqual(repaired['people'][0]['today']['open'], '12:00')
        self.assertEqual(repaired['meta']['profile_fallback_people'], 0)
        self.assertFalse(repaired['meta']['full_refresh_due'])
        self.assertEqual(repaired['meta']['incomplete_profile_shops'], [])

    def test_incomplete_refresh_retains_same_day_alias_for_fresh_schedules_until_success(self):
        alias = dict(kind='estama_alias', shop='a', sid='1', url='https://example.test/aliases')
        self.tasks.append(alias)
        old_aliases = {'Catchphrase': 'SyntheticA', 'OldOnly': 'SyntheticA'}
        with patch.object(fetch, 'parse_estama_cast_alias', return_value=old_aliases):
            self.collect()
        self.now += datetime.timedelta(minutes=5)
        self.schedule = {'Catchphrase': dict(open='12:00', close='19:00'),
                         'NovaMember': dict(open='13:00', close='20:00')}
        self.get.side_effect = lambda url, timeout=20: response(url, status=0 if url == alias['url'] else 200)
        failed = self.collect()
        self.assertEqual(failed['meta']['discovery_refreshed_shops'], 1)
        self.assertEqual(failed['alias_map']['a'], old_aliases)
        self.assertEqual(failed['people'][0]['today']['open'], '12:00')
        self.assertTrue(failed['meta']['full_refresh_due'])
        self.assertFalse(failed['meta']['profile_sources'][fetch.profile_task_key(alias)]['last_attempt_ok'])
        self.now += datetime.timedelta(minutes=5)
        self.schedule['Catchphrase']['open'] = '14:00'
        retried = self.collect()
        self.assertEqual(retried['meta']['discovery_refreshed_shops'], 0)
        self.assertEqual(retried['people'][0]['today']['open'], '14:00')
        self.assertTrue(retried['meta']['full_refresh_due'])
        self.now += datetime.timedelta(minutes=5)
        self.get.side_effect = lambda url, timeout=20: response(url)
        with patch.object(fetch, 'parse_estama_cast_alias', return_value={'Catchphrase': 'Renamed'}), \
             patch.object(fetch, 'parse_estama_cast', return_value={
                 '1': dict(name='Synthetic A', age=30, cup='C', height=160),
                 '2': dict(name='Renamed', age=25, cup='C', height=160)}):
            repaired = self.collect()
        self.assertEqual(repaired['alias_map']['a'], {'Catchphrase': 'Renamed'})
        self.assertFalse(repaired['meta']['full_refresh_due'])
        renamed = next(p for p in repaired['people'] if p['name'] == 'Renamed')
        self.assertEqual(renamed['today']['open'], '14:00')

    def test_successful_but_unmatched_signal_is_suppressed_only_for_fifteen_minutes(self):
        self.collect()
        self.now += datetime.timedelta(minutes=5)
        self.schedule['NotYetPublished'] = dict(open='12:00', close='19:00')
        checked = self.collect()  # Profile still returns only the known member.
        self.assertEqual(checked['meta']['discovery_refreshed_shops'], 1)
        self.assertIn('a', checked['meta']['profile_discovery'])
        self.now += datetime.timedelta(minutes=5)
        unchanged = self.collect()
        self.assertEqual(unchanged['meta']['discovery_refreshed_shops'], 0)
        self.now += datetime.timedelta(minutes=10)
        rechecked = self.collect()
        self.assertEqual(rechecked['meta']['discovery_refreshed_shops'], 1)
        self.assertNotIn('NotYetPublished', [p['name'] for p in rechecked['people']])
        self.assertEqual([c.args[0] for c in self.get.call_args_list].count(TASKS[0]['url']), 3)

    def test_new_signal_bypasses_same_shop_suppression_and_full_never_gets_second_pass(self):
        self.schedule['FirstNewName'] = dict(open='12:00', close='19:00')
        full = self.collect()
        self.assertEqual(full['meta']['discovery_refreshed_shops'], 0)
        self.assertIn('a', full['meta']['profile_discovery'])
        self.now += datetime.timedelta(minutes=5)
        self.schedule['DifferentNewName'] = dict(open='13:00', close='20:00')
        second = self.collect()
        self.assertEqual(second['meta']['discovery_refreshed_shops'], 1)
        self.assertEqual([c.args[0] for c in self.get.call_args_list].count(TASKS[0]['url']), 2)

    def test_cached_week_fallback_names_do_not_trigger_fresh_profile_discovery(self):
        self.collect()
        self.now += datetime.timedelta(minutes=5)
        with patch.object(fetch, 'plan_week_tasks', return_value=([],
                {'a': {'estama': {'OldUnknown': ['11:00~18:00']}}}, {})):
            second = self.collect()
        self.assertEqual(second['meta']['discovery_refreshed_shops'], 0)
        self.assertEqual([c.args[0] for c in self.get.call_args_list].count(TASKS[0]['url']), 1)


if __name__ == '__main__':
    unittest.main()
