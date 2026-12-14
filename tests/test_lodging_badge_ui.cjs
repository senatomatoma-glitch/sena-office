// 숙박 사업부 카드의 매출 칸·'확인 전' 배지 규칙(2026-12-14).
// 전달(마감)·익월·다다음달(예상치)에는 배지를 달지 않고, 공식 수입 확인이 남은 당월에만 단다.
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');
const start = html.indexOf('function abYen(n)');
const end = html.indexOf('\nfunction renderAirbnbBoard()', start);
assert.ok(start >= 0 && end > start, 'revenue view helpers present');
const helpers = html.slice(start, end);

function view(month) {
  const ctx = { Number, String, Math };
  vm.runInNewContext(helpers + '\nthis.result = abRevView(input);', Object.assign(ctx, { input: month }));
  return ctx.result;
}

const settled = { role: '전달', revenue_state: 'settled', has_rev: true, total: 900000,
                  revenue_official: false, expected: 0 };
const official = { role: '당월', revenue_state: 'official', has_rev: true, total: 1600000,
                   revenue_official: true };
const waiting = { role: '당월', revenue_state: 'waiting', has_rev: false, total: null,
                  revenue_official: false };
const waitingWithNumber = { role: '당월', revenue_state: 'waiting', has_rev: true, total: 500000,
                            revenue_official: false };
const forecast = { role: '익월', revenue_state: 'forecast', has_rev: true, total: 700,
                   revenue_official: false, expected: 700 };
const forecast2 = { role: '다다음달', revenue_state: 'forecast', has_rev: true, total: 300,
                    revenue_official: false, expected: 300 };

test('closed past month keeps its amount without a pending-official badge', () => {
  const v = view(settled);
  assert.equal(v.text, '¥900,000');
  assert.equal(v.tag, '');
});

test('future months are booking estimates, not pending confirmation', () => {
  assert.equal(view(forecast).tag, '');
  assert.equal(view(forecast2).tag, '');
});

test('current month with the official line is clean', () => {
  const v = view(official);
  assert.equal(v.text, '¥1,600,000');
  assert.equal(v.tag, '');
});

test('current month without the official line waits instead of inventing a number', () => {
  const v = view(waiting);
  assert.equal(v.text, '확인 대기');
  assert.equal(v.tag, '');
});

test('a number shown before official confirmation still carries the badge', () => {
  assert.ok(view(waitingWithNumber).tag.includes('확인 전'));
});

test('older payloads without revenue_state fall back to the month role', () => {
  const legacyPast = { role: '전달', has_rev: true, total: 900000, revenue_official: false };
  const legacyCurrent = { role: '당월', has_rev: true, total: 1000, revenue_official: false };
  const legacyNext = { role: '익월', has_rev: true, total: 500, revenue_official: false };
  assert.equal(view(legacyPast).tag, '');
  assert.equal(view(legacyNext).tag, '');
  assert.ok(view(legacyCurrent).tag.includes('확인 전'));
  assert.equal(view({ role: '당월', has_rev: false }).text, '확인 대기');
});

test('the blanket badge rule is gone from the card renderer', () => {
  assert.ok(!html.includes('m.has_rev && m.revenue_official === false'));
  assert.ok(html.includes('abRevView(m)'));
});
