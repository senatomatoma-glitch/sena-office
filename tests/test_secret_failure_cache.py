"""Offline checks for the independent, encrypted retry history."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.exceptions import InvalidTag

import test_secret_efficiency as fx


cache = fx.cache
NOW = datetime(2026, 12, 17, 14, 59, tzinfo=timezone.utc)  # 23:59 JST
SOURCE = "ab" * 32
FINGERPRINT = "cd" * 32


def sample(failures=3):
    return {"meta": {
        "date_jst": "2026-12-17", "last_collected_at": NOW.isoformat(),
        "source_history": {
            SOURCE: {"attempted_at": NOW.isoformat(), "failures": failures,
                     "snapshot": "private data", "last_success_at": "not retained"},
            "ff" * 32: {"failures": 0, "snapshot": "also private"},
        },
    }, "people": [{"name": "private data"}]}


class FailureCacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / cache.FAILURE_CACHE_PATH
        self.output = self.root / "outputs"
        env = patch.dict(os.environ, {"GITHUB_OUTPUT": str(self.output)}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def save(self, live=None, key=fx.CACHE_KEY):
        return cache.save_failure_cache(self.root, key, FINGERPRINT,
                                        live if live is not None else sample(), now=NOW)

    def restore(self, now=NOW, key=fx.CACHE_KEY, fingerprint=FINGERPRINT):
        return cache.restore_failure_cache(self.root, key, fingerprint, now=now)

    def test_failure_history_is_minimal_and_separate_from_good_cache(self):
        good = self.root / cache.CACHE_PATH
        good.parent.mkdir(parents=True)
        good.write_bytes(b"previous encrypted collection")
        self.assertIsNone(self.restore())
        self.assertEqual(self.save(), "saved")
        self.assertEqual(self.output.read_text(), "failure_cache_saved=true\n")
        self.assertEqual(good.read_bytes(), b"previous encrypted collection")
        self.assertNotIn(SOURCE, self.path.read_text())
        envelope = json.loads(self.path.read_text())
        doc = cache.decrypt_cache_document(envelope, fx.CACHE_KEY, aad=cache.FAILURE_CACHE_AAD)
        stamp = "2026-12-17T23:59:00+09:00"
        expected = {"collected_at": stamp,
                    "entries": {SOURCE: {"attempted_at": stamp, "failures": 3}}}
        self.assertEqual(doc, dict(expected, source_fingerprint=FINGERPRINT))
        self.assertEqual(self.restore(), expected)
        # With the collection format the exact same key must reject this file.
        with self.assertRaises(InvalidTag):
            cache.decrypt_cache_document(envelope, fx.CACHE_KEY)

    def test_recovery_persists_an_explicit_empty_retry_history(self):
        self.assertEqual(self.save(), "saved")
        self.assertTrue(self.restore()["entries"])
        self.output.unlink()
        self.assertEqual(self.save(sample(0)), "saved")
        self.assertEqual(self.restore()["entries"], {})
        self.assertEqual(self.output.read_text(), "failure_cache_saved=true\n")

    def test_wrong_source_key_future_timestamps_and_jst_rollover_discard_history(self):
        self.assertEqual(self.save(), "saved")
        self.assertIsNone(self.restore(fingerprint="00" * 32))
        self.assertIsNone(self.restore(key=fx.WRONG_CACHE_KEY))
        self.assertIsNone(self.restore(now=NOW - timedelta(seconds=1)))
        self.assertIsNone(self.restore(now=NOW + timedelta(minutes=1)))
        self.path.write_bytes(b"unreadable")
        self.assertIsNone(self.restore())

    def test_invalid_history_is_not_marked_for_upload(self):
        for bad in (-1, True, 4, "1"):
            self.assertEqual(self.save(sample(bad)), "save_failed")
        live = sample()
        live["meta"]["source_history"][SOURCE]["attempted_at"] = (NOW + timedelta(seconds=1)).isoformat()
        self.assertEqual(self.save(live), "save_failed")
        live = sample()
        live["meta"]["source_history"]["plain text"] = {"failures": 1, "attempted_at": NOW.isoformat()}
        self.assertEqual(self.save(live), "save_failed")
        self.assertFalse(self.output.exists())
        self.assertFalse(self.path.exists())

    def test_missing_key_or_failed_storage_does_not_end_the_run(self):
        for key in (None, fx.PIN):
            self.assertTrue(self.save(key=key).startswith("disabled_"))
            self.assertIsNone(self.restore(key=key))
        with patch.object(cache, "_write_json", side_effect=PermissionError("private data")):
            self.assertEqual(self.save(), "save_failed")
        self.assertFalse(self.output.exists())
        self.assertFalse(self.path.exists())

    def test_total_failure_passes_only_counters_to_next_cold_run_then_clears_them(self):
        flow = fx.WrapperFlowTests()
        self.addCleanup(flow.doCleanups)
        flow.setUp()
        fetch = flow.wrapper["subprocess"].run
        observed = []

        def collect(arguments, check):
            observed.append(json.loads(arguments[arguments.index("--failure-history") + 1])
                            if "--failure-history" in arguments else None)
            fetch(arguments, check)
            path = Path(arguments[arguments.index("--out") + 1])
            live = json.loads(path.read_text())
            meta = live["meta"]
            stamp = meta["last_collected_at"]
            meta["date_jst"] = datetime.fromisoformat(stamp).astimezone(cache.JST).date().isoformat()
            failed = int(len(observed) == 1)
            meta["source_history"] = {SOURCE: {"failures": failed, "attempted_at": stamp,
                                               "snapshot": "private snapshot"}}
            meta["collection_quality"] = dict(state="failed" if failed else "complete", planned=1,
                                              ok=1 - failed, failed=failed, cooldown=0, deferred=0, retained=0)
            path.write_text(json.dumps(live))

        with patch.object(flow.wrapper["subprocess"], "run", side_effect=collect):
            with self.assertRaises(SystemExit):
                flow.run_main()
            self.assertFalse(flow.cache_saved())
            self.assertFalse(flow.protected.exists())
            self.assertFalse(flow.public.exists())
            self.assertIn("failure_cache_saved=true", flow.github_output.read_text().splitlines())
            flow.run_main()
            self.assertNotIn("--quick", flow.calls[-1])
            self.assertEqual(observed[1]["entries"][SOURCE]["failures"], 1)
            self.assertNotIn("private snapshot", json.dumps(observed[1]))
            flow.run_main()
            self.assertEqual(observed[2]["entries"], {})

    def test_failed_full_attempt_is_rate_limited_even_after_another_rejection(self):
        def record(mode, age, blocked, previous):
            now = NOW - timedelta(minutes=age)
            live = sample(0)
            live["meta"].update(collection_mode=mode, last_collected_at=now.isoformat(),
                                last_full_attempt_at=(NOW - timedelta(hours=2)).isoformat())
            self.assertEqual(cache.save_failure_cache(
                self.root, fx.CACHE_KEY, FINGERPRINT, live, now=now,
                previous=previous, blocked=blocked), "saved")
            return self.restore(now=now)

        rejected = record("quick", 45, True, None)
        self.assertTrue(rejected["retry_full"])
        failed_full = record("full", 35, True, rejected)
        self.assertNotIn("retry_full", failed_full)
        self.assertEqual(failed_full["last_full_at"], "2026-12-17T23:24:00+09:00")
        again = record("partial", 31, True, failed_full)
        self.assertTrue(again["retry_full"])
        self.assertEqual(again["last_full_at"], failed_full["last_full_at"])
        recovered = record("quick", 29, False, again)
        self.assertNotIn("retry_full", recovered)
        self.assertEqual(recovered["last_full_at"], failed_full["last_full_at"])

    def test_blocked_incremental_does_not_replace_snapshot_or_add_work_to_same_run(self):
        flow = fx.WrapperFlowTests()
        self.addCleanup(flow.doCleanups)
        flow.setUp()
        fetch = flow.wrapper["subprocess"].run

        def collect(arguments, check):
            fetch(arguments, check)
            path = Path(arguments[arguments.index("--out") + 1])
            live = json.loads(path.read_text())
            meta = live["meta"]
            stamp = meta["last_collected_at"]
            meta.update(date_jst=datetime.fromisoformat(stamp).astimezone(cache.JST).date().isoformat(),
                        source_history={}, collection_mode="quick" if "--quick" in arguments else "full")
            if len(flow.calls) == 2:
                meta["collection_quality"] = dict(state="partial", planned=127, ok=95,
                                                   failed=32, cooldown=0, deferred=0, retained=0)
            path.write_text(json.dumps(live))

        with patch.object(flow.wrapper["subprocess"], "run", side_effect=collect):
            flow.run_main()
            before = flow.public.read_bytes(), flow.protected.read_bytes()
            with self.assertRaises(SystemExit):
                flow.run_main()
            self.assertEqual(len(flow.calls), 2)
            self.assertEqual(before, (flow.public.read_bytes(), flow.protected.read_bytes()))
            flow.run_main()
            args = flow.calls[-1]
            self.assertIn("--quick", args)
            self.assertTrue(json.loads(args[args.index("--failure-history") + 1])["retry_full"])
            flow.run_main()
            args = flow.calls[-1]
            self.assertNotIn("retry_full", json.loads(args[args.index("--failure-history") + 1]))
