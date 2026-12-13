#!/usr/bin/env python3
"""Publish generated sync files without replaying generators or overwriting races.

Only the selected outputs are staged, using a temporary index based on the latest
main. Unrelated upstream changes are preserved, and a workflow-file change made
during generation is unrelated to the data (it is not a generator input). If an
output or a real generator input (scripts/, config/, secret work/) changed since
generation, the run is regenerated from the newest main and tried again (once,
when a regeneration command is given through --regenerate); if it still changes,
stop and let the next fresh run regenerate it. A push race on unrelated files may
be retried; a force push is never used.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shlex
import subprocess
import tempfile


OUTPUTS = {
    "office": ("index.html", "assets/office-enc.js", ".office_sync_hash", ".office_sync_state.json", "data/weather.json"),
    "secret": ("secret_enc.json",),
}
MESSAGES = {"office": "Auto sync office sheet and weather", "secret": "Update secret_enc.json"}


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
        unsafe = sorted(path for path in changed if (
            path in outputs
            or path.startswith(("scripts/", "config/"))
            or (kind == "secret" and path.startswith("work/"))
        ))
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
