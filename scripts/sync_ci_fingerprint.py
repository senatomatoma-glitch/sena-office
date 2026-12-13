"""Fingerprint only checked-in code/test inputs, not encrypted generated data."""
import hashlib
import importlib.metadata
import os
from pathlib import Path
import re
import subprocess
import sys


def normalized_html(raw):
    raw = re.sub(rb"assets/office-enc\.js\?v=[a-f0-9]+", b"assets/office-enc.js?v=GENERATED", raw)
    return re.sub(rb'const LAST_CHECKED = "[^"]*";', b'const LAST_CHECKED = "GENERATED";', raw)


def included(name):
    if name in {"index.html", "living.html"}:
        return True
    if name.startswith(("scripts/", "tests/", "config/", ".github/workflows/")):
        return True
    if name.startswith("assets/") or name.startswith("game/"):
        return name.endswith((".js", ".css", ".cjs", ".html")) and name != "assets/office-enc.js"
    return name in {"work/secret_fetch.py", "work/secret_build_cards.py",
                    "work/secret_cache.json", "work/secret_official_urls.json"}


def fingerprint(root):
    names = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).decode().split("\0")
    digest = hashlib.sha256()
    for name in sorted(set(n for n in names if n and included(n))):
        raw = (Path(root) / name).read_bytes()
        if name == "index.html":
            raw = normalized_html(raw)
        digest.update(name.encode() + b"\0" + hashlib.sha256(raw).digest())
    digest.update(sys.version.encode())
    for dep in ("cryptography", "pillow"):
        digest.update((dep + "=" + importlib.metadata.version(dep)).encode())
    digest.update(subprocess.check_output(["node", "--version"], cwd=root))
    return digest.hexdigest()


def main():
    root = Path(__file__).resolve().parents[1]
    value = fingerprint(root)
    print("SYNC_CI_FINGERPRINT " + value)
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write("fingerprint=" + value + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
