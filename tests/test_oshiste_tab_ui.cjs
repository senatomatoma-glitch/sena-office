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
    ['osNum', 'osShort', 'osDateShort', 'osWhen', 'osTicketRank', 'osTickets', 'osSegs', 'osCovRow', 'osTopList', 'osTopRgn', 'renderOshisteTab'].map(grab).join('\n')
    + '\nreturn { osNum, osShort, osDateShort, osWhen, osTicketRank, osTickets, osSegs, osCovRow, osTopList, osTopRgn, renderOshisteTab };');
  const env = factory(document, { tickets: [], ...data }, esc, esc);
  return { env, box, asof };
}

const LIVE = {
  oshiste: {
    ok: true,
    events: { ok: true, total: 2934, open: 441, full: 84, na: 2409, window_from: '2026-12-31', window_to: '2027-07-25', as_of: '2027-01-01T10:55:07+09:00' },
    profile: { ok: true, pct: 91.37, covered: 3450, total: 3776, empty: 326, actionable: 324, hold_kids: 2, updated_at: '2027-01-01' },
    sns: { ok: true, total: 104861296, totals: { x: 59044144, youtube: 20027757, instagram: 9001614, tiktok: 16787781 }, teams: 1385, team_counts: { x: 1385, youtube: 1031, instagram: 648, tiktok: 634 }, as_of: '2027-01-01T09:46:15+09:00' },
    member_sns: { ok: true, members: 6944, counts: { x: 6944, instagram: 2956, tiktok: 2878 }, followers: { x: 58559933, instagram: 52683862, tiktok: 60404934 }, uncollected: { instagram: 3988, tiktok: 4066 }, as_of: '2027-01-01T09:44:48+09:00' },
    followers: { ok: true, members: 6944, total_members: 8077, teams: 1385, checked_at: '2026-12-31 23:55 JST', as_of: '2027-01-01T09:44:48+09:00' },
    teams: { ok: true, registered: 5325, idol: 3776, as_of: '2027-01-01T11:52:02+09:00' },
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

test('4대 SNS 막대는 전체 아이돌팀(pf.total) 기준 보유 팀 수 비율, 오른쪽은 팔로워·구독자 실측 합계다', () => {
  const { env, box } = mount(LIVE);
  env.renderOshisteTab();
  const start = box.innerHTML.indexOf('📣 4대 SNS 실측 합계');
  assert.ok(start > 0);
  const card = box.innerHTML.slice(start, box.innerHTML.indexOf('👤 멤버 3대 SNS 보유 현황'));
  // 분모 = 프로필 커버리지의 전체 아이돌팀 3,776팀 (sns.teams 1,385팀이 분모가 아니다)
  assert.ok(card.includes('전체 아이돌 3,776팀 기준'));
  assert.ok(card.includes('1,385팀 집계'));
  // 보유 팀 수 · 비율
  assert.ok(card.includes('<span class="os-sns-name">X<em>1,385팀 · 36.7%</em></span>'));
  assert.ok(card.includes('<span class="os-sns-name">YouTube<em>1,031팀 · 27.3%</em></span>'));
  assert.ok(card.includes('<span class="os-sns-name">Instagram<em>648팀 · 17.2%</em></span>'));
  assert.ok(card.includes('<span class="os-sns-name">TikTok<em>634팀 · 16.8%</em></span>'));
  // 막대 길이 = 보유 팀 수 / 전체 아이돌팀 — X 가 100%로 꽉 차지 않는다
  assert.ok(card.includes('width:36.7%;background:#4E9C86;'));
  assert.ok(card.includes('width:27.3%;background:#F2789B;'));
  assert.ok(card.includes('width:17.2%;background:#F0A35E;'));
  assert.ok(card.includes('width:16.8%;background:#6C8FD6;'));
  assert.ok(!card.includes('width:100%;background:#4E9C86;'));
  // 오른쪽 숫자는 기존대로 팔로워·구독자 실측 합계
  assert.ok(card.includes('<span class="os-sns-val">59,044,144</span>'));
  assert.ok(card.includes('<span class="os-sns-val">20,027,757</span>'));
  assert.ok(card.includes('<span class="os-sns-val">9,001,614</span>'));
  assert.ok(card.includes('<span class="os-sns-val">16,787,781</span>'));
  // 하단 안내: 분모·비율/합계 구분 + 단어 중간 줄바꿈 방지(keep-all)
  assert.ok(card.includes('전체 아이돌 3,776팀 중 그 플랫폼을 보유한 팀 수 비율'));
  assert.ok(card.includes('실측 합계예요'));
  assert.match(HTML, /\.os-sns-note \{[^}]*word-break: keep-all;/);
});

test('4대 SNS 막대는 팀 수가 없으면 0으로 그리지 않고, 전체 아이돌팀 수가 없으면 비율을 표시하지 않는다', () => {
  const noCnt = JSON.parse(JSON.stringify(LIVE));
  noCnt.oshiste.sns.team_counts.tiktok = null;
  const a = mount(noCnt);
  a.env.renderOshisteTab();
  const tiktokRow = a.box.innerHTML.slice(a.box.innerHTML.indexOf('<span class="os-sns-name">TikTok'));
  assert.match(tiktokRow, /^<span class="os-sns-name">TikTok<\/span>/);
  assert.doesNotMatch(tiktokRow.slice(0, 300), /0팀 · 0\.0%/);
  assert.match(tiktokRow, /<div class="os-sns-bar"><i style="width:0%;background:#6C8FD6;"><\/i><\/div>/);

  // 프로필 커버리지가 실패하면 같은 전체 아이돌팀 숫자(등록 팀의 idol 수)로 분모를 잇는다
  const onlyTm = JSON.parse(JSON.stringify(LIVE));
  onlyTm.oshiste.profile = { ok: false, pct: null, covered: null, total: null, empty: null, actionable: null, hold_kids: null, updated_at: '' };
  const t = mount(onlyTm);
  t.env.renderOshisteTab();
  assert.ok(t.box.innerHTML.includes('전체 아이돌 3,776팀 기준'));
  assert.ok(t.box.innerHTML.includes('<span class="os-sns-name">X<em>1,385팀 · 36.7%</em></span>'));

  // 전체 아이돌팀 수(pf.total·tm.idol)가 없으면 sns.teams(1,385)를 분모로 쓰지 않고 비율·막대를 비운다
  const noDenom = JSON.parse(JSON.stringify(LIVE));
  noDenom.oshiste.profile = { ok: false, pct: null, covered: null, total: null, empty: null, actionable: null, hold_kids: null, updated_at: '' };
  noDenom.oshiste.teams.idol = null;
  const b = mount(noDenom);
  b.env.renderOshisteTab();
  const card = b.box.innerHTML.slice(b.box.innerHTML.indexOf('📣 4대 SNS 실측 합계'), b.box.innerHTML.indexOf('👤 멤버 3대 SNS 보유 현황'));
  assert.ok(card.includes('<em>1,385팀</em>'));
  assert.ok(!card.includes('%</em>'));
  assert.ok(!card.includes('width:100%;background:#4E9C86;'));
  assert.ok(card.includes('width:0%;background:#4E9C86;'));
  assert.ok(card.includes('전체 아이돌팀 수를 확인할 수 없어 막대 비율은 표시하지 않았어요'));
  assert.ok(card.includes('<span class="os-sns-val">59,044,144</span>'));
});

test('멤버 3대 SNS 보유 현황은 총 멤버(pf 없이 fl.total_members) 기준 3개 플랫폼 막대와 보유 인원·비율·팔로워 합계를 그린다', () => {
  const { env, box } = mount(LIVE);
  env.renderOshisteTab();
  const start = box.innerHTML.indexOf('👤 멤버 3대 SNS 보유 현황');
  assert.ok(start > 0);
  const card = box.innerHTML.slice(start, box.innerHTML.indexOf('📌 2027 5원칙 가동 현황'));
  // 분모 = 총 멤버 8,077명 (SNS 집계 멤버 6,944명이 아니다)
  assert.ok(card.includes('총 멤버 8,077명 기준'));
  assert.ok(card.includes('01-01 09:44 기준'));
  // 플랫폼은 X·Instagram·TikTok 3개만 (개인 YouTube 없음)
  assert.equal((card.match(/class="os-sns-row"/g) || []).length, 3);
  assert.ok(card.includes('<span class="os-sns-name">X<em>6,944명 · 86.0%</em></span>'));
  assert.ok(card.includes('<span class="os-sns-name">Instagram<em>2,956명 · 36.6%</em></span>'));
  assert.ok(card.includes('<span class="os-sns-name">TikTok<em>2,878명 · 35.6%</em></span>'));
  assert.ok(!card.includes('YouTube'));
  // 막대 길이 = 보유 멤버 수 / 총 멤버
  assert.ok(card.includes('width:86%;background:#4E9C86;'));
  assert.ok(card.includes('width:36.6%;background:#F0A35E;'));
  assert.ok(card.includes('width:35.6%;background:#6C8FD6;'));
  // 오른쪽 숫자 = 보유 멤버 팔로워 합계
  assert.ok(card.includes('<span class="os-sns-val">58,559,933</span>'));
  assert.ok(card.includes('<span class="os-sns-val">52,683,862</span>'));
  assert.ok(card.includes('<span class="os-sns-val">60,404,934</span>'));
  // 미수집은 0으로 세지 않고 안내에 그대로 표시
  assert.ok(card.includes('미수집 멤버(Instagram 3,988명 · TikTok 4,066명)는 0으로 세지 않고 뺐어요'));
});

test('멤버 3대 SNS 보유 현황은 미수집 플랫폼을 0으로 만들지 않고, 총 멤버 수가 없으면 비율을 표시하지 않는다', () => {
  const noCnt = JSON.parse(JSON.stringify(LIVE));
  noCnt.oshiste.member_sns.counts.tiktok = null;
  noCnt.oshiste.member_sns.followers.tiktok = null;
  const a = mount(noCnt);
  a.env.renderOshisteTab();
  const card = a.box.innerHTML.slice(a.box.innerHTML.indexOf('👤 멤버 3대 SNS 보유 현황'), a.box.innerHTML.indexOf('📌 2027 5원칙 가동 현황'));
  assert.ok(card.includes('<span class="os-sns-name">TikTok<em>미수집</em></span>'));
  assert.ok(!card.includes('0명'));
  assert.ok(card.includes('<span class="os-sns-val">—</span>'));
  assert.ok(card.includes('width:0%;background:#6C8FD6;'));

  // 총 멤버 수(followers)가 없으면 비율·막대를 비운다 (SNS 집계 멤버 6,944명을 분모로 쓰지 않는다)
  const noDenom = JSON.parse(JSON.stringify(LIVE));
  noDenom.oshiste.followers = { ok: false, members: null, total_members: null, teams: null, checked_at: '', as_of: '' };
  const b = mount(noDenom);
  b.env.renderOshisteTab();
  const card2 = b.box.innerHTML.slice(b.box.innerHTML.indexOf('👤 멤버 3대 SNS 보유 현황'), b.box.innerHTML.indexOf('📌 2027 5원칙 가동 현황'));
  assert.ok(card2.includes('<em>6,944명</em>'));
  assert.ok(!card2.includes('%</em>'));
  assert.ok(!card2.includes('width:86%;background:#4E9C86;'));
  assert.ok(card2.includes('width:0%;background:#4E9C86;'));
  assert.ok(card2.includes('총 멤버 수를 확인할 수 없어 막대 비율은 표시하지 않았어요'));
  assert.ok(card2.includes('<span class="os-sns-val">58,559,933</span>'));

  // member_sns 원천이 실패하면 카드만 확인 불가로 둔다
  const srcFail = JSON.parse(JSON.stringify(LIVE));
  srcFail.oshiste.member_sns = { ok: false, members: null, counts: { x: null, instagram: null, tiktok: null }, followers: { x: null, instagram: null, tiktok: null }, uncollected: { instagram: null, tiktok: null }, as_of: '' };
  const c = mount(srcFail);
  c.env.renderOshisteTab();
  const card3 = c.box.innerHTML.slice(c.box.innerHTML.indexOf('👤 멤버 3대 SNS 보유 현황'), c.box.innerHTML.indexOf('📌 2027 5원칙 가동 현황'));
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
