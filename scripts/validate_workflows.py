#!/usr/bin/env python3
"""Validate GitHub Actions workflows with pinned actionlint, without ignoring errors."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
QUEUE_EXTENSION_WORKFLOWS = {"office-sync.yml", "secret-sync.yml"}


def normalize_known_queue_extension(text, filename):
    """Older lint schemas may not know the repository's queue:max extension.

    Validate exactly the two existing top-level shared-publisher groups. Only
    comment out that extension in the temporary lint copy; no other key,
    expression or source file is modified or ignored.
    """
    lines = text.splitlines(keepends=True)
    found = [i for i, line in enumerate(lines) if re.match(r"^\s*queue\s*:", line)]
    if not found:
        return text
    if filename not in QUEUE_EXTENSION_WORKFLOWS or len(found) != 1:
        raise ValueError("Unexpected workflow queue configuration: " + filename)
    i = found[0]
    if lines[i].strip() != "queue: max" or not lines[i].startswith("  queue:"):
        raise ValueError("Invalid known queue extension: " + filename)
    top = max((j for j in range(i) if re.match(r"^[^\s#]", lines[j])), default=-1)
    block = "".join(lines[top:i+1])
    if (top < 0 or lines[top].strip() != "concurrency:"
            or "  group: sena-office-main-publish\n" not in block
            or "  cancel-in-progress: false\n" not in block):
        raise ValueError("Unsafe publisher concurrency configuration: " + filename)
    lines[i] = "  # queue: max (validated repository extension)\n"
    return "".join(lines)


def lint_all(actionlint, root=ROOT):
    workflow_dir = Path(root) / ".github" / "workflows"
    files = sorted([*workflow_dir.glob("*.yml"), *workflow_dir.glob("*.yaml")])
    if not files:
        raise RuntimeError("No workflow YAML files found")
    with tempfile.TemporaryDirectory(prefix="office-workflow-lint-") as tmp:
        lint_paths = []
        for path in files:
            dest = Path(tmp) / path.name
            dest.write_text(normalize_known_queue_extension(path.read_text(encoding="utf-8"), path.name),
                            encoding="utf-8")
            lint_paths.append(str(dest))
        # No suppression of syntax, context availability, action input or
        # security diagnostics. Shell/Python style tools are separate.
        subprocess.run([str(actionlint), "-shellcheck=", "-pyflakes=", *lint_paths],
                       cwd=root, check=True)
    print("WORKFLOW_LINT verified files=%d" % len(files))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--actionlint", required=True)
    args = parser.parse_args()
    lint_all(args.actionlint)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
