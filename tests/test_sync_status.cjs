const assert = require('node:assert/strict');
const test = require('node:test');
const { createClient, summarize, statusText, jstTime, TTL } = require('../assets/sync-status.js');
/* 청소 복사(카톡 양식) 테스트도 워크플로의 이 실행에 같이 들어가게 한다. */
require('./test_clean_copy.cjs');
const NOW = Date.parse('2026-12-13T02:00:00Z');
function run(id, kind, status = 'completed', conclusion = 'success', time = '2026-12-13T01:58:00Z') {
  return { id, path: `.github/workflows/${kind}-sync.yml`, head_branch: 'main', status, conclusion, updated_at: time };
}

test('one request serves concurrent consumers and repeated reads within five minutes', async () => {
  let calls = 0, now = NOW;
  const read = createClient(async () => { calls++; return { workflow_runs: [run(10, 'office'), run(11, 'secret')] }; }, () => now);
  const [office, secret] = await Promise.all([read(), read()]);
  assert.equal(calls, 1);
  assert.equal(office, secret);
  assert.equal(office.office.runId, 10);
  assert.equal(secret.secret.runId, 11);
  await read(); assert.equal(calls, 1);
  now += TTL; await read(); assert.equal(calls, 2);
});

test('failed and in-progress runs never become successful checks', () => {
  const state = summarize([run(12, 'office', 'completed', 'failure'), run(11, 'office')], 'office', NOW);
  assert.equal(state.successId, 11);
  assert.equal(statusText({office: state}, 'office', NOW), '최근 동기화 실패');
  const running = summarize([run(13, 'office', 'in_progress', null), run(11, 'office')], 'office', NOW);
  assert.equal(statusText({office: running}, 'office', NOW), '동기화 진행 중');
});

test('Pages and other branches are ignored; a future latest run cannot hide behind an older success', () => {
  const candidates = [run(10, 'office'), run(20, 'secret'), run(30, 'office')];
  candidates[2].head_branch = 'feature';
  candidates.push({...run(50, 'office'), path: '.github/workflows/pages.yml'});
  assert.equal(summarize(candidates, 'office', NOW).runId, 10);
  candidates.push(run(40, 'office', 'completed', 'success', '2026-12-14T01:58:00Z'));
  const state = summarize(candidates, 'office', NOW);
  assert.equal(state.runId, 40);
  assert.equal(state.successId, 10);
  assert.equal(statusText({office: state}, 'office', NOW), '동기화 확인 불가');
});

test('API failure is visible and retries are throttled', async () => {
  let calls = 0, now = NOW;
  const read = createClient(async () => { calls++; if(calls > 1) throw new Error('Rate limit'); return { workflow_runs: [run(10, 'office')] }; }, () => now);
  await read(); now += TTL;
  const failed = await read();
  assert.equal(failed.office.successId, 10);
  assert.equal(statusText(failed, 'office', now), '동기화 확인 불가');
  await read(); assert.equal(calls, 2);
});

test('missing records and old success are distinguished from current success', () => {
  assert.equal(statusText({ office: summarize([], 'office', NOW) }, 'office', NOW), '동기화 확인 불가');
  const old = summarize([run(10, 'office', 'completed', 'success', '2026-12-13T01:00:00Z')], 'office', NOW);
  assert.equal(statusText({office: old}, 'office', NOW), '동기화 지연 10:00');
  assert.equal(jstTime('2026-12-12T01:00:00Z', NOW), '12/12 10:00');
});

test('queued and pending runs use creation time even when updated_at advances', () => {
  for (const status of ['queued', 'pending', 'waiting', 'requested']) {
    for (const [created, expected] of [
      ['2026-12-13T01:31:00Z', '동기화 대기 중'],
      ['2026-12-13T01:30:00Z', '동기화 대기 지연'],
      ['2026-12-13T01:00:00Z', '동기화 대기 지연'],
    ]) {
      const latest = {...run(12, 'office', status, null), created_at: created};
      const state = summarize([latest, run(11, 'office')], 'office', NOW);
      assert.equal(statusText({office: state}, 'office', NOW), expected, status + ' ' + created);
    }
  }
});

test('running duration starts at run_started_at and does not reset on recent updates', () => {
  for (const [started, expected] of [
    ['2026-12-13T01:40:00Z', '동기화 진행 중'],
    ['2026-12-13T01:30:00Z', '동기화 실행 지연'],
    ['2026-12-13T01:00:00Z', '동기화 실행 지연'],
  ]) {
    const latest = {...run(12, 'office', 'in_progress', null),
      created_at: '2026-12-13T00:00:00Z', run_started_at: started};
    const state = summarize([latest, run(11, 'office')], 'office', NOW);
    assert.equal(statusText({office: state}, 'office', NOW), expected, started);
  }
});

test('active runs fall back through valid creation and update clocks only', () => {
  const cases = [
    ['in_progress', {created_at: '2026-12-13T01:00:00Z'}, '동기화 실행 지연'],
    ['in_progress', {created_at: '2026-12-13T01:00:00Z', run_started_at: '2026-12-14T01:00:00Z'}, '동기화 실행 지연'],
    ['in_progress', {updated_at: '2026-12-13T01:00:00Z'}, '동기화 실행 지연'],
    ['queued', {updated_at: '2026-12-13T01:00:00Z'}, '동기화 대기 지연'],
    ['queued', {created_at: 'invalid', updated_at: '2026-12-13T01:00:00Z'}, '동기화 대기 지연'],
    ['queued', {created_at: '2026-12-13T10:00:00+09:00'}, '동기화 대기 지연'],
    ['queued', {updated_at: null, run_started_at: '2026-12-13T01:00:00Z'}, '동기화 확인 불가'],
  ];
  for (const [status, clocks, expected] of cases) {
    const state = summarize([{...run(12, 'office', status, null), ...clocks}], 'office', NOW);
    assert.equal(statusText({office: state}, 'office', NOW), expected, JSON.stringify(clocks));
  }
});

test('missing malformed timezone-free and future clocks never imply a healthy active run', () => {
  for (const status of ['queued', 'pending', 'in_progress']) {
    for (const value of [null, '', 'invalid', '2026-12-13T01:00:00', '2026-12-14T01:00:00Z']) {
      const latest = {...run(12, 'office', status, null, value), created_at: value, run_started_at: value};
      const state = summarize([latest, run(11, 'office')], 'office', NOW);
      assert.equal(state.runId, 12);
      assert.equal(state.successId, 11);
      assert.equal(statusText({office: state}, 'office', NOW), '동기화 확인 불가');
    }
  }
});

test('impossible chronological order cannot establish a start or completion time', () => {
  const latest = {...run(12, 'office', 'in_progress', null),
    created_at: '2026-12-13T01:40:00Z', run_started_at: '2026-12-13T01:00:00Z'};
  let state = summarize([latest], 'office', NOW);
  assert.equal(state.startedAt, null);
  assert.equal(statusText({office: state}, 'office', NOW), '동기화 진행 중');
  state = summarize([{...latest, status: 'completed', conclusion: 'success',
    run_started_at: '2026-12-13T01:45:00Z', updated_at: '2026-12-13T01:30:00Z'}, run(11, 'office')], 'office', NOW);
  assert.equal(state.updatedAt, null);
  assert.equal(statusText({office: state}, 'office', NOW), '동기화 확인 불가');
});

test('invalid latest clocks preserve failure cancellation and unknown state instead of older success', () => {
  for (const [status, conclusion, expected] of [
    ['completed', 'failure', '최근 동기화 실패'],
    ['completed', 'cancelled', '최근 동기화 취소'],
    ['completed', 'success', '동기화 확인 불가'],
    ['completed', null, '동기화 확인 불가'],
    ['unexpected', null, '동기화 확인 불가'],
    [null, null, '동기화 확인 불가'],
  ]) {
    const state = summarize([run(12, 'office', status, conclusion, null), run(11, 'office')], 'office', NOW);
    assert.equal(state.runId, 12);
    assert.equal(statusText({office: state}, 'office', NOW), expected);
    assert.equal(statusText({office: state, unavailable: true}, 'office', NOW), '동기화 확인 불가');
  }
  const success = summarize([run(12, 'office')], 'office', NOW);
  assert.equal(statusText({office: success}, 'office', NOW), '동기화 10:58');
});

test('cached active runs cross the delay threshold without another API request', async () => {
  let calls = 0, now = NOW;
  const queued = {...run(12, 'office', 'queued', null), created_at: '2026-12-13T01:32:00Z'};
  const read = createClient(async () => { calls++; return {workflow_runs: [queued]}; }, () => now);
  assert.equal(statusText(await read(), 'office', now), '동기화 대기 중');
  now += 3 * 60 * 1000;
  assert.equal(statusText(await read(), 'office', now), '동기화 대기 지연');
  assert.equal(calls, 1);
});

/* ── 접수 큐 마감 표시: `보류`는 기한이 지나도 '지연'으로 세지 않는다 (2026-12-13 세나 승인) ──
   사무실 요약(🚨 기한 지연)·기한 지난 건 카드·멤버 카드 지연 수가 모두 ticketIsHold/ticketIsLate를 탄다. */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const INDEX_HTML = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');

/* index.html에서 함수 본문을 이름으로 잘라 온다(중괄호 짝 맞추기). */
function grabFn(name) {
  const start = INDEX_HTML.indexOf('function ' + name + '(');
  assert.ok(start >= 0, `${name}를 index.html에서 찾지 못함`);
  let depth = 0, i = INDEX_HTML.indexOf('{', start);
  for (; i < INDEX_HTML.length; i++) {
    if (INDEX_HTML[i] === '{') depth++;
    else if (INDEX_HTML[i] === '}') { depth--; if (depth === 0) return INDEX_HTML.slice(start, i + 1); }
  }
  throw new Error(`${name} 본문이 닫히지 않음`);
}

const QUEUE_CTX = vm.createContext({ DATA: { today: '2026-12-13' }, Date, String, Math, console });
for (const name of ['jstToday', 'jstNowStr', 'ticketDueRaw', 'ticketDueDate', 'ticketDueTime', 'ticketIsDone', 'ticketIsHold', 'ticketIsLate']) {
  vm.runInContext(grabFn(name), QUEUE_CTX);
}
const isLate = t => vm.runInContext(`ticketIsLate(${JSON.stringify(t)})`, QUEUE_CTX);
const PAST_DUE = { due: '2026-12-10 12:00' };
const FUTURE_DUE = { due: '2099-01-01 12:00' };

test('보류는 마감이 지나도 지연이 아니다', () => {
  assert.equal(isLate({ ...PAST_DUE, status: '보류' }), false);
  assert.equal(isLate({ ...PAST_DUE, status: '보류', owner: '아카네' }), false);
});

test('실행 중·검증 중·접수·결정 필요는 그대로 지연으로 센다', () => {
  for (const status of ['실행 중', '검증 중', '접수', '결정 필요']) {
    assert.equal(isLate({ ...PAST_DUE, status }), true, status);
  }
});

test('완료·마감 전·마감 없음은 지연이 아니다', () => {
  assert.equal(isLate({ ...PAST_DUE, status: '완료' }), false);
  assert.equal(isLate({ ...FUTURE_DUE, status: '실행 중' }), false);
  assert.equal(isLate({ status: '보류', due: '' }), false);
  assert.equal(isLate({ status: '보류', due: '상시' }), false);
});

test('멤버 카드 지연 수에서도 보류는 빠진다', () => {
  const tickets = [
    { owner: '미유', status: '보류', ...PAST_DUE },
    { owner: '미유', status: '실행 중', ...PAST_DUE },
    { owner: '아카네', status: '보류', ...PAST_DUE },
  ];
  const cnt = name => tickets.filter(t => t.owner === name && isLate(t)).length;
  assert.equal(cnt('미유'), 1);
  assert.equal(cnt('아카네'), 0);
});

test('사무실 요약·기한 지난 건 필터에 보류 제외가 들어 있고, 대기/보류 카운트는 유지된다', () => {
  const lateBlock = INDEX_HTML.slice(INDEX_HTML.indexOf('const lateItems = indexed'), INDEX_HTML.indexOf('const lateDays ='));
  assert.match(lateBlock, /!ticketIsHold\(x\.t\)/);
  const overdueLine = INDEX_HTML.slice(INDEX_HTML.indexOf('const overdueItems = indexed'), INDEX_HTML.indexOf('const nowJst = jstNowStr()'));
  assert.match(overdueLine, /!ticketIsHold\(x\.t\)/);
  assert.match(INDEX_HTML, /const holdCnt = tickets\.filter\(t => t\.status === '보류' \|\| t\.status === '접수'\)\.length;/);
});

/* ── 한 자리 시 마감('2027-01-01 5:00') 0패딩 — Python deadline_is_overdue와 같은 판정 ──
   2027-01-01 사고: '5:00'을 0패딩 없이 돌려줘 '2027-01-01 5:00' < '2027-01-01 13:06'이
   false가 되면서 T-447~449 세 건이 지연 목록에서 숨었다. */
const LATE_CTX = vm.createContext({ DATA: { today: '2027-01-01' }, Date, String, Math, console });
for (const name of ['jstToday', 'ticketDueRaw', 'ticketDueDate', 'ticketDueTime', 'ticketIsDone', 'ticketIsHold', 'ticketIsLate']) {
  vm.runInContext(grabFn(name), LATE_CTX);
}
LATE_CTX.jstNowStr = () => '2027-01-01 13:06';
const lateAt = t => vm.runInContext(`ticketIsLate(${JSON.stringify(t)})`, LATE_CTX);
const dueTime = t => vm.runInContext(`ticketDueTime(${JSON.stringify(t)})`, LATE_CTX);

test('한 자리 시 마감은 05:00으로 0패딩된다', () => {
  assert.equal(dueTime({ due: '2027-01-01 5:00' }), '05:00');
  assert.equal(dueTime({ due: '2027-01-01 0:58' }), '00:58');
  assert.equal(dueTime({ due: '2027-01-01 05:00' }), '05:00');
  assert.equal(dueTime({ due: '상시' }), '');
});

test('한 자리 시 마감도 13:06 기준이면 기한 초과로 잡힌다', () => {
  for (const status of ['검증 중', '대기', '실행 중', '접수']) {
    assert.equal(lateAt({ due: '2027-01-01 5:00', status }), true, status);
  }
  assert.equal(lateAt({ due: '2027-01-01 05:00', status: '검증 중' }), true);
  assert.equal(lateAt({ due: '2027-01-01 23:59', status: '검증 중' }), false);
  assert.equal(lateAt({ due: '2027-01-02 5:00', status: '검증 중' }), false);
});

/* ── 숙박사업 인사이트 기간 비교(전일·전주·전월·전분기) 표 ──
   시트 `기간 비교` 블록(airbnb_insights.compare)을 그대로 받아 그린다.
   값이 없으면 지어내지 않고 '—'/'미제공'으로 남긴다. */
const CMP_CTX = vm.createContext({
  esc: s => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'),
  Number, String, Math, isFinite, console,
});
vm.runInContext(grabFn('abiCompareHtml'), CMP_CTX);
vm.runInContext(grabFn('abiRoomIds'), CMP_CTX);
vm.runInContext(grabFn('abiChipsHtml'), CMP_CTX);
vm.runInContext(grabFn('abiRowsFor'), CMP_CTX);
const cmpHtml = (list, room) => vm.runInContext(`abiCompareHtml(${JSON.stringify(list)}, ${JSON.stringify(room)})`, CMP_CTX);
const chipsHtml = (abi, room) => vm.runInContext(`abiChipsHtml(${JSON.stringify(abi)}, ${JSON.stringify(room)})`, CMP_CTX);
const rowsFor = (abi, room) => vm.runInContext(`abiRowsFor(${JSON.stringify(abi)}, ${JSON.stringify(room)})`, CMP_CTX);

const CMP_ROWS = [
  { name: '전일', period: '12월 12일', prev_period: '12월 11일', days: 1,
    views_per_day: 174, conv_pct: 0.56, first_page_pct: null,
    prev_views_per_day: 218, prev_conv_pct: 0.85, prev_first_page_pct: 64.4,
    views_delta_pct: -20.2, conv_delta_pp: -0.29, fp_delta_pp: null, note: '' },
  { name: '전주', period: '12월 7일 ~ 12월 12일', prev_period: '11월 30일 ~ 12월 6일', days: 6,
    views_per_day: 172, conv_pct: 0.42, first_page_pct: 62.5,
    prev_views_per_day: 100.6, prev_conv_pct: 0.48, prev_first_page_pct: 61.1,
    views_delta_pct: 71, conv_delta_pp: -0.06, fp_delta_pp: 1.4, note: '' },
  { name: '전분기', period: '10월 1일 ~ 12월 12일', prev_period: '7월 1일 ~ 9월 30일', days: 73,
    views_per_day: 118.8, conv_pct: 0.75, first_page_pct: 62.8,
    prev_views_per_day: 42.9, prev_conv_pct: 1.36, prev_first_page_pct: 56.4,
    views_delta_pct: 176.9, conv_delta_pp: -0.61, fp_delta_pp: 6.4, note: '' },
];

test('기간 비교: 전일·전주·전분기를 조회수/일·전환율·첫 페이지로 그린다', () => {
  const html = cmpHtml(CMP_ROWS);
  assert.match(html, /기간 비교/);
  assert.match(html, /조회수\/일/);
  for (const name of ['전일', '전주', '전분기']) assert.ok(html.includes(name), name);
  assert.ok(html.includes('12/12'), '짧은 기간 표기 12/12');
  assert.ok(html.includes('vs 11/30~12/6'), '비교 기간 표기');
  assert.ok(html.includes('<b>174.0</b>'), '조회수/일');
  assert.ok(html.includes('▼ 20.2%'), '조회수 감소');
  assert.ok(html.includes('▲ 71.0%'), '조회수 증가');
  assert.ok(html.includes('0.56<em class="pc">%</em>'), '전환율');
  assert.ok(html.includes('▼ 0.29%p'), '전환율 감소(%p)');
  assert.ok(html.includes('▲ 6.4%p'), '첫 페이지 증가(%p)');
  assert.equal((html.match(/abi-cmp-row/g) || []).length, 3);
});

test('기간 비교: 없는 값은 — 로 두고 0으로 채우지 않는다', () => {
  const html = cmpHtml(CMP_ROWS);
  const dayRow = html.slice(html.indexOf('전일'), html.indexOf('전주'));
  assert.match(dayRow, /<span class="fp">—<\/span>/);
  assert.ok(!/▼ 0/.test(dayRow.replace('▼ 0.29%p', '')), '없는 첫 페이지 증감을 0으로 그리지 않는다');
});

test('기간 비교: 비교 데이터가 없으면 스냅샷 누적 중으로 남긴다', () => {
  for (const empty of [[], null, undefined]) {
    const html = cmpHtml(empty);
    assert.match(html, /스냅샷 누적 중/);
    assert.equal((html.match(/abi-cmp-row/g) || []).length, 1);
  }
});

test('기간 비교: 전부 비어 있는 구간은 미제공으로 표기한다', () => {
  const html = cmpHtml([{ name: '전월', period: '12월 1일 ~ 12월 12일', views_per_day: null, conv_pct: null, first_page_pct: null }]);
  assert.match(html, /미제공/);
  assert.equal((html.match(/<span class="fp">—<\/span>/g) || []).length, 3);
});

test('숙박사업 카드가 기간 비교 블록을 카드 안에 넣는다', () => {
  assert.match(INDEX_HTML, /const abiCmpBox = abiCompareHtml\(abiRows, abiRoom\);/);
  assert.match(INDEX_HTML, /<div id="abi-cmp-box">\$\{abiCmpBox\}<\/div>/);
  assert.match(INDEX_HTML, /\$\{abiChips\}/);
});

test('호실 칩: 전체 + 실제 호실만 만들고 선택한 칩에 on 을 단다', () => {
  const abi = {
    rooms: [{ room: '702' }, { room: '705' }, { room: '802' }, { room: '803' }, { room: '805' }, { room: '805(2)' }],
    room_compare: [],
  };
  const html = chipsHtml(abi, '705');
  assert.match(html, /abi-chip on" data-room="705"/);
  for (const id of ['전체', '702', '705', '802', '803', '805', '805(2)']) assert.ok(html.includes(`>${id}호<`) || html.includes(`>${id}<`), id);
  assert.equal((html.match(/data-room=/g) || []).length, 7);
  assert.equal(chipsHtml({}, '전체'), '');
});

test('호실 칩: 고른 호실의 기간 비교를 그 호실 행으로 돌려준다', () => {
  const abi = {
    compare: [{ name: '전일', period: '12월 12일', views_per_day: 174, conv_pct: 0.56 }],
    room_compare: [
      { room: '702', rows: [{ name: '전일', period: '12월 12일', views_per_day: 1, conv_pct: 0, first_page_pct: null }] },
      { room: '805(2)', rows: [{ name: '전일', period: '12월 12일', views_per_day: 14, conv_pct: 11 }] },
    ],
  };
  assert.equal(rowsFor(abi, '전체')[0].views_per_day, 174);
  assert.equal(rowsFor(abi, '805(2)')[0].views_per_day, 14);
  assert.equal(rowsFor(abi, '1105').length, 0);
  const html = cmpHtml(rowsFor(abi, '805(2)'), '805(2)');
  assert.match(html, /805\(2\)호 기간 비교/);
  assert.ok(html.includes('<b>14.0</b>'), '그 호실 조회수/일');
  assert.match(cmpHtml([], '702'), /702호<em>호실별 비교 데이터 없음/);
});
