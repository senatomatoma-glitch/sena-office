"""Offline tests for protected runner state and unchanged encrypted output."""
import ast
from contextlib import redirect_stdout
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("secret_sync_cache", ROOT / "scripts/secret_sync_cache.py")
cache = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cache)
NOW = datetime(2026, 12, 13, 1, 0, tzinfo=timezone.utc)
PIN = "synthetic-test-key"


def live_at(now=NOW, counter=1):
    return {
        "meta": {
            "cache_schema": 1,
            "source_fingerprint": "synthetic-config",
            "last_collected_at": now.isoformat(),
            "last_full_fetch_at": (now - timedelta(hours=1)).isoformat(),
            "last_full_attempt_at": (now - timedelta(hours=1)).isoformat(),
            "full_refresh_due": True,
            "profile_sources": {"synthetic": {"last_success_at": (now - timedelta(hours=7)).isoformat()}},
            "test_counter": counter,
            "week_days": ["12/13"],
        },
        "shops": {"synthetic": {"name": "synthetic-private-marker"}},
        "people": [{"name": "synthetic person", "shop": "synthetic"}],
    }


def payload_at(updated="earlier"):
    return {
        "updated": updated,
        "cards": [{"id": "one", "items": [{"name": "synthetic", "price": "100", "status": "available"}]}],
        "items": [], "counts": {"total": 1}, "week_days": ["12/13"],
        "_wc": {"v": 2, "items": {"week": {"ts": 100}}},
        "_monthly_shops": {"v": 1, "updated_at": "earlier", "shops": [{"key": "synthetic"}]},
    }


def wrapper_functions(root, **dependencies):
    """Load the real wrapper functions without importing its private data modules."""
    source = ast.parse((ROOT / "scripts/run_secret_sync.py").read_text(encoding="utf-8"))
    functions = [n for n in source.body if isinstance(n, ast.FunctionDef)]
    namespace = {
        "os": os, "sys": sys, "json": json, "base64": __import__("base64"),
        "time": __import__("time"), "deepcopy": deepcopy,
        "datetime": datetime, "timezone": timezone, "timedelta": timedelta,
        "PBKDF2HMAC": cache.PBKDF2HMAC, "hashes": cache.hashes, "AESGCM": cache.AESGCM,
        "sync_cache": cache, "ROOT": str(root), "JST": timezone(timedelta(hours=9)),
        "ENC_PATH": str(root / "secret_enc.json"),
        "WEEK_CACHE": str(root / "work/secret_week_cache.json"),
        "MONTHLY_STATE": str(root / "work/secret_monthly.json"),
        "MONTHLY_TTL": timedelta(hours=168), "MONTHLY_REFRESH_HOUR": 4,
        "sfc": SimpleNamespace(MONTHLY_STATE_V=2),
    }
    namespace.update(dependencies)
    exec(compile(ast.Module(body=functions, type_ignores=[]), "run_secret_sync.py", "exec"), namespace)
    return namespace


class ProtectedCacheTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="secret-cache-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.week = {"v": 2, "items": {"week": {"ts": NOW.timestamp() - 60, "d": {}}}}
        self.monthly = {"updated_at": NOW.isoformat(), "shops": [{"key": "synthetic"}]}

    def save(self, **changes):
        arguments = dict(root=self.root, pin=PIN, fingerprint="source-v1", live=live_at(),
                         week_cache=self.week, monthly_state=self.monthly, now=NOW)
        arguments.update(changes)
        cache.save_cache(**arguments)

    def assert_no_plaintext(self):
        for name in ("secret_live.json", "secret_week_cache.json", "secret_monthly.json"):
            self.assertFalse((self.root / "work" / name).exists())

    def test_roundtrip_is_encrypted_and_preserves_freshness_debt(self):
        original = live_at()
        self.save(live=original)
        encrypted = (self.root / cache.CACHE_PATH).read_bytes()
        self.assertNotIn(b"synthetic-private-marker", encrypted)
        self.assert_no_plaintext()
        status = cache.restore_cache(self.root, PIN, "source-v1", now=NOW + timedelta(minutes=10))
        self.assertEqual(status, "restored")
        restored = self.root / "work/secret_live.json"
        self.assertEqual(json.loads(restored.read_text()), original)
        self.assertEqual(restored.stat().st_mtime, NOW.timestamp())
        self.assertTrue(json.loads(restored.read_text())["meta"]["full_refresh_due"])
        self.assertEqual(json.loads((self.root / "work/secret_week_cache.json").read_text()), self.week)
        self.assertEqual(json.loads((self.root / "work/secret_monthly.json").read_text()), self.monthly)

    def test_wrong_key_or_changed_source_cannot_restore_plaintext(self):
        self.save()
        self.assertEqual(cache.restore_cache(self.root, "wrong-key", "source-v1", now=NOW), "invalid")
        self.assert_no_plaintext()
        self.assertEqual(cache.restore_cache(self.root, PIN, "source-v2", now=NOW), "source_changed")
        self.assert_no_plaintext()

    def test_expired_future_schema_and_tampered_caches_are_rejected(self):
        self.save()
        path = self.root / cache.CACHE_PATH
        envelope = json.loads(path.read_text())
        document = cache.decrypt_document(envelope, PIN, cache.CACHE_AAD)
        variants = (
            ("expired", {"saved_at": (NOW - timedelta(days=8)).isoformat()}),
            ("expired", {"saved_at": (NOW + timedelta(hours=1)).isoformat()}),
            ("schema_mismatch", {"schema": 999}),
            ("invalid", {"live": live_at(NOW + timedelta(hours=1))}),
            ("invalid", {"week_cache": {"v": 2, "items": {"week": "invalid"}}}),
            ("invalid", {"week_cache": {"v": 2, "items": {"week": {"ts": "invalid"}}}}),
            ("invalid", {"week_cache": {"v": 2, "items": {"week": {"ts": (NOW + timedelta(hours=1)).timestamp()}}}}),
            ("invalid", {"monthly_state": {"shops": ["invalid"]}}),
        )
        for expected, changes in variants:
            with self.subTest(expected=expected, changed=list(changes)):
                changed = deepcopy(document)
                changed.update(changes)
                path.write_text(json.dumps(cache.encrypt_document(changed, PIN, cache.CACHE_AAD)))
                self.assertEqual(cache.restore_cache(self.root, PIN, "source-v1", now=NOW), expected)
                self.assert_no_plaintext()
        envelope["c"] = envelope["c"][:-4] + "AAAA"
        path.write_text(json.dumps(envelope))
        self.assertEqual(cache.restore_cache(self.root, PIN, "source-v1", now=NOW), "invalid")
        self.assert_no_plaintext()

    def test_collection_timestamp_requires_timezone_and_is_not_refreshed_by_save(self):
        malformed = live_at()
        malformed["meta"]["last_collected_at"] = "2026-12-13T01:00:00"
        with self.assertRaisesRegex(ValueError, "timezone"):
            self.save(live=malformed)
        expired = live_at(NOW - timedelta(days=8))
        with self.assertRaisesRegex(ValueError, "Expired"):
            self.save(live=expired)

    def test_code_and_seed_changes_change_fingerprint(self):
        for relative in cache.SOURCE_FILES:
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("synthetic initial content")
        initial = cache.source_fingerprint(self.root)
        (self.root / "work/secret_cache.json").write_text("synthetic changed seed")
        seed_changed = cache.source_fingerprint(self.root)
        self.assertNotEqual(initial, seed_changed)
        (self.root / "scripts/run_secret_sync.py").write_text("synthetic changed code")
        self.assertNotEqual(seed_changed, cache.source_fingerprint(self.root))


class ContentPublicationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="secret-content-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.output = self.root / "secret_enc.json"

    def test_clock_and_internal_cache_churn_leave_ciphertext_byte_identical(self):
        previous = payload_at()
        self.assertTrue(cache.write_output_if_changed(self.output, previous, None, PIN))
        before = self.output.read_bytes()
        current = deepcopy(previous)
        current["updated"] = "later checked time"
        current["_wc"]["items"]["week"]["ts"] = 999
        current["_monthly_shops"]["updated_at"] = "later collection time"
        with patch.object(cache, "encrypt_document", side_effect=AssertionError("unnecessary encryption")):
            self.assertFalse(cache.write_output_if_changed(self.output, current, previous, PIN))
        self.assertEqual(self.output.read_bytes(), before)
        self.assertEqual(cache.decrypt_document(json.loads(before), PIN)["updated"], "earlier")

    def test_real_display_changes_and_monthly_membership_publish_with_fresh_randomness(self):
        previous = payload_at()
        cache.write_output_if_changed(self.output, previous, None, PIN)
        old_envelope = json.loads(self.output.read_text())
        for field, value in (("price", "200"), ("status", "unavailable")):
            current = deepcopy(previous)
            current["cards"][0]["items"][0][field] = value
            self.assertTrue(cache.write_output_if_changed(self.output, current, previous, PIN))
            new_envelope = json.loads(self.output.read_text())
            self.assertNotEqual(old_envelope["s"], new_envelope["s"])
            self.assertNotEqual(old_envelope["i"], new_envelope["i"])
            self.assertEqual(cache.decrypt_document(new_envelope, PIN), current)
            previous, old_envelope = current, new_envelope
        current = deepcopy(previous)
        current["_monthly_shops"]["shops"].append({"key": "new synthetic member"})
        self.assertTrue(cache.write_output_if_changed(self.output, current, previous, PIN))

    def test_missing_output_is_recreated_even_with_matching_previous_payload(self):
        previous = payload_at()
        self.assertTrue(cache.write_output_if_changed(self.output, previous, previous, PIN))
        self.assertTrue(self.output.exists())

    def test_display_list_order_remains_a_meaningful_change(self):
        previous = payload_at()
        previous["cards"][0]["items"].append({"name": "second synthetic person"})
        cache.write_output_if_changed(self.output, previous, None, PIN)
        changed = deepcopy(previous)
        changed["cards"][0]["items"].reverse()
        self.assertTrue(cache.write_output_if_changed(self.output, changed, previous, PIN))


class LegacyFallbackTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="secret-legacy-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / "work").mkdir()
        self.wrapper = wrapper_functions(self.root)

    def test_legacy_output_recovers_weekly_and_monthly_without_protected_cache(self):
        previous = payload_at()
        previous["_wc"]["items"]["week"]["ts"] = NOW.timestamp() - 60
        previous["_monthly_shops"].update(v=2, updated_at=NOW.isoformat())
        cache.write_output_if_changed(self.root / "secret_enc.json", previous, None, PIN)
        with redirect_stdout(io.StringIO()):
            recovered = self.wrapper["_read_old_payload"](PIN)
            self.wrapper["restore_week_cache"](recovered)
            monthly = self.wrapper["restore_monthly_state"](recovered)
        self.assertEqual(monthly, previous["_monthly_shops"])
        self.assertEqual(json.loads((self.root / "work/secret_week_cache.json").read_text()), previous["_wc"])
        self.assertFalse(self.wrapper["monthly_due"](monthly, NOW)[0])

    def test_newer_protected_state_wins_and_weekly_entries_merge_by_collection_time(self):
        week = {"v": 2, "items": {
            "same": {"ts": NOW.timestamp(), "data": "newer protected"},
            "legacy_newer": {"ts": NOW.timestamp() - 100, "data": "older protected"},
        }}
        monthly = {"v": 2, "updated_at": NOW.isoformat(), "shops": [{"key": "current"}]}
        cache.save_cache(self.root, PIN, "source-v1", live_at(), week, monthly, now=NOW)
        self.assertEqual(cache.restore_cache(self.root, PIN, "source-v1", now=NOW), "restored")
        old = {"_wc": {"v": 2, "items": {
            "same": {"ts": NOW.timestamp() - 50, "data": "older legacy"},
            "legacy_newer": {"ts": NOW.timestamp(), "data": "newer legacy"},
            "only_legacy": {"ts": NOW.timestamp(), "data": "legacy"},
        }}, "_monthly_shops": {"v": 2, "updated_at": (NOW - timedelta(days=1)).isoformat(),
                                "shops": [{"key": "old"}]}}
        with redirect_stdout(io.StringIO()):
            self.wrapper["restore_week_cache"](old)
            self.assertEqual(self.wrapper["restore_monthly_state"](old), monthly)
            old["_monthly_shops"]["updated_at"] = "invalid time"
            self.assertEqual(self.wrapper["restore_monthly_state"](old), monthly)
        merged = json.loads((self.root / "work/secret_week_cache.json").read_text())["items"]
        self.assertEqual(merged["same"], week["items"]["same"])
        self.assertEqual(merged["legacy_newer"], old["_wc"]["items"]["legacy_newer"])
        self.assertIn("only_legacy", merged)

    def test_malformed_legacy_payload_is_a_cold_start_without_content_in_logs(self):
        (self.root / "secret_enc.json").write_text(json.dumps(cache.encrypt_document(["private marker"], PIN)))
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertIsNone(self.wrapper["_read_old_payload"](PIN))
        self.assertNotIn("private marker", output.getvalue())


class StableCardTests(unittest.TestCase):
    def test_equal_rank_candidates_build_identical_cards_after_reversed_arrival(self):
        # Load only the actual pure functions/constants. Office tests need no
        # Pillow install, private seed files, photo filesystem, or live fetches.
        def load_definitions(path, names, constants):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            definitions = [node for node in tree.body if
                           (isinstance(node, ast.FunctionDef) and node.name in names) or
                           (isinstance(node, ast.Assign) and any(isinstance(target, ast.Name)
                            and target.id in constants for target in node.targets))]
            namespace = {"re": __import__("re"), "photo_maybe": lambda person: True}
            exec(compile(ast.Module(body=definitions, type_ignores=[]), str(path), "exec"), namespace)
            return namespace

        crawler = load_definitions(ROOT / "work/secret_fetch.py", {"norm_name", "people_order_key"}, {"CUP_ORDER"})
        builder = load_definitions(ROOT / "work/secret_build_cards.py", {
            "norm_name", "to_min", "cup_rank", "status_of", "official_ok", "eligible",
            "sort_key_cup", "sort_key_young", "sort_key_old_shop", "sort_key_old",
            "shop_best", "display_order", "build",
        }, {"CUP_ORDER", "STATUS_RANK"})
        shops = {f"shop-{i:02}": {"active": True, "adapter": "brand", "price_free": 100}
                 for i in range(12)}
        people = [{"shop": shop, "name": name, "age": 25, "cup": "H", "height": 150,
                   "new": True, "today": {"open": "09:00", "close": "18:00"},
                   "url": f"https://example.test/{shop}/{name}"}
                  for shop in shops for name in ("Zeta", "Alpha")]
        statuses = {shop: {"official_rank": [{"rank": 1, "name": "Zeta"}, {"rank": 2, "name": "Alpha"}]}
                    for shop in shops}
        outputs = []
        for arrivals in (people, list(reversed(people))):
            live = {"shops": shops, "shop_status": statuses,
                    "people": sorted(deepcopy(arrivals), key=crawler["people_order_key"])}
            outputs.append(builder["build"](live, {}, NOW.replace(hour=10, tzinfo=None)))
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(len(outputs[0]["card3"]), 10)
        self.assertTrue(all(person["name"] == "Alpha" for person in outputs[0]["card3"]))
        self.assertTrue(all(person["name"] == "Zeta" for person in outputs[0]["reps2"]))


class WrapperFlowTests(unittest.TestCase):
    def test_unchanged_run_still_saves_new_protected_raw_cache(self):
        with tempfile.TemporaryDirectory(prefix="secret-wrapper-test-") as temporary:
            root = Path(temporary)
            for relative in cache.SOURCE_FILES:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("synthetic dependency")
            (root / "work/secret_cache.json").write_text("{}")
            calls = []

            def fake_fetch(arguments, check):
                self.assertTrue(check)
                self.assertEqual(arguments[arguments.index("--max-age") + 1], "0")
                calls.append(arguments)
                live = live_at(datetime.now(timezone.utc), counter=len(calls))
                live["people"] = []
                Path(arguments[arguments.index("--out") + 1]).write_text(json.dumps(live))

            def fake_build(live, seed, now):
                live["meta"]["display_only_mutation"] = True
                return {}

            namespace = wrapper_functions(
                root, subprocess=SimpleNamespace(run=fake_fetch),
                sfc=SimpleNamespace(load_monthly_state=lambda: None, refresh_monthly_top5=lambda state: state),
                sbc=SimpleNamespace(build=fake_build, display_order=lambda *args: 0),
            )
            output = io.StringIO()
            with patch.dict(os.environ, {"SECRET_PIN": PIN, "SYNC_PUBLISH_MODE": "workflow"}):
                with redirect_stdout(output):
                    namespace["main"]()
                    before = (root / "secret_enc.json").read_bytes()
                    first_cache = (root / cache.CACHE_PATH).read_bytes()
                    namespace["main"]()
            self.assertEqual((root / "secret_enc.json").read_bytes(), before)
            self.assertNotEqual((root / cache.CACHE_PATH).read_bytes(), first_cache)
            persisted = cache.decrypt_document(json.loads((root / cache.CACHE_PATH).read_text()), PIN, cache.CACHE_AAD)
            self.assertEqual(persisted["live"]["meta"]["test_counter"], 2)
            self.assertNotIn("display_only_mutation", persisted["live"]["meta"])
            self.assertEqual(len(calls), 2)
            self.assertIn("SECRET_CONTENT unchanged", output.getvalue())
            self.assertNotIn("synthetic-private-marker", output.getvalue())


if __name__ == "__main__":
    unittest.main()
