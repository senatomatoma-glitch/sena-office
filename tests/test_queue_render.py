"""Offline queue checks. Page content stays in the browser in production."""
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import verify_deployed_office as deploy


class QueueRenderTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(deploy.urllib.request, "urlopen",
                                       side_effect=AssertionError("Unexpected network request")))
        self.enterContext(patch.object(deploy, "load_revision",
                                       side_effect=AssertionError("Unexpected remote revision request")))

    def test_grouped_cards_and_snapshot_corruption(self):
        # CI installs Playwright only in the separate browser job. Run the
        # shipped renderer and verifier here with synthetic DOM/layout signals.
        source = (ROOT / "index.html").read_text(encoding="utf-8")

        def section(start, end):
            begin = source.index(start)
            return source[begin:source.index(end, begin)]

        renderer = (section("let curQStatus =", "function showTab(")
                    + section("function ticketCardHtml(", "function formatMdRich(")
                    + section("function qSortActive(", "function loungeParseTs("))
        script = "const matchesQueue = " + deploy.QUEUE_RENDER_MATCH + ";\n" + renderer + r"""
const assert = require('node:assert/strict');
const DATA = {tickets: [
    {ticket:'T-9', title:'Synthetic  one', status:'완료', type:'단발', area:'A'},
    {ticket:'T-1', title:'Two', status:'실행 중', type:'상시', area:'B'},
    {ticket:'', title:'No identifier', status:'기타'}
]};
const localStorage = {getItem: () => null};
const fields = {'queue-summary': {}, 'queue-list-count': {}, 'queue-list': {}};
const element = (innerText, children={}) => ({
    innerText,
    checkVisibility: () => true,
    getBoundingClientRect: () => ({width: 80, height: 12}),
    querySelector: selector => children[selector] || null
});
const children = {};
const queue = element('', children);
const document = {
    getElementById: key => fields[key],
    querySelectorAll: () => [],
    querySelector: selector => selector === '#tab-queue.active #queue-wrap' ? queue : null
};
let rows, list;
function render() {
    renderQueue();
    children['#queue-summary .qs-top b'] = element(
        fields['queue-summary'].innerHTML.match(/class="qs-top"><b>([^<]*)/)[1]);
    children['#queue-list-count'] = element(fields['queue-list-count'].innerText);
    const html = fields['queue-list'].innerHTML;
    const pattern = /class="card" onclick="([^"]+)">[\s\S]*?<strong>([^<]*)<\/strong>[\s\S]*?class="t-title">([^<]*)</g;
    rows = [...html.matchAll(pattern)].map(([, action, heading, title]) => ({
        ...element('', {'.card-head > strong': element(heading), '.t-title': element(title)}),
        getAttribute: key => key === 'onclick' ? action : null
    }));
    list = children['#queue-list'] = element('', {
        '.empty-card': html.includes('class="empty-card"') ? element('empty') : null
    });
    list.querySelectorAll = key => key === '.card' ? rows : [];
}
render();
assert.equal(rows[0].getAttribute('onclick'), 'openTicket(1)');
assert.equal(matchesQueue(), true);
for (const mutate of [
    () => rows.pop(),
    () => { rows[1] = rows[0]; },
    () => { rows[0].querySelector('.card-head > strong').innerText = 'T-10 · B · 상시'; },
    () => { rows[2].querySelector('.t-title').innerText = 'Replaced'; },
    () => { rows[0].checkVisibility = () => false; },
    () => { rows[0].querySelector('.card-head > strong').checkVisibility = () => false; },
    () => { rows[0].getBoundingClientRect = () => ({width: 0, height: 0}); },
    () => { rows[0].getAttribute = () => 'openTicket(2)'; },
    () => { children['#queue-list-count'].innerText = '총 99건'; },
    () => { children['#queue-summary .qs-top b'].innerText = '총 99건'; }
]) {
    render();
    mutate();
    assert.equal(matchesQueue(), false);
}
DATA.tickets = [];
render();
assert.equal(matchesQueue(), true);
list.querySelector = () => null;
assert.equal(matchesQueue(), false);
"""
        subprocess.run(["node", "-"], input=script, check=True, text=True, timeout=10, cwd=ROOT)

    def test_error_log_and_exception_do_not_expose_ticket_text(self):
        page = Mock()
        page.wait_for_function.side_effect = RuntimeError("private synthetic title")
        log = StringIO()
        with redirect_stdout(log), self.assertRaisesRegex(RuntimeError, "^QUEUE_TICKET_RENDER_MISMATCH$"):
            deploy.verify_queue_render(page)
        self.assertEqual(log.getvalue().strip(), "DEPLOY_QUEUE_RENDER failed snapshot=unverified")
        page.wait_for_function.assert_called_once_with(deploy.QUEUE_RENDER_MATCH, timeout=5000)
        page.locator.assert_not_called()

    def test_asset_recheck_never_reports_a_new_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary = Path(tmp) / "summary"
            log = StringIO()
            env = {"EXPECTED_DEPLOY_SHA": "a" * 40, "EXPECTED_DEPLOY_RUN": "1",
                   "GITHUB_STEP_SUMMARY": str(summary)}
            with patch.dict(os.environ, env, clear=True), redirect_stdout(log), \
                 patch.object(deploy, "verify_assets", return_value=({}, {})), \
                 patch.object(deploy, "verify_final_anchor") as anchor, \
                 patch.object(deploy, "browser_smoke") as browser:
                self.assertEqual(deploy.main(["--assets-only"]), 0)
            browser.assert_not_called()
            anchor.assert_called_once()
            self.assertIn("DEPLOY_QUEUE_RENDER not_run", log.getvalue())
            self.assertNotIn("DEPLOY_QUEUE_RENDER verified", log.getvalue())
            self.assertIn("were not rerun", summary.read_text())
