"""Token endpoint and keys are synthetic. No live traffic or saved credentials."""
import base64
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
import urllib.error
from urllib.parse import parse_qs
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import office_google_auth as auth
import run_office_sync as office
import sync_board as board
import sync_blog_calendar as calendar
import sync_shop as shop


def response(token="fixture", ttl=3600):
    return io.BytesIO(json.dumps({"access_token": token, "expires_in": ttl}).encode())


def error(status, code, headers=None):
    payload = {"error": code, "error_description": "DO_NOT_LOG_RAW_DATA"}
    return urllib.error.HTTPError("https://example.invalid", status, "NEVER_ECHO", headers or {},
                                  io.BytesIO(json.dumps(payload).encode()))


class AuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.info = {"client_email": "example@example.invalid",
                    "private_key": rsa.generate_private_key(public_exponent=65537, key_size=2048)
                    .private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.NoEncryption()).decode()}

    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(auth._TOKENS, {}, clear=True))
        self.stack.enter_context(patch.dict(auth.METRICS, dict.fromkeys(auth.METRICS, 0)))
        self.net = self.stack.enter_context(patch.object(auth.urllib.request, "urlopen"))
        self.sleep = self.stack.enter_context(patch.object(auth.time, "sleep"))
        self.output = self.stack.enter_context(contextlib.redirect_stdout(io.StringIO()))

    def test_scope_isolation_and_exact_reuse(self):
        self.net.side_effect = [response("read"), response("write"), response("other")]
        self.assertEqual(office.get_google_token(self.info), "read")
        self.assertEqual(board.get_sa_token(dict(self.info)), "read")
        self.assertEqual(shop.get_google_token(self.info), "read")
        self.assertEqual(calendar.get_token(self.info, calendar.SCOPE), "write")
        self.assertEqual(calendar.get_token(self.info, calendar.SCOPE), "write")
        self.assertEqual(office.get_google_token(dict(self.info, client_email="other@example.invalid")), "other")
        self.assertEqual(self.net.call_count, 3)
        self.assertEqual(auth.METRICS["auth_reused"], 3)
        for call, scope in zip(self.net.call_args_list, [auth.READ_SCOPE, calendar.SCOPE, auth.READ_SCOPE]):
            req = call.args[0]
            self.assertEqual(req.full_url, "https://oauth2.googleapis.com/token")
            jwt = parse_qs(req.data.decode())["assertion"][0]
            claim = json.loads(base64.urlsafe_b64decode(jwt.split(".")[1] + "=="))
            self.assertEqual(claim["scope"], scope)
            self.assertEqual(claim["exp"] - claim["iat"], 3600)
            self.assertNotIn(jwt, self.output.getvalue())

    def test_expiry_and_missing_expiry(self):
        self.net.side_effect = [response("one", 61), response("two", None), response("three")]
        with patch.object(auth.time, "monotonic", return_value=1):
            self.assertEqual(office.get_google_token(self.info), "one")
        with patch.object(auth.time, "monotonic", return_value=2):
            self.assertEqual(office.get_google_token(self.info), "two")
            self.assertEqual(office.get_google_token(self.info), "three")

    def test_rotated_key_cannot_use_cached_success(self):
        self.net.side_effect = [response()]
        office.get_google_token(self.info)
        with self.assertRaisesRegex(auth.GoogleAuthError, "signing_failed"):
            office.get_google_token(dict(self.info, private_key="MUST_NOT_LEAK"))
        self.assertNotIn("MUST_NOT_LEAK", self.output.getvalue())

    def test_bad_grant_does_not_retry_or_reveal_data(self):
        for code in ("invalid_grant", "invalid_client", "invalid_scope", "UNTRUSTED_RAW_VALUE", {}):
            self.net.side_effect = [error(400, code)]
            with self.assertRaises(auth.GoogleAuthError) as cm:
                office.get_google_token(self.info)
            self.assertIn("http=400", str(cm.exception))
        self.assertEqual(auth.METRICS["auth_failures"], 5)
        self.assertEqual(auth.METRICS["auth_requests"], 5)
        self.sleep.assert_not_called()
        self.assertIn("reason=invalid_grant", self.output.getvalue())
        for value in ("DO_NOT_LOG_RAW_DATA", "NEVER_ECHO", "UNTRUSTED_RAW_VALUE", "example.invalid"):
            self.assertNotIn(value, self.output.getvalue())

    def test_temporary_error_refreshes_request_just_once(self):
        self.net.side_effect = [error(400, "temporarily_unavailable"), response()]
        self.assertEqual(office.get_google_token(self.info), "fixture")
        self.assertIsNot(self.net.call_args_list[0].args[0], self.net.call_args_list[1].args[0])
        self.assertEqual(auth.METRICS, {"auth_requests": 2, "auth_retries": 1,
                                        "auth_failures": 0, "auth_reused": 0})
        self.sleep.assert_called_once_with(1)

    def test_long_retry_after_or_permanent_error_stops(self):
        for status, code, wait in [(429, "", "60"), (503, "invalid_client", "1"),
                                   (403, "server_error", "1"), (429, "", "not a number")]:
            self.net.side_effect = [error(status, code, {"Retry-After": wait})]
            with self.assertRaises(auth.GoogleAuthError):
                office.get_google_token(self.info)
        self.sleep.assert_not_called()
        self.assertEqual(self.net.call_count, 4)

    def test_exhaustion_no_silent_success_or_failure_cache(self):
        self.net.side_effect = [error(429, "", {"Retry-After": "3"}), error(503, "server_error"), response()]
        with self.assertRaisesRegex(auth.GoogleAuthError, "http=503"):
            office.get_google_token(self.info)
        self.assertEqual(self.net.call_count, 2)
        self.sleep.assert_called_once_with(3)
        self.assertEqual(auth.METRICS["auth_failures"], 1)
        self.assertEqual(office.get_google_token(self.info), "fixture")

    def test_timeout_and_malformed_response(self):
        self.net.side_effect = [urllib.error.URLError(TimeoutError()), io.BytesIO(b"not-json")]
        with self.assertRaisesRegex(auth.GoogleAuthError, "invalid_response"):
            office.get_google_token(self.info)
        self.assertEqual(self.net.call_count, 2)
        self.assertFalse(auth._TOKENS)
        for token in (None, "", "contains whitespace", 1):
            self.net.side_effect = [response(token)]
            with self.assertRaisesRegex(auth.GoogleAuthError, "invalid_response"):
                office.get_google_token(self.info)

    def test_never_read_sheets_or_publish_after_permanent_error(self):
        self.net.side_effect = [error(400, "invalid_grant")]
        with patch.dict(office.os.environ, {"GOOGLE_SA_JSON": json.dumps(self.info), "OFFICE_PIN": "fixture"}), \
                patch.object(office, "read_core_batch") as read, patch.object(office, "check_and_notify") as notify:
            with self.assertRaises(auth.GoogleAuthError):
                office.main()
        read.assert_not_called()
        notify.assert_not_called()
        self.assertEqual(auth.METRICS["auth_failures"], 1)
