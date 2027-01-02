const assert = require('node:assert/strict');
const test = require('node:test');
const { install } = require('../assets/sync-status.js');

const partial = { state: 'partial', planned: 259, ok: 255, failed: 2, cooldown: 1, deferred: 1,
  retained: 3, privateName: 'never-render-this' };
const complete = { state: 'complete', planned: 259, ok: 259, failed: 0, cooldown: 0, deferred: 0, retained: 0 };
const updated = '2026-12-17 16:00 JST';
const flush = () => new Promise(resolve => setImmediate(resolve));

function dashboard(fetch) {
  const coverage = [];
  const secret = { before: node => coverage.push(node) };
  const office = {}, publicPanel = {};
  const elements = { 'sec-sync-status': secret, 'hdr-sub': office,
    'system-health-panel': {}, 'system-health-body': publicPanel };
  const api = install({
    fetch, setTimeout, clearTimeout, setInterval: () => 1, clearInterval() {},
    document: {
      addEventListener() {},
      getElementById: id => elements[id],
      createElement: () => ({ style: {}, remove() { coverage.splice(coverage.indexOf(this), 1); } }),
    },
  });
  return { api, coverage, secret, office, publicPanel };
}

test('snapshot counts are secret-only and remain distinct from the latest workflow result', async () => {
  const { api, coverage, secret, office, publicPanel } = dashboard(async () => ({
    ok: true, json: async () => ({ workflow_runs: [{ id: 21, path: '.github/workflows/secret-sync.yml',
      head_branch: 'main', status: 'completed', conclusion: 'success', updated_at: new Date().toISOString() }] }),
  }));
  api.watch('office', updated, partial);
  assert.equal(coverage.length, 0);
  api.watch('secret', updated, partial);
  assert.equal(coverage[0].textContent, '갱신 당시 부분 수집 255/259건\n실패 2건 · 재시도 대기 1건 · 보류 1건\n이 중 이전 기록 보존 3건');
  await flush();
  assert.match(secret.textContent, /^동기화 \d\d:\d\d$/);
  assert.doesNotMatch(JSON.stringify({ office, publicPanel, secret }), /수집|259|never-render-this/);
  api.watch('secret', updated, complete);
  assert.equal(coverage.length, 1);
  assert.equal(coverage[0].textContent, '갱신 당시 전체 수집 259/259건');
  api.stop('secret');
  assert.equal(coverage.length, 0);
  assert.equal(secret.title, '');
  api.stop();
});

test('unreleased shops are external and never shown as collection failures', async () => {
  const { api, coverage } = dashboard(async () => ({ ok: true, json: async () => ({ workflow_runs: [] }) }));
  api.watch('secret', updated, { state: 'complete', planned: 100, ok: 75, failed: 0, cooldown: 0,
    deferred: 0, retained: 0, unreleased: 25, empty: 3 });
  assert.equal(coverage[0].textContent, '갱신 당시 전체 수집 75/75건\n미공개 25건');
  api.watch('secret', updated, { ...partial, unreleased: 0, empty: 0 });
  assert.equal(coverage[0].textContent,
    '갱신 당시 부분 수집 255/259건\n실패 2건 · 재시도 대기 1건 · 보류 1건\n이 중 이전 기록 보존 3건');
  for (const invalid of [{ ...partial, unreleased: 1 }, { ...partial, empty: 256 },
    { ...partial, unreleased: -1 }, { ...partial, unreleased: 'x' }]) {
    api.watch('secret', updated, invalid);
    assert.equal(coverage.length, 0);
  }
  api.stop();
});

test('unavailable public status leaves the snapshot visible, legacy and inconsistent data clear it', async () => {
  const { api, secret, coverage } = dashboard(async () => ({ ok: false }));
  api.watch('secret', updated, partial);
  await flush();
  assert.equal(secret.textContent, '동기화 확인 불가');
  assert.match(coverage[0].textContent, /부분 수집/);
  for (const invalid of [undefined, null, { ...partial, state: 'complete' }, { ...partial, ok: 258 },
    { ...partial, retained: 5 }, { ...partial, failed: 'private' }, { ...partial, failed: -1 }]) {
    api.watch('secret', updated, invalid);
    assert.equal(coverage.length, 0);
  }
  api.stop();
});

test('late workflow responses cannot restore secret metadata after either lock', async () => {
  for (const kind of ['secret', undefined]) {
    let finish;
    const { api, coverage, secret } = dashboard(() => new Promise(resolve => { finish = resolve; }));
    api.watch('office', updated);
    api.watch('secret', updated, partial);
    await flush();
    api.stop(kind);
    finish({ ok: false });
    await flush();
    assert.equal(coverage.length, 0);
    assert.equal(secret.title, '');
    assert.equal(secret.textContent, '동기화 확인 중');
    api.stop();
  }
});
