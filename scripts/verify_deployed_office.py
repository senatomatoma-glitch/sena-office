#!/usr/bin/env python3
"""Read-only public deployment integrity and isolated Chromium rendering.

Never log credentials, decrypted business data, screenshots, or browser traces.
The browser receives deployed bytes through a local route; all external network
requests are denied so production credentials cannot leave the test process.
"""
import json
import mimetypes
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import time
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
REPO = "senatomatoma-glitch/sena-office"
BASE = "https://senatomatoma-glitch.github.io/sena-office/"
ASSETS = ("index.html", "assets/office-enc.js", "secret_enc.json",
          "assets/sync-status.js", "assets/mint-ux.js", "assets/mint-privacy.js",
          "assets/clean-copy.js", "assets/mint-oss.js", "game/team-care.js")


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
    latest = max(successful, key=lambda r: r["id"])
    if not re.fullmatch(r"[0-9a-f]{40}", latest.get("head_sha", "")):
        raise RuntimeError("INVALID_PAGES_SHA")
    return latest


def git_bytes(sha, path):
    return subprocess.check_output(["git", "show", sha + ":" + path], cwd=ROOT,
                                   stderr=subprocess.DEVNULL)


def load_revision(sha):
    subprocess.run(["git", "fetch", "--no-tags", "--depth=1", "origin", sha],
                   cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)


def verify_assets(attempts=3):
    for attempt in range(attempts):
        run = latest_pages()
        sha = run["head_sha"]
        load_revision(sha)
        matched = {}
        for path in ASSETS:
            url = BASE + path + "?deploy_verify=" + sha[:12]
            actual = request(url)
            if actual != git_bytes(sha, path):
                print("DEPLOY_ASSET_PENDING", path)
                break
            matched[path] = actual
        if len(matched) == len(ASSETS) and latest_pages()["id"] == run["id"]:
            print("DEPLOY_ASSETS verified run=%s commit=%s count=%s" % (run["id"], sha, len(matched)))
            return run, matched
        if attempt + 1 < attempts:
            time.sleep(7)
    raise RuntimeError("DEPLOY_ASSET_MISMATCH_OR_NEW_DEPLOYMENT")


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
                        route.fulfill(status=200, body=body,
                                      content_type=mimetypes.guess_type(path)[0] or "application/octet-stream")
                    except Exception:
                        route.abort()
                context.route("**/*", route_asset)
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
                for tab in ("queue", "realestate", "airbnb", "clean", "homecare"):
                    page.locator('button[data-tab="' + tab + '"]').click(timeout=10000)
                    page.locator("#tab-" + tab).wait_for(state="visible", timeout=10000)
                if not page.locator("#queue-list").count():
                    raise RuntimeError("QUEUE_NOT_RENDERED")
                if errors:
                    raise RuntimeError("BROWSER_UNCAUGHT_ERROR")
                if secret_pin:
                    # Verify Secret decryption and renderer without sending any data.
                    page.locator("#secret-leaf").click(timeout=10000)
                    page.evaluate("""async value => {
                        const input = document.getElementById('sec-pin');
                        input.value = value;
                        try { await unlockSecret(); } finally { input.value = ''; }
                    }""", secret_pin)
                    page.locator("#secret-view").wait_for(state="visible", timeout=15000)
                    if page.locator("#sec-err").inner_text().strip() or errors:
                        raise RuntimeError("SECRET_RENDER_ERROR")
                print("DEPLOY_BROWSER verified viewport=%sx%s secret=%s" %
                      (viewport["width"], viewport["height"], "verified" if secret_pin else "not_checked"))
                context.close()
        finally:
            browser.close()


def main():
    try:
        run, assets = verify_assets()
        pin = os.environ.pop("OFFICE_PIN", "")
        secret_pin = os.environ.pop("SECRET_PIN", "")
        browser_smoke(run, assets, pin, secret_pin)
        if not secret_pin:
            print("DEPLOY_BROWSER Secret PIN unavailable; Secret login not verified")
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as handle:
                handle.write("## Deployed Office verification\n")
                handle.write("- Pages run: %s\n- Commit: %s\n" % (run["id"], run["head_sha"]))
                handle.write("- Published bytes: exact match\n- Isolated mobile and desktop Chromium: passed\n")
                handle.write("- Secret login: %s\n" % ("passed" if secret_pin else "not checked"))
        return 0
    except Exception as error:
        # Exceptions may contain page text or parameters. Only print class.
        print("DEPLOY_VERIFY_FAILED", type(error).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
