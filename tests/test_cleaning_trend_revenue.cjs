/* 청소사업 탭 '📈 월별 청소 방 수 · 매출' 카드 — 정산월별 매출 합계·표기·영업이익률.
   mint-ux.js 는 브라우저 IIFE 라 통째로 require 할 수 없으므로,
   실제 구현 함수 본문을 그대로 떼어내 실행해 값만 검증한다(구현을 복사하지 않는다). */
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.join(__dirname, '..');
const SRC = fs.readFileSync(path.join(ROOT, 'assets', 'mint-ux.js'), 'utf8');
const CSS = fs.readFileSync(path.join(ROOT, 'assets', 'mint-ux.css'), 'utf8');
const HTML = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');

function grab(name) {
  const m = SRC.match(new RegExp('function ' + name + '\\([^)]*\\) \\{[\\s\\S]*?\\n  \\}'));
  assert.ok(m, name + ' 구현을 찾지 못했다');
  return m[0];
}

function load(name, extra) {
  const body = grab(name);
  const fn = new Function((extra || '') + '\n' + body + '\n return ' + name + ';');
  return fn();
}

const period = (label, startIso, endIso, lastIso) => ({ title: label, startIso, endIso, lastIso, label: 'x' });

test('정산월 매출 = 그 달(전월 25일~당월 24일) 날짜별 수입의 합', () => {
  const cleanRevOfPeriod = load('cleanRevOfPeriod');
  const byDate = {
    '2026-11-24': 999999,   // 앞 정산월
    '2026-11-25': 10000,    // 시작일 포함
    '2026-12-01': 30000,
    '2026-12-24': 20000,    // 마지막 날 포함
    '2026-12-25': 777777,   // 다음 정산월
  };
  const p = period('2026년 12월', '2026-11-25', '2026-12-25', '2026-12-24');
  assert.equal(cleanRevOfPeriod(byDate, p), 10000 + 30000 + 20000);
  assert.equal(cleanRevOfPeriod(byDate, p, '2026-12-01'), 40000);   // 확정분(그날까지)
  assert.equal(cleanRevOfPeriod(byDate, null), 0);
  assert.equal(cleanRevOfPeriod({}, p), 0);
});

test('카드의 각 달은 cleanRevByDate·revShort 로 매출을 K/M 으로 그리고 툴팁에 정확한 금액·이익률을 넣는다', () => {
  const trend = grab('paintTrend');
  assert.match(trend, /cleanRevByDate\(\)/);
  assert.match(trend, /cleanRevOfPeriod\(revByDate, p\)/);
  assert.match(trend, /cleanRevOfPeriod\(revByDate, p, todayIso\)/);   // 진행 중인 달 확정·예정
  assert.match(trend, /revShort\(c\.rev\)/);
  assert.match(trend, /class="mct-rev"/);
  assert.match(trend, /yen\(c\.rev\)/);                                 // 툴팁 정확한 ¥ 금액
  assert.match(trend, /cleanMonthMargin\(c\.p, c\.rev\)/);
  assert.match(trend, /영업이익률 /);
  assert.doesNotMatch(grab('cleanRevOfPeriod'), /엔/);
});

test('영업이익률 = (shiwa 매출 − shiwa 비용) ÷ shiwa 매출, 비용 입력이 없으면 null — safe·OOKINI 비용은 빼지 않는다', () => {
  const extra = [
    'function payMembers(p) { return [{ name: "mari", total: 1000 }]; }',
    'function evelynPay(p) { return { total: 500 }; }',
    // 2026-12-30: safe·OOKINI 비용은 영업이익률에서 제외 — 호출되면 실패한다
    'function costOf(p, c) { throw new Error("safe·OOKINI 비용은 영업이익률에서 빼야 한다: " + c); }',
  ].join('\n');
  const margin = load('cleanMonthMargin', extra);
  const p = period('2026년 12월', '2026-11-25', '2026-12-25', '2026-12-24');
  // 매출 1500 · 비용 1000+500 = 1500 → 0%
  assert.equal(margin(p, 1500), 0);
  // 매출 3000 → (3000-1500)/3000 = +50%
  assert.equal(margin(p, 3000), 50);
  // 매출 750 → -100%
  assert.equal(margin(p, 750), -100);

  const noCost = load('cleanMonthMargin', [
    'function payMembers(p) { return []; }',
    'function evelynPay(p) { return { total: 0 }; }',
  ].join('\n'));
  assert.equal(noCost(p, 5000), null);   // 비용 미입력 → 비율 없음
  assert.equal(noCost(p, 0), null);      // 매출 0 → 비율 없음
});

test('하단 합계 줄에 방 수 요약과 매출 합계가 함께 있고 좁은 화면에서 줄이 나뉜다', () => {
  const trend = grab('paintTrend');
  assert.match(trend, /해당 정산월 합계 <b>' \+ sum \+ '방<\/b>/);
  assert.match(trend, /매출 합계 <b>' \+ revShort\(revSum\)/);
  assert.match(trend, /mct-frow/);
  assert.match(CSS, /\.mct-foot \{ display: flex; flex-direction: column; gap: 2px;/);
  assert.match(CSS, /\.mct-frow \{ white-space: nowrap; \}/);
});

test('매출 숫자 스타일(파랑)과 좁은 화면 축소 규칙이 있다', () => {
  assert.match(CSS, /\.mct-rev \{[^}]*font-variant-numeric: tabular-nums;[^}]*white-space: nowrap;[^}]*\}/);
  assert.match(CSS, /\.mct-frev b \{ color: #3E6FA6; \}/);
  // 2026-12-19 P2: 모바일 최소 글씨 10px (좁은 화면 축소 규칙도 10px 밑으로 내리지 않는다)
  assert.match(CSS, /@media \(max-width: 390px\) \{[\s\S]*#mx-clean-trend \.mct-val, #mx-clean-trend \.mct-rev, #mx-clean-trend \.mct-m \{ font-size: 10px; \}/);
  assert.match(CSS, /@media \(max-width: 340px\) \{[\s\S]*#mx-clean-trend \.mct-val, #mx-clean-trend \.mct-rev, #mx-clean-trend \.mct-m \{ font-size: 10px; \}/);
});

test('추이 카드 제목에 매출이 함께 적혀 있고 캐시 버전이 올라가 있다', () => {
  assert.match(grab('paintTrend'), /📈 월별 청소 방 수 · 매출/);
  assert.match(HTML, /assets\/mint-ux\.css\?v=(?:4[7-9]|[5-9]\d|\d{3,})/);
  assert.match(HTML, /assets\/mint-ux\.js\?v=(?:89|9\d|\d{3,})/);
});
