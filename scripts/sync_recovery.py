"""Recover stale Secret Sync without competing with an active publish.

The scheduled guard remains a fallback. Trusted main-branch Office completions
also wake the guard, independently of Secret's cron. No raw data is read.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from check_sync_freshness import _load_runs, _latest, _ago_minutes, _emit_output

WORKFLOW = "secret-sync.yml"
ACTIVE = {"queued", "in_progress", "waiting", "pending", "requested"}
STALE_MIN = 20
COOLDOWN_MIN = 15
STALL_MIN = 30


def recovery_plan(runs, now):
    """Return a reason, not a claim that a dispatch completed successfully."""
    runs = [r for r in runs if r.get("head_branch") == "main"]
    success = _latest(runs, lambda r: r.get("status") == "completed"
                      and r.get("conclusion") == "success", "updated_at")
    request = _latest(runs, lambda r: True)
    success_age, request_age = _ago_minutes(success, now), _ago_minutes(request, now)
    active = [r for r in runs if r.get("status") in ACTIVE]
    if active:
        # Check every active run, not just the most recent one.
        stalled = any((_ago_minutes(_latest([r], lambda x: True), now) or 0) >= STALL_MIN
                      for r in active)
        return "active_stalled" if stalled else "active_wait"
    if success_age is not None and success_age < STALE_MIN:
        return "fresh"
    if request_age is not None and request_age < COOLDOWN_MIN:
        return "cooldown"
    return "dispatch"


def dispatch_secret(repo, token):
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/actions/workflows/{WORKFLOW}/dispatches",
        data=json.dumps({"ref": "main"}).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}",
                 "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json",
                 "X-GitHub-Api-Version": "2022-11-28",
                 "User-Agent": "mint-office-sync-recovery"},
        method="POST")
    # Do not blindly retry POST after an ambiguous timeout: the next guard
    # observes the run list first.
    with urllib.request.urlopen(req, timeout=20) as response:
        if response.status not in (200, 201, 204):
            raise RuntimeError("dispatch_not_accepted")


def main():
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GH_TOKEN", "")
    if not repo or not token:
        _emit_output("SECRET_RECOVERY API_CONFIGURATION_MISSING")
        return 1
    try:
        plan = recovery_plan(_load_runs(repo, WORKFLOW), datetime.now(timezone.utc))
        if plan == "dispatch":
            # Re-read immediately before requesting to reduce cron/guard races.
            plan = recovery_plan(_load_runs(repo, WORKFLOW), datetime.now(timezone.utc))
            if plan == "dispatch":
                dispatch_secret(repo, token)
                _emit_output("SECRET_RECOVERY DISPATCH_ACCEPTED; completion not yet verified")
                return 0
        _emit_output("SECRET_RECOVERY " + plan.upper())
        return 0
    except Exception as exc:
        # Never print exception bodies, request headers or credentials.
        _emit_output("SECRET_RECOVERY API_ERROR " + type(exc).__name__)
        return 1


if __name__ == "__main__":
    sys.exit(main())
