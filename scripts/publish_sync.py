#!/usr/bin/env python3
"""Publish generated sync files without replaying generators or overwriting races.

Only the selected outputs are staged, using a temporary index based on the latest
main. Unrelated upstream changes are preserved. If an output or a generator input
changed since generation, stop and let the next fresh run regenerate it. A push
race on unrelated files may be retried; a force push is never used.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import tempfile


OUTPUTS = {
    "office": ("index.html", ".office_sync_hash", ".office_sync_state.json", "data/weather.json"),
    "secret": ("secret_enc.json",),
}
MESSAGES = {"office": "Auto sync office sheet and weather", "secret": "Update secret_enc.json"}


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


def publish(repo: Path, kind: str, attempts: int = 3):
    repo = Path(repo)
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
        unsafe = sorted(path for path in changed if (
            path in outputs
            or path.startswith(("scripts/", "config/", ".github/workflows/"))
            or (kind == "secret" and path.startswith("work/"))
        ))
        if unsafe:
            raise RuntimeError("Sync inputs or outputs changed during generation; fresh run required: " + ", ".join(unsafe))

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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=OUTPUTS)
    options = parser.parse_args(argv)
    try:
        publish(Path(__file__).resolve().parent.parent, options.kind)
    except RuntimeError as error:
        print(f"SYNC_PUBLISH_FAILED {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
