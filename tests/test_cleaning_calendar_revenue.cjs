/* 청소 달력 날짜 칸의 하루 수입(확정·예정) 표기와 계산.
   mint-ux.js 는 브라우저 IIFE 라 통째로 require 할 수 없으므로,
   실제 구현 함수 본문을 그대로 떼어내 실행해 값만 검증한다(구현을 복사하지 않는다). */
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');

const SRC = fs.readFileSync(path.join(__dirname, '..', 'assets', 'mint-ux.js'), 'utf8');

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

test('하루 수입은 9K · 25.8K · 1.05M 처럼 K/M 으로 줄이고 엔은 붙이지 않는다', () => {
  const revShort = load('revShort');
  assert.equal(revShort(0), '');
  assert.equal(revShort(null), '');
  assert.equal(revShort(-500), '');
  assert.equal(revShort(800), '800');
  assert.equal(revShort(999), '999');
  assert.equal(revShort(1000), '1K');
  assert.equal(revShort(9000), '9K');
  assert.equal(revShort(9500), '9.5K');
  assert.equal(revShort(9999), '10K');
  assert.equal(revShort(10000), '10K');          // 1만 엔 = 10K (1M 아님)
  assert.equal(revShort(12000), '12K');
  assert.equal(revShort(13500), '13.5K');
  assert.equal(revShort(25800), '25.8K');
  assert.equal(revShort(30900), '30.9K');
  assert.equal(revShort(122500), '122.5K');      // 12만 2,500 엔 = 122.5K
  assert.equal(revShort(999499), '999.5K');
  assert.equal(revShort(999500), '1M');          // 100만 엔 = 1M
  assert.equal(revShort(1000000), '1M');
  assert.equal(revShort(1046245), '1.05M');      // 104만 6,245 엔 = 1.05M
  assert.equal(revShort(1200000), '1.2M');
  assert.equal(revShort(4527100), '4.53M');      // 452만 7,100 엔 = 4.53M
  assert.doesNotMatch(grab('revShort'), /엔/);
});

/* 회귀(2026-12-30): 1만 엔 단위(만)를 M(백만)으로 붙여 금액이 100배로 보였다.
   표기 숫자 × 단위(K=1,000 · M=1,000,000)가 실제 엔화 금액과 맞는지 전수 검산한다. */
test('회귀: K·M 표기를 되돌려 읽으면 실제 ¥ 금액과 일치한다 (¥1,046,245 ≠ 104.62M)', () => {
  const revShort = load('revShort');
  const back = (s) => {
    const m = String(s).match(/^(\d+(?:\.\d+)?)([KM]?)$/);
    assert.ok(m, '숫자+K/M 꼴이 아니다: ' + s);
    return Number(m[1]) * (m[2] === 'M' ? 1e6 : (m[2] === 'K' ? 1e3 : 1));
  };
  const cases = [25800, 31700, 1046245, 1235800, 4527100, 84700, 912300, 999500, 1000000, 1200000, 9999999];
  cases.forEach((yen) => {
    const shown = revShort(yen);
    const approx = back(shown);
    // 반올림 오차(표기 최소 단위의 1/2) 안에서만 실제 금액과 같아야 한다
    const unit = /M$/.test(shown) ? 1e4 : (/K$/.test(shown) ? 10 : 1);
    assert.ok(Math.abs(approx - yen) <= unit / 2 + 1e-6, yen + ' → ' + shown + ' (' + approx + ')');
  });
  assert.equal(revShort(1046245), '1.05M');
  assert.notEqual(revShort(1046245), '104.62M');
  assert.equal(revShort(25800), '25.8K');
  assert.notEqual(revShort(25800), '2.58M');
  assert.ok(back(revShort(1046245)) < 1046245 * 1.01);
});

test('하루 수입 = shiwa(s) + 실비 교통비(a) 만 날짜별로 더한다 — safe(f)·OOKINI(o) 제외', () => {
  const cleanRevByDate = load('cleanRevByDate',
    'var DATA = { cleaning_revenue: { days: ['
    + ' { d: "2026-12-15", s: 33237.5, f: 0, o: 0 },'
    + ' { d: "2026-12-16", s: 30900, f: 5000, o: 0 },'
    + ' { d: "2026-12-17", s: 12025, f: 0, o: 3000 },'
    + ' { d: "2026-12-18", s: 0, f: 40000, o: 0 },'
    + ' { d: "2026-12-19", s: 0, f: 0, o: 11000 } ] },'
    + ' cleaning_pay: { transport: ['
    + ' { d: "2026-12-16", n: "mari", a: 2040 },'
    + ' { d: "2026-12-17", n: "mari", a: 0 } ] } };'
    + ' function D() { return DATA; }');
  const out = cleanRevByDate();
  assert.equal(out['2026-12-15'], 33237.5);
  assert.equal(out['2026-12-16'], 30900 + 2040);   // safe f 5000 은 합계 제외
  assert.equal(out['2026-12-17'], 12025);       // 교통비 0 · OOKINI o 3000 은 더하지 않는다
  assert.equal(out['2026-12-18'], undefined);   // safe 만 있는 날은 수입 없음
  assert.equal(out['2026-12-19'], undefined);   // OOKINI 만 있는 날은 수입 없음
});

test('확정·예정 구분은 데이터 기준 오늘(DATA.today)을 쓴다', () => {
  const dataTodayIso = load('dataTodayIso',
    'var DATA = { today: "2026-12-16" }; function D() { return DATA; }');
  assert.equal(dataTodayIso(), '2026-12-16');
  const fallback = load('dataTodayIso',
    'var DATA = { today: "" }; function D() { return DATA; }'
    + ' function isoOfDate(d) { return "FALLBACK"; }');
  assert.equal(fallback(), 'FALLBACK');
});

test('달력 칸은 확정/예정 배지와 함께 금액을 그린다', () => {
  const cell = grab('calCellHtml');
  assert.match(cell, /revAmt/);
  assert.match(cell, /revConf \? '확정' : '예정'/);
  assert.match(cell, /revShort\(revAmt\)/);
  assert.match(cell, /확정 ' : '예정 '\) \+ yen\(revAmt\)/);   // 툴팁에 정확한 ¥ 금액
  const cal = grab('paintCalendar');
  assert.match(cal, /cleanRevByDate\(\)/);
  assert.match(cal, /dataTodayIso\(\)/);
});

test('달력 CSS 에 확정(민트)·예정(호박) 칸 스타일이 있다', () => {
  const css = fs.readFileSync(path.join(__dirname, '..', 'assets', 'mint-ux.css'), 'utf8');
  assert.match(css, /\.mc-rev-c \{[^}]*#E7F8F1/);
  assert.match(css, /\.mc-rev-p \{[^}]*#FFF4E3/);
  assert.match(css, /\.mc-rev \.mc-rl-s \{ display: inline; \}/);
});

test('매출·비용 요약에 영업이익률 세 번째 칸이 있다', () => {
  const rev = grab('paintRevenue');
  assert.match(rev, /영업이익률/);
  assert.match(rev, /mcr-k marg/);
  assert.match(rev, /var margin = totalRev > 0 \? \(net \/ totalRev\) \* 100 : null;/);
  assert.match(rev, /toFixed\(1\)/);
  const css = fs.readFileSync(path.join(__dirname, '..', 'assets', 'mint-ux.css'), 'utf8');
  assert.match(css, /\.mcr-kpi \{ display: grid; grid-template-columns: 1fr 1fr 1fr;/);
  assert.match(css, /\.mcr-k\.marg \{/);
});
