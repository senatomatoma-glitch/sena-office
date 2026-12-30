/* 7·8층 호실(702·705·802·803·805) 매출 제외 — 화면 쪽 확인(2026-12-30).
   서버(build_cleaning_revenue)가 날마다 x78(뺀 금액)·n78(뺀 행 수)을 남기고,
   화면은 그 값을 정산월 매출 요약에 안내 한 줄로 보여준다. */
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

function load(name, extra) {
  const body = grab(name);
  const fn = new Function((extra || '') + '\n' + body + '\n return ' + name + ';');
  return fn();
}

const DATA = {
  cleaning_revenue: {
    days: [
      // 7·8층 호실 1행(705 · 1,837.5)은 서버가 매출에서 빼고 sl 1,500 만 남겼다
      { d: '2026-12-26', sr: 3675, sl: 1500, sv: 0, s: 5175, sn: 2, f: 0, o: 0, x78: 1837.5, n78: 1 },
      { d: '2026-12-27', sr: 2317.5, sl: 0, sv: 0, s: 2317.5, sn: 1, f: 0, o: 0, x78: 9187.5, n78: 5 },
      { d: '2026-12-28', sr: 1837.5, sl: 0, sv: 0, s: 1837.5, sn: 1, f: 10000, o: 0, x78: 0, n78: 0 },
    ],
  },
  cleaning_pay: { transport: [] },
};
const PERIOD = { startIso: '2026-12-25', endIso: '2027-01-25' };   // 1월 정산월(12/25~1/24)

test('revOf 는 7·8층 제외 금액(x78)·건수(n78)를 정산 기간만큼 더한다', () => {
  const revOf = load('revOf', 'var DATA = ' + JSON.stringify(DATA) + '; function D() { return DATA; }');
  const r = revOf(PERIOD);
  assert.equal(r.x78, 1837.5 + 9187.5);
  assert.equal(r.n78, 6);
  assert.equal(r.s, 5175 + 2317.5 + 1837.5);
  assert.equal(r.s, r.sr + r.sl + r.sv);
  // 기간 밖 날짜는 세지 않는다
  const out = revOf({ startIso: '2026-12-27', endIso: '2026-12-28' });
  assert.equal(out.n78, 5);
  assert.equal(out.x78, 9187.5);
});

test('정산월 매출·비용 요약에 7·8층 매출 제외 안내 한 줄이 보인다', () => {
  const rev = grab('paintRevenue');
  assert.match(rev, /r\.n78 > 0/);
  assert.match(rev, /7·8층 호실\(702·705·802·803·805\)은 매출에서 빼요/);
  assert.match(rev, /yen\(r\.x78\)/);
  assert.match(rev, /r\.n78 \+ '방 제외/);
  assert.match(rev, /배정·급여·리더 수당은 그대로/);
  // 기준 보기 각주에도 규칙이 남는다
  assert.match(rev, /more\.push\('7·8층 호실\(702·705·802·803·805\)은 매출에서만 빼요/);
});

test('월별 청소 방 수·매출 추이에 7·8층 제외가 표시된다', () => {
  const trend = grab('paintTrend');
  assert.match(trend, /까지 · shiwa만 · 7·8층 제외/);
  assert.match(trend, /※ 7·8층 호실\(702·705·802·803·805\) 매출 제외/);
  assert.match(trend, /※ shiwa\(시아와세\)만 — safe·OOKINI 합계 제외/);
});

test('index.html 달력 안내·사업부별 매출 줄에도 7·8층 제외가 적혀 있다', () => {
  assert.match(HTML, /날짜 칸 <b>수입<\/b>은 shiwa\(시아와세\)만 셈해요 — safe·OOKINI 합계 제외, 7·8층 호실\(702·705·802·803·805\) 매출 제외/);
  assert.match(HTML, /정산월 \$\{clSpan\} · 예상 포함 \$\{bzYen\(clExp\)\} · shiwa만 · 7·8층 제외/);
  assert.match(HTML, /shiwa\(시아와세\)만 — safe·OOKINI 합계 제외 · 7·8층 호실\(702·705·802·803·805\) 매출 제외 \| 탭 열기/);
  // 자체 계산 fallback(clRevOf)도 x78·n78 을 그대로 모은다
  assert.match(HTML, /out\.x78 \+= Number\(x\.x78\) \|\| 0; out\.n78 \+= Number\(x\.n78\) \|\| 0;/);
});

test('mint-ux.js 캐시 버전이 올라가 있다', () => {
  assert.match(HTML, /assets\/mint-ux\.js\?v=100/);
  assert.match(HTML, /assets\/mint-ux\.css\?v=56/);
});
