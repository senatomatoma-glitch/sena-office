/* 청소 매출·방 수 집계는 shiwa(시아와세)만 — safe·OOKINI 합계 제외 (2026-12-30 세나님 지시 "시이와세만 카운트 해줘").
   - revOf/cleanRevenue/cleanRevByDate/cleanMonthMargin/paintRevenue/paintTrend 와 index.html fallback 확인.
   - 7·8층 제외(서버가 s·sn 에서 이미 뺌)와 revShort(K/M)는 그대로 유지된다.
   mint-ux.js 는 브라우저 IIFE 라 통째로 require 할 수 없으므로 실제 구현 함수 본문을 그대로 떼어내 실행한다. */
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.join(__dirname, '..');
const SRC = fs.readFileSync(path.join(ROOT, 'assets', 'mint-ux.js'), 'utf8');
const HTML = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');

function grab(name) {
  const m = SRC.match(new RegExp('function ' + name + '\\([^)]*\\) \\{[\\s\\S]*?\\n  \\}'));
  assert.ok(m, name + ' 구현을 찾지 못했다');
  return m[0];
}

const PERIOD = {
  startIso: '2026-11-25', endIso: '2026-12-25', lastIso: '2026-12-24',
  title: '2026년 12월', label: '11/25 ~ 12/24',
};

const DATA = {
  today: '2026-12-30',
  cleaning_revenue: {
    days: [
      // 정산 기간 안 — shiwa 10,000(4방) + safe 3,000(1건)
      { d: '2026-11-26', sr: 8000, sl: 2000, sv: 0, s: 10000, sn: 4, f: 3000, fe: 500, fl: 0, fn: 1, o: 0, oe: 0, ol: 0, on: 0, x78: 500, n78: 1 },
      // safe 4,000(2건) · OOKINI 5,000(2건) 만 있는 날 — shiwa 0
      { d: '2026-12-01', sr: 0, sl: 0, sv: 0, s: 0, sn: 0, f: 4000, fe: 0, fl: 0, fn: 2, o: 5000, oe: 0, ol: 0, on: 2, x78: 0, n78: 0 },
      // 정산 기간 밖(다음 정산월) — 세지 않는다
      { d: '2026-12-26', sr: 70000, sl: 0, sv: 0, s: 77777, sn: 9, f: 0, o: 0, fn: 0, on: 0, x78: 0, n78: 0 },
    ],
  },
  cleaning_pay: {
    transport: [
      { n: 'mari', d: '2026-11-26', a: 1200 },
      { n: 'mari', d: '2026-12-01', a: 800 },
      { n: 'mari', d: '2026-12-26', a: 9999 },   // 기간 밖
    ],
  },
};

function loadRevOf(data) {
  const body = grab('revOf');
  return new Function('var DATA = ' + JSON.stringify(data || DATA) + ';\n'
    + 'function D() { return DATA; }\n' + body + '\n return revOf;')();
}

test('revOf: total = shiwa(s) + 실비 교통비(tr) 만 — safe(f)·OOKINI(o)는 total 에 넣지 않는다', () => {
  const revOf = loadRevOf();
  const r = revOf(PERIOD);
  assert.equal(r.s, 10000);
  assert.equal(r.tr, 2000);            // 1200 + 800 (기간 밖 9999 제외)
  assert.equal(r.f, 7000);             // 참고용으로는 그대로 모은다
  assert.equal(r.o, 5000);
  assert.equal(r.sn, 4);
  assert.equal(r.fn, 3);
  assert.equal(r.on, 2);
  assert.equal(r.total, 12000);        // 10000 + 2000 — f·o 미포함
  assert.equal(r.total, r.s + r.tr);
  assert.notEqual(r.total, r.s + r.tr + r.f + r.o);
  assert.equal(r.has, true);
  // 확정분(오늘까지)도 shiwa 만
  const conf = revOf(PERIOD, '2026-11-30');
  assert.equal(conf.total, 10000 + 1200);
  assert.equal(conf.f, 3000);
  assert.equal(conf.o, 0);
});

test('revOf: safe·OOKINI 만 있는 기간은 총 매출 0 · has=false (기록 없음)', () => {
  const onlyOther = {
    cleaning_revenue: { days: [{ d: '2026-12-01', s: 0, sn: 0, f: 4000, fn: 2, o: 5000, on: 2 }] },
    cleaning_pay: { transport: [] },
  };
  const r = loadRevOf(onlyOther)(PERIOD);
  assert.equal(r.total, 0);
  assert.equal(r.f, 4000);
  assert.equal(r.o, 5000);
  assert.equal(r.has, false);
});

test('cleanRevenue: 확정·예상 방 수는 shiwa 청구 방 수(sn)만 — fn·on 제외', () => {
  const rvFn = new Function(
    'var DATA = ' + JSON.stringify(DATA) + ';\n'
    + 'function D() { return DATA; }\n'
    + 'function isoOfDate() { return "2026-12-30"; }\n'
    + 'function dateFromIso() { return { y: 2026 }; }\n'
    + 'function settleAnchor(d) { return d; }\n'
    + 'function periodOf() { return ' + JSON.stringify(PERIOD) + '; }\n'
    + 'function dayGap() { return 5; }\n'
    + grab('revOf') + '\n' + grab('cleanRevenue') + '\n return cleanRevenue;'
  );
  const rv = rvFn()();
  assert.equal(rv.ok, true);
  assert.equal(rv.has, true);
  assert.equal(rv.conf.total, 12000);
  assert.equal(rv.exp.total, 12000);
  assert.equal(rv.confRooms, 4);       // sn 만 (fn 3 · on 2 미포함)
  assert.equal(rv.expRooms, 4);
  assert.equal(rv.pct, 100);
  assert.equal(rv.title, '2026년 12월');
});

test('paintRevenue: KPI·차액·영업이익률은 shiwa 만 더하고, safe·OOKINI 블록은 "합계 제외"로 남긴다', () => {
  const code = [
    'var DATA = ' + JSON.stringify(DATA) + ';',
    'function D() { return DATA; }',
    'var BOX = { innerHTML: "" };',
    'function el() { return BOX; }',
    // shiwa 멤버 급여 3,000(교통 500 포함) · EVELYN 주급 700
    'function payMembers() { return [{ name: "a", total: 3000, tr: 500 }]; }',
    'function evelynPay() { return { rooms: 1, rate: 600, leader: 0, tr: 100, roomPay: 600, total: 700 }; }',
    // safe 비용 400 · OOKINI 비용 300 — 합계에 들어가면 안 된다
    'function costOf(p, c) { return c === "safe" ? { has: true, sal: 0, tr: 0, la: 0, ot: 0, tot: 400 }'
      + ' : { has: true, sal: 0, tr: 0, la: 0, ot: 0, tot: 300 }; }',
    'function yen(v) { return "¥" + Math.round(Number(v) || 0).toLocaleString("en-US"); }',
    'function esc(s) { return String(s); }',
    'function isoOfDate() { return "2099-01-01"; }',
    grab('revOf'),
    grab('syen'),
    grab('paintRevenue'),
    'return { paintRevenue: paintRevenue, box: BOX };',
  ].join('\n');
  const api = new Function(code)();
  const paintRevenue = api.paintRevenue;
  assert.equal(paintRevenue(PERIOD), true);
  const html = api.box.innerHTML;
  // shiwa 매출 = sr 8,000 + sl 2,000 + tr 2,000 = 12,000 · shiwa 비용 = 3,000 + 700 = 3,700
  // 차액 8,300 ÷ 12,000 = 69.2%
  assert.match(html, /<span class="mcr-kk">shiwa 매출<\/span><b>¥12,000<\/b>/);
  assert.match(html, /<span class="mcr-kk">shiwa 비용<\/span><b>¥3,700<\/b>/);
  assert.match(html, /<span class="mcr-kk">영업이익률<\/span><b>69\.2%<\/b>/);
  assert.match(html, /<span>차액 \(shiwa\)<\/span><b>¥8,300<\/b>/);
  // safe(7,000 + 4,000)·OOKINI(5,000)는 KPI 합계에 절대 안 들어간다
  assert.doesNotMatch(html, /<span class="mcr-kk">총 매출<\/span>/);
  assert.doesNotMatch(html, /<span class="mcr-kk">shiwa 매출<\/span><b>¥28,000<\/b>/);
  // safe·OOKINI 블록은 남되 "합계 제외" 배지가 두 번 붙는다
  assert.equal((html.match(/class="mcr-bx excl">합계 제외<\/span>/g) || []).length, 2);
  assert.match(html, /<b class="mcr-bn">safe<\/b>/);
  assert.match(html, /<b class="mcr-bn">OOKINI<\/b>/);
  // 기준 보기에도 shiwa만 규칙이 남는다
  assert.match(html, /매출·방 수·차액·영업이익률 합계는 shiwa\(시아와세\)만 — safe·OOKINI는 합계 제외/);
  // 구현 자체: totalRev = shiwaRev · totalCost = shiwaCost
  assert.match(grab('paintRevenue'), /var totalRev = shiwaRev;/);
  assert.match(grab('paintRevenue'), /var totalCost = shiwaCost;/);
  // safe·OOKINI 비용이 아직 없어도 합계 경고(missing)에는 넣지 않는다
  assert.doesNotMatch(grab('paintRevenue').match(/function clientBlock[\s\S]*?\n    \}/)[0], /missing\.push/);
});

test('paintTrend: 방 수 막대는 cleaning_revenue 의 sn(shiwa · 7·8층 제외)만 쓴다 — cleaning.days total 미사용', () => {
  const trend = grab('paintTrend');
  assert.match(trend, /\(\(d\.cleaning_revenue \|\| \{\}\)\.days \|\| \[\]\)\.forEach/);
  assert.match(trend, /var n = Number\(x && x\.sn\) \|\| 0;/);
  assert.doesNotMatch(trend, /\(d\.cleaning \|\| \{\}\)\.days/);
  assert.match(trend, /shiwa만 · 7·8층 제외/);
  assert.match(trend, /※ shiwa\(시아와세\)만 — safe·OOKINI 합계 제외/);
  // 막대 숫자·합계가 sn 합과 맞는지: cleanRevByDate 와 같은 기간 경계(>= startIso && <= lastIso)
  assert.match(trend, /if \(ds >= p\.startIso && ds <= p\.lastIso\) \{ total \+= sums\[ds\]; has = true; \}/);
});

test('cleanMonthMargin 은 safe·OOKINI 비용(costOf)을 부르지 않는다', () => {
  const body = grab('cleanMonthMargin');
  assert.doesNotMatch(body, /costOf\(/);
  assert.match(body, /cost \+= evelynPay\(period\)\.total;/);
});

test('index.html fallback(clRevOf·clCleanRevenueFallback)도 shiwa 만 센다', () => {
  assert.match(HTML, /out\.total = out\.s \+ out\.tr;\s+\/\/ shiwa만 — safe\(f\)·OOKINI\(o\)는 합계 제외/);
  assert.doesNotMatch(HTML, /out\.total = out\.s \+ out\.tr \+ out\.f \+ out\.o;/);
  assert.match(HTML, /const roomsOf = o => Number\(o\.sn\) \|\| 0;    \/\/ shiwa 방 수만/);
  assert.doesNotMatch(HTML, /const roomsOf = o => \(Number\(o\.sn\) \|\| 0\) \+ \(Number\(o\.fn\) \|\| 0\) \+ \(Number\(o\.on\) \|\| 0\);/);
  assert.match(HTML, /if \(s > 0\) out\.has = true;\s+\/\/ shiwa만/);
});

test('서버 source 문구와 예전 7·8층·revShort 수정은 그대로 남아 있다', () => {
  const py = fs.readFileSync(path.join(ROOT, 'scripts', 'office_cleaning_finance.py'), 'utf8');
  assert.match(py, /합계는 shiwa만/);
  assert.ok(py.includes('EXCLUDED_FLOOR_ROOM_RE = re.compile(r"^[78]\\d{2}(?:\\D|$)")'));
  assert.match(SRC, /if \(n >= 999500\) return \(Math\.round\(n \/ 10000\) \/ 100\) \+ 'M';/);
});
