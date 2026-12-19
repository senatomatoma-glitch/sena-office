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
