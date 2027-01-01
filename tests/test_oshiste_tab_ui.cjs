/* 🎤 오시스테 탭 UI 회귀 테스트 — 탭 배치·렌더러·확인 불가 폴백·포맷터. */
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.join(__dirname, '..');
const HTML = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');

function grab(name) {
  const start = HTML.indexOf('function ' + name + '(');
  assert.ok(start >= 0, name + ' 구현을 찾지 못했다');
  let i = HTML.indexOf('{', start);
  let depth = 0;
  let quote = '';
  for (let j = i; j < HTML.length; j++) {
    const ch = HTML[j];
    if (quote) {
      if (ch === '\\') { j++; continue; }
      if (ch === quote) quote = '';
      continue;
    }
    if (ch === '"' || ch === "'" || ch === '`') { quote = ch; continue; }
    if (ch === '{') depth++;
    else if (ch === '}') { depth--; if (depth === 0) return HTML.slice(start, j + 1); }
  }
  throw new Error('unbalanced ' + name);
}

function mount(data) {
  const box = { innerHTML: '', dataset: {} };
  const asof = { textContent: '' };
  const document = { getElementById: id => id === 'oshiste-board' ? box : (id === 'os-asof' ? asof : null) };
  const esc = s => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const factory = new Function('document', 'DATA', 'esc', 'escAttr',
    ['osNum', 'osShort', 'osDateShort', 'osTicketRank', 'osTickets', 'renderOshisteTab'].map(grab).join('\n')
    + '\nreturn { osNum, osShort, osDateShort, osTicketRank, osTickets, renderOshisteTab };');
  const env = factory(document, { tickets: [], ...data }, esc, esc);
  return { env, box, asof };
}

const LIVE = {
  oshiste: {
    ok: true,
    events: { ok: true, total: 2934, open: 441, full: 84, na: 2409, window_from: '2026-12-31', window_to: '2027-07-25', as_of: '2027-01-01T10:55:07+09:00' },
    profile: { ok: true, pct: 91.37, covered: 3450, total: 3776, empty: 326, actionable: 324, hold_kids: 2, updated_at: '2027-01-01' },
    sns: { ok: true, total: 104861296, totals: { x: 59044144, youtube: 20027757, instagram: 9001614, tiktok: 16787781 }, teams: 1385, team_counts: { x: 1385, youtube: 1031, instagram: 648, tiktok: 634 }, as_of: '2027-01-01T09:46:15+09:00' },
    followers: { ok: true, members: 6944, total_members: 8077, teams: 1385 },
    teams: { ok: true, registered: 5325, idol: 3776 },
  },
  tickets: [
    { ticket: 'T-450', area: '오시스테', status: '검증 중', owner: '유키', deadline: '2027-01-01 5:00', title: '[미카→유키] 새해 4시간 QC/QA 파트D' },
    { ticket: 'T-326', area: 'SNS', status: '실행 중', owner: '유키', title: '[유키] @oshiste_jp X 리포스트 회차' },
    { ticket: 'T-999', area: '오시스테', status: '완료', owner: '미카', title: '[오시스테] 이미 끝난 일' },
    { ticket: 'T-777', area: '운영', status: '접수', owner: '미카', title: '[유키→미카] [오시스테 QA] 점검 요청' },
    { ticket: 'T-781', area: '오시스테', status: '대기', owner: '미카', deadline: '2027-01-03 18:00', title: '[오시스테] 대기 건 C' },
    { ticket: 'T-780', area: '오시스테', status: '대기', owner: '미카', deadline: '2027-01-02 18:00', title: '[오시스테] 대기 건 B' },
    { ticket: 'T-782', area: '오시스테', status: '대기', owner: '미카', deadline: '2027-01-04 18:00', title: '[오시스테] 대기 건 D' },
    { ticket: 'T-783', area: '오시스테', status: '대기', owner: '미카', deadline: '2027-01-05 18:00', title: '[오시스테] 대기 건 E' },
    { ticket: 'T-100', area: '블로그·맛집', status: '실행 중', owner: '미유', title: '블로그 글' },
  ],
};

test('탭 바에 🎤 오시스테가 사업부 줄 마지막(9번째)으로 들어간다', () => {
  const nav = HTML.slice(HTML.indexOf('<nav role="tablist"'), HTML.indexOf('</nav>'));
  const tabs = [...nav.matchAll(/class="tab-btn[^"]*"[^>]*data-tab="([^"]+)"[^>]*>([^<]+)</g)].map(m => [m[1], m[2]]);
  assert.deepEqual(tabs.map(t => t[0]), ['map', 'briefing', 'queue', 'meeting', 'realestate', 'airbnb', 'clean', 'homecare', 'oshiste']);
  assert.equal(tabs[8][1], '🎤 오시스테');
  assert.match(nav, /aria-controls="tab-oshiste"[^>]*data-tab="oshiste"[^>]*onclick="showTab\('oshiste', this\)"/);
  // 20칸 그리드: 1줄 4개(span 5) + 사업부 5개(span 4) → 390px에서 5개가 한 줄
  assert.match(HTML, /nav \{[^}]*grid-template-columns: repeat\(20, minmax\(0, 1fr\)\)/);
  assert.match(HTML, /nav > \.tab-btn:nth-child\(-n\+4\) \{ grid-column: span 5; \}/);
  assert.match(HTML, /nav > \.tab-btn:nth-child\(n\+5\):nth-child\(-n\+9\) \{ grid-column: span 4; \}/);
});

test('오시스테 탭 섹션과 렌더 호출이 연결돼 있다', () => {
  assert.match(HTML, /<div id="tab-oshiste" class="section">/);
  assert.match(HTML, /<div id="oshiste-board" class="os-wrap"><\/div>/);
  assert.match(HTML, /renderHomecareTab\(\); renderOshisteTab\(\);/);
});

test('숫자·날짜·티켓 포맷터가 실측값을 그대로 보여준다', () => {
  const { env } = mount({});
  assert.equal(env.osNum(2934), '2,934');
  assert.equal(env.osNum(null), '');
  assert.equal(env.osShort(104861296), '1억 486만');
  assert.equal(env.osShort(59044144), '5,904만');
  assert.equal(env.osShort(9001614), '900만');
  assert.equal(env.osDateShort('2027-01-01T10:55:07+09:00'), '01-01 10:55');
  assert.equal(env.osDateShort('2027-01-01'), '01-01');
});

test('오시스테 진행 티켓만 골라 상태 순으로 정렬하고 완료를 뺀다', () => {
  const { env } = mount(LIVE);
  const ids = env.osTickets().map(x => x.t.ticket);
  assert.deepEqual(ids, ['T-326', 'T-450', 'T-777', 'T-780', 'T-781', 'T-782', 'T-783']);
});

test('실측 데이터로 KPI·게이지·SNS 바·4원칙·바로가기·티켓을 렌더한다', () => {
  const { env, box, asof } = mount(LIVE);
  env.renderOshisteTab();
  assert.equal(box.dataset.rendered, '1');
  for (const text of ['2,934', '91.37%', '104,861,296', '5,325', '8,077', '3,450 / 3,776', '빈 팀 326',
    '목표 98%', '5,904만', '2,002만', '900만', '1,678만',
    '2027 4원칙 가동 현황', '새 공연 갱신', '5분 자동 · 가동 중', '지난 공연 숨김', '종료 시각 기준',
    '6시간 파이썬', '월·수·금·일 09:00 자동 티켓', '매월 1일 11:00', '솔로/2명 미만 이관',
    'https://oshiste.com/', 'https://oshiste.com/ranking.html', 'https://oshiste.com/board.html', 'https://oshiste.com/shop.html',
    '오시스테 진행 티켓', 'T-326', 'T-450', 'T-777', '접수큐에서 나머지']) {
    assert.ok(box.innerHTML.includes(text), '누락: ' + text);
  }
  assert.ok(!box.innerHTML.includes('T-999'), '완료 티켓은 목록에서 뺀다');
  assert.ok(!box.innerHTML.includes('T-100'), '오시스테가 아닌 티켓은 뺀다');
  assert.match(asof.textContent, /oshiste\.com/);
});

test('데이터가 없거나 실패하면 숫자 대신 확인 불가를 보여준다', () => {
  const { env, box, asof } = mount({});
  env.renderOshisteTab();
  assert.equal((box.innerHTML.match(/확인 불가/g) || []).length >= 4, true);
  assert.ok(!/2,934|104,861,296|91\.37/.test(box.innerHTML), '숫자를 지어내면 안 된다');
  assert.match(asof.textContent, /확인 불가/);
  assert.ok(box.innerHTML.includes('5분 자동 · 확인 불가'));
  // 링크·4원칙은 데이터 실패와 무관하게 남는다
  assert.ok(box.innerHTML.includes('https://oshiste.com/ranking.html'));
  assert.ok(box.innerHTML.includes('매월 1일 11:00'));
});

test('일부 원천만 실패하면 그 카드만 확인 불가로 둔다', () => {
  const partial = JSON.parse(JSON.stringify(LIVE));
  partial.oshiste.profile = { ok: false, pct: null, covered: null, total: null, empty: null, actionable: null, hold_kids: null, updated_at: '' };
  const { env, box } = mount(partial);
  env.renderOshisteTab();
  assert.ok(box.innerHTML.includes('확인 불가'));
  assert.ok(box.innerHTML.includes('2,934'));
  assert.ok(!box.innerHTML.includes('91.37%'));
});
