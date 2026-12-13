"""Protected runner cache and content-aware output for Secret Sync.

Only the encrypted cache file is eligible for Actions cache storage. Restored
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


CACHE_SCHEMA = 1
CACHE_PATH = "work/secret_sync_cache.enc.json"
CACHE_AAD = b"mint-office-secret-runner-cache-v1"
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


def _write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with open(temporary, "w", encoding="utf-8") as handle:
        os.chmod(temporary, 0o600)
        json.dump(value, handle, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        handle.write("\n")
    os.replace(temporary, path)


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


def restore_cache(root, pin, fingerprint, now=None):
    """Restore authenticated state; invalid caches leave no new plaintext files."""
    root, now = Path(root), _now(now)
    path = root / CACHE_PATH
    if not path.is_file():
        return "missing"
    try:
        envelope = json.loads(path.read_text(encoding="utf-8"))
        document = decrypt_document(envelope, pin, CACHE_AAD)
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

    live_path = root / "work/secret_live.json"
    _write_json(live_path, live)
    # Restoration time must never make old collected data appear fresh.
    os.utime(live_path, (collected.timestamp(), collected.timestamp()))
    _write_json(root / "work/secret_week_cache.json", week)
    if monthly is not None:
        _write_json(root / "work/secret_monthly.json", monthly)
    return "restored"


def save_cache(root, pin, fingerprint, live, week_cache, monthly_state, now=None):
    """Persist cache state even when display content is unchanged."""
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
    _write_json(Path(root) / CACHE_PATH, encrypt_document(document, pin, CACHE_AAD))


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
