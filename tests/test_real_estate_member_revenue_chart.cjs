/* 🎯 멤버별 성약률 카드의 매출 그래프(2026-12-18).
   세나님 요청: "매출 고마워 근데 그래프로 나오게 해줘여".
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
const privacy = require('../assets/mint-privacy.js');

function grab(name) {
  const m = SRC.match(new RegExp('function ' + name + '\\([^)]*\\) \\{[\\s\\S]*?\\n  \\}'));
  assert.ok(m, name + ' 구현을 찾지 못했다');
  return m[0];
}

function loadConv() {
  const names = ['convMembers', 'cvPctTxt', 'cvMoneyShort', 'cvRateOk', 'cvRevOk', 'cvBuckets',
    'cvRevBuckets', 'cvBothBuckets', 'cvPicked', 'cvMoneyTick', 'cvMoneyTop', 'cvLabels', 'cvXAxis',
    'cvTooltip', 'cvRateAxisObj', 'cvMoneyAxisObj', 'cvRateSeries', 'cvMoneyLabel', 'convRateOption',
    'convRevOption', 'convBothOption', 'convOption', 'cvAxis', 'cvSetMode', 'paintConvRev'];
  const code = [
    'var CVK = { year: "years", month: "months", region: "regions" };',
    'var CV_ETC = "기타";',
    'var CVMODES = { both: 1, rev: 1, rate: 1 };',
    'var TOOLTIP = {};',
    'function esc(s) { return String(s == null ? "" : s); }',
    'function yen(n) { return "¥" + Math.round(Number(n) || 0).toLocaleString("en-US"); }',
    'var FAKE_NODES = {};',
    'function el(id) { return FAKE_NODES[id] || null; }',
    names.map(grab).join('\n'),
    'return { NODES: FAKE_NODES, convOption, convRateOption, convRevOption, convBothOption, cvPicked, cvBuckets, cvRevBuckets,',
    '  cvBothBuckets, cvRateOk, cvRevOk, cvMoneyShort, cvMoneyTick, cvMoneyTop, cvXAxis, cvSetMode, paintConvRev };'
  ].join('\n');
  return new Function(code)();
}

const api = loadConv();

const member = {
  name: '02 しろ',
  months: [
    { label: '26/10', total: 10, rate: 50, revenue: 0 },
    { label: '26/11', total: 4, rate: 0, revenue: 50000 },
    { label: '26/12', total: 5, rate: 20, revenue: 300000 },
  ],
  regions: [
    { label: '오사카', total: 10, rate: 50, won: 5, lost: 5, revenue: 1000000, rev_cases: 4 },
    { label: '도쿄', total: 3, rate: 0, won: 0, lost: 3, revenue: 0 },
    { label: '홋카이도', total: 3, rate: 100, won: 3, lost: 0, revenue: 50000, rev_cases: 1 },
    { label: '후쿠오카', total: 4, rate: 0, won: 0, lost: 4, revenue: 120000, rev_cases: 1 },
    { label: '기타', total: 5, rate: 40, won: 2, lost: 3, revenue: 200000, rev_cases: 2 },
  ],
  years: [
    { label: 'FY2025', total: 100, rate: 40, won: 40, lost: 60, revenue: 0 },
    { label: 'FY2026', total: 100, rate: 60, won: 60, lost: 40, revenue: 22467920, rev_cases: 219 },
    { label: 'FY2027', full: 'FY2027(2026.12~2027.11)', total: 25, rate: 0, won: 0, lost: 0, open: 25, revenue: 1338400, rev_cases: 10 },
  ],
  revenue: { total: 38585185, cases: 374, avg: 103169 },
};

test('매출 금액 표기는 ¥3,260만 · ¥125만 처럼 줄여 쓴다', () => {
  assert.equal(api.cvMoneyShort(32600500), '¥3,260만');
  assert.equal(api.cvMoneyShort(1248100), '¥125만');
  assert.equal(api.cvMoneyShort(0), '—');
});

test('성약률 항목은 종전 그대로 — 0%·100%와 기타 지역은 막대에서 빠진다', () => {
  const labels = api.cvBuckets(member, 'region').map((b) => b.label);
  assert.deepEqual(labels, ['오사카']);
  assert.equal(api.cvRateOk(member.regions[1], 'region'), false);   // 0%
  assert.equal(api.cvRateOk(member.regions[2], 'region'), false);   // 100%
  assert.equal(api.cvRateOk(member.regions[4], 'region'), false);   // 기타
  assert.equal(api.cvRateOk(member.regions[4], 'month'), true);     // 기타 제외는 지역만
});

test('매출 그래프 항목은 매출이 있는 항목을 하나도 빠뜨리지 않는다 — 기타·100% 지역 포함', () => {
  const labels = api.cvRevBuckets(member, 'region').map((b) => b.label);
  assert.deepEqual(labels, ['오사카', '홋카이도', '후쿠오카', '기타']);
  const both = api.cvBothBuckets(member, 'region').map((b) => b.label);
  assert.deepEqual(both, ['오사카', '홋카이도', '후쿠오카', '기타']);
  // 0%여도 매출이 있으면 매출·함께에 들어가고, 성약률 모드에서는 빠진다
  const revMonths = api.cvPicked(member, 'month', 'rev').map((b) => b.label);
  assert.deepEqual(revMonths, ['26/11', '26/12']);
  const rateMonths = api.cvPicked(member, 'month', 'rate').map((b) => b.label);
  assert.deepEqual(rateMonths, ['26/10', '26/12']);
  const bothMonths = api.cvPicked(member, 'month', 'both').map((b) => b.label);
  assert.deepEqual(bothMonths, ['26/10', '26/11', '26/12']);
});

test('기본 함께 모드는 성약률 막대 + 매출 선(오른쪽 ¥ 축)을 그리고 점 위에 금액 라벨을 단다', () => {
  const opt = api.convOption(member, 'region', '#0F9B7F', 'both', member.regions.filter((b) =>
    api.cvRateOk(b, 'region') || api.cvRevOk(b)));
  assert.equal(opt.series.length, 2);
  assert.equal(opt.series[0].type, 'bar');
  assert.equal(opt.series[0].label.show, false);          // 막대 위 % 라벨은 매출 라벨과 겹쳐 끈다
  assert.equal(opt.series[1].type, 'line');
  assert.equal(opt.series[1].yAxisIndex, 1);
  assert.equal(Array.isArray(opt.yAxis), true);
  assert.equal(opt.yAxis[0].axisLabel.formatter, '{value}%');   // 비공개 모드가 % 축을 알아보는 표식
  assert.equal(opt.yAxis[1].position, 'right');
  assert.deepEqual(opt.series[1].data, [1000000, 50000, 120000, 200000]);
  assert.equal(opt.series[1].label.formatter({ dataIndex: 0 }), '¥100만');
  assert.equal(opt.series[1].label.formatter({ dataIndex: 1 }), '¥5만');
  // 비공개 모드에서 금액 라벨·축이 가려진다
  assert.equal(privacy.maskAmounts(opt.series[1].label.formatter({ dataIndex: 3 })), '¥••만');
  assert.match(privacy.maskAmounts(opt.series[1].label.formatter({ dataIndex: 0 })), /^¥•+만$/);
});

test('매출 모드는 매출 막대만 그리고 월 12칸에서는 라벨을 엇갈리게 적는다', () => {
  const months = [
    { label: '26/01', revenue: 10000 }, { label: '26/02', revenue: 20000 }, { label: '26/03', revenue: 30000 },
    { label: '26/04', revenue: 40000 }, { label: '26/05', revenue: 50000 }, { label: '26/06', revenue: 60000 },
    { label: '26/07', revenue: 70000 }, { label: '26/08', revenue: 80000 }, { label: '26/09', revenue: 90000 },
  ].concat(member.months);
  const opt = api.convOption(member, 'month', '#0F9B7F', 'rev', months);
  assert.equal(opt.series.length, 1);
  assert.equal(opt.series[0].type, 'bar');
  const f = opt.series[0].label.formatter;
  assert.equal(f({ dataIndex: 0 }), '¥1만');
  assert.equal(f({ dataIndex: 1 }), '\n¥2만');             // 홀수 칸은 한 줄 위로
  assert.equal(f({ dataIndex: 10 }), '¥5만');
  assert.equal(f({ dataIndex: 11 }), '\n¥30만');
  assert.equal(opt.yAxis.axisLabel.formatter(12340000), '1,234만');
});

test('성약률 모드는 종전처럼 막대 위에 비율·건수를 적는다', () => {
  const opt = api.convOption(member, 'region', '#0F9B7F', 'rate', api.cvBuckets(member, 'region'));
  assert.equal(opt.series.length, 1);
  assert.equal(opt.series[0].label.show, true);
  assert.equal(opt.series[0].label.formatter({ dataIndex: 0 }), '50%\n5/10');
});

test('툴팁은 성약률과 매출(총액·건수·건당)을 함께 보여주고 비공개 모드에서 금액만 가린다', () => {
  const buckets = api.cvBothBuckets(member, 'region');
  const tip = api.convOption(member, 'region', '#0F9B7F', 'both', buckets).tooltip.formatter([{ dataIndex: 0 }]);
  assert.match(tip, /성약률 <b>50%<\/b> \(5\/10건\)/);
  assert.match(tip, /매출 <b>¥1,000,000<\/b> \(4건 · 건당 ¥250,000\)/);
  const masked = privacy.maskAmounts(tip);
  assert.doesNotMatch(masked, /¥[\d,]+/);
  assert.match(masked, /50%/);
});

test('매출은 100% 지역 등 성약률 막대가 없는 항목도 선으로 이어지고 금액 라벨이 붙는다', () => {
  const buckets = api.cvBothBuckets(member, 'region');
  const opt = api.convOption(member, 'region', '#0F9B7F', 'both', buckets);
  assert.deepEqual(opt.series[0].data.map((d) => d.value), [50, null, null, null]);
  assert.deepEqual(opt.series[1].data, [1000000, 50000, 120000, 200000]);
});

test('연도별은 성약률이 0%인 FY2027도 매출 점과 라벨이 남는다', () => {
  const buckets = api.cvBothBuckets(member, 'year');
  assert.deepEqual(buckets.map((b) => b.label), ['FY2025', 'FY2026', 'FY2027']);
  const opt = api.convOption(member, 'year', '#0F9B7F', 'both', buckets);
  assert.deepEqual(opt.series[0].data.map((d) => d.value), [40, 60, null]);
  assert.deepEqual(opt.series[1].data, [null, 22467920, 1338400]);
  assert.equal(opt.series[1].label.formatter({ dataIndex: 2 }), '¥134만');
});

test('성약률 모드에서만 차트 아래 매출 칸(cv-rv)을 다시 보여준다', () => {
  const node = { style: {}, innerHTML: '' };
  api.NODES['cvrv-0'] = node;
  api.paintConvRev(0, member, 'region', 'both');
  assert.equal(node.style.display, 'none');
  assert.equal(node.innerHTML, '');
  api.paintConvRev(0, member, 'region', 'rev');
  assert.equal(node.style.display, 'none');
  api.paintConvRev(0, member, 'region', 'rate');
  assert.equal(node.style.display, '');
  assert.match(node.innerHTML, /cv-rv-grid/);
  assert.match(node.innerHTML, /¥100만/);
  assert.match(node.innerHTML, /기타/);
});

test('320px 좁은 화면에서는 지역 이름 4글자를 두 줄로 나눠 이웃과 겹치지 않게 한다', () => {
  const labels = ['오사카', '도쿄', '후쿠오카', '홋카이도', '나고야', '기타'];
  const narrow = api.cvXAxis('region', labels, true).axisLabel.formatter;
  assert.equal(narrow('후쿠오카', 2), '후쿠\n오카');
  assert.equal(narrow('홋카이도', 3), '홋카\n이도');
  assert.equal(narrow('오사카', 0), '오사카');
  const wide = api.cvXAxis('region', labels, false).axisLabel.formatter;
  assert.equal(wide('후쿠오카', 2), '후쿠오카');
});

test('카드에 함께·매출·성약률 모드 토글이 있고 차트는 비공개 대상(data-pm-money)이다', () => {
  assert.match(HTML, /id="cvmode-\$\{i\}"/);
  assert.match(HTML, /data-cvm="\$\{i\}:\$\{k\}"/);
  assert.match(HTML, /\['both', '📊 함께'\]/);
  assert.match(HTML, /\['rev', '💰 매출'\]/);
  assert.match(HTML, /\['rate', '🎯 성약률'\]/);
  assert.match(HTML, /id="mx-cv-\$\{i\}" class="mx-chart" data-pm-money="1"/);
  assert.match(CSS, /\.cv-card \.fseg\.cvmode \{/);
  assert.match(HTML, /assets\/mint-ux\.css\?v=(?:4[7-9]|[5-9]\d|\d{3,})/);
  assert.match(HTML, /assets\/mint-ux\.js\?v=(?:89|9\d|\d{3,})/);
});
