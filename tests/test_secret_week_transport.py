"""Offline weekly transport checks. All token, body and status data are synthetic."""
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

import test_secret_fetch_efficiency as fx

fetch = fx.fetch
TOKEN = '<input value="synthetic-token" name="ctk">'
ROW = '<div class="cast-schedule-row"><span class="cast-name">Example(30)</span>'
CELL = '<div class="daily-row"><b class="label-pc">{}日</b>{}</div>'
SHIFT = ROW + CELL.format(13, '11:00～19:00') + '</div>'
GRID = ROW + ''.join(CELL.format(n, '-') for n in range(13, 20)) + '</div>'


def reply(body, code=200, rc=0):
    return SimpleNamespace(stdout=body.encode(), returncode=rc,
                           stderr=f'synthetic-token\nWEEK_HTTP={code}\n'.encode())


def page(markup, **kwargs):
    return reply(json.dumps({'html': markup}), **kwargs)


class WeeklyTransportTests(fx.NoNetworkTest):
    def collect(self, *responses):
        with patch.object(fetch.subprocess, 'run', side_effect=responses) as run, \
             patch.object(fetch.time, 'sleep'), patch.object(fetch, 'jst_now', return_value=fx.NOW), \
             patch.dict(fetch._ESTAMA_BLOCK, fails=0):
            result = fetch.fetch_estama_week('123')
        self.assertEqual(run.call_count, len(responses))
        self.assertNotIn('synthetic-token', repr(result))
        commands = [call.args[0] for call in run.call_args_list]
        for cmd in commands:
            self.assertIn('--fail', cmd)
            self.assertIn('--write-out', cmd)
            self.assertNotIn('-L', cmd)
            self.assertNotIn('--location', cmd)
        self.assertFalse(Path(commands[0][commands[0].index('-c') + 1]).exists())
        return result

    def assert_failure(self, cause, *responses):
        result = self.collect(*responses)
        self.assertEqual((result['status'], result['text'], result['bytes']), (0, '', 0))
        self.assertEqual(fetch._transport_cause(result['error']), cause)

    def test_short_html_requires_a_dated_shift_full_blank_week_or_explicit_closure(self):
        for markup in (SHIFT, GRID, '<p>今週の出勤予定はありません</p>'):
            with self.subTest(markup=markup):
                self.assertLessEqual(len(markup), 500)
                result = self.collect(reply(TOKEN), page(markup))
                self.assertEqual((result['status'], result['text']), (200, markup))
        for markup in ('本日の出勤はありません', 'loading', SHIFT[:-6], SHIFT.replace('13日', '22日'),
                       GRID.replace(CELL.format(16, '-'), ''), SHIFT + '準備中', 'Access denied' + SHIFT):
            with self.subTest(markup=markup):
                self.assert_failure('week_unverified_short', reply(TOKEN), page(markup))

    def test_redirect_error_and_missing_status_never_publish_a_valid_looking_body(self):
        self.assert_failure('week_get_http_302', reply(TOKEN, 302))
        self.assert_failure('week_get_http_429', reply(TOKEN, 429, 22))
        self.assert_failure('week_post_http_307', reply(TOKEN), page(SHIFT, code=307))
        self.assert_failure('week_post_http_502', reply(TOKEN), page(SHIFT, code=502, rc=22))
        unknown = page(SHIFT)
        unknown.stderr = b''
        self.assert_failure('week_post_http_unknown', reply(TOKEN), unknown)

    def test_transport_and_payload_errors_report_only_safe_causes(self):
        self.assert_failure('week_get_empty_body', reply(''))
        self.assert_failure('week_no_token', reply('<form>synthetic-token</form>'))
        self.assert_failure('week_get_timeout', reply('', 0, 28))
        self.assert_failure('week_get_curl', reply('', 0, 6))
        for cause, response in [('timeout', subprocess.TimeoutExpired(['curl', 'synthetic-token'], 1)),
                                ('curl', OSError('synthetic-token')), ('empty_body', reply('  ')),
                                ('invalid_json', reply('synthetic-token')), ('missing_html', reply('[]')),
                                ('missing_html', page(None)), ('missing_html', page(' '))]:
            with self.subTest(cause=cause):
                self.assert_failure('week_post_' + cause, reply(TOKEN), response)
        self.assertEqual(fetch._transport_cause('jina rc=28 synthetic-token'), 'jina_rc=28')
        self.assertEqual(fetch._transport_cause('week_post_http_500 synthetic-token'), 'other')

    def test_pagination_is_deduplicated_and_all_or_nothing(self):
        first = page(SHIFT + '{"page":2}{"page":2}')
        last = page(SHIFT.replace('Example', 'Second') + '{"page":1}')
        result = self.collect(reply(TOKEN), first, last)
        self.assertEqual(set(fetch.parse_estama_week(result['text'], fx.NOW)), {'Example', 'Second'})
        self.assert_failure('week_page_http_503', reply(TOKEN), first, page(SHIFT, code=503, rc=22))
        for bad_page in ('loading', SHIFT[:-6], SHIFT.replace('cast-name', 'unknown')):
            self.assert_failure('week_page_incomplete', reply(TOKEN), first, page(bad_page))
        pages = [page(SHIFT + json.dumps({'page': n})) for n in range(2, 12)]
        self.assert_failure('week_page_limit', reply(TOKEN), *pages)
