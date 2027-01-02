"""Use a synthetic clock, isolated host and fake transport. Never issue live requests."""
from unittest.mock import patch
from contextlib import ExitStack
import test_secret_fetch_efficiency as fx

f = fx.fetch


class ReaderBudgetTests(fx.NoNetworkTest):
    def setUp(self):
        super().setUp()
        self.clock = 1000.0
        self.url = 'https://schedule.example.test/schedule'
        self.page = 'Markdown Content:\n' + ('page' * 800)
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(f, 'BLOCKED_HOSTS', {'schedule.example.test'}))
        stack.enter_context(patch.object(f, '_JINA_LAST', [0.0]))
        stack.enter_context(patch.object(f, '_READER_PAUSE_UNTIL', [0.0]))
        stack.enter_context(patch.object(f, '_JINA_GAP', 2.2))
        stack.enter_context(patch.object(f.time, 'monotonic', side_effect=lambda: self.clock))
        stack.enter_context(patch.object(f.time, 'sleep', side_effect=self.wait))
        self.curl = stack.enter_context(patch.object(f, '_curl'))

    def wait(self, seconds):
        self.clock += seconds

    def test_server_error_waits_and_uses_only_existing_second_attempt(self):
        self.curl.side_effect = [('', 0, 503), (self.page, 1, 0)]
        result = f.http_get(self.url)
        self.assertEqual((result['status'], result['error']), (200, None))
        self.assertEqual(self.curl.call_count, 2)
        self.assertGreaterEqual(self.clock, 1003)

    def test_limit_defers_unsent_urls_and_does_not_hide_attempted_failure(self):
        self.curl.side_effect = [('', 0, 502), ('', 0, 429), (self.page, 0, 0)]
        first = f.http_get(self.url)
        self.assertNotIn('_skipped', first)
        self.assertEqual(first['error'], 'reader_limited')
        other = f.http_get(self.url + '?day=2')
        self.assertEqual((other['_skipped'], other['error']), ('deferred', 'reader_paused'))
        self.assertEqual(self.curl.call_count, 2)
        self.wait(61)
        self.assertEqual(f.http_get(self.url + '?day=3')['status'], 200)
        self.assertEqual(self.curl.call_count, 3)

    def test_denial_and_missing_routes_stop_without_retry(self):
        for rc, expected in ((403, 'reader_denied'), (404, 'reader_http_404'), (451, 'reader_http_451')):
            self.curl.reset_mock()
            self.curl.return_value = ('private-example', 0, rc)
            result = f.http_get(self.url)
            self.assertEqual(result['error'], expected)
            self.assertEqual(f._transport_cause(result['error']), expected)
            self.curl.assert_called_once()
            self.assertNotIn('private-example', repr(result))

    def test_queue_expiry_is_distinct_from_network_errors(self):
        f._JINA_LAST[0] = self.clock
        self.assertEqual(f._jina_curl(self.url, 1)[2], f._READER_QUEUE)
        self.curl.assert_not_called()
        self.assertEqual(f._transport_cause('reader_http_504 with data'), 'other')
        for rc, cause in ((0, 'reader_invalid_body'), (6, 'reader_dns'), (28, 'reader_timeout'),
                          (35, 'reader_tls'), (503, 'reader_http_503'), (-2, 'reader_queue')):
            self.assertEqual(f._transport_cause(f._reader_error(rc, 'private-example')), cause)

    def test_backoff_cannot_extend_deadline(self):
        self.curl.return_value = ('', 0, 503)
        with patch.object(f, 'GET_BUDGET_SECONDS', 3), patch.object(f, 'JINA_ONLY_BUDGET_SECONDS', 3):
            result = f.http_get(self.url)
        self.assertEqual(result['error'], 'reader_http_503')
        self.curl.assert_called_once()

    def test_api_key_becomes_bearer_header_and_never_appears_in_results(self):
        with patch.object(f, 'JINA_KEY', 'synthetic-secret-key'):
            self.assertEqual(f.jina_auth_headers(), ['Authorization: Bearer synthetic-secret-key'])
            self.curl.return_value = (self.page, 0, 0)
            result = f.http_get(self.url)
            self.assertEqual(result['status'], 200)
            self.assertEqual(self.curl.call_args.kwargs.get('headers'),
                             ['Authorization: Bearer synthetic-secret-key'])
            self.assertNotIn('synthetic-secret-key', repr(result))
        self.assertEqual(f.jina_auth_headers(), [])
        _ = self.page

    def test_reader_auth_rejection_is_shared_transport_and_stops_remaining_calls(self):
        # 401 = 리더가 이 러너의 egress IP 를 거부(AuthenticationRequiredError)한 것이다.
        # 대상 페이지의 결함이 아니므로 소스별 실패 횟수를 올리지 않고, 남은 리더 호출도 보내지 않는다.
        with patch.object(f, '_READER_AUTH_BLOCKED', [0.0]), \
             patch.object(f.time, 'monotonic', side_effect=lambda: self.clock):
            self.curl.return_value = ('', 0, 401)
            first = f.http_get(self.url)
            self.assertEqual(first['error'], 'reader_http_401')
            self.assertTrue(f.shared_transport_failure(dict(status=0, error='reader_http_401')))
            self.assertFalse(f.shared_transport_failure(dict(status=0, error='reader_http_404')))
            self.assertEqual(f._transport_cause(first['error']), 'reader_http_401')
            self.assertEqual(self.curl.call_count, 1)
            second = f.http_get(self.url + '?day=1')
            self.assertEqual(second['error'], 'reader_http_401')
            self.assertEqual(self.curl.call_count, 1)
            self.clock += f.READER_AUTH_WINDOW + 1
            self.curl.return_value = (self.page, 0, 0)
            self.assertEqual(f.http_get(self.url + '?day=2')['status'], 200)
            self.assertEqual(self.curl.call_count, 2)
