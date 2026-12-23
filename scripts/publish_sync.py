#!/usr/bin/env python3
"""Publish generated sync files without replaying generators or overwriting races.

Only the selected outputs are staged, using a temporary index based on the latest
main. Unrelated upstream changes are preserved, and a workflow-file change made
during generation is unrelated to the data (it is not a generator input). If an
output or a selected generator input changed since generation, the run stops
unless an explicit regeneration command is supplied. After a notification, an
Office UI-only race may instead carry the two generated index fields onto the
new UI without running the generator again. Office and Secret have
separate dependency lists: unrelated code changes must not reject long Secret
collections. Push races on unrelated files may be retried. Force push is never
used.
"""
from __future__ import annotations

import argparse
from contextlib import suppress
import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import tempfile
import time
from datetime import datetime
import statistics
import urllib.request


OUTPUTS = {
    "office": ("index.html", "assets/office-enc.js", ".office_sync_hash", ".office_sync_state.json", "data/weather.json", "data/revenue_state.json",
               "idol-stay.html", "data/idol_availability.json", "data/idol_events_auto.json", "data/idol_events_user.json",
               "data/idol_portal_events.json", "data/idol_teams.json",
               "data/board.json", "data/teams_user.json",
               "data/shop.json", "data/groupbuys.json"),
    "secret": ("secret_enc.json",),
}
MESSAGES = {"office": "Auto sync office sheet and weather", "secret": "Update secret_enc.json"}
FETCH_TIMEOUT_SECONDS = 25


# Explicit generator inputs prevent Office-only fixes from invalidating a long
# Secret collection and vice versa. The publisher itself is shared and always
# requires a fresh checkout after a concurrent change.
OFFICE_INPUTS = frozenset({
    "scripts/run_office_sync.py",
    "scripts/office_google_auth.py",
    "scripts/sync_board.py",
    "scripts/sync_shop.py",
    "scripts/sync_idol_stay.py",
    "scripts/office_airbnb_core.py",
    "scripts/office_cleaning_finance.py",
    "scripts/office_homecare_core.py",
    "scripts/office_real_estate_core.py",
    "scripts/office_source_health.py",
    "scripts/office_bundle.py",
    "scripts/form_regions.py",
    "scripts/fetch_weather.py",
    "scripts/sync_blog_calendar.py",
    "config/nook_listings.json",
})

SECRET_INPUTS = frozenset({
    "scripts/run_secret_sync.py",
    "scripts/secret_sync_cache.py",
    "work/secret_fetch.py",
    "work/secret_build_cards.py",
    "work/secret_cache.json",
    "work/secret_official_urls.json",
})


def _affects_generation(kind: str, path: str) -> bool:
    """True only for changed outputs or inputs consumed by this generator.

    Keep failsafe handling for new Secret work assets, while not confusing
    changes to the independent Office Python modules with Secret sources.
    """
    if path in OUTPUTS[kind] or path == "scripts/publish_sync.py":
        return True
    if kind == "office":
        return path in OFFICE_INPUTS
    if kind == "secret":
        return path in SECRET_INPUTS or path.startswith("work/secret_")
    raise ValueError("Unknown sync kind")


class StaleGeneration(RuntimeError):
    """Generation ran on an older main than the one another commit produced."""

    def __init__(self, paths, upstream):
        self.paths = list(paths)
        self.upstream = upstream
        super().__init__(
            "Sync inputs or outputs changed during generation; fresh run required: "
            + ", ".join(self.paths)
        )


def _git(repo: Path, *args: str, env=None, check=True, binary=False):
    result = subprocess.run(
        ["git", *args], cwd=repo, env=env, text=not binary,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if check and result.returncode:
        # Avoid printing authenticated remote URLs or generated business data.
        raise RuntimeError(f"git {args[0]} failed (exit {result.returncode})")
    return result


def _fetch_once(repo: Path) -> int | None:
    """Bound one read of origin/main, including Git's transport helpers on Linux."""
    with subprocess.Popen(
        ["git", "fetch", "--no-tags", "origin", "main"], cwd=repo,
        env=dict(os.environ, GIT_TERMINAL_PROMPT="0"), start_new_session=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ) as process:
        try:
            return process.wait(timeout=FETCH_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            # Give Git a chance to release locks, then stop any stuck helpers
            # in its own process group before the context reaps the leader.
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
                time.sleep(0.5)
                os.killpg(process.pid, signal.SIGKILL)
            return None


def _fetch_main(repo: Path) -> str:
    """Retry the fetch once. A previous FETCH_HEAD cannot prove freshness."""
    for attempt in (1, 2):
        status = _fetch_once(repo)
        if status == 0:
            return _git(repo, "rev-parse", "FETCH_HEAD").stdout.strip()
        reason = "timeout" if status is None else f"exit {status}"
        if attempt == 1:
            print(f"SYNC_FETCH retry ({reason})")
            time.sleep(1)
    raise RuntimeError(f"git fetch failed after 2 attempts ({reason})")


def _changed_paths(repo: Path, base: str, head: str):
    return set(filter(None, _git(repo, "diff", "--name-only", "--no-renames", "-z", base, head).stdout.split("\0")))


def _notification_attempted():
    marker = os.environ.get("SYNC_NOTIFY_ATTEMPT_MARKER", "").strip()
    return bool(marker and Path(marker).is_file())


def _office_fields(html):
    """Accept only the unambiguous split-bundle format written by office_bundle."""
    if (html.count(b"assets/office-enc.js") != 1 or html.count(b"const LAST_CHECKED") != 1
            or html.count(b"const ENC = window.MINT_OFFICE_ENC;") != 1):
        return None
    script = re.search(rb'<script src="assets/office-enc\.js\?v=([a-f0-9]{20})"></script>', html)
    stamp = re.search(rb'const LAST_CHECKED = "(\d{4}-\d\d-\d\d \d\d:\d\d JST)";', html)
    if not script or not stamp:
        return None
    try:
        datetime.strptime(stamp[1].decode("ascii"), "%Y-%m-%d %H:%M JST")
    except ValueError:
        return None
    return script[0], stamp[0], script[1]


def _office_ui_overlay(repo, base, upstream):
    """Prove the runner changed only the bundle fields and upstream changed neither."""
    for path in ("index.html", ".office_sync_hash", "assets/office-enc.js"):
        if not (repo / path).is_file() or (repo / path).is_symlink():
            return None
    if not _git(repo, "ls-tree", upstream, "--", "index.html").stdout.startswith("100644 blob "):
        return None
    original = _git(repo, "cat-file", "blob", f"{base}:index.html", binary=True).stdout
    latest = _git(repo, "cat-file", "blob", f"{upstream}:index.html", binary=True).stdout
    generated = (repo / "index.html").read_bytes()
    old, new = _office_fields(original), _office_fields(generated)
    if not old or not new or _office_fields(latest) != old or new[1] < old[1]:
        return None
    digest = (repo / ".office_sync_hash").read_bytes().strip()
    if not re.fullmatch(rb"[a-f0-9]{64}", digest) or new[2] != digest[:20]:
        return None
    with (repo / "assets/office-enc.js").open("rb") as cipher:
        if not cipher.read(32).startswith(b"window.MINT_OFFICE_ENC = {"):
            return None
    # The generator already verified its encrypted output before notification
    # recovery. A new revision still requires an accompanying changed asset.
    if new[2] != old[2] and _git(
            repo, "diff", "--quiet", base, "--", "assets/office-enc.js", check=False).returncode != 1:
        return None

    def apply(html):
        return html.replace(old[0], new[0], 1).replace(old[1], new[1], 1)

    return apply(latest) if apply(original) == generated else None


def _sync_to_upstream(repo: Path, upstream: str):
    """Move the runner's worktree to the newest main without touching the remote.

    The runner makes no local commits, so resetting to upstream only discards the
    now-stale generated files; the regeneration command recreates them from the
    newest main. Untracked local caches (e.g. work/) stay in place, and nothing is
    ever force-pushed.
    """
    _git(repo, "reset", "--hard", upstream)


def _regenerate(repo: Path, command: str):
    print("SYNC_PUBLISH_REGENERATE " + command)
    result = subprocess.run(
        command, cwd=repo, shell=True, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    tail = "\n".join(result.stdout.strip().splitlines()[-5:])
    if result.returncode:
        raise RuntimeError(f"Regeneration failed (exit {result.returncode})" + (f": {tail}" if tail else ""))



ACTIVE_PAGES_STATES = {"queued", "pending", "waiting", "requested", "in_progress"}
PAGES_DISCOVERY_GRACE = 45


def _pages_runs(repo_name, token):
    req = urllib.request.Request(
        "https://api.github.com/repos/" + repo_name + "/actions/runs?branch=main&per_page=100",
        headers={"Authorization": "Bearer " + token,
                 "Accept": "application/vnd.github+json",
                 "User-Agent": "mint-office-publish"})
    with urllib.request.urlopen(req, timeout=5) as response:
        runs = json.loads(response.read().decode("utf-8"))["workflow_runs"]
    return [run for run in runs
            if str(run.get("name", "")).lower() == "pages build and deployment"
            and run.get("head_branch", "main") == "main"]


def _pages_active(repo_name, token):
    return any(run.get("status") in ACTIVE_PAGES_STATES for run in _pages_runs(repo_name, token))


def pages_wait_budget(runs):
    """Adapt the shared publisher gate to actual recent successful durations."""
    durations = []
    for run in runs:
        if run.get("status") != "completed" or run.get("conclusion") != "success":
            continue
        try:
            first = datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))
            last = datetime.fromisoformat(run["updated_at"].replace("Z", "+00:00"))
            elapsed = (last - first).total_seconds()
            if 0 < elapsed <= 900:
                durations.append(elapsed)
        except (KeyError, ValueError, TypeError):
            continue
        if len(durations) >= 8:
            break
    return max(60, min(150, int(statistics.median(durations) * 1.5 + 15))) if durations else 90


def pages_block_reason(runs, upstream_sha, upstream_age):
    if any(r.get("status") in ACTIVE_PAGES_STATES for r in runs):
        return "active_deployment"
    # GitHub may not list the next Pages run immediately after a push.
    # Don't start another generated commit in that discovery race.
    known = any(r.get("head_sha") == upstream_sha for r in runs)
    if upstream_sha and not known and upstream_age is not None and 0 <= upstream_age < PAGES_DISCOVERY_GRACE:
        return "awaiting_deployment_registration"
    return ""


def wait_for_pages(max_wait=None, upstream_sha=None, upstream_age=None):
    """One bounded pre-push gate shared by Office and Secret publishers.

    Protect active deployments and the initial discovery window. Adaptive
    waiting is capped so a Pages outage cannot stop source updates forever.
    External code pushes can still race; Git's fast-forward check is retained.
    """
    token = os.environ.get("SYNC_PAGES_TOKEN", "").strip()
    repo_name = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not token or not repo_name:
        return
    started = time.monotonic()
    try:
        if not upstream_sha:
            # Backward compatible direct callers without a commit identity.
            deadline = started + (45 if max_wait is None else max(0, max_wait))
            while _pages_active(repo_name, token):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    print("SYNC_PAGES_WAIT timeout_proceed")
                    return
                time.sleep(min(5, remaining))
            print("SYNC_PAGES_WAIT clear")
            return
        runs = _pages_runs(repo_name, token)
        budget = pages_wait_budget(runs) if max_wait is None else max(0, max_wait)
        deadline = started + budget
        print("SYNC_PAGES_GATE budget_seconds=%d" % budget)
        interval = 3
        while True:
            elapsed = time.monotonic() - started
            age = upstream_age + elapsed if upstream_age is not None else None
            reason = pages_block_reason(runs, upstream_sha, age)
            if not reason:
                print("SYNC_PAGES_WAIT clear")
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                print("SYNC_PAGES_WAIT timeout_proceed reason=" + reason)
                return
            print("SYNC_PAGES_WAIT " + reason)
            time.sleep(min(interval, remaining))
            interval = min(10, interval + 2)
            runs = _pages_runs(repo_name, token)
    except Exception as exc:
        print("SYNC_PAGES_WAIT unavailable", type(exc).__name__)


def _publish_generation(repo: Path, kind: str, attempts: int):
    outputs = OUTPUTS[kind]
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    selected = []
    for path in outputs:
        if (repo / path).is_file():
            selected.append(path)
        elif _git(repo, "cat-file", "-e", f"{base}:{path}", check=False).returncode == 0:
            raise RuntimeError(f"Generated file is missing: {path}")
    if not selected:
        raise RuntimeError("No generated sync files were found")

    for attempt in range(1, attempts + 1):
        upstream = _fetch_main(repo)
        if _git(repo, "merge-base", "--is-ancestor", base, upstream, check=False).returncode:
            raise RuntimeError("main no longer descends from the generation commit; regenerate from current main")
        changed = _changed_paths(repo, base, upstream)
        # 생성 결과에 영향을 주는 것만 막는다. 워크플로 파일(.github/workflows/)은
        # 데이터를 만드는 데 쓰이지 않아, 생성 중에 올라와도 최신 main 위에 그대로 올리면 된다.
        unsafe = sorted(path for path in changed if _affects_generation(kind, path))
        overlay = None
        if kind == "office" and unsafe == ["index.html"] and _notification_attempted():
            overlay = _office_ui_overlay(repo, base, upstream)
        if unsafe and overlay is None:
            # Another commit touched what this generation was made from, so the
            # generated files may be stale. The caller regenerates from this
            # newest main (or fails, leaving the data for the next fresh run).
            raise StaleGeneration(unsafe, upstream)

        # A separate index preserves both unrelated upstream changes and the
        # current worktree/index, including local caches written by generators.
        with tempfile.TemporaryDirectory(prefix="sync-publish-") as temporary:
            env = os.environ.copy()
            env["GIT_INDEX_FILE"] = str(Path(temporary) / "index")
            _git(repo, "read-tree", upstream, env=env)
            _git(repo, "add", "--", *selected, env=env)
            if overlay is not None:
                # Never rewrite the worktree. A push race must recheck against
                # the original generated file and the next upstream revision.
                merged = Path(temporary) / "index.html"
                merged.write_bytes(overlay)
                blob = _git(repo, "hash-object", "-w", "--", str(merged)).stdout.strip()
                _git(repo, "update-index", "--cacheinfo", f"100644,{blob},index.html", env=env)
                print("SYNC_RECOVERY preserved_upstream_office_ui")
            tree = _git(repo, "write-tree", env=env).stdout.strip()
            if tree == _git(repo, "rev-parse", f"{upstream}^{{tree}}").stdout.strip():
                print("SYNC_PUBLISH no_changes")
                return None
            commit = _git(
                repo, "-c", "user.name=github-actions[bot]",
                "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                "commit-tree", tree, "-p", upstream, "-m", MESSAGES[kind],
            ).stdout.strip()
        # Both workflows use the same concurrency group and the same gate.
        # Derive age from the actual upstream commit, not generation start.
        upstream_age = None
        if os.environ.get("SYNC_PAGES_TOKEN"):
            try:
                upstream_age = max(0, time.time() - int(_git(repo, "show", "-s", "--format=%ct", upstream).stdout.strip()))
            except (TypeError, ValueError, RuntimeError):
                pass
        wait_for_pages(upstream_sha=upstream, upstream_age=upstream_age)
        pushed = _git(repo, "push", "origin", f"{commit}:refs/heads/main", check=False)
        if pushed.returncode == 0:
            print(f"SYNC_PUBLISH success commit={commit} attempt={attempt}")
            return commit
        print(f"SYNC_PUBLISH retry attempt={attempt}")
    raise RuntimeError(f"Sync publish failed after {attempts} attempts; generated data was not force-pushed")


def publish(repo: Path, kind: str, attempts: int = 3, regenerate: str = "", regeneration_attempts: int = 2):
    """Publish generated files; on a stale generation, regenerate from newest main once.

    attempts counts push attempts for unrelated races; regeneration_attempts counts
    full generate-and-publish passes (1 = never regenerate, publish only what exists).
    """
    repo = Path(repo)
    for generation in range(1, max(1, regeneration_attempts) + 1):
        try:
            return _publish_generation(repo, kind, attempts)
        except StaleGeneration as stale:
            if _notification_attempted():
                print("SYNC_RECOVERY blocked_notification_replay")
                raise RuntimeError(str(stale)) from None
            if generation >= regeneration_attempts or not regenerate:
                raise RuntimeError(str(stale)) from None
            print(
                "SYNC_PUBLISH_REREGEN attempt=%d paths=%s"
                % (generation, ",".join(stale.paths))
            )
            _sync_to_upstream(repo, stale.upstream)
            _regenerate(repo, regenerate)
    raise RuntimeError("Sync publish ended without a result; generated data was not force-pushed")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=OUTPUTS)
    parser.add_argument(
        "--regenerate",
        default=os.environ.get("SYNC_REGENERATE", "").strip(),
        help="command that rebuilds the generated files from the current worktree",
    )
    options = parser.parse_args(argv)
    command = options.regenerate.strip()
    if command and shlex.split(command, posix=True) == ["python3", "scripts/publish_sync.py", options.kind]:
        command = ""  # never re-run the publisher itself
    try:
        publish(
            Path(__file__).resolve().parent.parent, options.kind,
            regenerate=command,
            regeneration_attempts=2 if command else 1,
        )
    except RuntimeError as error:
        print(f"SYNC_PUBLISH_FAILED {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
