#!/usr/bin/env python3
"""Read-only public deployment integrity and isolated Chromium rendering.

Never log credentials, decrypted business data, screenshots, or browser traces.
The browser receives deployed bytes through a local route; all external network
requests are denied so production credentials cannot leave the test process.
"""
import argparse
import json
import mimetypes
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import time
from datetime import datetime, timezone
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
REPO = "senatomatoma-glitch/sena-office"
BASE = "https://senatomatoma-glitch.github.io/sena-office/"
ASSETS = ("index.html", "assets/office-enc.js", "secret_enc.json",
          "assets/sync-status.js", "assets/mint-ux.js", "assets/mint-privacy.js",
          "assets/clean-copy.js", "assets/mint-oss.js", "game/team-care.js",
          "assets/mint-ux.css", "assets/mint-oss.css", "assets/mint-privacy.css",
          "game/team-care.css", "data/weather.json")


class DeploymentSuperseded(RuntimeError):
    pass


class DeploymentPending(RuntimeError):
    """A required revision is not live yet, but the 30-minute limit is not exceeded."""

    def __init__(self, required_sha, deployed_sha, age_seconds):
        super().__init__("required revision has not deployed yet")
        self.required_sha = required_sha
        self.deployed_sha = deployed_sha
        self.age_seconds = age_seconds


DEPLOY_DELAY_SECONDS = 30 * 60


def valid_sha(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) is not None


def api_json(path):
    token = os.environ.get("GH_TOKEN")
    return json.loads(request("https://api.github.com/repos/" + REPO + path, token))


def main_head():
    value = api_json("/git/ref/heads/main")["object"]["sha"]
    if not valid_sha(value):
        raise RuntimeError("INVALID_MAIN_SHA")
    return value


def contains_revision(candidate, required):
    if not (valid_sha(candidate) and valid_sha(required)):
        return False
    if candidate == required:
        return True
    result = api_json("/compare/" + required + "..." + candidate + "?per_page=1")
    return (result.get("status") == "ahead"
            and (result.get("merge_base_commit") or {}).get("sha") == required)


def write_output(name, value):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"{name}={value}\n")


def oldest_unpublished_age(deployed_sha, required_sha, now=None):
    """Measure lag from the oldest missing commit, not the latest moving head.

    GitHub's compare endpoint returns commits in chronological order. The
    first page with one commit establishes the start of the missing history.
    A diverged history, missing evidence or implausible clock is not normal.
    """
    if not (valid_sha(deployed_sha) and valid_sha(required_sha)):
        raise RuntimeError("INVALID_DEPLOY_LAG_SHA")
    comparison = api_json("/compare/" + deployed_sha + "..." + required_sha + "?per_page=1&page=1")
    if (comparison.get("status") != "ahead"
            or (comparison.get("merge_base_commit") or {}).get("sha") != deployed_sha
            or not comparison.get("commits")):
        raise RuntimeError("DEPLOY_LAG_EVIDENCE_UNAVAILABLE")
    first = comparison["commits"][0]
    stamp = ((first.get("commit") or {}).get("committer") or {}).get("date")
    try:
        committed = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        if committed.tzinfo is None:
            raise ValueError("missing timezone")
        age = ((now or datetime.now(timezone.utc)) - committed).total_seconds()
        if age < -60:
            raise ValueError("future timestamp")
        return max(0.0, age)
    except (ValueError, TypeError, OverflowError):
        raise RuntimeError("DEPLOY_LAG_TIMESTAMP_UNAVAILABLE") from None


def plan_deployment(required=None, attempts=12):
    # Capture the minimum acceptable revision at start. In particular, a push
    # event must never certify the previous deployment as its own success.
    head = main_head()
    if required:
        if not valid_sha(required) or not contains_revision(head, required):
            raise RuntimeError("EXPECTED_REVISION_NOT_IN_MAIN")
    required = head
    for attempt in range(attempts):
        run = latest_pages()
        if contains_revision(run["head_sha"], required):
            print("DEPLOY_PLAN required=%s target=%s pages_run=%s" %
                  (required, run["head_sha"], run["id"]))
            return run
        print("DEPLOY_PLAN waiting_for_required_revision")
        if attempt + 1 < attempts:
            time.sleep(8)
    # A normal publication race is not a browser failure. Recheck the
    # latest completed deployment one last time, then classify the actual lag.
    run = latest_pages()
    if contains_revision(run["head_sha"], required):
        print("DEPLOY_PLAN required=%s target=%s pages_run=%s" %
              (required, run["head_sha"], run["id"]))
        return run
    age = oldest_unpublished_age(run["head_sha"], required)
    if age < DEPLOY_DELAY_SECONDS:
        raise DeploymentPending(required, run["head_sha"], age)
    print("DEPLOY_PLAN overdue oldest_unpublished_seconds=%d" % age)
    raise RuntimeError("REQUIRED_REVISION_NOT_DEPLOYED_OVER_30M")


def request(url, token=None):
    headers = {"User-Agent": "MINT-deployment-verifier/1", "Cache-Control": "no-cache"}
    if token:
        headers["Authorization"] = "Bearer " + token
        headers["Accept"] = "application/vnd.github+json"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as response:
        return response.read()


def latest_pages():
    token = os.environ.get("GH_TOKEN")
    url = "https://api.github.com/repos/" + REPO + "/actions/runs?branch=main&per_page=100"
    runs = json.loads(request(url, token))["workflow_runs"]
    successful = [r for r in runs if r.get("head_branch") == "main"
                  and r.get("name", "").lower() == "pages build and deployment"
                  and r.get("status") == "completed" and r.get("conclusion") == "success"]
    if not successful:
        raise RuntimeError("NO_SUCCESSFUL_PAGES_RUN")
    latest = max(successful, key=lambda r: (r.get("updated_at", ""), r["id"]))
    if not valid_sha(latest.get("head_sha")):
        raise RuntimeError("INVALID_PAGES_SHA")
    return latest


def git_bytes(sha, path):
    return subprocess.check_output(["git", "show", sha + ":" + path], cwd=ROOT,
                                   stderr=subprocess.DEVNULL)


def load_revision(sha):
    subprocess.run(["git", "fetch", "--no-tags", "--depth=1", "origin", sha],
                   cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)


def same_target(run, target_sha, target_run):
    return run["head_sha"] == target_sha and str(run["id"]) == str(target_run)


def require_current_target(target_sha, target_run):
    if not same_target(latest_pages(), target_sha, target_run):
        raise DeploymentSuperseded("target replaced by a newer successful deployment")


def live_asset(sha, path):
    return request(BASE + path + "?deploy_verify=" + sha[:12])


def verify_assets(target_sha, target_run, attempts=5):
    if not valid_sha(target_sha) or not str(target_run).isdigit():
        raise RuntimeError("MISSING_EXACT_DEPLOY_TARGET")
    load_revision(target_sha)
    for attempt in range(attempts):
        run = latest_pages()
        if not same_target(run, target_sha, target_run):
            raise DeploymentSuperseded("target changed before verification")
        matched = {}
        for path in ASSETS:
            try:
                actual = live_asset(target_sha, path)
                if actual != git_bytes(target_sha, path):
                    print("DEPLOY_ASSET_PENDING", path)
                    break
                matched[path] = actual
            except Exception as exc:
                print("DEPLOY_ASSET_UNAVAILABLE", path, type(exc).__name__)
                break
        require_current_target(target_sha, target_run)
        if len(matched) == len(ASSETS):
            print("DEPLOY_ASSETS verified run=%s commit=%s count=%s" %
                  (run["id"], target_sha, len(matched)))
            return run, matched
        if attempt + 1 < attempts:
            time.sleep(7)
    raise RuntimeError("DEPLOY_ASSET_MISMATCH")


def verify_final_anchor(target_sha, target_run, assets):
    require_current_target(target_sha, target_run)
    for path in ("index.html", "assets/office-enc.js", "secret_enc.json"):
        if live_asset(target_sha, path) != assets[path]:
            require_current_target(target_sha, target_run)
            raise RuntimeError("FINAL_DEPLOY_ASSET_MISMATCH")
    require_current_target(target_sha, target_run)


def safe_asset_path(url):
    parsed = urllib.parse.urlsplit(url)
    origin = urllib.parse.urlsplit(BASE)
    if parsed.scheme != origin.scheme or parsed.netloc != origin.netloc:
        return None
    if not parsed.path.startswith(origin.path):
        return None
    name = urllib.parse.unquote(parsed.path[len(origin.path):]) or "index.html"
    if any(part in {"", ".", ".."} for part in name.split("/")) or "\\" in name:
        return None
    if PurePosixPath(name).suffix.lower() not in {
        ".html", ".js", ".css", ".json", ".png", ".jpg", ".jpeg", ".webp",
        ".svg", ".gif", ".woff", ".woff2", ".mp3", ".wav", ".mp4", ".ico"
    }:
        return None
    # Hidden source files and non-site data directories are never exposed.
    if any(part.startswith(".") for part in name.split("/")) or name.startswith(("work/", "scripts/", "tests/")):
        return None
    return name


def browser_smoke(run, assets, pin, secret_pin):
    from playwright.sync_api import sync_playwright
    sha = run["head_sha"]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            for viewport in ({"width": 390, "height": 844}, {"width": 1280, "height": 900}):
                context = browser.new_context(viewport=viewport, service_workers="block")
                errors = []
                route_errors = []
                def route_asset(route):
                    path = safe_asset_path(route.request.url)
                    if route.request.method != "GET" or not path:
                        route.abort()
                        return
                    try:
                        if route.request.resource_type in {"media", "image", "font"}:
                            route.abort()
                            return
                        body = assets.get(path)
                        if body is None:
                            body = git_bytes(sha, path)
                            if PurePosixPath(path).suffix.lower() in {".js", ".css", ".json", ".html"}:
                                if live_asset(sha, path) != body:
                                    route_errors.append(path)
                                    route.abort()
                                    return
                                assets[path] = body
                        route.fulfill(status=200, body=body,
                                      content_type=mimetypes.guess_type(path)[0] or "application/octet-stream")
                    except Exception:
                        if PurePosixPath(path).suffix.lower() in {".js", ".css", ".html"}:
                            route_errors.append(path)
                        route.abort()
                context.route("**/*", route_asset)
                if hasattr(context, "route_web_socket"):
                    context.route_web_socket("**/*", lambda ws: ws.close())
                page = context.new_page()
                page.on("pageerror", lambda _error: errors.append(1))
                page.goto(BASE, wait_until="domcontentloaded", timeout=30000)
                if not pin:
                    raise RuntimeError("OFFICE_PIN_UNAVAILABLE")
                # No real secrets in locators, command-line args or output.
                page.evaluate("""async value => {
                    document.getElementById('remember-chk').checked = false;
                    await unlock(value);
                }""", pin)
                page.locator("#app.unlocked").wait_for(state="visible", timeout=20000)
                if page.locator("#err-msg").inner_text().strip():
                    raise RuntimeError("OFFICE_UNLOCK_ERROR")
                page.locator("#source-health-panel").wait_for(state="visible", timeout=10000)
                # Verify actual rendered content, not only the existence of
                # an empty container. Return booleans only, never business data.
                tabs = {"queue": "#queue-summary", "realestate": "#real-estate-board",
                        "airbnb": "#goal-board", "clean": "#clean-summary", "homecare": "#hc-board"}
                for tab, selector in tabs.items():
                    page.locator('button[data-tab="' + tab + '"]').click(timeout=10000)
                    page.locator("#tab-" + tab).wait_for(state="visible", timeout=10000)
                    if not page.locator(selector).inner_text().strip():
                        raise RuntimeError("BUSINESS_CARD_NOT_RENDERED_" + tab)
                if not page.evaluate("""() => {
                    const total = document.querySelector('#queue-summary .qs-top b');
                    return Boolean(total && total.textContent.includes('총 ' + DATA.tickets.length + '건'));
                }"""):
                    raise RuntimeError("QUEUE_PROJECTION_UI_MISMATCH")
                if page.locator("#precision-audit-panel").count():
                    if not page.locator("#precision-audit-body").text_content().strip():
                        raise RuntimeError("PRECISION_PANEL_EMPTY")
                if errors or route_errors:
                    raise RuntimeError("BROWSER_OR_DEPENDENCY_ERROR")
                if not secret_pin:
                    raise RuntimeError("SECRET_PIN_UNAVAILABLE")
                if secret_pin:
                    # Verify decryption and a rendered view without sending or logging data.
                    page.locator("#secret-leaf").click(timeout=10000)
                    page.evaluate("""async value => {
                        const input = document.getElementById('sec-pin');
                        input.value = value;
                        try { await unlockSecret(); } finally { input.value = ''; }
                    }""", secret_pin)
                    page.locator("#secret-view").wait_for(state="visible", timeout=15000)
                    if page.locator("#sec-err").inner_text().strip() or errors or route_errors:
                        raise RuntimeError("SECRET_RENDER_ERROR")
                print("DEPLOY_BROWSER verified viewport=%sx%s secret=%s" %
                      (viewport["width"], viewport["height"], "verified" if secret_pin else "not_checked"))
                context.close()
        finally:
            browser.close()


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--assets-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.plan:
            run = plan_deployment(os.environ.get("REQUIRED_EVENT_SHA") or None)
            write_output("sha", run["head_sha"])
            write_output("run_id", run["id"])
            write_output("ready", "true")
            write_output("plan_state", "ready")
            return 0
        target_sha = os.environ.get("EXPECTED_DEPLOY_SHA", "")
        target_run = os.environ.get("EXPECTED_DEPLOY_RUN", "")
        if not target_sha and not target_run:
            planned = plan_deployment(os.environ.get("REQUIRED_EVENT_SHA") or None)
            target_sha, target_run = planned["head_sha"], planned["id"]
        run, assets = verify_assets(target_sha, target_run)
        if not args.assets_only:
            pin = os.environ.pop("OFFICE_PIN", "")
            secret_pin = os.environ.pop("SECRET_PIN", "")
            browser_smoke(run, assets, pin, secret_pin)
        verify_final_anchor(target_sha, target_run, assets)
        write_output("verified", "true")
        print("DEPLOY_EXACT_VERIFIED commit=%s run=%s mode=%s" %
              (target_sha, target_run, "assets_recheck" if args.assets_only else "browser"))
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as handle:
                handle.write("## Exact deployed revision verification\n")
                handle.write("- Pages run: %s\n- Commit: %s\n" % (target_run, target_sha))
                handle.write("- Published bytes: exact match\n")
                handle.write("- Isolated Chromium: %s\n" %
                             ("previous exact revision marker; asset recheck passed" if args.assets_only
                              else "new mobile + desktop + both unlock paths passed"))
        return 0
    except DeploymentPending as pending:
        write_output("ready", "false")
        write_output("verified", "false")
        write_output("plan_state", "deferred")
        print("DEPLOY_PLAN_DEFERRED required=%s deployed=%s oldest_unpublished_seconds=%d no_verification_claim" %
              (pending.required_sha, pending.deployed_sha, pending.age_seconds))
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as handle:
                handle.write("## Deferred: required deployment not yet confirmed\n")
                handle.write("- Required commit: %s\n- Last deployed commit: %s\n" %
                             (pending.required_sha, pending.deployed_sha))
                handle.write("- Oldest unpublished commit: %d seconds ago\n" % pending.age_seconds)
                handle.write("- No browser test or successful verification marker for the required revision.\n")
                handle.write("- The next deployment/scheduled/sync check will reassess. The 30-minute delay limit and actual verification errors still fail.\n")
        return 0
    except DeploymentSuperseded:
        write_output("verified", "false")
        print("DEPLOY_VERIFY_SUPERSEDED no_latest_success_claim")
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as handle:
                handle.write("## Verification superseded\nA newer deployment replaced this target. This run does not certify the newer deployment.\n")
        return 0
    except Exception as error:
        write_output("ready", "false")
        write_output("verified", "false")
        write_output("plan_state", "error")
        print("DEPLOY_VERIFY_FAILED", type(error).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
