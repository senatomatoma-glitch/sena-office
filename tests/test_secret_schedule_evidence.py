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

    def test_all_dated_cells_must_be_blank_for_every_member(self):
        grid = ('<div class="cast-schedule-row"><span class="cast-name">Example</span>' +
                ''.join(f'<div class="daily-row"><span class="label-pc">{n}日</span>-</div>'
                        for n in range(13,20)) + '</div>')
        task = dict(kind='estama_week')
        self.assertEqual(fetch._check_empty_schedule(grid*2, task, fx.NOW), 'confirmed_empty')
        for text in [grid.replace('19日','18日'), grid.replace('19日','20日'), grid+'13:00',
                     grid.replace('>-<', '>未定<'), grid.replace('>-<','>Unknown<'),
                     grid.replace('label-pc', 'old-format'), '<p>出勤表</p>']:
            self.assertFalse(fetch._blank_week_grid(text, fx.NOW))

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
