"""Exercise publication delay and the boundary between source and rendered data."""
import io
import os
import json
from pathlib import Path
from contextlib import redirect_stdout
from copy import deepcopy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from test_archive_parser import HEADER, mixed_row, row
from test_office_efficiency import CORE_ROWS
import run_office_sync as sync
import office_queue_proof as proof
import verify_deployed_office as deploy

OLD = {"head_sha": "1" * 40, "id": 1}
NEW = {"head_sha": "2" * 40, "id": 2}


class DeployedSourceTests(unittest.TestCase):
    def test_bounded_wait_for_publishing_without_moving_target(self):
        for count, age, expected in [(4, 12, True), (8, 22, False), (8, 1798, False), (8, 1800, False)]:
            with self.subTest(count=count, age=age), tempfile.TemporaryDirectory() as tmp, \
                 patch.dict(os.environ, {"GITHUB_OUTPUT": tmp+"/out", "REQUIRED_EVENT_SHA": NEW["head_sha"]}, clear=True), \
                 patch.object(deploy, "main_head", return_value=NEW["head_sha"]) as head, \
                 patch.object(deploy, "oldest_unpublished_age", return_value=age), \
                 patch.object(deploy, "contains_revision", side_effect=lambda a, b: a == b), \
                 patch.object(deploy, "latest_pages", side_effect=[OLD] * count + [NEW]), \
                 patch.object(deploy.time, "sleep") as wait:
                self.assertEqual(deploy.main(["--plan"]), int(age >= 1800))
                output = Path(tmp+"/out").read_text()
                self.assertEqual("ready=true" in output, expected)
                self.assertNotIn(OLD["head_sha"], output)
                self.assertNotIn("verified=true", output)
                self.assertEqual(wait.call_count, 0 if age >= 1798 else min(count, 6))
                head.assert_called_once()

    def test_independent_projection_and_cross_language_digest(self):
        rows = deepcopy(CORE_ROWS)
        rows[0].append(row(legacy=True)[:17])
        rows[1].append(["2026. 12. 21", "[CEO 브리핑] 10:00", "팀", "A", "B", "", "여러 줄\n🗓️"])
        rows[2] = [HEADER, mixed_row(), row(ticket="T-012", legacy=True)]
        rows[2][1][4], rows[2][2][4] = "🐱", "팀"
        rows[3].append(["2026-12-21", "팀", "잡담", "A & B \u2028 𠮷"])
        payload = sync.build_payload(*rows)
        verified = sync.validate_core_projection(*rows, payload)
        expected, _ = sync.expected_core_projection(*rows)
        self.assertEqual(proof.panel_proof(rows, expected), proof.panel_proof(rows, payload))
        changed = deepcopy(rows)
        changed[1][1][2] += "x"
        self.assertNotEqual(verified["core_source"], proof.panel_proof(changed, expected)["core_source"])
        script = "const check = " + deploy.PANEL_SHEET_MATCH + ";\n"
        script += "const DATA = " + json.dumps(payload) + ";\n"
        script += "const proof = " + json.dumps(verified) + ";\n"
        script += r"""
const crypto = require('node:crypto').webcrypto;
const assert = require('node:assert/strict');
(async () => {
    assert.equal(await check(proof),'partial_unanchored');
    DATA._core_source_sha256 = proof.core_source;
    DATA._panel_fields_sha256 = proof.panels;
    assert.equal(await check(proof),'verified');
    assert.equal(await check(null),'not_checked');
    assert.equal(await check({...proof,core_source:'newer'}),'partial_source_changed');
    assert.equal(await check({...proof,panels:'wrong'}),'source_mismatch');
    for (const key of ['done_total','done_recent','opinions','lounge','ceo_briefings',
                       'done_by_owner','archive_decision_total']) {
        const old=DATA[key];
        DATA[key]='mismatched';
        assert.equal(await check(proof),'snapshot_mismatch');
        DATA[key]=old;
    }
})().catch(() => {process.exitCode=1});
"""
        subprocess.run(["node", "-"], input=script, text=True, check=True, timeout=10)

    def test_both_results_required_and_incomplete_log_is_explicit(self):
        for result in (("verified", "partial_source_changed"), ("not_checked", "verified")):
            with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()) as out, \
                 patch.dict(os.environ, {"GITHUB_OUTPUT": tmp+"/out", "EXPECTED_DEPLOY_SHA": NEW["head_sha"],
                                         "EXPECTED_DEPLOY_RUN": "2"}, clear=True), \
                 patch.object(deploy, "verify_assets", return_value=(NEW, {})), \
                 patch.object(deploy, "verify_final_anchor"), patch.object(deploy,"browser_smoke",return_value=result):
                self.assertEqual(deploy.main([]), 0)
                self.assertIn("verified=false", Path(tmp+"/out").read_text())
                self.assertNotIn("DEPLOY_EXACT_VERIFIED", out.getvalue())
        page = Mock()
        page.evaluate.return_value = "private field"
        with self.assertRaisesRegex(RuntimeError, "^OFFICE_PANEL_SOURCE_MISMATCH$"):
            deploy.verify_panel_source(page, None)
