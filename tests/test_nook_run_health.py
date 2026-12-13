"""No network; differentiate a healthy Office sync from a failed Nook refresh."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_office_sync as office

class NookRunHealthTests(unittest.TestCase):
    def test_skipped_gate_does_not_claim_new_readback(self):
        nook = types.SimpleNamespace(main=lambda: 0, LAST_RESULT={"status": "deferred"})
        capture = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            summary = Path(directory) / "summary.md"
            with patch.dict(sys.modules, {"sync_blog_calendar": nook}), \
                 patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(summary)}), \
                 contextlib.redirect_stdout(capture):
                result = office._run_nook_availability()
            self.assertEqual(result["status"], "deferred")
            self.assertFalse(result["verified"])
            self.assertNotIn("::warning", capture.getvalue())
            self.assertIn("Gate skipped", summary.read_text())

    def test_successful_delta_reports_verified_write(self):
        nook = types.SimpleNamespace(main=lambda: 0,
            LAST_RESULT={"status":"verified", "verified": True,
                         "mode":"delta", "rows_total":700,
                         "changed_rows":2, "write_requests":1})
        with patch.dict(sys.modules, {"sync_blog_calendar": nook}), \
             contextlib.redirect_stdout(io.StringIO()) as output:
            result = office._run_nook_availability()
        self.assertEqual((result["status"],result["changed_rows"],
                          result["write_requests"]), ("verified",2,1))
        self.assertIn('"verified": true', output.getvalue())

    def test_failed_nook_warns_without_failing_office(self):
        nook = types.SimpleNamespace(main=lambda: 3,
            LAST_RESULT={"status":"failed", "mode":"delta",
                         "phase":"readback"})
        output = io.StringIO()
        with patch.dict(sys.modules, {"sync_blog_calendar": nook}), \
             contextlib.redirect_stdout(output):
            result = office._run_nook_availability()
        self.assertEqual(result["rc"],3)
        self.assertFalse(result["verified"])
        self.assertIn("::warning title=Nook availability refresh",output.getvalue())

    def test_sanitizes_untrusted_result_strings(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            result=office._nook_run_report(2,
                {"status":"skipped\\n::error::fake","mode":"evil",
                 "rows_total":"not a number"})
        self.assertEqual(result["status"],"failed")
        self.assertEqual(result["mode"],"unknown")
        self.assertEqual(result["rows_total"],0)
        self.assertNotIn("::error::fake",output.getvalue())

if __name__ == "__main__":
    unittest.main()
