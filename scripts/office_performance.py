#!/usr/bin/env python3
"""Daily read-only 7-day operational performance summary. No business data."""
import datetime as dt
import json
import math
import os
import statistics
import urllib.parse
import urllib.request

REPO = "senatomatoma-glitch/sena-office"
WORKFLOWS = ("office-sync.yml", "secret-sync.yml", "office-deploy-smoke.yml")
MAX_PAGES = 15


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


def summarize(runs, truncated=False):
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
        "sample_truncated": bool(truncated)
    }


def list_runs(workflow, since):
    runs = []
    for page in range(1, MAX_PAGES+1):
        params = urllib.parse.urlencode({"branch": "main", "created": ">=" + since,
                                          "per_page": 100, "page": page})
        url = "https://api.github.com/repos/" + REPO + "/actions/workflows/" + workflow + "/runs?" + params
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "MINT-performance"}
        token = os.environ.get("GH_TOKEN")
        if token:
            headers["Authorization"] = "Bearer " + token
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as response:
            result = json.load(response)
        part = result["workflow_runs"]
        runs.extend(part)
        if len(part) < 100 or len(runs) >= result.get("total_count", 0):
            return runs, False
    return runs, True


def main():
    now = dt.datetime.now(dt.timezone.utc)
    since = (now - dt.timedelta(days=7)).isoformat(timespec="seconds")
    result = {"window_start": since, "window_end": now.isoformat(timespec="seconds"), "workflows": {}}
    for workflow in WORKFLOWS:
        try:
            runs, truncated = list_runs(workflow, since)
            result["workflows"][workflow] = summarize(runs, truncated)
        except Exception as error:
            result["workflows"][workflow] = {"status": "unavailable", "error_type": type(error).__name__}
    output = json.dumps(result, ensure_ascii=False, indent=2)
    print("OFFICE_PERFORMANCE", output)
    with open("office-performance.json", "w", encoding="utf-8") as handle:
        handle.write(output + "\n")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write("## 7-day performance (GitHub run timing, not API source timing)\n")
            handle.write("| Workflow | Completed | Success % | Queue P95 s | Execution P95 s | Sample |\n|---|---:|---:|---:|---:|---|\n")
            for name, row in result["workflows"].items():
                handle.write("| %s | %s | %s | %s | %s | %s |\n" %
                             (name, row.get("completed", "N/A"), row.get("success_pct", "N/A"),
                              row.get("queue_p95_sec", "N/A"), row.get("execution_p95_sec", "N/A"),
                              "unavailable" if row.get("status") == "unavailable" else "truncated" if row["sample_truncated"] else "full"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
