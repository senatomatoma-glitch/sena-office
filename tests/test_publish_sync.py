"""Offline regression coverage for concurrent sync publication.

All remotes are temporary local bare repositories. No service credentials,
network calls, real sync scripts, notifications, or private data are used.
"""
import ast
from contextlib import redirect_stdout
import importlib.util
import io
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import unittest
from unittest.mock import DEFAULT, Mock, call, patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("publish_sync", ROOT / "scripts/publish_sync.py")
publisher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(publisher)


def git(repo, *args):
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    ).stdout.strip()


class PublishRegressionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="sync-publish-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.remote = self.root / "remote.git"
        self.repo = self.root / "runner"
        self.repo.mkdir()
        git(self.root, "init", "--bare", "--initial-branch=main", str(self.remote))
        git(self.repo, "init", "--initial-branch=main")
        self.configure(self.repo)
        self.write(self.repo, "index.html", "old office\n")
        self.write(self.repo, "data/weather.json", '{"temp":10}\n')
        self.write(self.repo, "secret_enc.json", "old secret\n")
        self.write(self.repo, "README.md", "original notes\n")
        self.write(self.repo, "scripts/run_office_sync.py", "# generator\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "base")
        git(self.repo, "remote", "add", "origin", str(self.remote))
        git(self.repo, "push", "-u", "origin", "main")
        self.base = self.head()
        self.other = self.root / "other"
        git(self.root, "clone", str(self.remote), str(self.other))
        self.configure(self.other)
        self.output = io.StringIO()
        self.redirect = redirect_stdout(self.output)
        self.redirect.__enter__()
        self.addCleanup(self.redirect.__exit__, None, None, None)

    def configure(self, repo):
        git(repo, "config", "user.name", "Sync Test")
        git(repo, "config", "user.email", "sync-test@example.invalid")
        git(repo, "config", "commit.gpgsign", "false")

    def write(self, repo, path, text):
        file = Path(repo) / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    def head(self):
        return git(self.remote, "rev-parse", "main")

    def remote_file(self, path):
        return git(self.remote, "show", f"main:{path}")

    def upstream_change(self, path, text):
        self.write(self.other, path, text)
        git(self.other, "add", "--", path)
        git(self.other, "commit", "-m", "concurrent update")
        git(self.other, "push", "origin", "main")
        return self.head()

    def test_one_commit_contains_office_weather_and_new_state_only(self):
        self.write(self.repo, "index.html", "new office\n")
        self.write(self.repo, "assets/office-enc.js", "window.MINT_OFFICE_ENC = {};\n")
        self.write(self.repo, "data/weather.json", '{"temp":15}\n')
        self.write(self.repo, ".office_sync_hash", "new hash\n")
        self.write(self.repo, ".office_sync_state.json", '{"done":["T-1"]}\n')
        self.write(self.repo, "README.md", "unrelated local work\n")
        git(self.repo, "add", "README.md")
        before_index = git(self.repo, "diff", "--cached")
        result = publisher.publish(self.repo, "office")
        self.assertEqual(self.head(), result)
        self.assertEqual(git(self.remote, "rev-list", "--count", "main"), "2")
        self.assertEqual(self.remote_file("index.html"), "new office")
        self.assertEqual(self.remote_file("assets/office-enc.js"), "window.MINT_OFFICE_ENC = {};")
        self.assertEqual(self.remote_file("data/weather.json"), '{"temp":15}')
        self.assertEqual(self.remote_file(".office_sync_hash"), "new hash")
        self.assertEqual(self.remote_file("README.md"), "original notes")
        self.assertEqual(git(self.repo, "diff", "--cached"), before_index)
        self.assertEqual((self.repo / "README.md").read_text(), "unrelated local work\n")

    def test_secret_publish_survives_concurrent_office_parser_edits(self):
        # Reproduces 2026-12-14 Secret publish failure: a long collection
        # finished after unrelated Office real-estate and main runner edits.
        self.write(self.repo, "secret_enc.json", "new secret after collection\n")
        before_a = self.upstream_change("scripts/run_office_sync.py",
                                         "# updated Office\n")
        before_b = self.upstream_change("scripts/office_real_estate_core.py",
                                         "# property accounting\n")
        result = publisher.publish(self.repo, "secret")
        self.assertEqual(self.head(), result)
        self.assertEqual(git(self.remote, "rev-parse", "main^"), before_b)
        self.assertEqual(self.remote_file("secret_enc.json"),
                         "new secret after collection")
        self.assertEqual(self.remote_file("scripts/run_office_sync.py"),
                         "# updated Office")
        self.assertEqual(self.remote_file("scripts/office_real_estate_core.py"),
                         "# property accounting")

    def test_office_publish_survives_concurrent_secret_parser_edit(self):
        self.write(self.repo, "index.html", "office after collection\n")
        before = self.upstream_change("scripts/run_secret_sync.py",
                                       "# updated Secret logic\n")
        result = publisher.publish(self.repo, "office")
        self.assertEqual(self.head(), result)
        self.assertEqual(git(self.remote, "rev-parse", "main^"), before)
        self.assertEqual(self.remote_file("index.html"), "office after collection")
        self.assertEqual(self.remote_file("scripts/run_secret_sync.py"),
                         "# updated Secret logic")

    def test_secret_publish_rejects_concurrent_secret_generator_change(self):
        self.write(self.repo, "secret_enc.json", "stale secret\n")
        before = self.upstream_change("work/secret_build_cards.py",
                                      "# changed Secret cards\n")
        with self.assertRaisesRegex(RuntimeError, "fresh run required"):
            publisher.publish(self.repo, "secret")
        self.assertEqual(self.head(), before)
        self.assertEqual(self.remote_file("secret_enc.json"), "old secret")

    def test_secret_publish_rejects_concurrent_secret_cache_source_change(self):
        self.write(self.repo, "secret_enc.json", "stale secret\n")
        before = self.upstream_change("work/secret_cache.json",
                                      '{"changed":true}\n')
        with self.assertRaisesRegex(RuntimeError, "fresh run required"):
            publisher.publish(self.repo, "secret")
        self.assertEqual(self.head(), before)
        self.assertEqual(self.remote_file("secret_enc.json"), "old secret")

    def test_office_publish_rejects_concurrent_homecare_logic_change(self):
        self.write(self.repo, "index.html", "stale office\n")
        before = self.upstream_change("scripts/office_homecare_core.py",
                                      "# changed Homecare totals\n")
        with self.assertRaisesRegex(RuntimeError, "fresh run required"):
            publisher.publish(self.repo, "office")
        self.assertEqual(self.head(), before)
        self.assertEqual(self.remote_file("index.html"), "old office")

    def test_shared_publisher_edit_is_stale_for_both_generators(self):
        for kind, output in (("secret", "secret_enc.json"),
                             ("office", "index.html")):
            with self.subTest(kind=kind):
                self.assertTrue(
                    publisher._affects_generation(kind, "scripts/publish_sync.py"))
        self.assertFalse(publisher._affects_generation(
            "secret", "scripts/office_source_health.py"))
        self.assertFalse(publisher._affects_generation(
            "office", "work/secret_fetch.py"))

    def test_unrelated_upstream_change_is_preserved(self):
        self.write(self.repo, "data/weather.json", '{"temp":15}\n')
        remote_before = self.upstream_change("secret_enc.json", "new secret\n")
        result = publisher.publish(self.repo, "office")
        self.assertEqual(git(self.remote, "rev-parse", "main^"), remote_before)
        self.assertEqual(self.head(), result)
        self.assertEqual(self.remote_file("secret_enc.json"), "new secret")
        self.assertEqual(self.remote_file("data/weather.json"), '{"temp":15}')

    def test_depth_one_checkout_fetches_descendants_and_preserves_upstream(self):
        # file:// is essential: a plain local-path clone ignores --depth.
        self.upstream_change("README.md", "notes before shallow checkout\n")
        shallow = self.root / "shallow-runner"
        git(self.root, "clone", "--depth=1", "--branch=main", self.remote.as_uri(), str(shallow))
        self.configure(shallow)
        self.assertEqual(git(shallow, "rev-parse", "--is-shallow-repository"), "true")
        self.assertEqual(git(shallow, "rev-list", "--count", "HEAD"), "1")
        self.write(shallow, "index.html", "new shallow-runner office\n")
        self.upstream_change("README.md", "notes after shallow checkout\n")
        remote_before = self.upstream_change("secret_enc.json", "new concurrent secret\n")

        result = publisher.publish(shallow, "office")

        self.assertEqual(self.head(), result)
        self.assertEqual(git(self.remote, "rev-parse", "main^"), remote_before)
        self.assertEqual(self.remote_file("index.html"), "new shallow-runner office")
        self.assertEqual(self.remote_file("README.md"), "notes after shallow checkout")
        self.assertEqual(self.remote_file("secret_enc.json"), "new concurrent secret")
        self.assertEqual(git(shallow, "rev-parse", "--is-shallow-repository"), "true")

    def test_concurrent_output_change_stops_without_overwriting(self):
        self.write(self.repo, "data/weather.json", '{"temp":15}\n')
        remote_before = self.upstream_change("data/weather.json", '{"temp":16}\n')
        with self.assertRaisesRegex(RuntimeError, "fresh run required.*data/weather.json"):
            publisher.publish(self.repo, "office")
        self.assertEqual(self.head(), remote_before)
        self.assertEqual(self.remote_file("data/weather.json"), '{"temp":16}')
        self.assertEqual((self.repo / "data/weather.json").read_text(), '{"temp":15}\n')

    def test_depth_one_checkout_still_rejects_changed_output_and_generator(self):
        self.upstream_change("README.md", "seed history before shallow checkout\n")
        for number, path in enumerate(("data/weather.json", "scripts/run_office_sync.py")):
            with self.subTest(path=path):
                shallow = self.root / f"shallow-conflict-{number}"
                git(self.root, "clone", "--depth=1", "--branch=main", self.remote.as_uri(), str(shallow))
                self.configure(shallow)
                self.write(shallow, "index.html", "outdated generated office\n")
                remote_before = self.upstream_change(path, "new upstream value\n")
                with self.assertRaisesRegex(RuntimeError, "fresh run required"):
                    publisher.publish(shallow, "office")
                self.assertEqual(self.head(), remote_before)
                self.assertEqual(self.remote_file("index.html"), "old office")
                self.assertEqual(git(shallow, "rev-parse", "--is-shallow-repository"), "true")

    def test_generator_change_requires_fresh_generation(self):
        self.write(self.repo, "index.html", "old generator result\n")
        remote_before = self.upstream_change("scripts/run_office_sync.py", "# new parser\n")
        with self.assertRaisesRegex(RuntimeError, "fresh run required.*scripts/run_office_sync.py"):
            publisher.publish(self.repo, "office")
        self.assertEqual(self.head(), remote_before)
        self.assertEqual(self.remote_file("index.html"), "old office")

    def test_push_race_retries_without_losing_unrelated_commit(self):
        self.write(self.repo, "index.html", "new office\n")
        original = publisher._git
        raced = []

        def racing_git(repo, *args, **kwargs):
            if args[0] == "push" and not raced:
                raced.append(self.upstream_change("README.md", "concurrent notes\n"))
            return original(repo, *args, **kwargs)

        with patch.object(publisher, "_git", side_effect=racing_git):
            publisher.publish(self.repo, "office")
        self.assertEqual(self.remote_file("README.md"), "concurrent notes")
        self.assertEqual(self.remote_file("index.html"), "new office")
        self.assertEqual(git(self.remote, "rev-parse", "main^"), raced[0])
        self.assertIn("attempt=2", self.output.getvalue())

    def test_push_race_on_output_is_not_retried_with_stale_data(self):
        self.write(self.repo, "index.html", "stale generated office\n")
        original = publisher._git
        raced = []

        def racing_git(repo, *args, **kwargs):
            if args[0] == "push" and not raced:
                raced.append(self.upstream_change("index.html", "newer office\n"))
            return original(repo, *args, **kwargs)

        with patch.object(publisher, "_git", side_effect=racing_git):
            with self.assertRaisesRegex(RuntimeError, "fresh run required.*index.html"):
                publisher.publish(self.repo, "office")
        self.assertEqual(self.head(), raced[0])
        self.assertEqual(self.remote_file("index.html"), "newer office")

    def test_secret_profile_leaves_local_caches_and_office_out(self):
        self.write(self.repo, "secret_enc.json", "new secret\n")
        self.write(self.repo, "work/cache.json", "private local cache\n")
        self.write(self.repo, "index.html", "unrelated local office\n")
        publisher.publish(self.repo, "secret")
        self.assertEqual(self.remote_file("secret_enc.json"), "new secret")
        self.assertEqual(self.remote_file("index.html"), "old office")
        paths = git(self.remote, "ls-tree", "-r", "--name-only", "main")
        self.assertNotIn("work/cache.json", paths)
        self.assertTrue((self.repo / "work/cache.json").exists())

    def test_no_changes_does_not_create_commit(self):
        self.assertIsNone(publisher.publish(self.repo, "office"))
        self.assertEqual(self.head(), self.base)

    def prepare_notified_office(self, *, data_changed=True):
        self.old_html = (
            '<main>original</main>\n<script src="assets/office-enc.js?v=' + 'a' * 20 + '"></script>\n'
            '<script>\nconst ENC = window.MINT_OFFICE_ENC;\n'
            'const LAST_CHECKED = "2026-12-19 09:00 JST";\n</script>\n')
        self.new_html = self.old_html.replace("a" * 20, "b" * 20).replace("09:00", "09:05")
        self.ui_html = self.old_html.replace("original", "new UI")
        self.write(self.repo, "index.html", self.old_html)
        self.write(self.repo, ".office_sync_hash", "a" * 64)
        self.write(self.repo, "assets/office-enc.js", 'window.MINT_OFFICE_ENC = {"c":"old"};\n')
        self.write(self.repo, ".office_sync_state.json", '{"sent":false}')
        self.write(self.repo, "data/revenue_state.json", '{"version":1}')
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "split bundle")
        git(self.repo, "push", "origin", "main")
        git(self.other, "pull", "--ff-only", "origin", "main")
        if data_changed:
            self.write(self.repo, "index.html", self.new_html)
            self.write(self.repo, ".office_sync_hash", "b" * 64)
            self.write(self.repo, "assets/office-enc.js", 'window.MINT_OFFICE_ENC = {"c":"new"};\n')
        self.write(self.repo, ".office_sync_state.json", '{"sent":true}')
        self.write(self.repo, "data/revenue_state.json", '{"version":2}')
        self.marker = self.root / "notification-attempted"
        self.marker.write_text("attempted\n")
        marker = patch.dict(os.environ, {"SYNC_NOTIFY_ATTEMPT_MARKER": str(self.marker)})
        marker.start()
        self.addCleanup(marker.stop)

    def publish_without_replay(self):
        with patch.object(publisher, "_regenerate", side_effect=AssertionError("notification replay")), \
             patch.object(publisher, "_sync_to_upstream", side_effect=AssertionError("discarded generation")):
            return publisher.publish(self.repo, "office", regenerate="unused")

    def test_notified_office_preserves_upstream_ui_and_publishes_generated_state_atomically(self):
        self.prepare_notified_office()
        self.upstream_change("assets/mint-ux.js", "// latest UI\n")
        before = self.upstream_change("index.html", self.ui_html)
        self.assertEqual(self.publish_without_replay(), self.head())
        self.assertEqual(git(self.remote, "rev-parse", "main^"), before)
        self.assertEqual(self.remote_file("index.html"), self.new_html.replace("original", "new UI").strip())
        self.assertEqual(self.remote_file("assets/mint-ux.js"), "// latest UI")
        self.assertEqual(self.remote_file("assets/office-enc.js"), 'window.MINT_OFFICE_ENC = {"c":"new"};')
        self.assertEqual(self.remote_file(".office_sync_hash"), "b" * 64)
        self.assertEqual(self.remote_file(".office_sync_state.json"), '{"sent":true}')
        self.assertEqual(self.remote_file("data/revenue_state.json"), '{"version":2}')
        self.assertEqual((self.repo / "index.html").read_text(), self.new_html)
        self.assertEqual(git(self.repo, "diff", "--cached"), "")
        self.assertTrue(self.marker.exists())

    def test_notified_state_only_update_carries_forward_new_ui(self):
        self.prepare_notified_office(data_changed=False)
        self.upstream_change("index.html", self.ui_html)
        self.publish_without_replay()
        self.assertEqual(self.remote_file("index.html"), self.ui_html.strip())
        self.assertEqual(self.remote_file(".office_sync_hash"), "a" * 64)
        self.assertEqual(self.remote_file(".office_sync_state.json"), '{"sent":true}')

    def test_notified_office_blocks_upstream_bundle_changes_or_ambiguous_fields(self):
        self.prepare_notified_office()
        for html in (self.ui_html.replace("09:00", "09:01"), self.ui_html.replace("a" * 20, "c" * 20),
                     self.ui_html + self.ui_html, self.ui_html.replace("const ENC", "const OLD_ENC")):
            with self.subTest():
                before = self.upstream_change("index.html", html)
                with self.assertRaisesRegex(RuntimeError, "fresh run required"):
                    self.publish_without_replay()
                self.assertEqual(self.head(), before)
        self.assertEqual(self.remote_file(".office_sync_state.json"), '{"sent":false}')

    def test_notified_office_blocks_local_drift_and_missing_or_mismatched_bundle(self):
        self.prepare_notified_office()
        before = self.upstream_change("index.html", self.ui_html)
        for path, invalid in (("index.html", self.new_html + "<p>unrelated change</p>"),
                              ("index.html", self.new_html.replace("09:05", "08:55")),
                              (".office_sync_hash", "c" * 64),
                              ("assets/office-enc.js", ""),
                              ("assets/office-enc.js", 'window.MINT_OFFICE_ENC = {"c":"old"};\n')):
            with self.subTest(path=path):
                original = (self.repo / path).read_text()
                self.write(self.repo, path, invalid)
                with self.assertRaisesRegex(RuntimeError, "fresh run required"):
                    self.publish_without_replay()
                self.write(self.repo, path, original)
                self.assertEqual(self.head(), before)
        (self.repo / "assets/office-enc.js").unlink()
        with self.assertRaisesRegex(RuntimeError, "Generated file is missing"):
            self.publish_without_replay()
        self.assertEqual(self.head(), before)

    def test_notified_office_rerenders_over_each_new_ui_without_replaying_generator(self):
        self.prepare_notified_office()
        self.upstream_change("index.html", self.ui_html)
        original = publisher._git
        raced = []

        def racing_git(repo, *args, **kwargs):
            if args[0] == "push" and not raced:
                newest = self.ui_html.replace("new UI", "second UI")
                raced.append(self.upstream_change("index.html", newest))
            return original(repo, *args, **kwargs)

        with patch.object(publisher, "_git", side_effect=racing_git):
            self.assertEqual(self.publish_without_replay(), self.head())
        self.assertEqual(raced, [git(self.remote, "rev-parse", "main^")])
        self.assertEqual(self.remote_file("index.html"), self.new_html.replace("original", "second UI").strip())
        self.assertEqual(self.remote_file(".office_sync_state.json"), '{"sent":true}')
        self.assertEqual(self.output.getvalue().count("SYNC_PUBLISH retry"), 1)

    def test_notified_office_rechecks_inputs_and_state_after_push_race(self):
        self.prepare_notified_office()
        self.upstream_change("index.html", self.ui_html)
        original = publisher._git
        pushes = []

        def racing_git(repo, *args, **kwargs):
            if args[0] == "push":
                pushes.append(self.upstream_change(".office_sync_state.json", '{"newer":true}'))
            return original(repo, *args, **kwargs)

        with patch.object(publisher, "_git", side_effect=racing_git):
            with self.assertRaisesRegex(RuntimeError, "fresh run required.*office_sync_state"):
                self.publish_without_replay()
        self.assertEqual(pushes, [self.head()])
        self.assertEqual(self.remote_file(".office_sync_state.json"), '{"newer":true}')
        self.assertEqual(self.remote_file("index.html"), self.ui_html.strip())
        self.assertIn("blocked_notification_replay", self.output.getvalue())

    def test_notified_office_refuses_concurrent_generator_change_with_ui(self):
        self.prepare_notified_office()
        self.upstream_change("index.html", self.ui_html)
        before = self.upstream_change("scripts/run_office_sync.py", "# changed generator\n")
        with self.assertRaisesRegex(RuntimeError, "fresh run required.*run_office_sync"):
            self.publish_without_replay()
        self.assertEqual(self.head(), before)

    def test_stalled_fetch_stops_only_its_transport_group(self):
        with patch.object(publisher.subprocess, "Popen") as start, \
             patch.object(publisher.os, "killpg") as stop, patch.object(publisher.time, "sleep"):
            process = start.return_value.__enter__.return_value
            process.pid = 12345
            process.wait.side_effect = subprocess.TimeoutExpired("git fetch", 25, stderr=b"private marker")
            self.assertIsNone(publisher._fetch_once(self.repo))
        self.assertTrue(start.call_args.kwargs["start_new_session"])
        self.assertEqual(start.call_args.kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")
        process.wait.assert_called_once_with(timeout=publisher.FETCH_TIMEOUT_SECONDS)
        self.assertEqual(stop.call_args_list, [call(12345, signal.SIGTERM), call(12345, signal.SIGKILL)])
        self.assertNotIn("private marker", self.output.getvalue())

    def test_fetch_timeout_then_recovery_preserves_unrelated_main_change(self):
        self.write(self.repo, "index.html", "new office\n")
        before = self.upstream_change("README.md", "notes during generation\n")
        with patch.object(publisher, "_fetch_once", wraps=publisher._fetch_once,
                          side_effect=[None, DEFAULT]) as fetch, patch.object(publisher.time, "sleep"):
            result = publisher.publish(self.repo, "office", attempts=1)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(self.head(), result)
        self.assertEqual(git(self.remote, "rev-parse", "main^"), before)
        self.assertEqual(self.remote_file("README.md"), "notes during generation")
        self.assertEqual(self.remote_file("index.html"), "new office")

    def test_unchanged_secret_still_checks_freshness_after_fetch_exit_128(self):
        git(self.repo, "fetch", "origin", "main")
        before = self.upstream_change("work/secret_fetch.py", "# revised collector\n")
        with patch.object(publisher, "_fetch_once", wraps=publisher._fetch_once,
                          side_effect=[128, DEFAULT]) as fetch, patch.object(publisher.time, "sleep"):
            with self.assertRaisesRegex(RuntimeError, "fresh run required.*secret_fetch"):
                publisher.publish(self.repo, "secret")
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(self.head(), before)

    def test_exhausted_fetch_never_uses_existing_fetch_head_or_regenerates(self):
        git(self.repo, "fetch", "origin", "main")
        self.write(self.repo, "index.html", "unverified office\n")
        with patch.object(publisher, "_fetch_once", side_effect=[128, None]) as fetch, \
             patch.object(publisher, "_git", wraps=publisher._git) as commands, \
             patch.object(publisher, "_regenerate") as regenerate, patch.object(publisher.time, "sleep"):
            with self.assertRaisesRegex(RuntimeError, "git fetch failed after 2 attempts"):
                publisher.publish(self.repo, "office", regenerate="unused")
        self.assertEqual(fetch.call_count, 2)
        regenerate.assert_not_called()
        self.assertFalse(any("FETCH_HEAD" in c.args or c.args[1] in ("push", "read-tree")
                             for c in commands.call_args_list))
        self.assertEqual(self.head(), self.base)

    def test_workflow_change_during_generation_does_not_block_publish(self):
        # 실제 2026-12-13 05:26 실패 원인: sync-guard.yml 이 생성 중에 올라왔을 뿐인데 막혔다.
        self.write(self.repo, "index.html", "new office\n")
        remote_before = self.upstream_change(".github/workflows/office-sync.yml", "name: changed\n")
        result = publisher.publish(self.repo, "office")
        self.assertEqual(self.head(), result)
        self.assertEqual(git(self.remote, "rev-parse", "main^"), remote_before)
        self.assertEqual(self.remote_file("index.html"), "new office")
        self.assertEqual(self.remote_file(".github/workflows/office-sync.yml"), "name: changed")

    # ── 생성 도중 다른 커밋이 올라온 경우: 최신 main으로 다시 생성해 한 번 더 시도 ──

    def seed_regeneration(self, text="regenerated office\n"):
        # 추적되지 않는 파일이라 reset --hard 뒤에도 남는다(실제 러너의 로컬 캐시와 같은 성격).
        self.write(self.repo, "seed.html", text)
        return "cp seed.html index.html"

    def test_stale_output_regenerates_from_newest_main_and_publishes(self):
        self.write(self.repo, "index.html", "stale generated office\n")
        remote_before = self.upstream_change("index.html", "newer office from other run\n")
        command = self.seed_regeneration()

        result = publisher.publish(self.repo, "office", regenerate=command)

        self.assertEqual(self.head(), result)
        self.assertEqual(git(self.remote, "rev-parse", "main^"), remote_before)
        self.assertEqual(self.remote_file("index.html"), "regenerated office")
        self.assertEqual(self.remote_file("data/weather.json"), '{"temp":10}')
        self.assertIn("SYNC_PUBLISH_REREGEN", self.output.getvalue())
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), remote_before)

    def test_generator_change_regenerates_and_preserves_other_upstream_files(self):
        self.write(self.repo, "index.html", "old generator result\n")
        self.upstream_change("scripts/run_office_sync.py", "# new parser\n")
        self.upstream_change("README.md", "concurrent notes\n")
        publisher.publish(self.repo, "office", regenerate=self.seed_regeneration())

        self.assertEqual(self.remote_file("index.html"), "regenerated office")
        self.assertEqual(self.remote_file("scripts/run_office_sync.py"), "# new parser")
        self.assertEqual(self.remote_file("README.md"), "concurrent notes")

    def test_regeneration_is_attempted_only_once(self):
        self.write(self.repo, "index.html", "stale generated office\n")
        self.upstream_change("index.html", "newer office\n")
        original = publisher._git
        pushes = []

        def always_racing(repo, *args, **kwargs):
            if args[0] == "push" and not pushes:
                pushes.append(self.upstream_change("index.html", "newest office\n"))
            return original(repo, *args, **kwargs)

        with patch.object(publisher, "_git", side_effect=always_racing):
            with self.assertRaisesRegex(RuntimeError, "fresh run required.*index.html"):
                publisher.publish(self.repo, "office", regenerate=self.seed_regeneration())
        self.assertEqual(len(pushes), 1)
        self.assertEqual(self.remote_file("index.html"), "newest office")
        self.assertEqual(self.output.getvalue().count("SYNC_PUBLISH_REREGEN"), 1)

    def test_regeneration_failure_stops_without_pushing(self):
        self.write(self.repo, "index.html", "stale generated office\n")
        remote_before = self.upstream_change("index.html", "newer office\n")
        with self.assertRaisesRegex(RuntimeError, "Regeneration failed"):
            publisher.publish(self.repo, "office", regenerate="exit 3")
        self.assertEqual(self.head(), remote_before)
        self.assertEqual(self.remote_file("index.html"), "newer office")

    def test_regenerate_option_defaults_to_disabled(self):
        self.write(self.repo, "index.html", "stale generated office\n")
        remote_before = self.upstream_change("index.html", "newer office\n")
        with self.assertRaisesRegex(RuntimeError, "fresh run required.*index.html"):
            publisher.publish(self.repo, "office", regenerate="")
        self.assertEqual(self.head(), remote_before)
        self.assertEqual(self.remote_file("index.html"), "newer office")

    def test_missing_tracked_output_is_not_deleted(self):
        (self.repo / "data/weather.json").unlink()
        with self.assertRaisesRegex(RuntimeError, "Generated file is missing"):
            publisher.publish(self.repo, "office")
        self.assertEqual(self.head(), self.base)


class OfficeOutputsTests(unittest.TestCase):
    def test_oshiste_portal_and_teams_cache_are_published(self):
        office = publisher.OUTPUTS["office"]
        for path in ("data/idol_portal_events.json", "data/idol_teams.json",
                     "data/board.json", "data/teams_user.json",
                     "data/shop.json", "data/groupbuys.json"):
            self.assertIn(path, office)
        # 포털 12시간 캐시가 바뀌면 낡은 생성으로 보고 다시 생성한다.
        self.assertTrue(publisher._affects_generation("office", "data/idol_portal_events.json"))
        self.assertTrue(publisher._affects_generation("office", "data/idol_teams.json"))


class HelperOwnershipTests(unittest.TestCase):
    def test_workflow_mode_prevents_both_helpers_from_committing(self):
        # Load only the actual publishing helper. Secret module imports a private
        # data-building package, so importing its whole module is inappropriate.
        for filename, function in (
            ("fetch_weather.py", "push_weather"),
            ("run_secret_sync.py", "push_secret_enc"),
        ):
            with self.subTest(filename=filename):
                source = ast.parse((ROOT / "scripts" / filename).read_text(encoding="utf-8"))
                node = next(n for n in source.body if isinstance(n, ast.FunctionDef) and n.name == function)
                git_mock = Mock(side_effect=AssertionError("helper attempted an independent git operation"))
                namespace = {"os": os, "ROOT": str(ROOT), "_git": git_mock}
                module = ast.fix_missing_locations(ast.Module(body=[node], type_ignores=[]))
                exec(compile(module, filename, "exec"), namespace)
                with patch.dict(os.environ, {"GITHUB_ACTIONS": "true", "SYNC_PUBLISH_MODE": "workflow"}):
                    with redirect_stdout(io.StringIO()):
                        namespace[function]()
                git_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
