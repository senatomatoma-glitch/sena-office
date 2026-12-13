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
  const REPO = 'senatomatoma-glitch/sena-office';
  const FILES = { office: 'office-sync.yml', secret: 'secret-sync.yml' };
  const URL = 'https://api.github.com/repos/' + REPO + '/actions/runs?branch=main&per_page=20';

  function summarize(runs, kind, now) {
    const path = '.github/workflows/' + FILES[kind];
    const valid = runs.filter(function (run) {
      return run && run.head_branch === 'main' && String(run.path || '').split('@')[0] === path
        && Number.isSafeInteger(run.id) && run.id > 0
        && Number.isFinite(Date.parse(run.updated_at))
        && Date.parse(run.updated_at) <= now + 60000;
    }).sort(function (a, b) { return b.id - a.id; });
    const last = valid[0];
    const success = valid.find(function (run) { return run.status === 'completed' && run.conclusion === 'success'; });
    return {
      runId: last ? last.id : null,
      status: last ? last.status : null,
      conclusion: last ? last.conclusion : null,
      successAt: success ? success.updated_at : null,
      successId: success ? success.id : null,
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
          secret: summarize(body.workflow_runs, 'secret', clock()), unavailable: false };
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
    if (s.status !== 'completed') return '동기화 진행 중';
    if (s.conclusion !== 'success') return s.conclusion === 'cancelled' ? '최근 동기화 취소' : '최근 동기화 실패';
    if (!s.successAt) return '동기화 확인 불가';
    return (now - Date.parse(s.successAt) > DELAY ? '동기화 지연 ' : '동기화 ') + jstTime(s.successAt, now);
  }

  function install(win) {
    const active = new Map();
    let timer = null;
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
    }

    async function refresh() {
      if (!active.size || win.document.hidden) return;
      render(await read());
    }
    win.document.addEventListener('visibilitychange', function () { if (!win.document.hidden) refresh(); });
    return {
      watch: function (kind, updated) {
        if (!Object.prototype.hasOwnProperty.call(FILES, kind)) return;
        active.set(kind, updated);
        refresh();
        if (!timer) timer = win.setInterval(refresh, TTL);
      },
      stop: function (kind) {
        if (kind) active.delete(kind); else active.clear();
        if (!active.size && timer) { win.clearInterval(timer); timer = null; }
      },
    };
  }
  return { createClient: createClient, summarize: summarize, statusText: statusText, jstTime: jstTime, install: install, TTL: TTL };
});
