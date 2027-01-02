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
    ['osNum', 'osShort', 'osDateShort', 'osWhen', 'osTicketRank', 'osTickets', 'osSegs', 'osCovRow', 'osTopList', 'osTopRgn', 'osRgnDefs', 'osRgnList', 'osRgnPick', 'osRgnChips', 'osSnsRgn', 'osMsRgn', 'osStDefs', 'osStLegend', 'osStCell', 'osStackRow', 'osSnsCard', 'osMsCard', 'osPosterCard', 'renderOshisteTab'].map(grab).join('\n')
    + '\nreturn { osNum, osShort, osDateShort, osWhen, osTicketRank, osTickets, osSegs, osCovRow, osTopList, osTopRgn, osStDefs, osStLegend, osStCell, osStackRow, osSnsCard, osMsCard, osPosterCard, osSnsRgn, osMsRgn, renderOshisteTab };');
  const env = factory(document, { tickets: [], ...data }, esc, esc);
  return { env, box, asof };
}

const LIVE = {
  oshiste: {
    ok: true,
    events: { ok: true, total: 2934, open: 441, full: 84, na: 2409, window_from: '2026-12-31', window_to: '2027-07-25', as_of: '2027-01-01T10:55:07+09:00' },
    profile: { ok: true, pct: 91.37, covered: 3450, total: 3776, empty: 326, actionable: 324, hold_kids: 2, updated_at: '2027-01-01' },
    sns: { ok: true, total: 104861296, totals: { x: 59044144, youtube: 20027757, instagram: 9001614, tiktok: 16787781 }, teams: 1385, team_counts: { x: 1385, youtube: 1031, instagram: 648, tiktok: 634 }, as_of: '2027-01-01T09:46:15+09:00',
      // 지역별 집계 — 지역별 프로필 커버리지의 지역별 팀 수(denom)와 합이 전체와 일치한다
      by_region: {
        tokyo: { key: 'tokyo', label: '도쿄', denom: 2996, teams: 1049, team_counts: { x: 1049, youtube: 800, instagram: 502, tiktok: 480 }, totals: { x: 45000000, youtube: 15000000, instagram: 6000000, tiktok: 10000000 }, total: 76000000 },
        osaka: { key: 'osaka', label: '오사카', denom: 476, teams: 174, team_counts: { x: 174, youtube: 150, instagram: 80, tiktok: 70 }, totals: { x: 7000000, youtube: 2000000, instagram: 900000, tiktok: 1500000 }, total: 11400000 },
        nagoya: { key: 'nagoya', label: '나고야', denom: 73, teams: 68, team_counts: { x: 68, youtube: 40, instagram: 25, tiktok: 20 }, totals: { x: 3000000, youtube: 1000000, instagram: 500000, tiktok: 800000 }, total: 5300000 },
        fukuoka: { key: 'fukuoka', label: '후쿠오카', denom: 33, teams: 32, team_counts: { x: 32, youtube: 15, instagram: 10, tiktok: 9 }, totals: { x: 1500000, youtube: 500000, instagram: 300000, tiktok: 400000 }, total: 2700000 },
        other: { key: 'other', label: '기타', denom: 62, teams: 39, team_counts: { x: 39, youtube: 20, instagram: 8, tiktok: 32 }, totals: { x: 2000000, youtube: 1000000, instagram: 1100000, tiktok: 3000000 }, total: 7100000 },
        unknown: { key: 'unknown', label: '미분류', denom: 136, teams: 23, team_counts: { x: 23, youtube: 6, instagram: 23, tiktok: 23 }, totals: { x: 544144, youtube: 527757, instagram: 201614, tiktok: 1087781 }, total: 2361296 },
      } },
    member_sns: { ok: true, members: 6944, counts: { x: 6944, instagram: 2956, tiktok: 2878 }, followers: { x: 58559933, instagram: 52683862, tiktok: 60404934 }, uncollected: { instagram: 3988, tiktok: 4066 }, as_of: '2027-01-01T09:44:48+09:00',
      by_region: {
        tokyo: { key: 'tokyo', label: '도쿄', total_members: 6121, members: 5277, counts: { x: 5277, instagram: 2400, tiktok: 2300 }, followers: { x: 45000000, instagram: 40000000, tiktok: 45000000 }, uncollected: { instagram: 2877, tiktok: 2977 } },
        osaka: { key: 'osaka', label: '오사카', total_members: 906, members: 762, counts: { x: 762, instagram: 300, tiktok: 280 }, followers: { x: 6000000, instagram: 5000000, tiktok: 6000000 }, uncollected: { instagram: 462, tiktok: 482 } },
        nagoya: { key: 'nagoya', label: '나고야', total_members: 433, members: 404, counts: { x: 404, instagram: 100, tiktok: 90 }, followers: { x: 3000000, instagram: 3000000, tiktok: 3500000 }, uncollected: { instagram: 304, tiktok: 314 } },
        fukuoka: { key: 'fukuoka', label: '후쿠오카', total_members: 202, members: 190, counts: { x: 190, instagram: 60, tiktok: 58 }, followers: { x: 1500000, instagram: 1200000, tiktok: 1300000 }, uncollected: { instagram: 130, tiktok: 132 } },
        other: { key: 'other', label: '기타', total_members: 264, members: 208, counts: { x: 208, instagram: 50, tiktok: 50 }, followers: { x: 2000000, instagram: 2500000, tiktok: 3000000 }, uncollected: { instagram: 158, tiktok: 158 } },
        unknown: { key: 'unknown', label: '미분류', total_members: 151, members: 103, counts: { x: 103, instagram: 46, tiktok: 100 }, followers: { x: 1059933, instagram: 983862, tiktok: 1604934 }, uncollected: { instagram: 57, tiktok: 3 } },
      } },
    followers: { ok: true, members: 6944, total_members: 8077, teams: 1385, checked_at: '2026-12-31 23:55 JST', as_of: '2027-01-01T09:44:48+09:00' },
    teams: { ok: true, registered: 5325, idol: 3776, as_of: '2027-01-01T11:52:02+09:00' },
    // 🖼️ 이벤트 포스터 수집률 — oshiste.com/data/idol_event_posters(.json·_state.json) + planner 실측의 축소판
    posters: {
      ok: true, pct: 94.17, covered: 1405, total: 1492, ticket_url_total: 1535,
      statuses: { ok: 1405, no_poster: 62, pending: 14, failed: 7, blocked: 4 },
      status_order: ['ok', 'no_poster', 'pending', 'failed', 'blocked'],
      status_labels: { ok: '완료', no_poster: '포스터 없음', pending: '대기', failed: '일시 실패', blocked: '차단' },
      today: { date: '2027-01-02', covered: 5, total: 5, pct: 100.0 },
      window: { from: '2027-01-02', to: '2027-01-09', covered: 447, total: 470, pct: 95.11 },
      generated_at: '2027-01-02T20:52:46+09:00', state_updated_at: '2027-01-02T20:52:46+09:00',
    },
    event_regions: {
      ok: true, total: 2934, unknown: 0, mapped: 2934,
      rows: [
        { key: 'tokyo', label: '도쿄·요코하마', count: 2311, pct: 78.8 },
        { key: 'osaka', label: '오사카', count: 525, pct: 17.9 },
        { key: 'other', label: '나고야·후쿠오카', count: 35, pct: 1.2 },
        { key: 'korea', label: '서울·부산', count: 34, pct: 1.2 },
        { key: 'kobe', label: '고베', count: 29, pct: 1 },
      ],
    },
    top_teams: {
      ok: true, events: 2715, teams: 3077,
      regions: [
        { key: 'all', label: '전체', teams: [
          { name: 'Claire♡Dolls', count: 26 }, { name: 'Sistersあにま', count: 24 },
          { name: '蓋然性オルトイズム', count: 23 }, { name: '点染テンセイ少女。', count: 21 },
          { name: 'TEARS-ティアーズ-', count: 20 }, { name: 'メモワールパルファム', count: 20 },
          { name: '縷々', count: 19 }, { name: 'AFTERS', count: 18 },
          { name: 'KAIJU ON THE STAGE', count: 18 }, { name: 'あいすなっつ', count: 18 },
        ] },
        { key: 'tokyo', label: '도쿄·요코하마', teams: [{ name: 'Claire♡Dolls', count: 26 }] },
        { key: 'osaka', label: '오사카', teams: [{ name: '脳内パステル', count: 17 }, { name: 'KAMuRO', count: 15 }] },
      ],
    },
    regions: {
      ok: true, event_map: true, sources: { direct: 1937, event: 1703, unknown: 136 },
      rows: [
        { key: 'osaka', label: '오사카', covered: 426, total: 476, empty: 50, pct: 89.5 },
        { key: 'tokyo', label: '도쿄', covered: 2721, total: 2996, empty: 275, pct: 90.82 },
        { key: 'other', label: '기타', covered: 61, total: 62, empty: 1, pct: 98.39 },
        { key: 'nagoya', label: '나고야', covered: 73, total: 73, empty: 0, pct: 100 },
        { key: 'fukuoka', label: '후쿠오카', covered: 33, total: 33, empty: 0, pct: 100 },
        { key: 'unknown', label: '미분류', covered: 136, total: 136, empty: 0, pct: 100 },
      ],
    },
    tiers: {
      ok: true, other_detail: { artist: 2, unclassified: 27 },
      rows: [
        { key: 'major', label: '메이저', covered: 464, total: 464, empty: 0, pct: 100 },
        { key: 'underground', label: '지하아이돌', covered: 2958, total: 3283, empty: 325, pct: 90.1 },
        { key: 'other', label: '그 외', covered: 28, total: 29, empty: 1, pct: 96.55 },
      ],
    },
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

/* 6칸 SNS 상태 스냅샷 — oshiste.com/data/targets/sns_status_summary.json 의 축소판.
   분모(지역별 팀 수·총 멤버)는 위 by_region 과 같고, 실측 칸은 team_counts / counts 와 같다.
   지역별 6칸 합 == 그 지역 분모, 전체(all) == 지역 합. */
function stCell(denom, measured, extra) {
  const c = { measured, private: 0, suspended: 0, no_account: 0, unchecked: 0, excluded: 0, ...(extra || {}) };
  c.unchecked = denom - (c.measured + c.private + c.suspended + c.no_account + c.excluded);
  return c;
}
(function attachSnsStatus() {
  const o = LIVE.oshiste;
  const REG = ['tokyo', 'osaka', 'nagoya', 'fukuoka', 'other', 'unknown'];
  const team = {}, member = {};
  const teamExtra = {
    tokyo: { youtube: { private: 5, suspended: 2, no_account: 30, excluded: 3 } },
    osaka: { youtube: { no_account: 24 } },
  };
  const memExtra = {
    tokyo: { x: { private: 20, suspended: 3, no_account: 10, excluded: 2 }, instagram: { private: 1, no_account: 5 } },
    osaka: { tiktok: { no_account: 12 } },
  };
  for (const r of REG) {
    const tr = o.sns.by_region[r], mr = o.member_sns.by_region[r];
    team[r] = { denom: tr.denom, platforms: {} };
    for (const p of ['x', 'youtube', 'instagram', 'tiktok']) {
      team[r].platforms[p] = stCell(tr.denom, tr.team_counts[p], (teamExtra[r] || {})[p]);
    }
    member[r] = { denom: mr.total_members, platforms: {} };
    for (const p of ['x', 'instagram', 'tiktok']) {
      member[r].platforms[p] = stCell(mr.total_members, mr.counts[p], (memExtra[r] || {})[p]);
    }
  }
  team.all = { denom: o.profile.total, platforms: {} };
  for (const p of ['x', 'youtube', 'instagram', 'tiktok']) {
    const c = stCell(0, 0);
    for (const r of REG) for (const s of Object.keys(c)) if (s !== 'unchecked') c[s] += team[r].platforms[p][s];
    c.total = o.profile.total; delete c.total;
    c.unchecked = o.profile.total - (c.measured + c.private + c.suspended + c.no_account + c.excluded);
    team.all.platforms[p] = c;
  }
  member.all = { denom: o.followers.total_members, platforms: {} };
  for (const p of ['x', 'instagram', 'tiktok']) {
    const c = stCell(0, 0);
    for (const r of REG) for (const s of Object.keys(c)) if (s !== 'unchecked') c[s] += member[r].platforms[p][s];
    c.unchecked = o.followers.total_members - (c.measured + c.private + c.suspended + c.no_account + c.excluded);
    member.all.platforms[p] = c;
  }
  o.sns_status = {
    ok: true, as_of: '2027-01-02T12:30:00+09:00',
    statuses: ['measured', 'private', 'suspended', 'no_account', 'unchecked', 'excluded'],
    labels: { measured: '실측 완료', private: '비공개', suspended: '정지', no_account: '계정 없음', unchecked: '미확인', excluded: '대상 아님' },
    team, member,
  };
})();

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
  assert.equal(env.osDateShort('2026-12-31 23:55 JST'), '12-31 23:55');
  assert.equal(env.osWhen(''), '시각 미상');
  assert.equal(env.osWhen('2027-01-01'), '01-01');
});

test('오시스테 진행 티켓만 골라 상태 순으로 정렬하고 완료를 뺀다', () => {
  const { env } = mount(LIVE);
  const ids = env.osTickets().map(x => x.t.ticket);
  assert.deepEqual(ids, ['T-326', 'T-450', 'T-777', 'T-780', 'T-781', 'T-782', 'T-783']);
});

test('실측 데이터로 KPI·게이지·SNS 바·5원칙·바로가기·티켓을 렌더한다', () => {
  const { env, box, asof } = mount(LIVE);
  env.renderOshisteTab();
  assert.equal(box.dataset.rendered, '1');
  for (const text of ['2,934', '91.37%', '104,861,296', '5,325', '8,077', '3,450 / 3,776', '빈 팀 326',
    '목표 98%', '5,904만', '2,002만', '900만', '1,678만',
    '⏱ 팀 01-01 11:52 · 멤버 12-31 23:55', '⏱ 01-01 기준', '⏱ 01-01 09:46 기준',
    '지역별 공연 수', '도쿄·요코하마', '2,311건 · 78.8%', '525건 · 17.9%', '29건 · 1.0%',
    '지역 미상 0건', 'idol_planner_events.json region',
    '지역별 지하아이돌 출연 TOP 10', '공연 2,715건 · 3,077팀', 'Claire♡Dolls', '26회',
    '전체', '오사카',
    '지역별 프로필 커버리지', '구분별 프로필 커버리지',
    '오사카', '89.50%', '완료 426 / 476', '빈 팀 50',
    '도쿄', '90.82%', '완료 2,721 / 2,996', '빈 팀 275',
    '기타', '98.39%', '나고야', '후쿠오카', '미분류',
    '활동 거점 1,937팀 + 공연 지역 보완 1,703팀', '지역 미분류 136팀',
    '메이저', '100.00%', '완료 464 / 464',
    '지하아이돌', '90.10%', '완료 2,958 / 3,283', '빈 팀 325',
    '그 외', '96.55%', '완료 28 / 29', 'artist 2 + 미분류 27',
    '2027 5원칙 가동 현황', '새 공연 갱신', '5분 자동 · 가동 중', '지난 공연 숨김', '종료 시각 기준 · 가동 중',
    '6시간 파이썬 · 가동 중', '월·수·금·일 09:00 자동 티켓', '매월 1일 11:00 · 등록 완료', '솔로/2명 미만 이관',
    '기존 멤버 신규 SNS 개설 감지', '매월 1일 12:00 · 등록 완료', '미개설 칸만 확인',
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
  // 링크·5원칙은 데이터 실패와 무관하게 남는다
  assert.ok(box.innerHTML.includes('https://oshiste.com/ranking.html'));
  assert.ok(box.innerHTML.includes('매월 1일 11:00'));
});

test('일부 원천만 실패하면 그 카드만 확인 불가로 둔다', () => {
  const partial = JSON.parse(JSON.stringify(LIVE));
  partial.oshiste.profile = { ok: false, pct: null, covered: null, total: null, empty: null, actionable: null, hold_kids: null, updated_at: '' };
  partial.oshiste.regions = { ok: false, rows: [], sources: { direct: null, event: null, unknown: null }, event_map: false };
  partial.oshiste.tiers = { ok: false, rows: [], other_detail: { artist: null, unclassified: null } };
  partial.oshiste.event_regions = { ok: false, total: null, rows: [], unknown: null, mapped: null };
  partial.oshiste.top_teams = { ok: false, events: null, teams: null, regions: [] };
  const { env, box } = mount(partial);
  env.renderOshisteTab();
  assert.ok(box.innerHTML.includes('확인 불가'));
  assert.ok(box.innerHTML.includes('2,934'));
  assert.ok(!box.innerHTML.includes('91.37%'));
  assert.ok(box.innerHTML.includes('지역별 커버리지를 확인할 수 없어요'));
  assert.ok(box.innerHTML.includes('구분별 커버리지를 확인할 수 없어요'));
  assert.ok(!box.innerHTML.includes('89.50%'));
  assert.ok(box.innerHTML.includes('지역별 공연 수를 확인할 수 없어요'));
  assert.ok(box.innerHTML.includes('지역별 지하아이돌 출연 TOP 10을 확인할 수 없어요'));
  assert.ok(!box.innerHTML.includes('Claire♡Dolls'));
});

test('지역별·구분별 커버리지 바는 완료/전체·%·빈 팀과 98% 목표선을 그리고 낮은 커버리지는 강조한다', () => {
  const { env, box } = mount(LIVE);
  env.renderOshisteTab();
  const rows = [...box.innerHTML.matchAll(/<div class="os-cov-row">[\s\S]*?<\/div>\s*<\/div>/g)].map(m => m[0]);
  assert.equal(rows.length, 9, '지역 6 + 구분 3');
  const osakaRow = box.innerHTML.slice(box.innerHTML.indexOf('오사카'));
  assert.match(osakaRow, /class="os-cov-val low">89\.50%/);
  assert.match(osakaRow, /width:89\.50%;background:linear-gradient/);
  assert.match(osakaRow, /<u style="left:98%;"><\/u>/);
  assert.match(osakaRow, /완료 426 \/ 476/);
  assert.match(osakaRow, /빈 팀 50/);
  // 100% 구간은 강조하지 않는다
  const majorRow = box.innerHTML.slice(box.innerHTML.indexOf('메이저'));
  assert.match(majorRow, /class="os-cov-val">100\.00%/);
  assert.doesNotMatch(majorRow.slice(0, 300), /os-cov-val low/);
});

test('지역별 안내는 활동 거점·공연 지역 보완·미분류를 구분하고, 이벤트 매핑 실패를 표시한다', () => {
  const live = JSON.parse(JSON.stringify(LIVE));
  const { env, box } = mount(live);
  env.renderOshisteTab();
  assert.ok(box.innerHTML.includes('활동 거점 1,937팀 + 공연 지역 보완 1,703팀'));
  assert.ok(box.innerHTML.includes('지역 미분류 136팀'));
  assert.ok(!box.innerHTML.includes('공연 지역 매핑 확인 불가'));
  live.oshiste.regions.event_map = false;
  live.oshiste.regions.sources = { direct: 1937, event: 0, unknown: 1839 };
  env.renderOshisteTab();
  assert.ok(box.innerHTML.includes('공연 지역 매핑 확인 불가'));
  assert.ok(box.innerHTML.includes('지역 미분류 1,839팀'));
});

test('KPI 부제 줄바꿈: 등록 팀·멤버는 단어 묶음(keep-all+span), 4대 SNS는 두 줄(X·YT / IG·TT)로 나눈다', () => {
  const { env, box } = mount(LIVE);
  env.renderOshisteTab();
  // CSS: 단어 중간 잘림 방지
  assert.match(HTML, /\.os-kpi-s \{[^}]*word-break: keep-all;/);
  assert.match(HTML, /\.os-kpi-s \.os-seg \{ display: inline-block; \}/);
  assert.match(HTML, /\.os-kpi-s \.os-sub-line \{ display: block; \}/);
  // 등록 팀·멤버 부제: 아이돌 팀 문구가 한 span(.os-seg)으로 묶여 통째로 줄바꿈된다
  assert.ok(box.innerHTML.includes('<span class="os-seg">멤버 8,077명 (SNS 집계 6,944명) ·</span>'));
  assert.ok(box.innerHTML.includes('<span class="os-seg">아이돌 3,776팀</span>'));
  // 4대 SNS 부제: 두 줄로 명시 줄바꿈, 줄 첫머리에 가운뎃점이 떨어지지 않는다
  assert.ok(box.innerHTML.includes('<span class="os-sub-line">X 5,904만 · YT 2,002만</span>'));
  assert.ok(box.innerHTML.includes('<span class="os-sub-line">IG 900만 · TT 1,678만</span>'));
  assert.ok(!box.innerHTML.includes('<span class="os-sub-line">· '));
  assert.ok(!box.innerHTML.includes('<span class="os-seg">· '));
});

test('4대 SNS 보유 현황: 전체 아이돌팀(pf.total) 기준 6칸 누적 막대 — 실측 완료·비공개·정지·계정 없음·미확인·대상 아님 + 범례 + 숫자 요약', () => {
  const { env, box } = mount(LIVE);
  env.renderOshisteTab();
  const card = teamCardOf(box.innerHTML);
  // 분모 = 프로필 커버리지의 전체 아이돌팀 3,776팀 (sns.teams 1,385팀이 분모가 아니다)
  assert.ok(card.includes('전체 아이돌 3,776팀 기준'));
  assert.ok(card.includes('1,385팀 집계'));
  for (const n of ['X', 'YouTube', 'Instagram', 'TikTok']) assert.ok(card.includes(`<span class="os-sns-name">${n}</span>`), n);
  // 오른쪽 숫자는 실측 완료 수 / 분모 · 비율 (6칸 스냅샷의 measured)
  assert.ok(card.includes('<span class="os-sns-val">1,385 / 3,776팀 · 36.7%</span>'));
  assert.ok(card.includes('<span class="os-sns-val">1,031 / 3,776팀 · 27.3%</span>'));
  assert.ok(card.includes('<span class="os-sns-val">648 / 3,776팀 · 17.2%</span>'));
  assert.ok(card.includes('<span class="os-sns-val">634 / 3,776팀 · 16.8%</span>'));
  // 한눈 범례 6칸 — 실측 완료(플랫폼색) + 다섯 상태색
  assert.ok(card.includes('class="os-sns-legend"'));
  for (const l of ['실측 완료', '비공개', '정지', '계정 없음', '미확인', '대상 아님']) assert.ok(card.includes(l), l);
  for (const c of ['#f59e0b', '#ef4444', '#94a3b8', '#e2e8f0', '#a78bfa']) assert.ok(card.includes(c), c);
  // X 막대 = 실측 1,385(36.68%, 플랫폼색) + 미확인 2,391(63.32%) — 0인 칸(비공개 등)은 숫자 요약에서 숨김
  const xRow = card.slice(card.indexOf('<span class="os-sns-name">X</span>'), card.indexOf('<span class="os-sns-name">YouTube</span>'));
  assert.ok(xRow.includes('class="os-sns-bar os-sns-bar6"'));
  assert.ok(xRow.includes('width:36.68%;background:#4E9C86;'));
  assert.ok(xRow.includes('width:63.32%;background:#e2e8f0;'));
  assert.ok(xRow.includes('실측 1,385') && xRow.includes('미확인 2,391'));
  assert.ok(!xRow.includes('>비공개'));   // 0인 칸은 숫자 요약에서 숨김(aria-label 에는 남는다)
  // YouTube 막대 = 실측 + 비공개 5 + 정지 2 + 없음 54 + 대상아님 3 + 미확인 2,681
  const ytRow = card.slice(card.indexOf('<span class="os-sns-name">YouTube</span>'), card.indexOf('<span class="os-sns-name">Instagram</span>'));
  assert.ok(ytRow.includes('실측 1,031'));
  for (const t of ['비공개 5', '정지 2', '없음 54', '미확인 2,681', '대상아님 3']) assert.ok(ytRow.includes(t), t);
  for (const c of ['background:#F2789B;', 'background:#f59e0b;', 'background:#ef4444;', 'background:#94a3b8;', 'background:#a78bfa;']) assert.ok(ytRow.includes(c), c);
  // 팔로워·구독자 합계는 행 오른쪽에도 안내문에도 남지 않는다
  for (const v of ['59,044,144', '20,027,757', '9,001,614', '16,787,781', '104,861,296']) assert.ok(!card.includes(v), v);
  assert.ok(!card.includes('실측 합계'));
  assert.ok(!card.includes('팔로워'));
  assert.ok(!card.includes('<em>'));
  // 하단 안내: 분모·비율·미수집 기준 + 6칸 설명 + 단어 중간 줄바꿈 방지(keep-all)
  assert.ok(card.includes('막대와 오른쪽 숫자는 전체 아이돌 3,776팀 중 그 플랫폼을 보유한 팀 수와 비율이에요'));
  assert.ok(card.includes('수집하지 않은 플랫폼은 0으로 세지 않고 미수집으로 두었고'));
  assert.ok(card.includes('한 팀이 여러 플랫폼을 함께 보유하면 비율 합계는 100%를 넘을 수 있어요'));
  assert.ok(card.includes('실측 완료·비공개·정지·계정 없음·미확인·대상 아님으로 나눈 것이고'));
  assert.match(HTML, /\.os-sns-note \{[^}]*word-break: keep-all;/);
  // 오른쪽 값 CSS: 한 줄 고정 + 숫자 폭 고정(tabular-nums) + 미수집 흐린 색
  assert.match(HTML, /\.os-sns-val \{[^}]*white-space: nowrap;[^}]*font-variant-numeric: tabular-nums;/);
  assert.match(HTML, /\.os-sns-val\.miss \{[^}]*color: #8AA096;/);
  // 6칸 막대·범례·숫자 요약 CSS (390px 가로 넘침 방지: wrap + nowrap + keep-all)
  assert.match(HTML, /\.os-sns-bar\.os-sns-bar6 \{ display: flex;/);
  assert.match(HTML, /\.os-sns-legend \{[^}]*flex-wrap: wrap;/);
  assert.match(HTML, /\.os-sns-legend \.os-lg \{[^}]*white-space: nowrap; word-break: keep-all;/);
  assert.match(HTML, /\.os-sns-sum \{[^}]*flex-wrap: wrap;[^}]*font-variant-numeric: tabular-nums;/);
  assert.match(HTML, /\.os-sns-sum \.os-sm \{[^}]*white-space: nowrap; word-break: keep-all;/);
});
test('4대 SNS 보유 현황: 미수집 칸은 0으로 그리지 않고, 6칸 스냅샷이 없으면 실측 + 미확인 두 칸으로만 나눈다', () => {
  const noCnt = JSON.parse(JSON.stringify(LIVE));
  delete noCnt.oshiste.sns_status;   // 6칸 스냅샷 없음 → fallback
  noCnt.oshiste.sns.team_counts.tiktok = null;
  const a = mount(noCnt);
  a.env.renderOshisteTab();
  const tiktokRow = teamCardOf(a.box.innerHTML).slice(teamCardOf(a.box.innerHTML).indexOf('<span class="os-sns-name">TikTok'));
  assert.match(tiktokRow, /^<span class="os-sns-name">TikTok<\/span>\s*<span class="os-sns-val miss">미수집<\/span>/);
  assert.doesNotMatch(tiktokRow.slice(0, 300), /0팀 · 0\.0%/);
  // fallback 막대: 실측 완료(플랫폼색) + 미확인 두 칸만 — 분류 안 된 상태색(비공개 등)은 그리지 않는다
  const card = teamCardOf(a.box.innerHTML);
  const xRow = card.slice(card.indexOf('<span class="os-sns-name">X</span>'), card.indexOf('<span class="os-sns-name">YouTube</span>'));
  assert.ok(xRow.includes('width:36.68%;background:#4E9C86;'));
  assert.ok(xRow.includes('width:63.32%;background:#e2e8f0;'));
  assert.ok(!xRow.includes('>비공개'));   // 0인 칸은 숫자 요약에서 숨김(aria-label 에는 남는다)

  // 프로필 커버리지가 실패하면 같은 전체 아이돌팀 숫자(등록 팀의 idol 수)로 분모를 잇는다
  const onlyTm = JSON.parse(JSON.stringify(noCnt));
  onlyTm.oshiste.profile = { ok: false, pct: null, covered: null, total: null, empty: null, actionable: null, hold_kids: null, updated_at: '' };
  const t = mount(onlyTm);
  t.env.renderOshisteTab();
  assert.ok(t.box.innerHTML.includes('전체 아이돌 3,776팀 기준'));
  assert.ok(t.box.innerHTML.includes('<span class="os-sns-val">1,385 / 3,776팀 · 36.7%</span>'));

  // 전체 아이돌팀 수(pf.total·tm.idol)가 없으면 sns.teams(1,385)를 분모로 쓰지 않고 비율·막대를 비운다
  const noDenom = JSON.parse(JSON.stringify(noCnt));
  noDenom.oshiste.profile = { ok: false, pct: null, covered: null, total: null, empty: null, actionable: null, hold_kids: null, updated_at: '' };
  noDenom.oshiste.teams.idol = null;
  const b = mount(noDenom);
  b.env.renderOshisteTab();
  const card2 = teamCardOf(b.box.innerHTML);
  assert.ok(card2.includes('<span class="os-sns-val">1,385팀</span>'));
  assert.ok(card2.includes('<span class="os-sns-val">1,031팀</span>'));
  assert.ok(!card2.includes('%</span>'));
  assert.ok(!card2.includes(' / '));
  assert.ok(!card2.includes('width:100%'));
  assert.ok(!card2.includes('width:36.68%'));
  assert.ok(card2.includes('전체 아이돌팀 수를 확인할 수 없어 막대 비율은 표시하지 않았어요'));
  assert.ok(!card2.includes('59,044,144'));
});
test('멤버 3대 SNS 보유 현황은 총 멤버(pf 없이 fl.total_members) 기준 6칸 누적 막대와 보유 멤버 수 / 총 멤버 · 비율을 그린다', () => {
  const { env, box } = mount(LIVE);
  env.renderOshisteTab();
  const card = memberCardOf(box.innerHTML);
  // 분모 = 총 멤버 8,077명 (SNS 집계 멤버 6,944명이 아니다)
  assert.ok(card.includes('총 멤버 8,077명 기준'));
  assert.ok(card.includes('01-01 09:44 기준'));
  // 플랫폼은 X·Instagram·TikTok 3개만 (개인 YouTube 없음)
  assert.equal((card.match(/class="os-sns-row"/g) || []).length, 3);
  assert.ok(card.includes('<span class="os-sns-name">X</span>'));
  assert.ok(card.includes('<span class="os-sns-name">Instagram</span>'));
  assert.ok(card.includes('<span class="os-sns-name">TikTok</span>'));
  assert.ok(!card.includes('YouTube'));
  assert.ok(card.includes('<span class="os-sns-val">6,944 / 8,077명 · 86.0%</span>'));
  assert.ok(card.includes('<span class="os-sns-val">2,956 / 8,077명 · 36.6%</span>'));
  assert.ok(card.includes('<span class="os-sns-val">2,878 / 8,077명 · 35.6%</span>'));
  // 범례 6칸 + 막대는 실측 완료(플랫폼색)부터 누적
  assert.ok(card.includes('class="os-sns-legend"'));
  const xRow = card.slice(card.indexOf('<span class="os-sns-name">X</span>'), card.indexOf('<span class="os-sns-name">Instagram</span>'));
  assert.ok(xRow.includes('width:85.97%;background:#4E9C86;'));
  for (const t of ['실측 6,944', '비공개 20', '정지 3', '없음 10', '미확인 1,098', '대상아님 2']) assert.ok(xRow.includes(t), t);
  for (const c of ['background:#f59e0b;', 'background:#ef4444;', 'background:#94a3b8;', 'background:#e2e8f0;', 'background:#a78bfa;']) assert.ok(xRow.includes(c), c);
  // Instagram 단독(실측 + 비공개 1 + 없음 5 + 미확인 5,115)
  const igRow = card.slice(card.indexOf('<span class="os-sns-name">Instagram</span>'), card.indexOf('<span class="os-sns-name">TikTok</span>'));
  assert.ok(igRow.includes('실측 2,956') && igRow.includes('비공개 1') && igRow.includes('없음 5') && igRow.includes('미확인 5,115'));
  // 보유 멤버 팔로워 합계는 카드에 남지 않는다
  for (const v of ['58,559,933', '52,683,862', '60,404,934']) assert.ok(!card.includes(v), v);
  assert.ok(!card.includes('팔로워'));
  assert.ok(!card.includes('<em>'));
  // 미수집은 0으로 세지 않고 안내에 그대로 표시
  assert.ok(card.includes('미수집 멤버(Instagram 3,988명 · TikTok 4,066명)는 0으로 세지 않고 뺐어요'));
  assert.ok(card.includes('실측 완료·비공개·정지·계정 없음·미확인·대상 아님으로 나눈 것이고'));
});
test('멤버 3대 SNS 보유 현황은 미수집 플랫폼을 0으로 만들지 않고, 6칸 스냅샷이 없으면 실측 + 미확인 두 칸으로만 나눈다', () => {
  const noCnt = JSON.parse(JSON.stringify(LIVE));
  delete noCnt.oshiste.sns_status;
  noCnt.oshiste.member_sns.counts.tiktok = null;
  noCnt.oshiste.member_sns.followers.tiktok = null;
  const a = mount(noCnt);
  a.env.renderOshisteTab();
  const card = memberCardOf(a.box.innerHTML);
  assert.match(card, /<span class="os-sns-name">TikTok<\/span>\s*<span class="os-sns-val miss">미수집<\/span>/);
  assert.ok(!card.includes('0명'));
  // fallback: X = 실측 + 미확인 두 칸
  const xRow = card.slice(card.indexOf('<span class="os-sns-name">X</span>'), card.indexOf('<span class="os-sns-name">Instagram</span>'));
  assert.ok(xRow.includes('width:85.97%;background:#4E9C86;'));
  assert.ok(!xRow.includes('>비공개'));   // 0인 칸은 숫자 요약에서 숨김(aria-label 에는 남는다)

  // 총 멤버 수(followers)가 없으면 비율·막대를 비운다 (SNS 집계 멤버 6,944명을 분모로 쓰지 않는다)
  const noDenom = JSON.parse(JSON.stringify(noCnt));
  noDenom.oshiste.followers = { ok: false, members: null, total_members: null, teams: null, checked_at: '', as_of: '' };
  const b = mount(noDenom);
  b.env.renderOshisteTab();
  const card2 = memberCardOf(b.box.innerHTML);
  assert.ok(card2.includes('<span class="os-sns-val">6,944명</span>'));
  assert.ok(!card2.includes('%</span>'));
  assert.ok(!card2.includes(' / '));
  assert.ok(!card2.includes('width:85.97%'));
  assert.ok(card2.includes('총 멤버 수를 확인할 수 없어 막대 비율은 표시하지 않았어요'));
  assert.ok(!card2.includes('58,559,933'));

  // member_sns 원천이 실패하면 카드만 확인 불가로 둔다
  const srcFail = JSON.parse(JSON.stringify(LIVE));
  srcFail.oshiste.member_sns = { ok: false, members: null, counts: { x: null, instagram: null, tiktok: null }, followers: { x: null, instagram: null, tiktok: null }, uncollected: { instagram: null, tiktok: null }, as_of: '' };
  const c = mount(srcFail);
  c.env.renderOshisteTab();
  const card3 = memberCardOf(c.box.innerHTML);
  assert.ok(card3.includes('확인 불가'));
  assert.ok(card3.includes('멤버 SNS 보유 현황을 확인할 수 없어요'));
});
test('지역별 공연 수는 가장 많은 지역 대비 막대와 건수·비율을 그린다', () => {
  const { env, box } = mount(LIVE);
  env.renderOshisteTab();
  assert.ok(box.innerHTML.includes('공연 2,934건 · 01-01 10:55 기준'));
  assert.ok(box.innerHTML.includes('<span class="os-sns-name">도쿄·요코하마</span>'));
  assert.ok(box.innerHTML.includes('2,311건 · 78.8%'));
  const erCard = box.innerHTML.slice(box.innerHTML.indexOf('지역별 공연 수'), box.innerHTML.indexOf('프로필 커버리지 게이지'));
  assert.match(erCard, /width:100%;background:linear-gradient/);
  assert.match(erCard, /width:23%;background:linear-gradient/);
  assert.ok(erCard.includes('지역 미상 0건'));
});

test('지하아이돌 TOP 10 은 지역 칩·순위·출연 횟수·막대를 그리고 osTopList 로 지역을 바꿀 수 있다', () => {
  const { env, box } = mount(LIVE);
  env.renderOshisteTab();
  assert.ok(box.innerHTML.includes('data-tt-region="all"'));
  assert.ok(box.innerHTML.includes('onclick="osTopRgn(\'tokyo\')"'));
  assert.ok(box.innerHTML.includes('id="os-top-list"'));
  assert.ok(box.innerHTML.includes('<span class="os-tt-rank top">1</span>'));
  assert.ok(box.innerHTML.includes('<span class="os-tt-rank">4</span>'));
  assert.ok(box.innerHTML.includes('26회'));
  // 전체 리스트 10행
  const allList = env.osTopList(LIVE.oshiste.top_teams.regions[0]);
  assert.equal((allList.match(/class="os-tt-row"/g) || []).length, 10);
  // 지역 리스트로 교체
  const osaka = env.osTopList(LIVE.oshiste.top_teams.regions[2]);
  assert.ok(osaka.includes('脳内パステル'));
  assert.ok(osaka.includes('17회'));
  assert.ok(!osaka.includes('Claire♡Dolls'));
  assert.ok(env.osTopList({ teams: [] }).includes('없어요'));
});

test('5원칙 카드: 가동 중 3개는 초록 점, 등록 완료 2개는 파란 점으로 정확히 표시한다', () => {
  const { env, box } = mount(LIVE);
  env.renderOshisteTab();
  const start = box.innerHTML.indexOf('📌 2027 5원칙 가동 현황');
  assert.ok(start > 0);
  const card = box.innerHTML.slice(start, box.innerHTML.indexOf('🔗 바로가기'));
  assert.equal((card.match(/class="os-rule"/g) || []).length, 5, '원칙 5개');
  assert.ok(!box.innerHTML.includes('4원칙'), '옛 4원칙 문구가 남으면 안 된다');
  assert.ok(HTML.includes('2027 운영 5원칙'), '히어로 문구도 5원칙');
  assert.ok(!HTML.includes('2027 운영 4원칙'));
  // 항목별 점·문구
  assert.ok(card.includes('<span class="os-rule-n">1</span>') && card.includes('<b>새 공연 갱신</b><p><span class="os-dot os-dot-live"></span>5분 자동 · 가동 중</p>'));
  assert.ok(card.includes('<b>지난 공연 숨김</b><p><span class="os-dot os-dot-live"></span>종료 시각 기준 · 가동 중</p>'));
  assert.ok(card.includes('<b>새 팀·SNS 수집</b><p><span class="os-dot os-dot-live"></span>6시간 파이썬 · 가동 중<span class="os-chip">월·수·금·일 09:00 자동 티켓</span></p>'));
  assert.ok(card.includes('<span class="os-rule-n">4</span>') && card.includes('<b>월간 졸업·해산 정리</b><p><span class="os-dot os-dot-done"></span>매월 1일 11:00 · 등록 완료<span class="os-chip">솔로/2명 미만 이관</span></p>'));
  assert.ok(card.includes('<span class="os-rule-n">5</span>') && card.includes('<b>기존 멤버 신규 SNS 개설 감지</b><p><span class="os-dot os-dot-done"></span>매월 1일 12:00 · 등록 완료<span class="os-chip">미개설 칸만 확인</span></p>'));
  assert.equal((card.match(/os-dot os-dot-live/g) || []).length, 3, '가동 중 점 3개');
  assert.equal((card.match(/os-dot os-dot-done/g) || []).length, 2, '등록 완료 점 2개');
  assert.match(HTML, /\.os-dot \{[^}]*background: #16A34A;/);
  assert.match(HTML, /\.os-dot-done \{[^}]*background: #3D6FB4;/);
  // 데이터 실패 시 1번 점은 회색(확인 불가)이되고, 등록 완료 항목은 그대로 남는다
  const off = mount({});
  off.env.renderOshisteTab();
  assert.ok(off.box.innerHTML.includes('<span class="os-dot os-dot-off"></span>5분 자동 · 확인 불가'));
  assert.ok(off.box.innerHTML.includes('매월 1일 11:00 · 등록 완료'));
  assert.ok(off.box.innerHTML.includes('매월 1일 12:00 · 등록 완료'));
});

test('KPI 3종 갱신 시각이 없으면 시각 미상으로 정직하게 표시한다', () => {
  const live = JSON.parse(JSON.stringify(LIVE));
  live.oshiste.teams.as_of = '';
  live.oshiste.followers.checked_at = '';
  live.oshiste.followers.as_of = '';
  live.oshiste.profile.updated_at = '';
  live.oshiste.sns.as_of = '';
  const { env, box } = mount(live);
  env.renderOshisteTab();
  assert.ok(box.innerHTML.includes('⏱ 팀 시각 미상 · 멤버 시각 미상'));
  assert.ok(box.innerHTML.includes('⏱ 시각 미상 기준'));
  assert.ok(!/⏱ 팀 \d{2}-\d{2}/.test(box.innerHTML));
});

const chipLabels = s => [...s.matchAll(/class="os-rgn-chip[^"]*"[^>]*>([^<]+)</g)].map(m => m[1]);
const teamCardOf = html => html.slice(html.indexOf('📣 4대 SNS 보유 현황'), html.indexOf('👤 멤버 3대 SNS 보유 현황'));
const memberCardOf = html => html.slice(html.indexOf('👤 멤버 3대 SNS 보유 현황'), html.indexOf('📌 2027 5원칙 가동 현황'));

test('지역 칩: 두 카드 모두 전체·오사카·도쿄·나고야·후쿠오카·기타·미분류 순으로 그려지고 실측 없는 지역은 빠진다', () => {
  const { env, box } = mount(LIVE);
  env.renderOshisteTab();
  assert.deepEqual(chipLabels(teamCardOf(box.innerHTML)), ['전체', '오사카', '도쿄', '나고야', '후쿠오카', '기타', '미분류']);
  assert.deepEqual(chipLabels(memberCardOf(box.innerHTML)), ['전체', '오사카', '도쿄', '나고야', '후쿠오카', '기타', '미분류']);
  assert.match(teamCardOf(box.innerHTML), /class="os-rgn-chip active" role="tab" aria-selected="true" data-sns-rgn="all" onclick="osSnsRgn\('all'\)">전체</);
  assert.match(memberCardOf(box.innerHTML), /data-ms-rgn="osaka" onclick="osMsRgn\('osaka'\)">오사카</);
  // 실측이 없는 지역(항목 없음·denom/teams 모두 0)은 칩을 만들지 않는다
  const partial = JSON.parse(JSON.stringify(LIVE));
  delete partial.oshiste.sns.by_region.fukuoka;
  partial.oshiste.sns.by_region.nagoya.denom = 0;
  partial.oshiste.sns.by_region.nagoya.teams = 0;
  const p = mount(partial);
  p.env.renderOshisteTab();
  assert.deepEqual(chipLabels(teamCardOf(p.box.innerHTML)), ['전체', '오사카', '도쿄', '기타', '미분류']);
});

test('지역별 집계가 없는 예전 payload 에서는 칩 없이 전체 숫자만 그린다', () => {
  const old = JSON.parse(JSON.stringify(LIVE));
  delete old.oshiste.sns.by_region;
  delete old.oshiste.member_sns.by_region;
  const { env, box } = mount(old);
  env.renderOshisteTab();
  assert.ok(!box.innerHTML.includes('os-rgn-chip'));
  assert.ok(box.innerHTML.includes('전체 아이돌 3,776팀 기준 · 1,385팀 집계'));
  assert.ok(box.innerHTML.includes('총 멤버 8,077명 기준'));
});

test('팀 카드 오사카 칩: 총 팀 수·실측 수·비율·6칸 막대·안내문이 오사카 값으로 갱신된다', () => {
  const { env, box } = mount(LIVE);
  env.renderOshisteTab();
  env.osSnsRgn('osaka');
  assert.equal(box.dataset.snsRgn, 'osaka');
  let c = teamCardOf(box.innerHTML);
  assert.ok(c.includes('오사카 아이돌 476팀 기준 · 174팀 집계 · 01-01 09:46 기준'));
  assert.match(c, /class="os-rgn-chip active" role="tab" aria-selected="true" data-sns-rgn="osaka"/);
  assert.ok(c.includes('<span class="os-sns-name">X</span>'));
  assert.ok(c.includes('<span class="os-sns-val">174 / 476팀 · 36.6%</span>'));
  assert.ok(c.includes('<span class="os-sns-val">150 / 476팀 · 31.5%</span>'));
  assert.ok(c.includes('<span class="os-sns-val">80 / 476팀 · 16.8%</span>'));
  assert.ok(c.includes('<span class="os-sns-val">70 / 476팀 · 14.7%</span>'));
  assert.ok(c.includes('width:36.55%;background:#4E9C86;'));
  assert.ok(c.includes('width:31.51%;background:#F2789B;'));
  assert.ok(c.includes('width:16.81%;background:#F0A35E;'));
  assert.ok(c.includes('width:14.71%;background:#6C8FD6;'));
  // 오사카 YouTube 는 계정 없음 24팀이 분류돼 있다
  const ytRow = c.slice(c.indexOf('<span class="os-sns-name">YouTube</span>'), c.indexOf('<span class="os-sns-name">Instagram</span>'));
  assert.ok(ytRow.includes('없음 24'));
  assert.ok(ytRow.includes('background:#94a3b8;'));
  // 지역 팔로워 합계·전체 합계는 그리지 않는다
  for (const v of ['7,000,000', '2,000,000', '900,000', '1,500,000']) assert.ok(!c.includes(v), '지역 팔로워 합계: ' + v);
  assert.ok(!c.includes('59,044,144'), '전체 값이 지역 값에 남으면 안 된다');
  assert.ok(c.includes('막대와 오른쪽 숫자는 오사카 아이돌 476팀 중 그 플랫폼을 보유한 팀 수와 비율이에요'));
  assert.ok(c.includes('지역별 프로필 커버리지와 같은 분류예요'));
  assert.ok(!c.includes('전체 아이돌 3,776팀 중 그 플랫폼을 보유한 팀 수 비율'));
  // 멤버 카드는 그대로 전체를 본다
  assert.ok(box.innerHTML.includes('총 멤버 8,077명 기준'));
  // 전체로 돌리면 원래 숫자로 돌아온다
  env.osSnsRgn('all');
  c = teamCardOf(box.innerHTML);
  assert.ok(c.includes('전체 아이돌 3,776팀 기준 · 1,385팀 집계 · 01-01 09:46 기준'));
  assert.ok(c.includes('<span class="os-sns-val">1,385 / 3,776팀 · 36.7%</span>'));
  assert.ok(!c.includes('59,044,144'));
});
test('실측 팀이 없는 지역은 보유 수를 0으로 지어내지 않고 미수집으로 두며 안내한다', () => {
  const live = JSON.parse(JSON.stringify(LIVE));
  delete live.oshiste.sns_status;
  live.oshiste.sns.by_region.other = { key: 'other', label: '기타', denom: 62, teams: 0, team_counts: { x: 0, youtube: 0, instagram: 0, tiktok: 0 }, totals: { x: null, youtube: null, instagram: null, tiktok: null }, total: null };
  const { env, box } = mount(live);
  env.renderOshisteTab();
  env.osSnsRgn('other');
  const c = teamCardOf(box.innerHTML);
  assert.ok(c.includes('기타 아이돌 62팀 기준 · 01-01 09:46 기준'));
  assert.equal((c.match(/<span class="os-sns-val miss">미수집<\/span>/g) || []).length, 4, '0팀을 0으로 그리지 않고 미수집으로 표시');
  assert.ok(!c.includes('0 / 62팀'));
  assert.ok(!c.includes('0.0%'));
  assert.ok(c.includes('이 지역은 아직 SNS 실측이 집계된 팀이 없어요'));
});
test('지역에서 한 플랫폼을 실측한 팀이 0팀이면 0 대신 미수집으로 두고, 6칸 분류가 없으면 실측 + 미확인으로만 나눈다', () => {
  const live = JSON.parse(JSON.stringify(LIVE));
  delete live.oshiste.sns_status;
  live.oshiste.sns.by_region.osaka.team_counts.youtube = 0;
  live.oshiste.sns.by_region.osaka.totals.youtube = null;
  const { env, box } = mount(live);
  env.renderOshisteTab();
  env.osSnsRgn('osaka');
  const c = teamCardOf(box.innerHTML);
  const yt = c.slice(c.indexOf('<span class="os-sns-name">YouTube'));
  assert.match(yt, /^<span class="os-sns-name">YouTube<\/span>\s*<span class="os-sns-val miss">미수집<\/span>/);
  assert.ok(!yt.includes('background:#F2789B;'));
  assert.ok(!c.includes('">0 / 476팀'));
  assert.ok(c.includes('수집하지 않은 플랫폼은 0으로 세지 않고 미수집으로 두었고'));
  // 나머지 플랫폼 숫자는 그대로
  assert.ok(c.includes('<span class="os-sns-val">174 / 476팀 · 36.6%</span>'));
  assert.ok(!c.includes('7,000,000'));
  // 6칸 스냅샷이 있으면 그 지역 YouTube 는 실측 0 + 계정 없음 24 로 그린다
  const withSt = mount(LIVE);
  withSt.env.renderOshisteTab();
  withSt.env.osSnsRgn('osaka');
  const ytRow = teamCardOf(withSt.box.innerHTML).slice(teamCardOf(withSt.box.innerHTML).indexOf('<span class="os-sns-name">YouTube</span>'), teamCardOf(withSt.box.innerHTML).indexOf('<span class="os-sns-name">Instagram</span>'));
  assert.ok(ytRow.includes('없음 24') && ytRow.includes('미확인 302'));
  assert.ok(ytRow.includes('width:5.04%;background:#94a3b8;'));   // 24 / 476
});
test('멤버 카드에서 실측 인원이 0명인 플랫폼은 0명 대신 미수집으로 둔다', () => {
  const live = JSON.parse(JSON.stringify(LIVE));
  live.oshiste.member_sns.by_region.unknown.counts.instagram = 0;
  live.oshiste.member_sns.by_region.unknown.followers.instagram = null;
  live.oshiste.member_sns.by_region.unknown.uncollected.instagram = 103;
  live.oshiste.sns_status.member.unknown.platforms.instagram = { measured: 0, private: 0, suspended: 0, no_account: 0, unchecked: 151, excluded: 0 };
  const { env, box } = mount(live);
  env.renderOshisteTab();
  env.osMsRgn('unknown');
  const c = memberCardOf(box.innerHTML);
  const ig = c.slice(c.indexOf('<span class="os-sns-name">Instagram'));
  assert.match(ig, /^<span class="os-sns-name">Instagram<\/span>\s*<span class="os-sns-val miss">미수집<\/span>/);
  assert.ok(!c.includes('">0 / 151명'));
  assert.ok(ig.includes('미확인 151'));
  assert.ok(!ig.includes('실측 0'));
  assert.ok(c.includes('미수집 멤버(Instagram 103명 · TikTok 3명)'));
});
test('멤버 카드 지역 칩: 총 멤버 분모·실측 멤버 수·비율·6칸 막대·미수집이 지역 값으로 갱신된다', () => {
  const { env, box } = mount(LIVE);
  env.renderOshisteTab();
  env.osMsRgn('osaka');
  assert.equal(box.dataset.msRgn, 'osaka');
  const c = memberCardOf(box.innerHTML);
  assert.ok(c.includes('오사카 멤버 906명 기준 · 01-01 09:44 기준'));
  assert.match(c, /class="os-rgn-chip active" role="tab" aria-selected="true" data-ms-rgn="osaka"/);
  assert.ok(c.includes('<span class="os-sns-name">X</span>'));
  assert.ok(c.includes('<span class="os-sns-val">762 / 906명 · 84.1%</span>'));
  assert.ok(c.includes('<span class="os-sns-val">300 / 906명 · 33.1%</span>'));
  assert.ok(c.includes('<span class="os-sns-val">280 / 906명 · 30.9%</span>'));
  assert.ok(c.includes('width:84.11%;background:#4E9C86;'));
  assert.ok(c.includes('width:33.11%;background:#F0A35E;'));
  assert.ok(c.includes('width:30.91%;background:#6C8FD6;'));
  // 오사카 TikTok 은 계정 없음 12명
  const ttRow = c.slice(c.indexOf('<span class="os-sns-name">TikTok'));
  assert.ok(ttRow.includes('없음 12') && ttRow.includes('background:#94a3b8;'));
  for (const v of ['6,000,000', '5,000,000']) assert.ok(!c.includes(v), '지역 팔로워 합계: ' + v);
  assert.ok(!c.includes('58,559,933'));
  assert.ok(c.includes('미수집 멤버(Instagram 462명 · TikTok 482명)는 0으로 세지 않고 뺐어요.'));
  assert.ok(c.includes('지역별 프로필 커버리지와 같은 분류예요'));
  // 팀 카드는 전체 그대로
  assert.ok(box.innerHTML.includes('전체 아이돌 3,776팀 기준 · 1,385팀 집계'));
});
test('실측 멤버가 없는 지역은 0명으로 만들지 않고 미수집으로 둔다', () => {
  const live = JSON.parse(JSON.stringify(LIVE));
  delete live.oshiste.sns_status;
  live.oshiste.member_sns.by_region.unknown = { key: 'unknown', label: '미분류', total_members: 151, members: 0, counts: { x: null, instagram: null, tiktok: null }, followers: { x: null, instagram: null, tiktok: null }, uncollected: { instagram: null, tiktok: null } };
  const { env, box } = mount(live);
  env.renderOshisteTab();
  env.osMsRgn('unknown');
  const c = memberCardOf(box.innerHTML);
  assert.ok(c.includes('미분류 멤버 151명 기준 · 01-01 09:44 기준'));
  assert.equal((c.match(/<span class="os-sns-val miss">미수집<\/span>/g) || []).length, 3);
  assert.ok(!c.includes('0명'));
  assert.ok(c.includes('수집하지 않은 SNS는 0으로 세지 않고 미수집으로 두었어요'));
});
test('지역 칩 CSS: 칩 줄바꿈은 칩 경계에서만, 칩 안쪽은 nowrap, 안내문은 keep-all', () => {
  assert.match(HTML, /\.os-rgn-chips \{ display: flex; flex-wrap: wrap; gap: 3px;/);
  assert.match(HTML, /\.os-rgn-chip \{[^}]*white-space: nowrap; word-break: keep-all;/);
  assert.match(HTML, /\.os-rgn-chip\.active \{/);
  assert.match(HTML, /\.os-sns-note \{[^}]*word-break: keep-all;/);
});

test('실측 합계의 지역별 by_region 합은 전체 숫자와 정확히 같다 (fixture 정합)', () => {
  const o = LIVE.oshiste, by = o.sns.by_region, mb = o.member_sns.by_region;
  const sum = (obj, f) => Object.values(obj).reduce((a, v) => a + f(v), 0);
  assert.equal(sum(by, v => v.denom), o.profile.total);
  assert.equal(sum(by, v => v.teams), o.sns.teams);
  assert.equal(sum(by, v => v.total), o.sns.total);
  for (const p of ['x', 'youtube', 'instagram', 'tiktok']) {
    assert.equal(sum(by, v => v.team_counts[p]), o.sns.team_counts[p], p);
    assert.equal(sum(by, v => v.totals[p]), o.sns.totals[p], p);
  }
  assert.equal(sum(mb, v => v.total_members), o.followers.total_members);
  assert.equal(sum(mb, v => v.members), o.member_sns.members);
  for (const p of ['x', 'instagram', 'tiktok']) {
    assert.equal(sum(mb, v => v.counts[p]), o.member_sns.counts[p], p);
    assert.equal(sum(mb, v => v.followers[p]), o.member_sns.followers[p], p);
  }
  for (const p of ['instagram', 'tiktok']) assert.equal(sum(mb, v => v.uncollected[p]), o.member_sns.uncollected[p], p);
});

test('🖼️ 이벤트 포스터 수집률 카드: 지원 도메인 기준 전체·오늘·+7일·상태 요약·기준 시각을 실측값 그대로 그린다', () => {
  const { env, box } = mount(LIVE);
  env.renderOshisteTab();
  const html = box.innerHTML;
  assert.ok(html.includes('🖼️ 이벤트 포스터 수집률'));
  assert.ok(html.includes('94.17%'));
  assert.ok(html.includes('1,405 / 1,492 지원 도메인 공연'));
  assert.match(html, /aria-label="이벤트 포스터 수집률 94\.17% · 지원 도메인 공연 1,492건 중 1,405건"/);
  assert.match(html, /os-gauge-fill" style="width:94\.17%;"/);
  assert.ok(html.includes('오늘 (+0일)'));
  assert.ok(html.includes('100.0%'));
  assert.ok(html.includes('5 / 5건'));
  assert.ok(html.includes('오늘~+7일'));
  assert.ok(html.includes('95.1%'));
  assert.ok(html.includes('447 / 470건'));
  for (const text of ['완료 1,405', '포스터 없음 62', '대기 14', '일시 실패 7', '차단 4']) {
    assert.ok(html.includes(text), '누락: ' + text);
  }
  assert.match(html, /aria-label="포스터 상태 완료 1,405 · 포스터 없음 62 · 대기 14 · 일시 실패 7 · 차단 4"/);
  assert.ok(html.includes('기준 01-02 20:52 JST · 지원 도메인 기준'));
  assert.ok(html.includes('티켓 URL 보유 1,535건 중 지원 도메인 1,492건'));
  // 프로필 커버리지 게이지 바로 뒤에 놓인다
  assert.ok(html.indexOf('프로필 커버리지 게이지') < html.indexOf('이벤트 포스터 수집률'));
  assert.ok(html.indexOf('이벤트 포스터 수집률') < html.indexOf('지역별 프로필 커버리지'));
});

test('포스터 수집률 데이터가 없거나 비어 있으면 0%를 지어내지 않고 확인 불가를 보여준다', () => {
  const none = JSON.parse(JSON.stringify(LIVE));
  delete none.oshiste.posters;
  const r1 = mount(none);
  r1.env.renderOshisteTab();
  assert.ok(r1.box.innerHTML.includes('포스터 수집률을 확인할 수 없어요'));
  assert.ok(!r1.box.innerHTML.includes('94.17%'));
  const empty = JSON.parse(JSON.stringify(LIVE));
  empty.oshiste.posters = { ok: false, pct: null, covered: null, total: null, statuses: {}, status_order: [], status_labels: {}, today: { date: '', covered: null, total: null, pct: null }, window: { from: '', to: '', covered: null, total: null, pct: null }, generated_at: '', state_updated_at: '' };
  const r2 = mount(empty);
  r2.env.renderOshisteTab();
  const i = r2.box.innerHTML.indexOf('이벤트 포스터 수집률');
  const j = r2.box.innerHTML.indexOf('<div class="os-card">', i);
  const card = r2.box.innerHTML.slice(i, j);
  assert.ok(card.includes('포스터 수집률을 확인할 수 없어요'));
  assert.ok(!card.includes('0.00%'));
  assert.ok(!card.includes('os-gauge-fill'));
});

test('포스터 수집률 카드 CSS: 두 기간 박스 2열·범례 줄바꿈·오른쪽 라벨 잘림 없음', () => {
  assert.match(HTML, /\.os-poster-periods \{ display: grid; grid-template-columns: repeat\(2, minmax\(0, 1fr\)\);/);
  assert.match(HTML, /\.os-poster-period \{[^}]*min-width: 0;/);
  assert.match(HTML, /\.os-poster-legend \{ display: flex; flex-wrap: wrap;/);
  assert.match(HTML, /\.os-poster-legend \.os-lg \{[^}]*white-space: nowrap; word-break: keep-all;/);
});
