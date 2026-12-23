"""Service-account exchange shared only by hooks in this Python process."""
import base64
import hashlib
import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

_ENDPOINT = "https://oauth2.googleapis.com/token"
READ_SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
_AUTH_CODES = frozenset({
    "invalid_grant", "invalid_client", "invalid_request", "invalid_scope",
    "unauthorized_client", "disabled_client", "deleted_client",
    "access_denied", "admin_policy_enforced", "org_internal",
    "server_error", "temporarily_unavailable", "unsupported_grant_type",
})
_TRANSIENT = frozenset({"server_error", "temporarily_unavailable"})
_TOKENS = {}
METRICS = {"auth_requests": 0, "auth_retries": 0, "auth_failures": 0, "auth_reused": 0}


class GoogleAuthError(RuntimeError):
    """Message fields must be fixed identifiers or numeric status codes."""


def _encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _request(info, scope):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    now = int(time.time())
    header = _encode(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claims = _encode(json.dumps({
        "iss": info["client_email"], "scope": scope, "aud": _ENDPOINT,
        "iat": now, "exp": now + 3600,
    }).encode())
    data = f"{header}.{claims}".encode("ascii")
    key = serialization.load_pem_private_key(info["private_key"].encode(), password=None)
    signature = key.sign(data, padding.PKCS1v15(), hashes.SHA256())
    body = urllib.parse.urlencode({
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": f"{header}.{claims}.{_encode(signature)}",
    }).encode()
    return urllib.request.Request(_ENDPOINT, data=body, method="POST",
                                  headers={"Content-Type": "application/x-www-form-urlencoded"})


def _error_code(exc):
    # Never forward the body, description, headers or exception string.
    try:
        with exc:
            body = json.loads(exc.read(4096))
        code = body.get("error") if isinstance(body, dict) else None
        if isinstance(code, str) and code in _AUTH_CODES:
            return code
    except Exception:
        pass
    return "http_error"


def _http_delay(exc, code):
    if code not in _TRANSIENT and code != "http_error":
        return None
    if exc.code not in (429, 500, 502, 503, 504) and not (
            exc.code == 400 and code in _TRANSIENT):
        return None
    value = (exc.headers or {}).get("Retry-After")
    if value is None:
        return 1
    value = value.strip()
    if value in ("0", "1", "2", "3", "4", "5"):
        return int(value)
    return None


def _fail(reason, status=0):
    METRICS["auth_failures"] += 1
    message = f"OFFICE_AUTH failed http={status} reason={reason}"
    print(message)
    raise GoogleAuthError(message) from None


def service_token(info, scope, timeout=20):
    """No persistence, no reuse across scopes/accounts/rotated credentials."""
    try:
        identity = (info["client_email"], hashlib.sha256(info["private_key"].encode()).digest(), scope)
        cached = _TOKENS.get(identity)
    except (KeyError, TypeError, AttributeError, UnicodeError):
        _fail("invalid_configuration")
    if cached and time.monotonic() < cached[0]:
        METRICS["auth_reused"] += 1
        return cached[1]
    _TOKENS.pop(identity, None)
    for attempt in range(2):
        try:
            req = _request(info, scope)
        except Exception:
            _fail("signing_failed")
        status, delay = 0, None
        started = time.monotonic()
        METRICS["auth_requests"] += 1
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                result = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            status, reason = exc.code, _error_code(exc)
            delay = _http_delay(exc, reason)
        except (OSError, urllib.error.URLError) as exc:
            cause = exc.reason if isinstance(exc, urllib.error.URLError) else exc
            reason = "transport_error"
            if isinstance(cause, (TimeoutError, ConnectionError)) and not isinstance(cause, ssl.SSLError):
                delay = 1
        except Exception:
            _fail("invalid_response")
        else:
            token = result.get("access_token") if isinstance(result, dict) else None
            if not isinstance(token, str) or not token.strip() or any(c.isspace() for c in token):
                _fail("invalid_response")
            ttl = result.get("expires_in")
            if type(ttl) is int and ttl > 60:
                _TOKENS[identity] = (started + min(600, ttl - 60), token)
            return token
        if attempt or delay is None:
            _fail(reason, status)
        METRICS["auth_retries"] += 1
        print(f"OFFICE_AUTH retry http={status} reason={reason} delay={delay}")
        time.sleep(delay)
