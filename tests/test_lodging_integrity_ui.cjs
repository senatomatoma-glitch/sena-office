const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const html = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');
function renderer(name, next) {
  const begin = html.indexOf('function ' + name + '(');
  const end = html.indexOf('\nfunction ' + next + '(', begin);
  assert.ok(begin >= 0 && end > begin);
  return html.slice(begin, end);
}
function audit(month) {
  const lines = [];
  const body = { appendChild(child) { lines.push(child.textContent); } };
  const document = {
    getElementById(id) { return id === 'precision-audit-body' ? body : {}; },
    createElement() { return { style: {} }; },
  };
  const pay = { ok: true, complete: true, warning_months: 1, months: [month] };
  const DATA = { airbnb_board: { ledger_reconciliation: { ok: true, payment_audit: pay } } };
  vm.runInNewContext(renderer('renderPrecisionAudit', 'renderSourceHealth') +
                     '\nrenderPrecisionAudit();', { document, DATA });
  return lines.join('\n');
}

test('signed official difference stays a warning, never proof of receipt', () => {
  for (const gap of [-1234, 1234]) {
    const month = { month: '2026-05', result: 'official_summary_mismatch',
      official_summary_difference: gap, official_gap_matches_cancellations: true };
    const text = audit(month);
    assert.match(text, /경고 1개월/);
    assert.match(text, /취소 건/);
    assert.match(text, /지급 여부/);
    assert.match(text, gap < 0 ? /1,234 적습니다/ : /1,234 많습니다/);
    assert.doesNotMatch(audit({...month, official_gap_matches_cancellations: false}), /취소 건/);
  }
});

test('unknown today cannot hide a valid tomorrow, or manufacture full occupancy', () => {
  const draw = airbnb => vm.runInNewContext(renderer('abTodayStrip', 'openAirbnb') +
      '\nabTodayStrip();', { DATA: { today_ops: { airbnb } }, esc: String });
  const good = { ok: true, vacant: ['702'] };
  const bad = { ok: false, vacant: [] };
  for (const airbnb of [{ ...bad, tomorrow: good }, { ...good, tomorrow: bad }]) {
    const text = draw(airbnb);
    assert.match(text, /확인 필요/);
    assert.match(text, /1\/5/);
    assert.doesNotMatch(text, /만실/);
  }
  assert.doesNotMatch(draw({ ...bad, tomorrow: bad }), /만실|빈방/);
});
