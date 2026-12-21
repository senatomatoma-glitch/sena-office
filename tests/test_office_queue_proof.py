"""Offline checks for the 17-field source and the visible queue columns."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import office_queue_proof as proof
import verify_deployed_office as deploy


HEADER = [""] * 5 + ["상태"] + [""] * 8 + ["제목·요청 요약", "", "티켓 번호"]
ROW = ["", "Synthetic", "One", "", "Owner", "실행 중", "2020", "", "Reviewer",
       "", "", "", "", "12/20", "샘플", "Synthetic\nmemo", "T-000"]
ROWS = [[], HEADER, ROW, [], ROW[:15]]
FIELDS = ("time area type director owner status started finished verifier ver_started "
          "final_owner final_time priority deadline title memo ticket").split()


class QueueProofTests(unittest.TestCase):
    def test_revision_and_ticket_projection_are_distinct(self):
        value = proof.queue_proof(ROWS)
        self.assertEqual(value["tickets"], proof.digest([ROW, ROW[:15] + ["", ""]]))
        altered = proof.queue_proof(ROWS + [["untitled"]])
        self.assertEqual(value["tickets"], altered["tickets"])
        self.assertNotEqual(value["source"], altered["source"])
        with self.assertRaises(ValueError):
            proof.queue_proof([ROW])

    def test_single_use_private_file_and_no_source_text_in_logs(self):
        sync = Mock()
        from test_office_efficiency import CORE_ROWS
        from office_source_audit import CORE_RANGES
        from run_office_sync import expected_core_projection
        sync.fetch_ranges.return_value = CORE_ROWS
        projection = expected_core_projection(*CORE_ROWS)
        sync.expected_core_projection.return_value = projection
        expected = proof.queue_proof(CORE_ROWS[0])
        expected.update(proof.panel_proof(CORE_ROWS, projection[0]))
        with tempfile.TemporaryDirectory() as d, patch.dict(sys.modules, run_office_sync=sync), \
                patch.dict(os.environ, RUNNER_TEMP=d, GOOGLE_SA_JSON="{}"), redirect_stdout(io.StringIO()) as log:
            proof.prepare_proof()
            self.assertNotIn("GOOGLE_SA_JSON", os.environ)
            self.assertEqual(proof.proof_file().stat().st_mode & 0o777, 0o600)
            self.assertEqual(proof.take_proof(), expected)
            self.assertIsNone(proof.take_proof())
            sync.fetch_ranges.assert_called_once_with(sync.get_google_token.return_value, list(CORE_RANGES))
            os.environ["GOOGLE_SA_JSON"] = "{}"
            sync.fetch_ranges.side_effect = ValueError("synthetic sensitive text")
            proof.prepare_proof()
            self.assertIsNone(proof.take_proof())
            self.assertEqual(log.getvalue().splitlines(),
                             ["DEPLOY_QUEUE_SOURCE read", "::warning::DEPLOY_QUEUE_SOURCE unavailable"])

    def test_rendered_fields_and_changed_source(self):
        expected = proof.queue_proof([HEADER, ROW])
        script = "const check = " + deploy.QUEUE_SHEET_MATCH + ";\n"
        script += "const proof = " + json.dumps(expected) + ";\n"
        script += "const t = " + json.dumps(dict(zip(FIELDS, ROW))) + ";\n"
        script += r"""
const assert = require("node:assert/strict");
const crypto = require("node:crypto").webcrypto;
const DATA = {tickets:[t], _queue_source_sha256:proof.source, _queue_fields_sha256:proof.tickets};
const el = innerText => ({innerText, checkVisibility:()=>true, getBoundingClientRect:()=>({width:5,height:4})});
const status = el(t.status), owner = el(t.owner), reviewer = el(t.verifier);
reviewer.nextSibling = {textContent:' · 마감: '+t.deadline};
const card = {getAttribute:()=> 'openTicket(0)', querySelector:()=>el(''),
              querySelectorAll: q=>q==='.card-head .badge' ? [el('checked'), status] : [owner, reviewer]};
const document = {querySelectorAll:()=>[card]};
(async () => {
   assert.equal(await check(proof), 'verified');
   assert.equal(await check(null), 'not_checked');
   assert.equal(await check({...proof,source:'changed'}), 'partial_source_changed');
   assert.equal(await check({...proof,tickets:'changed'}), 'source_mismatch');
   for (const element of [status, owner, reviewer]) {
       const prev = element.innerText; element.innerText = 'wrong';
       assert.equal(await check(proof),'render_mismatch');
       element.innerText = prev;
   }
   reviewer.nextSibling.textContent += 'wrong';
   assert.equal(await check(proof),'render_mismatch');
   reviewer.nextSibling.textContent = ' · 마감: '+t.deadline;
   t.final_time = 'changed';
   assert.equal(await check(proof),'snapshot_mismatch');
   delete DATA._queue_source_sha256;
   assert.equal(await check(proof),'partial_unanchored');
})().catch(() => {process.exitCode = 1;});
"""
        subprocess.run(["node", "-"], input=script, text=True, check=True, timeout=10)

    def test_no_marker_if_missing_changed_or_partial(self):
        for state in ("not_checked", "partial_source_changed", "partial_unanchored", "verified"):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as d, redirect_stdout(io.StringIO()), \
                 patch.dict(os.environ, GITHUB_OUTPUT=d+"/out", GITHUB_STEP_SUMMARY=d+"/summary",
                            EXPECTED_DEPLOY_SHA="a"*40, EXPECTED_DEPLOY_RUN="1"), \
                 patch.object(deploy, "verify_assets", return_value=({}, {})), \
                 patch.object(deploy, "verify_final_anchor"), patch.object(deploy, "browser_smoke", return_value=(state, state)):
                self.assertEqual(deploy.main([]), 0)
                outputs = (Path(d) / "out").read_text()
                self.assertIn("queue_sheet=" + state, outputs)
                self.assertEqual("verified=true" in outputs, state == "verified")

    def test_untrusted_browser_result_or_exception_cannot_expose_text(self):
        page = Mock()
        with redirect_stdout(io.StringIO()) as log:
            page.evaluate.return_value = "synthetic sensitive value"
            with self.assertRaisesRegex(RuntimeError, "^QUEUE_SOURCE_CHECK_FAILED$"):
                deploy.verify_queue_source(page, None)
            page.evaluate.side_effect = Exception("synthetic sensitive error")
            with self.assertRaisesRegex(RuntimeError, "^QUEUE_SOURCE_CHECK_ERROR$"):
                deploy.verify_queue_source(page, None)
            self.assertNotIn("synthetic", log.getvalue())
