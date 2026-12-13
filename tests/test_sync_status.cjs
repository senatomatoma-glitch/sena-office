const assert = require('node:assert/strict');
const test = require('node:test');
const { createClient, summarize, statusText, jstTime, TTL } = require('../assets/sync-status.js');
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

test('Pages, other branches and future timestamps cannot claim Office freshness', () => {
  const candidates = [run(10, 'office'), run(20, 'secret'), run(30, 'office')];
  candidates[2].head_branch = 'feature';
  candidates.push(run(40, 'office', 'completed', 'success', '2026-12-14T01:58:00Z'));
  candidates.push({...run(50, 'office'), path: '.github/workflows/pages.yml'});
  assert.equal(summarize(candidates, 'office', NOW).runId, 10);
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
