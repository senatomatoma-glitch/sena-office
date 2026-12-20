/* 📈 월별 총매출 그래프(향후 6개월) UI 규칙 — 2026-12-20.
   세나님 요청: "향후 6개월껀 그래프로 보고 싶어".
   mint-ux.js 는 브라우저 IIFE 라 통째로 require 할 수 없으므로, 실제 구현 함수 본문(abChartRows·parseYen2)을
   그대로 떼어내 실행해 값만 검증한다(구현을 복사하지 않는다). */
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.join(__dirname, '..');
const SRC = fs.readFileSync(path.join(ROOT, 'assets', 'mint-ux.js'), 'utf8');

function grab(name) {
  const m = SRC.match(new RegExp('function ' + name + '\\([^)]*\\) \\{[\\s\\S]*?\\n  \\}'));
  assert.ok(m, name + ' 구현을 찾지 못했다');
  return m[0];
}

const api = new Function(
  grab('parseYen2') + '\n' + grab('abChartRows') + '\nreturn { parseYen2, abChartRows };'
)();

// 2026-12-20 실제 payload 모양(숫자는 `에어비앤비 매출`·`숙박 공식 수입` 탭 그대로).
const chartMonths = [
  { key: '2026-11', label: '11월', year: 2026, role: '전달', confirmed: 1102134, expected: 0, total: 1102134, occ: 100.0, has_rev: true, revenue_state: 'settled', revenue_source: '에어비앤비 정산(지급일 기준) · 마감' },
  { key: '2026-12', label: '12월', year: 2026, role: '당월', confirmed: 557357, expected: 575688, total: 1133045, occ: 100.0, has_rev: true, revenue_state: 'official', revenue_source: 'Airbnb 공식 웹' },
  { key: '2027-01', label: '1월', year: 2027, role: '익월', confirmed: 0, expected: 821321, total: 821321, occ: 80.6, has_rev: true, revenue_state: 'forecast', revenue_source: '에어비앤비 정산(지급일 기준) · 예약 예상치' },
  { key: '2027-02', label: '2월', year: 2027, role: '다다음달', confirmed: 0, expected: 484337, total: 484337, occ: 51.4, has_rev: true, revenue_state: 'forecast', revenue_source: '에어비앤비 정산(지급일 기준) · 예약 예상치' },
  { key: '2027-03', label: '3월', year: 2027, role: '3개월 후', confirmed: 0, expected: 615937, total: 615937, occ: 59.4, has_rev: true, revenue_state: 'forecast', revenue_source: '에어비앤비 정산(지급일 기준) · 예약 예상치' },
  { key: '2027-04', label: '4월', year: 2027, role: '4개월 후', confirmed: 0, expected: 538135, total: 538135, occ: 48.7, has_rev: true, revenue_state: 'forecast', revenue_source: '에어비앤비 정산(지급일 기준) · 예약 예상치' },
  { key: '2027-05', label: '5월', year: 2027, role: '5개월 후', confirmed: 0, expected: 387255, total: 387255, occ: 33.5, has_rev: true, revenue_state: 'forecast', revenue_source: '에어비앤비 정산(지급일 기준) · 예약 예상치' },
];
const oldMonths = [
  { key: '2026-11', label: '11월', year: 2026, role: '전달', confirmed: 1102134, expected: 0, total: 1102134, occ: 100.0, has_rev: true },
  { key: '2026-12', label: '12월', year: 2026, role: '당월', confirmed: 557357, expected: 575688, total: 1133045, occ: 100.0, has_rev: true },
  { key: '2027-01', label: '1월', year: 2027, role: '익월', confirmed: 0, expected: 821321, total: 821321, occ: 80.6, has_rev: true },
  { key: '2027-02', label: '2월', year: 2027, role: '다다음달', confirmed: 0, expected: 484337, total: 484337, occ: 51.4, has_rev: true },
];
const abMonthly = [
  { month: '11월', detail: '확정매출 ¥1,102,134 / 예상매출 ¥0 / 예약률 100.00% / 공실률 0.00% / 숙박 150박' },
  { month: '12월', detail: 'Airbnb 공식 합계 ¥1,133,045 · 수령 완료 ¥557,357 · 예정 ¥575,688' },
  { month: '1월', detail: '확정매출 ¥0 / 예상매출 ¥821,321 / 예약률 80.60% / 공실률 19.40% / 숙박 125박' },
  { month: '2월', detail: '확정매출 ¥0 / 예상매출 ¥484,337 / 예약률 51.40% / 공실률 48.60% / 숙박 72박' },
];

test('chart_months 7개월(11월~5월)을 순서대로 그래프 줄로 만든다', () => {
  const rows = api.abChartRows({ chart_months: chartMonths, months: oldMonths }, abMonthly);
  assert.deepEqual(rows.map((r) => r.label), ['11월', '12월', '1월', '2월', '3월', '4월', '5월']);
  assert.deepEqual(rows.map((r) => r.key), ['2026-11', '2026-12', '2027-01', '2027-02', '2027-03', '2027-04', '2027-05']);
});

test('확정·예상 금액을 그대로 나눠 싣는다(공식 수입 12월은 수령 완료/수령 예정)', () => {
  const rows = api.abChartRows({ chart_months: chartMonths }, []);
  assert.deepEqual([rows[0].confirmed, rows[0].expected, rows[0].total], [1102134, 0, 1102134]);
  assert.deepEqual([rows[1].confirmed, rows[1].expected, rows[1].total], [557357, 575688, 1133045]);
  assert.deepEqual([rows[2].confirmed, rows[2].expected, rows[2].total], [0, 821321, 821321]);
  assert.deepEqual([rows[6].confirmed, rows[6].expected, rows[6].total], [0, 387255, 387255]);
});

test('예약률은 원장 가동률(occ)에서 %로 만들고, 없으면 월 요약 문구를 쓴다', () => {
  const rows = api.abChartRows({ chart_months: chartMonths }, []);
  assert.deepEqual(rows.map((r) => r.rate), ['100%', '100%', '80.6%', '51.4%', '59.4%', '48.7%', '33.5%']);
  const noOcc = api.abChartRows({ chart_months: [{ ...chartMonths[2], occ: -1 }] }, abMonthly);
  assert.equal(noOcc[0].rate, '80.60%');
});

test('has_rev=false 인 달은 금액을 0으로 둔다(숫자를 지어내지 않는다)', () => {
  const rows = api.abChartRows({ chart_months: [{ ...chartMonths[3], has_rev: false, total: null, confirmed: null, expected: null }] }, []);
  assert.deepEqual([rows[0].confirmed, rows[0].expected, rows[0].total, rows[0].hasRev], [0, 0, 0, false]);
});

test('chart_months 가 없는 예전 캐시는 전달·당월·익월·다다음달 4개월로 되돌아간다', () => {
  const rows = api.abChartRows({ months: oldMonths }, abMonthly);
  assert.deepEqual(rows.map((r) => r.label), ['11월', '12월', '1월', '2월']);
  assert.deepEqual(rows.map((r) => r.role), ['전달', '당월', '익월', '다다음달']);
  assert.equal(rows[1].total, 1133045);
  const onlyAb = api.abChartRows({}, abMonthly);
  assert.deepEqual(onlyAb.map((r) => r.label), ['11월', '12월', '1월', '2월']);
  assert.equal(onlyAb[2].total, 821321);
});

test('그래프 구현이 chart_months 를 읽고 비공개 모드·기준선·툴팁을 유지한다', () => {
  assert.ok(SRC.includes('var rows = abChartRows(bd, ab);'));
  assert.ok(SRC.includes("chart(\'mx-ab-months\')"));
  assert.ok(SRC.includes('id="mx-ab-months" class="mx-chart" data-pm-money="1"'));
  assert.ok(SRC.includes('점선 = 목표 1.0M · 최소 50만'));
  assert.ok(SRC.includes('name: \'목표\''));
  assert.ok(SRC.includes('name: \'최소 50만\''));
  assert.ok(SRC.includes('<br>확정 '));
  assert.ok(SRC.includes('<br>예상 '));
  assert.ok(SRC.includes('interval: 0, fontSize: rows.length > 5 ? 8 : 8.6'));
  // 다른 카드가 쓰는 4개월 목록(months·future_months)은 그래프 확장으로 바뀌지 않는다.
  assert.ok(!/months\s*=\s*\[[^\]]*3개월 후/.test(SRC));
});

test('월별 총매출 막대 색: 선명한 민트(확정) + 밝은 앰버 골드(예상) — 2026-12-20 세나님 선택', () => {
  const chartBlock = SRC.slice(SRC.indexOf("var barsCh = chart('mx-ab-months');"), SRC.indexOf('runCountUp();'));
  assert.ok(chartBlock.includes("{ name: '확정', type: 'bar'") && /name: '확정'[^\n]*itemStyle: \{ color: '#10B981' \}/.test(chartBlock));
  assert.ok(/name: '예상'[^\n]*itemStyle: \{ color: '#FBBF24'/.test(chartBlock));
  // 범례는 시리즈 색을 따라가므로 별도 legend 색 지정을 두지 않는다.
  assert.ok(!/legend:\s*\{[^}]*itemStyle/.test(chartBlock));
  // 칙칙한 기존 올리브·황토는 막대 시리즈에서 빠졌다.
  assert.ok(!/name: '확정'[^\n]*#0F9B7F/.test(chartBlock));
  assert.ok(!/name: '예상'[^\n]*#C89A4B/.test(chartBlock));
});
