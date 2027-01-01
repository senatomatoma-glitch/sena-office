#!/usr/bin/env python3
"""Read-only public deployment integrity and isolated Chromium rendering.

Never log credentials, decrypted business data, screenshots, or browser traces.
The browser receives deployed bytes through a local route; all external network
requests are denied so production credentials cannot leave the test process.
"""
import argparse
import hashlib
import secrets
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


class AssetPropagationPending(RuntimeError):
    """Only recognized previous deployment bytes may be deferred."""
    def __init__(self, path, previous_sha, target_sha, age_seconds):
        super().__init__("known previous deployment still served")
        self.path = path
        self.previous_sha = previous_sha
        self.target_sha = target_sha
        self.age_seconds = age_seconds


DEPLOY_DELAY_SECONDS = 30 * 60
ASSET_PROPAGATION_GRACE_SECONDS = 5 * 60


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


def plan_deployment(required=None, attempts=12, prefer_event=False):
    # Capture the minimum acceptable revision at start. In particular, a push
    # event must never certify the previous deployment as its own success.
    head = main_head()
    if required:
        if not valid_sha(required) or not contains_revision(head, required):
            raise RuntimeError("EXPECTED_REVISION_NOT_IN_MAIN")
    # A Pages completion event is already tied to a deployed revision. It
    # need not wait for an unrelated, newer main commit. Heartbeats and pushes
    # still enforce the oldest unpublished revision delay against current main.
    required = required if prefer_event and required else head
    # Many Office/Secret completion events arrive before Pages is live.
    # Wait only in the planner, without taking the browser concurrency slot.
    # Never move the minimum target while a follow-up publish is in flight.
    previous = None
    deadline = time.monotonic() + 90
    for attempt in range(attempts):
        run = latest_pages()
        if run["head_sha"] != previous and contains_revision(run["head_sha"], required):
            print("DEPLOY_PLAN required=%s target=%s pages_run=%s" %
                  (required, run["head_sha"], run["id"]))
            return run
        previous = run["head_sha"]
        if attempt + 1 >= attempts or time.monotonic() + 12 > deadline:
            break
        if attempt == 0:
            age = oldest_unpublished_age(previous, required)
            # Do not postpone alerts for an already overdue deployment.
            if age >= DEPLOY_DELAY_SECONDS:
                break
            deadline = min(deadline, time.monotonic() + DEPLOY_DELAY_SECONDS - age)
            if time.monotonic() + 12 > deadline:
                break
        print("DEPLOY_PLAN waiting_for_required_revision retry=%d" % (attempt + 1))
        time.sleep(12)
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
    headers = {"User-Agent": "MINT-deployment-verifier/2",
               "Cache-Control": "no-cache, no-store, max-age=0", "Pragma": "no-cache"}
    if token:
        headers["Authorization"] = "Bearer " + token
        headers["Accept"] = "application/vnd.github+json"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as response:
        return response.read()


def successful_pages():
    token = os.environ.get("GH_TOKEN")
    url = "https://api.github.com/repos/" + REPO + "/actions/runs?branch=main&per_page=100"
    runs = json.loads(request(url, token))["workflow_runs"]
    successful = [r for r in runs if r.get("head_branch") == "main"
                  and r.get("name", "").lower() == "pages build and deployment"
                  and r.get("status") == "completed" and r.get("conclusion") == "success"]
    if not successful:
        raise RuntimeError("NO_SUCCESSFUL_PAGES_RUN")
    return sorted(successful, key=lambda r: (r.get("updated_at", ""), r["id"]), reverse=True)


def latest_pages():
    latest = successful_pages()[0]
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
    # Never reuse one fixed query key across independent retries/runners.
    # The canonical root is additionally checked below, without a cache buster.
    return request(BASE + path + "?deploy_verify=" + sha[:12] + "-" + secrets.token_hex(8))


def canonical_homepage():
    return request(BASE)


def asset_digest(body):
    return hashlib.sha256(body).hexdigest()


def prior_matching_revision(path, actual, target_sha, candidates):
    """Identify old bytes, rather than assume every mismatch is a CDN cache."""
    for candidate in candidates:
        sha = candidate.get("head_sha")
        if not valid_sha(sha) or sha == target_sha:
            continue
        try:
            load_revision(sha)
            if git_bytes(sha, path) == actual and contains_revision(target_sha, sha):
                return sha
        except (OSError, RuntimeError, subprocess.CalledProcessError, ValueError, KeyError):
            continue
    return None


def classify_mismatch(path, actual, expected, target_sha, target_run, reason):
    """Never report verified for stale, unknown or inconsistent bytes.

    A short, evidence-backed propagation grace uses the oldest unpublished
    commit, not the newest deployment timestamp, so it cannot reset on each
    new push. Unknown bytes and overdue propagation remain real failures.
    """
    require_current_target(target_sha, target_run)
    print("DEPLOY_ASSET_DIGEST_MISMATCH path=%s actual=%s expected=%s" %
          (path, asset_digest(actual), asset_digest(expected)))
    try:
        candidates = [r for r in successful_pages() if r.get("head_sha") != target_sha][:5]
        previous = prior_matching_revision(path, actual, target_sha, candidates)
        if previous:
            age = oldest_unpublished_age(previous, target_sha)
            print("DEPLOY_ASSET_PREVIOUS_REVISION path=%s revision=%s lag_seconds=%d" %
                  (path, previous, age))
            if age < ASSET_PROPAGATION_GRACE_SECONDS:
                raise AssetPropagationPending(path, previous, target_sha, age)
    except (DeploymentSuperseded, AssetPropagationPending):
        raise
    except Exception as exc:
        print("DEPLOY_ASSET_PRIOR_EVIDENCE_UNAVAILABLE", type(exc).__name__)
    require_current_target(target_sha, target_run)
    raise RuntimeError(reason)


def verify_assets(target_sha, target_run, attempts=4):
    if not valid_sha(target_sha) or not str(target_run).isdigit():
        raise RuntimeError("MISSING_EXACT_DEPLOY_TARGET")
    load_revision(target_sha)
    expected = {path: git_bytes(target_sha, path) for path in ASSETS}
    last_mismatch = None
    for attempt in range(attempts):
        run = latest_pages()
        if not same_target(run, target_sha, target_run):
            raise DeploymentSuperseded("target changed before verification")
        matched = {}
        last_mismatch = None
        for path in ASSETS:
            try:
                actual = live_asset(target_sha, path)
                if actual != expected[path]:
                    last_mismatch = (path, actual, expected[path])
                    print("DEPLOY_ASSET_PENDING", path)
                    break
                matched[path] = actual
            except Exception as exc:
                print("DEPLOY_ASSET_UNAVAILABLE", path, type(exc).__name__)
                break
        if len(matched) == len(ASSETS):
            try:
                root = canonical_homepage()
                if root != expected["index.html"]:
                    last_mismatch = ("index.html", root, expected["index.html"])
                    print("DEPLOY_CANONICAL_ROOT_PENDING")
            except Exception as exc:
                print("DEPLOY_CANONICAL_ROOT_UNAVAILABLE", type(exc).__name__)
                matched = {}
        require_current_target(target_sha, target_run)
        if len(matched) == len(ASSETS) and last_mismatch is None:
            print("DEPLOY_ASSETS verified run=%s commit=%s count=%s canonical_root=match" %
                  (run["id"], target_sha, len(matched)))
            return run, matched
        if attempt + 1 < attempts:
            time.sleep(min(12, 2 ** (attempt + 1)))
    if last_mismatch is not None:
        classify_mismatch(*last_mismatch, target_sha, target_run, "DEPLOY_ASSET_MISMATCH")
    raise RuntimeError("DEPLOY_ASSET_UNAVAILABLE")


def verify_final_anchor(target_sha, target_run, assets):
    require_current_target(target_sha, target_run)
    for path in ("index.html", "assets/office-enc.js", "secret_enc.json"):
        actual = live_asset(target_sha, path)
        if actual != assets[path]:
            classify_mismatch(path, actual, assets[path], target_sha, target_run,
                              "FINAL_DEPLOY_ASSET_MISMATCH")
    root = canonical_homepage()
    if root != assets["index.html"]:
        classify_mismatch("index.html", root, assets["index.html"], target_sha, target_run,
                          "FINAL_CANONICAL_ROOT_MISMATCH")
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


# Run in the unlocked page while the queue tab is active. Check layout, including
# scrollable rows below the fold, without opening cards or exporting any content.
# Grouping changes display order, but each card keeps its original snapshot index.
QUEUE_RENDER_MATCH = r"""() => {
    const shown = el => {
        if (!el || !el.checkVisibility({opacityProperty: true, visibilityProperty: true})) return false;
        const rect = el.getBoundingClientRect();
        return rect.width > 0 && rect.height > 0;
    };
    const compact = value => String(value || '').replace(/\s+/g, ' ').trim();
    const matches = (el, text) => shown(el) && compact(el.innerText) === compact(text);
    const queue = document.querySelector('#tab-queue.active #queue-wrap');
    if (!shown(queue) || typeof DATA === 'undefined' || !Array.isArray(DATA?.tickets)) return false;
    const tickets = DATA.tickets;
    const count = '총 ' + tickets.length + '건';
    const total = queue.querySelector('#queue-summary .qs-top b');
    const list = queue.querySelector('#queue-list');
    if (!shown(total) || !compact(total.innerText).endsWith(count) ||
        !matches(queue.querySelector('#queue-list-count'), count) || !shown(list)) return false;
    const cards = list.querySelectorAll('.card');
    const empty = list.querySelector('.empty-card');
    if (cards.length !== tickets.length) return false;
    if (!cards.length) return shown(empty) && !!compact(empty.innerText);
    if (empty) return false;
    const seen = new Set();
    for (const card of cards) {
        const action = /^openTicket\((\d+)\)$/.exec(card.getAttribute('onclick') || '');
        if (!action || !shown(card)) return false;
        const i = Number(action[1]);
        const t = tickets[i];
        if (!t || seen.has(i) || !compact(t.title)) return false;
        seen.add(i);
        // The queue admits titled rows without assigned IDs. The UI displays
        // a dash in that case, so compare the title and index as well.
        const heading = [t.ticket || '-', t.area || '', t.type || ''].join(' · ');
        if (!matches(card.querySelector('.card-head > strong'), heading) ||
            !matches(card.querySelector('.t-title'), t.title)) return false;
    }
    return true;
}"""


def verify_queue_render(page):
    """Check the current in-memory snapshot against rendered rows only."""
    try:
        # The queue wrapper fades in when changing tabs. Wait for visible rows.
        page.wait_for_function(QUEUE_RENDER_MATCH, timeout=5000)
    except Exception:
        # Playwright exception text can include data from the unlocked page.
        print("DEPLOY_QUEUE_RENDER failed snapshot=unverified")
        raise RuntimeError("QUEUE_TICKET_RENDER_MISMATCH") from None


# Keep both the loaded ticket values and all computed row data inside the
# isolated page. Only a fixed result code leaves Chromium.
QUEUE_SHEET_MATCH = r"""async proof => {
    const fields = ['time','area','type','director','owner','status','started',
                    'finished','verifier','ver_started','final_owner','final_time',
                    'priority','deadline','title','memo','ticket'];
    const tickets = DATA.tickets;
    const compact = s => String(s || '').replace(/\s+/g, ' ').trim();
    const shown = el => !!el && el.checkVisibility({opacityProperty: true, visibilityProperty: true})
        && el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0;
    const matches = (el, text) => shown(el) && compact(el.innerText) === compact(text);
    const cards = document.querySelectorAll('#tab-queue.active #queue-list .card');
    if (cards.length !== tickets.length) return 'render_mismatch';
    for (const card of cards) {
        const action = /^openTicket\((\d+)\)$/.exec(card.getAttribute('onclick') || '');
        const t = action && tickets[Number(action[1])];
        const badges = card.querySelectorAll('.card-head .badge');
        const people = card.querySelectorAll('.t-meta > b');
        const meta = card.querySelector('.t-meta');
        // A separate optional due pill may follow the deadline text node.
        if (!t || !matches(badges[badges.length - 1], t.status || '접수')
            || people.length !== 2 || !matches(people[0], t.owner || '-')
            || !matches(people[1], t.verifier || '-') || !shown(meta)
            || compact(people[1].nextSibling?.textContent) !== compact('· 마감: ' + (t.deadline || '-')))
            return 'render_mismatch';
    }
    if (!DATA._queue_source_sha256 || !DATA._queue_fields_sha256) return 'partial_unanchored';
    const rows = tickets.map(t => fields.map(k => t[k]));
    const bytes = new TextEncoder().encode(JSON.stringify(rows));
    const sum = await crypto.subtle.digest('SHA-256', bytes);
    const actual = Array.from(new Uint8Array(sum), x => x.toString(16).padStart(2,'0')).join('');
    if (actual !== DATA._queue_fields_sha256) return 'snapshot_mismatch';
    if (!proof) return 'not_checked';
    if (proof.source !== DATA._queue_source_sha256) return 'partial_source_changed';
    return proof.tickets === actual ? 'verified' : 'source_mismatch';
}"""


def verify_queue_source(page, proof):
    try:
        result = page.evaluate(QUEUE_SHEET_MATCH, proof)
    except Exception:
        raise RuntimeError("QUEUE_SOURCE_CHECK_ERROR") from None
    if result not in ("verified", "not_checked", "partial_unanchored", "partial_source_changed"):
        reason = result if result in ("render_mismatch", "snapshot_mismatch", "source_mismatch") else "error"
        print("DEPLOY_QUEUE_CHECK failed reason=" + reason)
        raise RuntimeError("QUEUE_SOURCE_CHECK_FAILED")
    return result


# Check the exact projected contents inside Chromium. No text leaves the page.
# Object keys are compared by Unicode code point, matching Python sort_keys.
PANEL_SHEET_MATCH = r"""async proof => {
    if (!DATA._core_source_sha256 || !DATA._panel_fields_sha256) return 'partial_unanchored';
    const values = [DATA.opinions, DATA.ceo_briefings, DATA.lounge, DATA.done_total,
                    DATA.done_recent, DATA.done_by_owner, DATA.archive_decision_total];
    const cmp = (a, b) => {
        const x = Array.from(a), y = Array.from(b);
        for (let i=0; i<Math.min(x.length,y.length); i++) {
            if (x[i] !== y[i]) return x[i].codePointAt(0) - y[i].codePointAt(0);
        }
        return x.length-y.length;
    };
    const canonical = x => {
        if (Array.isArray(x)) return '[' + x.map(canonical).join(',') + ']';
        if (!x || typeof x !== 'object') return JSON.stringify(x);
        return '{' + Object.keys(x).sort(cmp).map(k => JSON.stringify(k)+':'+canonical(x[k])).join(',') + '}';
    };
    const bytes = new TextEncoder().encode(canonical(values));
    const sum = await crypto.subtle.digest('SHA-256', bytes);
    const actual = Array.from(new Uint8Array(sum), x => x.toString(16).padStart(2,'0')).join('');
    if (actual !== DATA._panel_fields_sha256) return 'snapshot_mismatch';
    if (!proof) return 'not_checked';
    if (proof.core_source !== DATA._core_source_sha256) return 'partial_source_changed';
    return actual === proof.panels ? 'verified' : 'source_mismatch';
}"""


def verify_panel_source(page, proof):
    try:
        state = page.evaluate(PANEL_SHEET_MATCH, proof)
    except Exception:
        raise RuntimeError("OFFICE_PANEL_CHECK_ERROR") from None
    if state not in ("verified", "partial_unanchored", "not_checked", "partial_source_changed"):
        raise RuntimeError("OFFICE_PANEL_SOURCE_MISMATCH")
    return state


def browser_smoke(run, assets, pin, secret_pin):
    from playwright.sync_api import sync_playwright
    from office_queue_proof import take_proof
    from office_panel_check import verify_panels
    proof = take_proof()
    checks = []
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
                        "airbnb": "#goal-board", "clean": "#clean-summary", "homecare": "#hc-board",
                        "oshiste": "#oshiste-board"}
                for tab, selector in tabs.items():
                    page.locator('button[data-tab="' + tab + '"]').click(timeout=10000)
                    page.locator("#tab-" + tab).wait_for(state="visible", timeout=10000)
                    if tab == "queue":
                        verify_queue_render(page)
                        queue = verify_queue_source(page, proof)
                        panels = verify_panel_source(page, proof)
                        verify_panels(page)
                        checks.append((queue, panels))
                        print("DEPLOY_QUEUE_RENDER verified viewport=%sx%s snapshot=match sheet=%s" %
                              (viewport["width"], viewport["height"], queue))
                        print("DEPLOY_PANELS viewport=%sx%s snapshot=match sheet=%s" %
                              (viewport["width"], viewport["height"], panels))
                    elif not page.locator(selector).inner_text().strip():
                        raise RuntimeError("BUSINESS_CARD_NOT_RENDERED_" + tab)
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
    if len(checks) != 2 or checks[0] != checks[1]:
        raise RuntimeError("QUEUE_VIEWPORT_CHECK_DISAGREEMENT")
    return checks[0]


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--assets-only", action="store_true")
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.plan:
            # Up to six waits of 12s, with a final check and no premature marker.
            run = plan_deployment(os.environ.get("REQUIRED_EVENT_SHA") or None, attempts=7,
                                  prefer_event=os.environ.get("TRIGGER_WORKFLOW") == "pages build and deployment")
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
        if args.preflight:
            write_output("ready", "true")
            write_output("verified", "false")
            print("DEPLOY_PREFLIGHT_READY commit=%s run=%s" % (target_sha, target_run))
            return 0
        sheet = panels = "not_run"
        if not args.assets_only:
            pin = os.environ.pop("OFFICE_PIN", "")
            secret_pin = os.environ.pop("SECRET_PIN", "")
            try:
                sheet, panels = browser_smoke(run, assets, pin, secret_pin)
            except Exception:
                # A newer successful deployment during the browser test is
                # supersession, not a renderer defect of the old target.
                require_current_target(target_sha, target_run)
                raise
        verify_final_anchor(target_sha, target_run, assets)
        # The cache is authoritative only when both viewports and the
        # independent read match. A changed source will be checked again.
        write_output("queue_sheet", sheet)
        write_output("panel_sheet", panels)
        verified = sheet == panels == "verified"
        write_output("verified", "true" if verified else "false")
        if args.assets_only:
            print("DEPLOY_QUEUE_RENDER not_run mode=assets_recheck")
            result = "DEPLOY_ASSETS_RECHECKED"
        elif not verified:
            result = "DEPLOY_SOURCE_PARTIAL"
            print("DEPLOY_SOURCE_UNCONFIRMED no_verification_marker")
        else:
            result = "DEPLOY_EXACT_VERIFIED"
        print("%s commit=%s run=%s mode=%s queue_sheet=%s panel_sheet=%s" %
              (result, target_sha, target_run, "assets_recheck" if args.assets_only else "browser",
               sheet, panels))
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as handle:
                handle.write("## Exact deployed revision verification\n")
                handle.write("- Pages run: %s\n- Commit: %s\n" % (target_run, target_sha))
                handle.write("- Published bytes: exact match\n")
                if args.assets_only:
                    handle.write("- Asset recheck only. Browser and queue checks were not rerun.\n")
                else:
                    handle.write("- Isolated Chromium passed on mobile and desktop with both unlock paths.\n")
                    handle.write("- Visible queue IDs, categories, titles, status, owners, verifiers "
                                 "and deadlines matched the loaded snapshot on both screens.\n")
                    handle.write("- Both screens matched the opinion cards, lounge messages and "
                                 "briefing headings. Archive totals and recent items were checked in the loaded data.\n")
                    if verified:
                        handle.write("- All 17 queue fields and the displayed projections of the four "
                                     "Office tabs matched a separate read of the same source contents.\n")
                    else:
                        handle.write("- Source comparison incomplete (queue %s, panels %s). "
                                     "No success marker recorded.\n" % (sheet, panels))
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
    except AssetPropagationPending as pending:
        write_output("ready", "false")
        write_output("verified", "false")
        write_output("plan_state", "propagation_pending")
        print("DEPLOY_PROPAGATION_DEFERRED path=%s previous=%s target=%s lag_seconds=%d no_verification_claim" %
              (pending.path, pending.previous_sha, pending.target_sha, pending.age_seconds))
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as handle:
                handle.write("## Previous deployment bytes still served\n")
                handle.write("Known prior revision %s for %s; target %s. No verification marker.\n" %
                             (pending.previous_sha, pending.path, pending.target_sha))
                handle.write("Five-minute grace is measured from the first missing commit, not reset by later pushes.\n")
        return 0
    except DeploymentSuperseded:
        write_output("ready", "false")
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
