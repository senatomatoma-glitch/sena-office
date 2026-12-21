import datetime as dt
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import urllib.parse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import office_performance as perf

START = perf.timestamp("2026-12-01T00:00:00Z")
DAY = dt.timedelta(days=1)


def run_at(key, seconds, status="success"):
    at = perf.utc(START + dt.timedelta(seconds=seconds))
    return {"id": key, "updated_at": at, "created_at": at, "run_started_at": at,
            "status": "completed", "conclusion": status, "display_title": "private title"}


class PerformanceTests(unittest.TestCase):
    def test_seven_days_cover_2016_runs_with_closed_created_ranges(self):
        rows = [run_at(i, 300*i) for i in range(2016)]

        def request(req, timeout):
            params = urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)
            self.assertEqual(params["branch"], ["main"])
            lo, hi = params["created"][0].split("..")
            selected = [r for r in rows if lo <= r["created_at"] <= hi]
            first = 100 * (int(params["page"][0]) - 1)
            return io.StringIO(json.dumps({"total_count": len(selected),
                                           "workflow_runs": selected[first:first+100]}))

        with patch.object(perf.urllib.request, "urlopen", side_effect=request) as fetch:
            runs, partial = perf.list_runs("office-sync.yml", START, START + DAY*7)
        self.assertFalse(partial)
        self.assertEqual(fetch.call_count, 21)
        self.assertEqual({r["id"] for r in runs}, set(range(2016)))
        self.assertNotIn("private title", str(runs))
        self.assertEqual(perf.summarize(runs)["max_success_gap_sec"], 300)

    def test_dense_day_splits_even_at_exact_search_limit(self):
        def fetch(workflow, lo, hi, page):
            count = 1000 if hi-lo == DAY else 600
            first = (600 if lo > START else 0) + (page - 1)*100
            return {"total_count": count, "workflow_runs": [run_at(i, i*72) for i in range(first, first+100)]}

        with patch.object(perf, "fetch_page", side_effect=fetch) as get:
            runs, partial = perf.list_runs("x", START, START + DAY)
            self.assertEqual((len(runs), partial, get.call_count), (1200, False, 13))
        with patch.object(perf, "fetch_page", side_effect=fetch), patch.object(perf, "MAX_REQUESTS", 2):
            runs, partial = perf.list_runs("x", START, START + DAY)
            self.assertEqual((len(runs), partial), (100, True))

    def test_duplicate_short_or_interrupted_page_cannot_prove_gaps(self):
        first = {"total_count": 101, "workflow_runs": [run_at(i, i) for i in range(100)]}
        for last in ({"total_count": 101, "workflow_runs": [run_at(0, 2000)]},
                     {"total_count": 101, "workflow_runs": []}, OSError("private")):
            with patch.object(perf, "fetch_page", side_effect=[first, last]):
                runs, partial = perf.list_runs("x", START, START + DAY)
                self.assertEqual((len(runs), partial), (100, True))
                self.assertIsNone(perf.summarize(runs, partial)["success_gaps_30m"])

    def test_success_intervals_sorted_by_completion_and_inclusive_at_30m(self):
        rows = [run_at(4, 3599), run_at(3, 2100, "cancelled"), run_at(2, 1799), run_at(1, 0)]
        result = perf.summarize(rows, until=START + dt.timedelta(hours=2))
        self.assertEqual(result["success_pct"], 75)
        self.assertEqual(result["max_success_gap_sec"], 1800)
        self.assertEqual(result["last_success_age_sec"], 3601)
        self.assertEqual(result["success_gaps_30m"], [
            {"start": "2026-12-01T00:29:59Z", "end": "2026-12-01T00:59:59Z", "seconds": 1800,
             "from_run_id": 2, "to_run_id": 4}])
        rows[2]["updated_at"] = "invalid"
        self.assertIsNone(perf.summarize(rows)["max_success_gap_sec"])

    def test_report_scope_and_redaction(self):
        rows = [run_at(1, 0), run_at(2, 2000)]
        report, summary = io.StringIO(), io.StringIO()
        for stream in (report, summary):
            stream.close = lambda: None
        with patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": "summary"}), \
             patch("builtins.open", side_effect=[report, summary]), patch("builtins.print"), \
             patch.object(perf, "list_runs", side_effect=[(rows, False), (rows, True), OSError("private")]):
            self.assertEqual(perf.main(), 0)
        result = json.loads(report.getvalue())
        self.assertEqual((result["source_check"], result["browser_proof"]), ("not_checked", "not_checked"))
        self.assertNotIn("private", report.getvalue() + summary.getvalue())
        for word in ("full", "partial", "unavailable", "Gaps ≥30m"):
            self.assertIn(word, summary.getvalue())
