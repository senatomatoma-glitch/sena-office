/* Read public run status without rewriting the dashboard for every heartbeat. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.OfficeSyncStatus = api.install(root);
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const TTL = 5 * 60 * 1000;
  const DELAY = 30 * 60 * 1000;
  const CLOCK_SKEW = 60 * 1000;
  const REPO = 'senatomatoma-glitch/sena-office';
  const FILES = { office: 'office-sync.yml', secret: 'secret-sync.yml' };
  const URL = 'https://api.github.com/repos/' + REPO + '/actions/runs?branch=main&per_page=20';

  function validTimestamp(value, now) {
    if (typeof value !== 'string' || !Number.isFinite(now)
        || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(value)) return null;
    const stamp = Date.parse(value);
    return Number.isFinite(stamp) && stamp <= now + CLOCK_SKEW ? value : null;
  }

  function runTimes(run, now) {
    const createdAt = validTimestamp(run.created_at, now);
    let startedAt = validTimestamp(run.run_started_at, now);
    let updatedAt = validTimestamp(run.updated_at, now);
    // An impossible start/update cannot establish freshness. Allow small clock skew.
    if (createdAt && startedAt && Date.parse(startedAt) < Date.parse(createdAt) - CLOCK_SKEW) startedAt = null;
    if ((createdAt && updatedAt && Date.parse(updatedAt) < Date.parse(createdAt) - CLOCK_SKEW)
        || (startedAt && updatedAt && Date.parse(updatedAt) < Date.parse(startedAt) - CLOCK_SKEW)) updatedAt = null;
    return { createdAt: createdAt, startedAt: startedAt, updatedAt: updatedAt };
  }

  function summarize(runs, kind, now) {
    const path = '.github/workflows/' + FILES[kind];
    const valid = runs.filter(function (run) {
      const matches = kind === 'pages'
        ? String(run && run.name || '').toLowerCase() === 'pages build and deployment'
        : String(run && run.path || '').split('@')[0] === path;
      return run && run.head_branch === 'main' && matches
        && Number.isSafeInteger(run.id) && run.id > 0;
    }).map(function (run) {
      return { run: run, times: runTimes(run, now) };
    }).sort(function (a, b) { return b.run.id - a.run.id; });
    const last = valid[0];
    const success = valid.find(function (entry) {
      return entry.run.status === 'completed' && entry.run.conclusion === 'success' && entry.times.updatedAt;
    });
    return {
      // Keep the newest run even when its clocks are invalid; an older success
      // must not hide its failed, pending, or unverified state.
      runId: last ? last.run.id : null,
      status: last ? last.run.status : null,
      conclusion: last ? last.run.conclusion : null,
      createdAt: last ? last.times.createdAt : null,
      startedAt: last ? last.times.startedAt : null,
      updatedAt: last ? last.times.updatedAt : null,
      successAt: success ? success.times.updatedAt : null,
      successId: success ? success.run.id : null,
    };
  }

  function createClient(fetcher, clock) {
    let saved = null;
    let fetchedAt = -Infinity;
    let pending = null;
    return function () {
      const now = clock();
      if (pending) return pending;
      if (saved && now >= fetchedAt && now - fetchedAt < TTL) return Promise.resolve(saved);
      pending = Promise.resolve().then(fetcher).then(function (body) {
        if (!body || !Array.isArray(body.workflow_runs)) throw new Error('Missing workflow runs');
        saved = { office: summarize(body.workflow_runs, 'office', clock()),
          secret: summarize(body.workflow_runs, 'secret', clock()),
          pages: summarize(body.workflow_runs, 'pages', clock()), unavailable: false };
      }).catch(function () {
        saved = Object.assign({}, saved || {}, { unavailable: true });
      }).then(function () {
        fetchedAt = clock();
        pending = null;
        return saved;
      });
      return pending;
    };
  }

  function jstTime(value, now) {
    const stamp = Date.parse(value);
    if (!Number.isFinite(stamp)) return '';
    const local = new Date(stamp + 9 * 60 * 60 * 1000).toISOString();
    const today = new Date(now + 9 * 60 * 60 * 1000).toISOString().slice(0, 10);
    return (local.slice(0, 10) === today ? '' : local.slice(5, 10).replace('-', '/') + ' ') + local.slice(11, 16);
  }

  function statusText(data, kind, now) {
    const s = data && data[kind];
    if (!data || data.unavailable || !s || !s.runId) return '동기화 확인 불가';
    const waiting = ['queued', 'pending', 'waiting', 'requested'].includes(s.status);
    if (waiting || s.status === 'in_progress') {
      // updated_at can advance while a run stays stuck. Use creation/start first;
      // an update is only a lower-bound fallback when those clocks are absent.
      const clocks = waiting ? [s.createdAt, s.updatedAt] : [s.startedAt, s.createdAt, s.updatedAt];
      const since = clocks.map(function (value) { return validTimestamp(value, now); }).find(Boolean);
      if (!since) return '동기화 확인 불가';
      const delayed = now - Date.parse(since) >= DELAY;
      return waiting ? (delayed ? '동기화 대기 지연' : '동기화 대기 중')
        : (delayed ? '동기화 실행 지연' : '동기화 진행 중');
    }
    if (s.status !== 'completed' || !s.conclusion) return '동기화 확인 불가';
    if (s.conclusion !== 'success') return s.conclusion === 'cancelled' ? '최근 동기화 취소' : '최근 동기화 실패';
    if (s.successId !== s.runId || !validTimestamp(s.successAt, now)) return '동기화 확인 불가';
    return (now - Date.parse(s.successAt) > DELAY ? '동기화 지연 ' : '동기화 ') + jstTime(s.successAt, now);
  }

  // Read only aggregate counts from the unlocked snapshot. The public workflow
  // may already be newer and must never overwrite or inherit these figures.
  function collectionText(q) {
    if (!q || !['planned', 'ok', 'failed', 'cooldown', 'deferred', 'retained']
      .every(key => Number.isSafeInteger(q[key]) && q[key] >= 0)) return '';
    const hasUnreleased = Object.prototype.hasOwnProperty.call(q, 'unreleased');
    const hasEmpty = Object.prototype.hasOwnProperty.call(q, 'empty');
    if ((hasUnreleased && !(Number.isSafeInteger(q.unreleased) && q.unreleased >= 0))
        || (hasEmpty && !(Number.isSafeInteger(q.empty) && q.empty >= 0))) return '';
    const unreleased = hasUnreleased ? q.unreleased : 0;
    const empty = hasEmpty ? q.empty : 0;
    const missing = q.failed + q.cooldown + q.deferred;
    if (!q.ok || q.ok + missing + unreleased !== q.planned || q.retained > missing + unreleased
        || empty > q.ok || q.state !== (missing ? 'partial' : 'complete')) return '';
    const collectible = q.planned - unreleased;
    const summary = '갱신 당시 ' + (missing ? '부분 수집 ' : '전체 수집 ') + q.ok + '/' + collectible + '건';
    const details = [];
    if (q.failed) details.push('실패 ' + q.failed + '건');
    if (q.cooldown) details.push('재시도 대기 ' + q.cooldown + '건');
    if (q.deferred) details.push('보류 ' + q.deferred + '건');
    if (unreleased) details.push('미공개 ' + unreleased + '건');
    return summary + (details.length ? '\n' + details.join(' · ') : '')
      + (q.retained ? '\n이 중 이전 기록 보존 ' + q.retained + '건' : '');
  }

  function install(win) {
    const active = new Map();
    let timer = null;
    let coverage = null;

    function setSecretHeader(quality) {
      if (coverage) { coverage.remove(); coverage = null; }
      const el = win.document.getElementById('sec-sync-status');
      if (!el) return;
      el.textContent = '동기화 확인 중';
      el.title = '';
      const text = collectionText(quality);
      if (!text) return;
      coverage = win.document.createElement('span');
      coverage.className = 't-meta';
      coverage.style.cssText = 'display:block;white-space:pre-line;word-break:keep-all;color:'
        + (quality.state === 'partial' ? '#925600' : '#226F58');
      coverage.textContent = text;
      el.before(coverage);
    }

    const read = createClient(async function () {
      const controller = new AbortController();
      const timeout = win.setTimeout(function () { controller.abort(); }, 8000);
      try {
        const response = await win.fetch(URL, { credentials: 'omit', signal: controller.signal,
          headers: { Accept: 'application/vnd.github+json' } });
        if (!response.ok) throw new Error('Run status unavailable');
        return await response.json();
      } finally { win.clearTimeout(timeout); }
    }, Date.now);

    function render(data) {
      const now = Date.now();
      active.forEach(function (updated, kind) {
        const el = win.document.getElementById(kind === 'office' ? 'hdr-sub' : 'sec-sync-status');
        if (!el) return;
        const state = data && data[kind];
        const detail = statusText(data, kind, now);
        const updatedStamp = String(updated || '').replace(' ', 'T').replace(/\s*JST$/, ':00+09:00');
        const updatedShort = jstTime(updatedStamp, now) || String(updated || '');
        el.textContent = kind === 'office' ? '갱신 ' + (updatedShort || '미확인') + '\n' + detail : detail;
        el.title = '업무 데이터 갱신: ' + (updated || '미확인')
          + '\n마지막 동기화 성공: ' + (state && state.successAt ? jstTime(state.successAt, now) + ' JST' : '미확인')
          + '\n동기화 성공은 실행 결과이며, 개별 원본의 검증 상태와 구분됩니다.';
      });
      const panel = win.document.getElementById('system-health-panel');
      const body = win.document.getElementById('system-health-body');
      if (panel && body && active.has('office')) {
        panel.hidden = false;
        body.textContent = [
          ['Office', 'office'], ['Secret', 'secret'], ['Pages', 'pages']
        ].map(function (item) {
          return item[0] + ': ' + statusText(data, item[1], now);
        }).join('  ·  ');
        body.title = '실행 기록 기준 · 개별 원본 및 실제 화면 검증과 구분';
      }
    }

    async function refresh() {
      if (!active.size || win.document.hidden) return;
      render(await read());
    }
    win.document.addEventListener('visibilitychange', function () { if (!win.document.hidden) refresh(); });
    return {
      watch: function (kind, updated, quality) {
        if (!Object.prototype.hasOwnProperty.call(FILES, kind)) return;
        if (kind === 'secret') setSecretHeader(quality);
        active.set(kind, updated);
        refresh();
        if (!timer) timer = win.setInterval(refresh, TTL);
      },
      stop: function (kind) {
        if (kind) active.delete(kind); else active.clear();
        if (!kind || kind === 'secret') setSecretHeader();
        if (!active.size && timer) { win.clearInterval(timer); timer = null; }
        if (!active.has('office')) {
          const panel = win.document.getElementById('system-health-panel');
          if (panel) panel.hidden = true;
        }
      },
    };
  }
  return { createClient: createClient, summarize: summarize, statusText: statusText, jstTime: jstTime, install: install, TTL: TTL };
});
