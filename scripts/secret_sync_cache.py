"""Protected runner cache and content-aware output for Secret Sync.

Only encrypted cache files are eligible for Actions cache storage. Restored
plaintext belongs to ignored runner-local files; it is never a published output.
"""
from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC


CACHE_SCHEMA = 2
CACHE_PATH = "work/secret_sync_cache.enc.json"
CACHE_AAD = b"mint-office-secret-runner-cache-v2"
FAILURE_CACHE_PATH = "work/secret_sync_failures.enc.json"
FAILURE_CACHE_AAD = b"mint-office-secret-source-failures-v1"
JST = timezone(timedelta(hours=9))
CACHE_MAX_AGE = timedelta(days=7)
CLOCK_SKEW = timedelta(minutes=5)
SOURCE_FILES = (
    "scripts/run_secret_sync.py",
    "scripts/secret_sync_cache.py",
    "work/secret_fetch.py",
    "work/secret_build_cards.py",
    "work/secret_cache.json",
)


def source_fingerprint(root):
    """Invalidate raw live data when its code or static seed changes."""
    digest = hashlib.sha256()
    for relative in SOURCE_FILES:
        value = (Path(root) / relative).read_bytes()
        digest.update(relative.encode("utf-8") + b"\0")
        digest.update(len(value).to_bytes(8, "big"))
        digest.update(value)
    return digest.hexdigest()


def _now(value=None):
    value = value or datetime.now(timezone.utc)
    if value.tzinfo is None:
        raise ValueError("Cache validation requires an aware current time")
    return value.astimezone(timezone.utc)


def _stamp(value):
    if not isinstance(value, str):
        raise ValueError("Missing cache timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Cache timestamp requires a timezone")
    return parsed.astimezone(timezone.utc)


def _key(pin, salt):
    return PBKDF2HMAC(
        algorithm=hashes.SHA256(), length=32, salt=salt, iterations=100000,
    ).derive(pin.encode("utf-8"))


def encrypt_document(document, pin, aad=None):
    """Use independent random salt and IV for every newly encrypted document."""
    salt, iv = os.urandom(16), os.urandom(12)
    raw = json.dumps(document, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    encrypted = AESGCM(_key(pin, salt)).encrypt(iv, raw, aad)
    return {
        "s": base64.b64encode(salt).decode("ascii"),
        "i": base64.b64encode(iv).decode("ascii"),
        "c": base64.b64encode(encrypted).decode("ascii"),
    }


def decrypt_document(envelope, pin, aad=None):
    salt = base64.b64decode(envelope["s"], validate=True)
    iv = base64.b64decode(envelope["i"], validate=True)
    encrypted = base64.b64decode(envelope["c"], validate=True)
    if len(salt) != 16 or len(iv) != 12:
        raise ValueError("Invalid encrypted document parameters")
    raw = AESGCM(_key(pin, salt)).decrypt(iv, encrypted, aad)
    return json.loads(raw.decode("utf-8"))


def validated_cache_key(value):
    """Accept only a separately provisioned 32-byte key encoded as 64 hex chars.

    Callers may check for None but must never print the returned bytes. The UI
    PIN is deliberately not a fallback for this cross-run raw-data cache.
    """
    if (not isinstance(value, str) or len(value) != 64
            or any(character not in "0123456789abcdefABCDEF" for character in value)):
        return None
    return bytes.fromhex(value)


def _disabled_key_status(value):
    return "disabled_missing_key" if value in (None, "") else "disabled_invalid_key"


def encrypt_cache_document(document, cache_key, *, aad=CACHE_AAD):
    key = validated_cache_key(cache_key)
    if key is None:
        raise ValueError("Invalid dedicated cache key")
    iv = os.urandom(12)
    raw = json.dumps(document, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    encrypted = AESGCM(key).encrypt(iv, raw, aad)
    return {"v": CACHE_SCHEMA, "i": base64.b64encode(iv).decode("ascii"),
            "c": base64.b64encode(encrypted).decode("ascii")}


def decrypt_cache_document(envelope, cache_key, *, aad=CACHE_AAD):
    key = validated_cache_key(cache_key)
    if key is None or not isinstance(envelope, dict) or envelope.get("v") != CACHE_SCHEMA:
        raise ValueError("Invalid dedicated cache document")
    iv = base64.b64decode(envelope["i"], validate=True)
    encrypted = base64.b64decode(envelope["c"], validate=True)
    if len(iv) != 12:
        raise ValueError("Invalid cache IV")
    return json.loads(AESGCM(key).decrypt(iv, encrypted, aad).decode("utf-8"))


def _write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with open(temporary, "w", encoding="utf-8") as handle:
        os.chmod(temporary, 0o600)
        json.dump(value, handle, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        handle.write("\n")
    os.replace(temporary, path)


def _failure_state(collected_at, history, now, *, retry_full=False, last_full_at=None):
    """Project only same-day retry state, never responses or snapshots."""
    today = now.astimezone(JST).date()
    collected = _stamp(collected_at)
    if collected > now or collected.astimezone(JST).date() != today:
        raise ValueError("Stale failure history")
    entries = {}
    for key, row in history.items():
        failures = row["failures"]
        if (not isinstance(key, str) or len(key) != 64
                or any(c not in "0123456789abcdef" for c in key)
                or type(failures) is not int or not 0 <= failures <= 3):
            raise ValueError("Invalid source counter")
        if not failures:
            continue
        attempted = _stamp(row["attempted_at"])
        if attempted > collected or attempted.astimezone(JST).date() != today:
            raise ValueError("Invalid source attempt time")
        entries[key] = {"failures": failures, "attempted_at": attempted.astimezone(JST).isoformat()}
    # Bound the optional argument passed to the fetch subprocess.
    if len(entries) > 768:
        raise ValueError("Oversized failure history")
    state = {"collected_at": collected.astimezone(JST).isoformat(), "entries": entries}
    if last_full_at is not None:
        full = _stamp(last_full_at)
        if full > collected or full.astimezone(JST).date() != today:
            raise ValueError("Invalid full refresh time")
        state["last_full_at"] = full.astimezone(JST).isoformat()
        if retry_full is True:
            state["retry_full"] = True
    return state


def restore_failure_cache(root, cache_key, fingerprint, now=None):
    """None means unavailable. An empty entries mapping means recovery."""
    if not fingerprint or validated_cache_key(cache_key) is None:
        return None
    try:
        path = Path(root) / FAILURE_CACHE_PATH
        envelope = json.loads(path.read_text(encoding="utf-8"))
        document = decrypt_cache_document(envelope, cache_key, aad=FAILURE_CACHE_AAD)
        if document["source_fingerprint"] != fingerprint:
            return None
        return _failure_state(document["collected_at"], document["entries"], _now(now),
                              retry_full=document.get("retry_full"), last_full_at=document.get("last_full_at"))
    except Exception:
        return None


def save_failure_cache(root, cache_key, fingerprint, live, now=None, *, previous=None, blocked=False):
    """Record attempts even when publication is blocked. Keep good raw data intact."""
    if validated_cache_key(cache_key) is None:
        return _disabled_key_status(cache_key)
    if not fingerprint:
        return "unavailable"
    try:
        meta = live["meta"]
        mode = meta.get("collection_mode")
        # An unsuccessful full refresh cannot update the good raw cache. Carry
        # its finish time forward separately so the next quick pass respects it.
        last_full = (previous or {}).get("last_full_at")
        if mode == "full":
            last_full = meta["last_collected_at"]
        elif mode in ("quick", "partial") and meta.get("last_full_attempt_at"):
            attempt = _stamp(meta["last_full_attempt_at"])
            if attempt.astimezone(JST).date().isoformat() == meta["date_jst"]:
                if not last_full or attempt > _stamp(last_full):
                    last_full = attempt.isoformat()
        document = _failure_state(meta["last_collected_at"], meta["source_history"], _now(now),
                                  retry_full=blocked and mode in ("quick", "partial"),
                                  last_full_at=last_full)
        if document["collected_at"][:10] != meta["date_jst"]:
            return "expired"
        # Always write a fresh document after recovery to retire older failures.
        document["source_fingerprint"] = fingerprint
        envelope = encrypt_cache_document(document, cache_key, aad=FAILURE_CACHE_AAD)
        _write_json(Path(root) / FAILURE_CACHE_PATH, envelope)
        output = os.environ.get("GITHUB_OUTPUT")
        if output:
            with open(output, "a", encoding="utf-8") as handle:
                handle.write("failure_cache_saved=true\n")
    except Exception:
        return "save_failed"
    return "saved"


def _validate_live(live, now, saved_at):
    if not isinstance(live, dict) or not isinstance(live.get("meta"), dict):
        raise ValueError("Invalid raw live cache")
    if not isinstance(live.get("shops"), dict) or not isinstance(live.get("people"), list):
        raise ValueError("Invalid live cache collections")
    collected = _stamp(live["meta"].get("last_collected_at"))
    if collected > now + CLOCK_SKEW or collected > saved_at + CLOCK_SKEW:
        raise ValueError("Future live collection timestamp")
    if now - collected > CACHE_MAX_AGE:
        raise ValueError("Expired live cache")
    return collected


def _validate_week(week, now):
    if not isinstance(week, dict) or week.get("v") != 2 or not isinstance(week.get("items"), dict):
        raise ValueError("Invalid weekly cache")
    for entry in week["items"].values():
        if not isinstance(entry, dict):
            raise ValueError("Invalid weekly cache entry")
        stamp = entry.get("ts")
        if (isinstance(stamp, bool) or not isinstance(stamp, (int, float))
                or not math.isfinite(stamp) or stamp < 0
                or stamp > (now + CLOCK_SKEW).timestamp()):
            raise ValueError("Invalid weekly collection timestamp")
        for key in ("d", "w"):
            if key in entry and not isinstance(entry[key], dict):
                raise ValueError("Invalid weekly collection data")


def _validate_monthly(monthly):
    if monthly is None:
        return
    if (not isinstance(monthly, dict) or not isinstance(monthly.get("shops"), list)
            or not all(isinstance(shop, dict) for shop in monthly["shops"])):
        raise ValueError("Invalid monthly cache")


def restore_cache(root, cache_key, fingerprint, now=None):
    """Best-effort v2 restoration; validation failures write no plaintext."""
    if validated_cache_key(cache_key) is None:
        return _disabled_key_status(cache_key)
    try:
        root, now = Path(root), _now(now)
        path = root / CACHE_PATH
        if not path.is_file():
            return "missing"
        envelope = json.loads(path.read_text(encoding="utf-8"))
        # The previous PIN-encrypted cache has no v2 envelope and is never read.
        if not isinstance(envelope, dict) or envelope.get("v") != CACHE_SCHEMA:
            return "schema_mismatch"
        document = decrypt_cache_document(envelope, cache_key)
        if not isinstance(document, dict) or document.get("schema") != CACHE_SCHEMA:
            return "schema_mismatch"
        if document.get("source_fingerprint") != fingerprint:
            return "source_changed"
        saved_at = _stamp(document.get("saved_at"))
        if saved_at > now + CLOCK_SKEW or now - saved_at > CACHE_MAX_AGE:
            return "expired"
        live = document.get("live")
        collected = _validate_live(live, now, saved_at)
        week = document.get("week_cache")
        monthly = document.get("monthly_state")
        _validate_week(week, now)
        _validate_monthly(monthly)
    except Exception:
        # No decrypted payloads, keys, URLs, or exception bodies in logs.
        return "invalid"

    try:
        live_path = root / "work/secret_live.json"
        _write_json(live_path, live)
        # Restoration time must never make old collected data appear fresh.
        os.utime(live_path, (collected.timestamp(), collected.timestamp()))
        _write_json(root / "work/secret_week_cache.json", week)
        if monthly is not None:
            _write_json(root / "work/secret_monthly.json", monthly)
    except Exception:
        # The wrapper permits a quick pass only after complete restoration.
        return "restore_failed"
    return "restored"


def save_cache(root, cache_key, fingerprint, live, week_cache, monthly_state, now=None):
    """Persist optional runner state without making publication depend on it."""
    if validated_cache_key(cache_key) is None:
        return _disabled_key_status(cache_key)
    try:
        now = _now(now)
        _validate_live(live, now, now)
        _validate_week(week_cache, now)
        _validate_monthly(monthly_state)
        document = {
            "schema": CACHE_SCHEMA,
            "source_fingerprint": fingerprint,
            "saved_at": now.isoformat(timespec="seconds"),
            "live": live,
            "week_cache": week_cache,
            "monthly_state": monthly_state,
        }
        _write_json(Path(root) / CACHE_PATH, encrypt_cache_document(document, cache_key))
    except Exception:
        # No exception body: it may contain a local path or decrypted content.
        return "save_failed"
    return "saved"


def semantic_payload(payload):
    """Exclude polling/cache clocks while retaining meaningful display fields."""
    if not isinstance(payload, dict):
        return None
    comparable = {k: v for k, v in payload.items() if k not in ("updated", "_wc")}
    monthly = comparable.get("_monthly_shops")
    if isinstance(monthly, dict):
        comparable["_monthly_shops"] = {k: v for k, v in monthly.items() if k != "updated_at"}
    return comparable


def semantic_digest(payload):
    value = semantic_payload(payload)
    return hashlib.sha256(json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")).hexdigest()


def write_output_if_changed(path, payload, previous_payload, pin):
    """Leave existing ciphertext and its last content-update time untouched."""
    path = Path(path)
    if path.is_file() and isinstance(previous_payload, dict):
        if semantic_digest(previous_payload) == semantic_digest(payload):
            return False
    _write_json(path, encrypt_document(payload, pin))
    return True
