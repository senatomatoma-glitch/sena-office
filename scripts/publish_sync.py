#!/usr/bin/env python3
"""Publish generated sync files without replaying generators or overwriting races.

Only the selected outputs are staged, using a temporary index based on the latest
main. Unrelated upstream changes are preserved, and a workflow-file change made
during generation is unrelated to the data (it is not a generator input). If an
output or a selected generator input changed since generation, the run stops
unless an explicit regeneration command is supplied. Office and Secret have
separate dependency lists: unrelated code changes must not reject long Secret
collections. Push races on unrelated files may be retried. Force push is never
used.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import time
import urllib.request


OUTPUTS = {
    "office": ("index.html", "assets/office-enc.js", ".office_sync_hash", ".office_sync_state.json", "data/weather.json"),
    "secret": ("secret_enc.json",),
}
MESSAGES = {"office": "Auto sync office sheet and weather", "secret": "Update secret_enc.json"}


# Explicit generator inputs prevent Office-only fixes from invalidating a long
# Secret collection and vice versa. The publisher itself is shared and always
# requires a fresh checkout after a concurrent change.
OFFICE_INPUTS = frozenset({
    "scripts/run_office_sync.py",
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


def _git(repo: Path, *args: str, env=None, check=True):
    result = subprocess.run(
        ["git", *args], cwd=repo, env=env, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if check and result.returncode:
        # Avoid printing authenticated remote URLs or generated business data.
        raise RuntimeError(f"git {args[0]} failed (exit {result.returncode})")
    return result


def _changed_paths(repo: Path, base: str, head: str):
    return set(filter(None, _git(repo, "diff", "--name-only", "--no-renames", "-z", base, head).stdout.split("\0")))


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



def _pages_active(repo_name, token):
    req = urllib.request.Request(
        "https://api.github.com/repos/" + repo_name + "/actions/runs?branch=main&per_page=30",
        headers={"Authorization": "Bearer " + token,
                 "Accept": "application/vnd.github+json",
                 "User-Agent": "mint-office-publish"})
    with urllib.request.urlopen(req, timeout=5) as response:
        runs = json.loads(response.read().decode("utf-8"))["workflow_runs"]
    return any(str(run.get("name", "")).lower() == "pages build and deployment"
               and run.get("status") in {"queued", "pending", "waiting", "requested", "in_progress"}
               for run in runs)


def wait_for_pages(max_wait=45):
    """Reduce overlapping auto-Pages deployments before a real data push.

    The shared publish concurrency group serializes the sync jobs, not the
    built-in Pages workflow. Wait only when it is actually active. This is
    bounded and fail-open: publishing business data remains the priority.
    """
    token = os.environ.get("SYNC_PAGES_TOKEN", "").strip()
    repo_name = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not token or not repo_name:
        return
    deadline = time.monotonic() + max(0, max_wait)
    try:
        while _pages_active(repo_name, token):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                print("SYNC_PAGES_WAIT timeout_proceed")
                return
            print("SYNC_PAGES_WAIT active_deployment")
            time.sleep(min(5, remaining))
        print("SYNC_PAGES_WAIT clear")
    except Exception as exc:
        # Never expose authenticated request URLs or block a valid sync.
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
        _git(repo, "fetch", "--no-tags", "origin", "main")
        upstream = _git(repo, "rev-parse", "FETCH_HEAD").stdout.strip()
        if _git(repo, "merge-base", "--is-ancestor", base, upstream, check=False).returncode:
            raise RuntimeError("main no longer descends from the generation commit; regenerate from current main")
        changed = _changed_paths(repo, base, upstream)
        # 생성 결과에 영향을 주는 것만 막는다. 워크플로 파일(.github/workflows/)은
        # 데이터를 만드는 데 쓰이지 않아, 생성 중에 올라와도 최신 main 위에 그대로 올리면 된다.
        unsafe = sorted(path for path in changed if _affects_generation(kind, path))
        if unsafe:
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
            tree = _git(repo, "write-tree", env=env).stdout.strip()
            if tree == _git(repo, "rev-parse", f"{upstream}^{{tree}}").stdout.strip():
                print("SYNC_PUBLISH no_changes")
                return None
            commit = _git(
                repo, "-c", "user.name=github-actions[bot]",
                "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                "commit-tree", tree, "-p", upstream, "-m", MESSAGES[kind],
            ).stdout.strip()
        wait_for_pages()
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
            marker = os.environ.get("SYNC_NOTIFY_ATTEMPT_MARKER", "").strip()
            if marker and Path(marker).is_file():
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
