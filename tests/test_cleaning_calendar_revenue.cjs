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

test('하루 수입은 9K · 1.2M · 1.35M 처럼 K/M 으로 줄이고 엔은 붙이지 않는다', () => {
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
  assert.equal(revShort(10000), '1M');
  assert.equal(revShort(12000), '1.2M');
  assert.equal(revShort(13500), '1.35M');
  assert.equal(revShort(30900), '3.09M');
  assert.equal(revShort(122500), '12.25M');
  assert.doesNotMatch(grab('revShort'), /엔/);
});

test('하루 수입 = shiwa(s) + safe(f) + OOKINI(o) + 실비 교통비(a) 를 날짜별로 더한다', () => {
  const cleanRevByDate = load('cleanRevByDate',
    'var DATA = { cleaning_revenue: { days: ['
    + ' { d: "2026-12-15", s: 33237.5, f: 0, o: 0 },'
    + ' { d: "2026-12-16", s: 30900, f: 5000, o: 0 },'
    + ' { d: "2026-12-17", s: 12025 } ] },'
    + ' cleaning_pay: { transport: ['
    + ' { d: "2026-12-16", n: "mari", a: 2040 },'
    + ' { d: "2026-12-17", n: "mari", a: 0 } ] } };'
    + ' function D() { return DATA; }');
  const out = cleanRevByDate();
  assert.equal(out['2026-12-15'], 33237.5);
  assert.equal(out['2026-12-16'], 30900 + 5000 + 2040);
  assert.equal(out['2026-12-17'], 12025);       // 교통비 0 은 더하지 않는다
  assert.equal(out['2026-12-19'], undefined);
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
