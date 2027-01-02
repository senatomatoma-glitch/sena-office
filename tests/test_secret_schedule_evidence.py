"""Date and source evidence required before confirming zero posted shifts."""
import unittest
import test_secret_fetch_efficiency as fx

fetch = fx.fetch


class ScheduleEvidenceTests(unittest.TestCase):
    def check(self, body, offset=0, adapter='sazae', kind='week_day'):
        task = dict(kind=kind, day=offset, adapter=adapter)
        return fetch._check_empty_schedule(body, task, fx.NOW)

    def test_published_empty_is_distinct_from_phone_only(self):
        self.assertEqual(self.check('<p>指定した日付にはセラピストが出勤していません。</p>', 4),
                         'confirmed_empty')
        self.assertEqual(self.check('<p>出勤情報がありません。</p>', 3, 'brand'),
                         'confirmed_empty')
        self.assertEqual(self.check('出勤セラピストについては、お電話にてご確認ください。'),
                         'unpublished')
        self.assertEqual(self.check('出勤情報は準備中です。'), 'unpublished')

    def test_hidden_nav_or_unrelated_day_is_not_evidence(self):
        for snippet in ['<nav>出勤なし</nav>', '<div hidden>出勤なし</div>',
                        '<div style="display:none">出勤なし</div>', '<template>出勤なし</template>',
                        '<!-- 出勤情報はありません -->', '<footer>出勤なし</footer>',
                        '<p>本日の出勤はありません</p>', '<p>出勤なし 12:00〜19:00</p>']:
            with self.subTest(snippet=snippet):
                self.assertEqual(self.check(snippet, 2), 'unconfirmed_empty')

    def test_home_hours_are_not_shifts_and_wrong_dates_are_unknown(self):
        self.assertEqual(self.check('営業時間 12:00～28:00 本日の出勤はありません'),
                         'confirmed_empty')
        invalid = '<a href="/schedule/d3/">1/01</a>指定した日付にはセラピストが出勤していません。'
        self.assertEqual(self.check(invalid, 2, 'brand'), 'date_mismatch')
        self.assertEqual(self.check(invalid, 3, 'brand', 'brand_schedule_day'), 'date_mismatch')
        self.assertEqual(self.check('本日の出勤はありません', kind='estama_week'), 'unconfirmed_empty')

    def test_diagnostic_labels_never_contain_original_content(self):
        label = fetch._source_shape({'text': '<h3>synthetic-private-name(29)</h3>12:30～15:20'})
        self.assertIn('times:1', label)
        self.assertNotIn('synthetic-private-name', label)
        self.assertNotIn('12:30', label)


class CalendarRowTests(unittest.TestCase):
    def test_split_inline_and_out_of_range_hours(self):
        rows = ('<li>Alpha(20)<span>17:00</span>～<i>29:00</i></li>'
                '<li>Beta<span>（30）</span><span>13:15〜翌1:30</span></li>'
                '<li>Gamma(25)</li><li>Delta(25) 12:00-18:00</li>'
                '<li>Bad(25) 19:77-20:00</li>')
        shifts = fetch.parse_estama_schedule_today(rows)
        self.assertEqual(set(shifts), {'Alpha', 'Beta', 'Delta'})
        self.assertEqual(shifts['Beta'], {'open': '13:15', 'close': '1:30'})

    def test_full_date_never_uses_month_as_day_and_safely_crosses_year(self):
        now = fx.NOW.replace(day=30)
        text = ('<div data-id="1" class="card cast-schedule-row">'
                '<span class="cast-name">Example(30)</span>'
                '<div class="daily-row active"><span class="label-pc">12/30</span>'
                '<b>9:15</b>～<b>18:00</b></div>'
                '<div class="daily-row"><span class="label-pc">01/01</span>10:00～23:00</div>'
                '<div class="daily-row"><span class="label-pc">02/01</span>11:00～23:00</div>'
                '<div class="daily-row"><span class="label-pc">2日</span><i>10:15</i><i>15:00</i></div></div>')
        week = fetch.parse_estama_week(text, now)
        self.assertEqual(week['Example'], ['09:15~18:00', '', '10:00~23:00', '10:15~15:00', '', '', ''])

    def test_short_schedule_needs_same_source_and_relevant_content(self):
        url = 'https://example.test/schedule?day=4'
        page = 'URL Source: ' + url + '\nMarkdown Content:\n出勤情報がありません。'
        self.assertTrue(fetch._verified_short_schedule(page, url))
        self.assertFalse(fetch._verified_short_schedule(page, url+'5'))
        self.assertFalse(fetch._verified_short_schedule(page+' メンテナンス中', url))
        self.assertFalse(fetch._verified_short_schedule(page.replace('がありません', ''), url))


class StructuredEvidenceTests(unittest.TestCase):
    week = ' '.join('12/'+str(n) for n in range(13,20))
    links = ''.join(f'<a href="?p={n}">day</a>' for n in range(1,7))
    schedule = '<ul class="schedule__list">{}</ul>'
    populated = '<li class="list__item"><h3>Example(31)</h3><div class="timedata"><p class="time">12:00-18:00</p></div></li>'
    host = 'https://example.test/schedule/'

    def check_list(self, target, sibling='a', reason='unconfirmed_empty'):
        rows = [dict(shop=sibling, url=self.host, adapter='sazae', kind='official_schedule',
                     text=self.schedule.format(self.populated)),
                dict(shop='a', url=self.host+'?p=1', day=1, adapter='sazae', kind='week_day', text=target)]
        reps = [dict(status=200, parsed=1), dict(status=200, parsed=0, reason=reason)]
        fetch._confirm_sazae_lists(rows, reps, fx.NOW)
        return reps[1].get('confirmed_empty', False)

    def test_empty_sibling_list_requires_intact_dated_template(self):
        blank = self.week + self.links + self.schedule.format(' ')
        self.assertTrue(self.check_list(blank))
        for text in (blank.replace('12/13', '12/06'), blank.replace('p=1', 'p=3'),
                     blank.replace('schedule__list', 'nav__list'), blank+'準備中',
                     blank.replace(' </ul>', '<li>Unknown</li></ul>'), self.week+self.links):
            with self.subTest(body=text):
                self.assertFalse(self.check_list(text))
        self.assertFalse(self.check_list(blank, sibling='b'))
        self.assertFalse(self.check_list(blank, reason='unpublished'))

    def test_nested_card_and_commented_markup_only_count_with_verified_sibling(self):
        blank = self.week + self.links + self.schedule.format(' ') + '<!-- <li class="list__item"> -->'
        self.populated = self.populated.replace('<h3>', '<ul class="tags"><li>tag</li></ul><h3>')
        self.assertTrue(self.check_list(blank))
        for bad in [
                blank + '<li class="list__item">Real</li>', blank + '13:00～19:30',
                blank + self.schedule.format(' '), blank + '<ul class="schedule__list">',
                blank + '出勤情報についてはお電話にてご確認ください。',
                blank.replace('href="?p=3', 'href="https://different.test/?p=3'),
                blank.replace(' </ul>', '<div hidden>Real</div></ul>'),
                blank.replace(' </ul>', '<li class="list__item">Real</li></ul>')]:
            self.assertFalse(self.check_list(bad))
        self.populated = self.populated.replace('12:00-18:00', 'unknown')
        self.assertFalse(self.check_list(blank))

    def test_only_unchanged_time_ranges_outside_same_batch_roster_are_allowed(self):
        hours = '<p>10:00～29:00</p>'
        self.schedule = hours + self.schedule + hours
        blank = self.week + self.links + self.schedule.format(' ')
        self.assertTrue(self.check_list(blank))
        self.assertFalse(self.check_list(blank.replace('10:00', '11:00')))
        self.assertFalse(self.check_list(blank+hours))
        self.assertFalse(self.check_list(blank.replace('10:00～29:00', '12:00-18:00')))
        self.assertFalse(self.check_list(blank.replace(' </ul>', hours+'</ul>')))

    def test_all_dated_cells_must_be_blank_for_every_member(self):
        grid = ('<div class="cast-schedule-row"><span class="cast-name">Example</span>' +
                ''.join(f'<div class="daily-row"><span class="label-pc">{n}日</span>-</div>'
                        for n in range(13,20)) + '</div>')
        task = dict(kind='estama_week')
        self.assertEqual(fetch._check_empty_schedule(grid*2, task, fx.NOW), 'confirmed_empty')
        for text in [grid.replace('19日','18日'), grid.replace('19日','20日'), grid+'13:00',
                     grid.replace('>-<', '>未定<'), grid.replace('>-<','>Unknown<'),
                     grid.replace('Example', ''), grid.replace('>-<','>123456<'),
                     grid.replace('19日', '19日調整中'), grid.replace('label-pc', 'old-format'), '<p>出勤表</p>']:
            self.assertFalse(fetch._blank_week_grid(text, fx.NOW))
        # 주말 표는 요일을 중첩 span(<span class="jp-day">)으로 감싸고, 값은 다음 div(sce-status)에 둔다.
        nested = ('<div class="cast-schedule-row"><span class="cast-name">\n\tExample\t(22)\t</span>'
                  + ''.join('<div class="daily-row is-not-work"><div class="day-label">'
                            f'<span class="label-pc">{n}<span class="jp-day">(土)</span></span></div>'
                            '<div class="sce-status"><span class="work-date">'
                            '<span class="color-white">─</span></span></div></div>' for n in range(13,20))
                  + '</div>')
        self.assertEqual(fetch._check_empty_schedule(nested, task, fx.NOW), 'confirmed_empty')
        for bad in (nested.replace('>─<', '>未定<', 1), nested.replace('(土)', '(10)', 1),
                    nested.replace('</span></div></div>', '</span>', 1)):
            self.assertFalse(fetch._blank_week_grid(bad, fx.NOW))

    def test_shared_branch_never_takes_another_branches_shift(self):
        source = 'https://mikado-spa.com/schedule?day=5'
        body = self.week + ' [皇SPA Example(29) 身長160cm (D) 12:00 - 18:00](https://sumeragi-spa.com/profile?lid=1)'
        task = dict(kind='week_day', adapter='spa2', url=source, day=5)
        self.assertTrue(fetch._other_branch_only(body, task, fx.NOW))
        for bad in [body+' Unparsed(25)', body.replace('皇SPA', '帝SPA'),
                    body.replace('12:00', '12:77'), body.replace('12/19','12/24')]:
            self.assertFalse(fetch._other_branch_only(bad, task, fx.NOW))

    def test_no_rounding_before_target_check(self):
        self.assertEqual(fetch.coverage_target(99,100), 'met')
        self.assertEqual(fetch.coverage_target(98,99), 'below')
        self.assertEqual(fetch.coverage_target(0,0), 'below')
        self.assertEqual(fetch.coverage_target(318,322), 'below')
        self.assertEqual(fetch.coverage_target(319,322), 'met')


class SazaeEmptyContainerTests(unittest.TestCase):
    week = ' '.join('12/' + str(n) for n in range(13, 20))
    links = ('<a href="/schedule">day</a>' +
             ''.join(f'<a href="/schedule?p={n}">day</a>' for n in range(1, 7)))
    host = 'https://example.test/schedule'

    def page(self, body=' ', extra='', links=None, week=None):
        return (f'<p>OPEN.20:00-翌4:00</p><div>{(week or self.week)}{(links or self.links)}</div>'
                f'<ul id="list" class="listswich gallist">{body}</ul>{extra}')

    def test_only_intact_week_empty_list_container_counts_as_unreleased_evidence(self):
        self.assertTrue(fetch._sazae_empty_container(self.page(), self.host + '?p=0', fx.NOW))
        self.assertTrue(fetch._sazae_empty_container(self.page(), self.host + '/', fx.NOW))
        for bad in (self.page('<li class="list__item">Example</li>'),
                    self.page(' ', '<p>12:00～18:00</p>'),
                    self.page(' ', week='12/06 12/07 12/08 12/09 12/10 12/11 12/12'),
                    self.page(' ', '<p>出勤情報は準備中です</p>'),
                    self.page(' ', '<p>出勤セラピストについてはお電話にてご確認ください</p>'),
                    self.page(' ', links='<a href="/schedule?p=1">day</a>'),
                    self.page(' ', '<!-- <li class="list__item">x</li> -->')):
            self.assertFalse(fetch._sazae_empty_container(bad, self.host + '?p=0', fx.NOW), bad)
        self.assertFalse(fetch._sazae_empty_container(self.page(), self.host + '?p=9', fx.NOW))
        self.assertFalse(fetch._sazae_empty_container(self.page(), 'https://example.test/cast/?p=0', fx.NOW))


class FutureSupplementTests(unittest.TestCase):
    def setUp(self):
        self.shops = {'a': dict(adapter='gcms', estama='123', schedule_url='https://example.test/s')}
        self.rows = [dict(kind='week_day', adapter='gcms', shop='a', day=n,
                          url=f'https://example.test/s?day={n}', text=StructuredEvidenceTests.week)
                     for n in [5,6]]
        self.reports = [dict(status=200, parsed=0, reason='unpublished') for _ in self.rows]
        self.wc = {'items': {}}

    def plan(self):
        return fetch._future_checks(self.rows, self.reports, self.shops, self.wc, fx.NOW)

    def test_one_secondary_request_for_two_days_and_no_other_shop_or_day(self):
        wanted, cache, requests = self.plan()
        self.assertEqual(wanted, {'a': {5,6}})
        self.assertEqual(len(requests), 1)
        slots = ['12:00~16:00'] * 7
        supplemental = dict(requests[0], _snapshot={'Test': slots, 'Unknown': slots})
        valid = dict(status=200, parsed=2)
        out = {'a': {5: {'Test': '09:00~14:00'}}}
        counts = fetch._apply_future_checks(wanted, cache, self.rows+[supplemental],
                                             self.reports+[valid], {'a|Test': {}}, out)
        self.assertEqual(counts, {'fresh': 1, 'cached': 0})
        self.assertEqual(out, {'a': {5: {'Test': '09:00~14:00'}, 6: {'Test': '12:00~16:00'}}})
        self.assertEqual([rep['reason'] for rep in self.reports], ['unpublished']*2)
        self.assertEqual(fetch._apply_future_checks(wanted, {}, [supplemental], [valid],
                                                     {'b|Test': {}}, {}), {'fresh': 0, 'cached': 0})

    def test_never_request_for_explicit_closure_wrong_dates_or_undeclared_source(self):
        import copy
        for change in (dict(complete=False), dict(day=0), dict(text='12/20'), dict(url='https://wrong.test')):
            old = copy.deepcopy(self.rows)
            for r in self.rows:
                r.update(change)
            self.assertEqual(self.plan(), ({}, {}, []))
            self.rows = old
        self.shops['a']['fetch_estama'] = False
        self.assertEqual(self.plan(), ({}, {}, []))
        self.shops['a'].pop('fetch_estama')
        self.reports = [dict(status=200, parsed=0, confirmed_empty=True) for _ in self.rows]
        self.assertEqual(self.plan(), ({}, {}, []))

    def test_cached_matches_are_never_called_fresh(self):
        import time
        _, _, requests = self.plan()
        self.wc['items'][requests[0]['ck']] = dict(ts=time.time(), w={'Test': ['']*6 + ['10:00~15:00']})
        wanted, cached, requests = self.plan()
        self.assertFalse(requests)
        matches = fetch._apply_future_checks(wanted, cached, [], [], {'a|Test': {}}, {})
        self.assertEqual(matches, dict(fresh=0, cached=1))
