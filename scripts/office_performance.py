#!/usr/bin/env python3
"""Daily read-only 7-day operational performance summary. No business data."""
import datetime as dt
import json
import math
import os
import time
import urllib.parse
import urllib.request

REPO = "senatomatoma-glitch/sena-office"
WORKFLOWS = ("office-sync.yml", "secret-sync.yml", "office-deploy-smoke.yml")
MAX_REQUESTS = 96  # Per workflow, including retries with narrower created ranges.
SECOND = dt.timedelta(seconds=1)


def percentile(values, quantile):
    if not values:
        return None
    values = sorted(values)
    return round(values[max(0, math.ceil(len(values) * quantile) - 1)], 1)


def timestamp(value):
    try:
        value = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return value if value.tzinfo else None
    except (ValueError, TypeError):
        return None


def utc(value):
    return value.astimezone(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def success_timing(successes, truncated, until):
    # A missing run could invent a long interval. Suppress gap evidence in that case.
    events = []
    for row in successes:
        end = timestamp(row.get("updated_at"))
        if not end:
            truncated = True
        elif not until or end < until:
            events.append((end, row.get("id")))
    if truncated:
        return {"max_success_gap_sec": None, "success_gaps_30m": None, "last_success_age_sec": None}
    events.sort(key=lambda e: e[0])
    maximum, gaps = None, []
    for (start, first), (end, last) in zip(events, events[1:]):
        seconds = (end - start).total_seconds()
        maximum = max(maximum or 0, seconds)
        if seconds >= 1800:
            gaps.append({"start": utc(start), "end": utc(end), "seconds": seconds,
                         "from_run_id": first, "to_run_id": last})
    age = (until - events[-1][0]).total_seconds() if until and events else None
    return {"max_success_gap_sec": maximum, "success_gaps_30m": gaps, "last_success_age_sec": age}


def summarize(runs, truncated=False, until=None):
    complete = [r for r in runs if r.get("status") == "completed"]
    successes = [r for r in complete if r.get("conclusion") == "success"]
    queue, execution = [], []
    for row in complete:
        start, end, created = [timestamp(row.get(k)) for k in ("run_started_at", "updated_at", "created_at")]
        if start and created and start >= created:
            queue.append((start - created).total_seconds())
        if start and end and end >= start:
            execution.append((end - start).total_seconds())
    return {
        "total_runs": len(runs), "completed": len(complete), "success": len(successes),
        "failures": sum(r.get("conclusion") in {"failure", "timed_out", "startup_failure"} for r in complete),
        "cancelled": sum(r.get("conclusion") == "cancelled" for r in complete),
        "success_pct": round(len(successes)*100/len(complete), 2) if complete else None,
        "queue_p50_sec": percentile(queue, .50), "queue_p95_sec": percentile(queue, .95),
        "execution_p50_sec": percentile(execution, .50), "execution_p95_sec": percentile(execution, .95),
        "sample_truncated": bool(truncated),
        **success_timing(successes, truncated, until),
    }


def fetch_page(workflow, start, stop, page):
    # GitHub's range endpoints are inclusive, while our windows are [start, stop).
    params = urllib.parse.urlencode({"branch": "main", "created": utc(start) + ".." + utc(stop - SECOND),
                                     "per_page": 100, "page": page, "exclude_pull_requests": "true"})
    url = f"https://api.github.com/repos/{REPO}/actions/workflows/{workflow}/runs?{params}"
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "MINT-performance"}
    if os.environ.get("GH_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as response:
        return json.load(response)


def list_runs(workflow, since, until=None):
    start = timestamp(since)
    stop = (until or dt.datetime.now(dt.timezone.utc)).replace(microsecond=0)
    if not start or start >= stop:
        raise ValueError("Invalid run window")
    windows = []
    while start < stop:
        end = min(stop, start + dt.timedelta(days=1))
        windows.append((start, end, None))
        start = end

    runs, partial = {}, False
    remaining, deadline = MAX_REQUESTS, time.monotonic() + 120
    while windows:
        start, end, floor = windows.pop()
        if floor is not None:
            partial |= len(runs) < floor
            continue
        before = len(runs)
        for page in range(1, 11):
            if remaining <= 0 or time.monotonic() >= deadline:
                return list(runs.values()), True
            remaining -= 1
            try:
                result = fetch_page(workflow, start, end, page)
                count, part = result.get("total_count"), result["workflow_runs"]
                if type(count) is not int or count < 0 or not isinstance(part, list):
                    raise ValueError("Invalid run page")
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                if not runs:
                    raise
                return list(runs.values()), True
            if page == 1:
                expected = count
                # Filtered run searches can silently stop at 1,000 results.
                if count >= 1000 and end - start > SECOND:
                    mid = start + SECOND * ((end - start) // SECOND // 2)
                    # Require at least the parent count once both halves have been read.
                    windows.extend([(start, end, before + count), (start, mid, None), (mid, end, None)])
                    break
            partial |= count != expected or count >= 1000
            for row in part:
                key = row.get("id") if isinstance(row, dict) else None
                if type(key) is not int or key in runs:
                    partial = True
                    continue
                runs[key] = {k: row.get(k) for k in ("id", "created_at", "run_started_at",
                                                     "updated_at", "status", "conclusion")}
            if len(part) < 100 or page * 100 >= expected or page == 10:
                partial |= len(runs) - before != expected
                break
    return list(runs.values()), partial


def main():
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    since = (now - dt.timedelta(days=7)).isoformat(timespec="seconds")
    result = {"window_start": since, "window_end": now.isoformat(timespec="seconds"),
              "timing": "GitHub runs created in [start,end), updated_at as completion proxy",
              "source_check": "not_checked", "browser_proof": "not_checked", "workflows": {}}
    for workflow in WORKFLOWS:
        try:
            runs, truncated = list_runs(workflow, since, now)
            result["workflows"][workflow] = summarize(runs, truncated, now)
        except Exception as error:
            result["workflows"][workflow] = {"status": "unavailable", "error_type": type(error).__name__}
    output = json.dumps(result, ensure_ascii=False, indent=2)
    print("OFFICE_PERFORMANCE", output)
    with open("office-performance.json", "w", encoding="utf-8") as handle:
        handle.write(output + "\n")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write("## 7-day GitHub workflow timing\n")
            handle.write("Success gaps use updated_at. Source checks and browser proof are unverified here.\n\n")
            handle.write("| Workflow | Completed | Success % | Queue P95 s | Execution P95 s | Max gap s | Gaps ≥30m | Last success age s | Sample |\n|---|---:|---:|---:|---:|---:|---:|---:|---|\n")
            for name, row in result["workflows"].items():
                gaps = row.get("success_gaps_30m")
                sample = row.get("status") or ("partial" if row["sample_truncated"] or gaps is None else "full")
                cells = [name, row.get("completed"), row.get("success_pct"), row.get("queue_p95_sec"),
                         row.get("execution_p95_sec"), row.get("max_success_gap_sec"),
                         len(gaps) if gaps is not None else None, row.get("last_success_age_sec"), sample]
                handle.write("| " + " | ".join("N/A" if v is None else str(v) for v in cells) + " |\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
