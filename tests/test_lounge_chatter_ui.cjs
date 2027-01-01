/* ☕ 라운지 톡 자동 잡담 분리 + 범례 줄바꿈 + 입력창 여백 회귀 테스트. */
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

test('기본 피드는 시트 글·답글만 쓰고 자동 잡담(live)은 따로 뺀다', () => {
  const fn = grab('renderLounge');
  assert.match(fn, /liveAll\.filter\(m => m && !m\.live\)/);
  assert.match(fn, /liveAll\.filter\(m => m && m\.live\)/);
  assert.match(fn, /renderLoungeChatter\(chatter, bubbleHtml\)/);
  assert.match(fn, /opt\.chatter \? ''/);
  const ch = grab('renderLoungeChatter');
  assert.match(ch, /lounge-chatter-wrap/);
  assert.match(ch, /id="lounge-chatter"/);
  assert.match(ch, /id="lounge-chatter-list"/);
  assert.match(ch, /자동 잡담 \$\{chatter\.length\}건 보기/);
  assert.match(ch, /\{ chatter: true \}/);
  // 기본 피드 컨테이너와 자동 잡담 컨테이너는 분리돼 있다
  const listIdx = HTML.indexOf('<div id="lounge-list"');
  const wrapIdx = HTML.indexOf('<div id="lounge-chatter-wrap"></div>');
  assert.ok(listIdx > 0 && wrapIdx > listIdx, '자동 잡담 영역은 기본 피드 밖(아래)에 있어야 한다');
  assert.match(HTML, /\.lounge-chatter \{[^}]*border: 1px dashed/);
});

test('범례는 항목 단위 줄바꿈으로 정리해 "돼" 외톨이를 없앤다', () => {
  assert.match(HTML, /\.lounge-legend \{[^}]*display: flex; flex-wrap: wrap;/);
  assert.match(HTML, /\.lounge-legend > span \{ display: inline-block; white-space: nowrap; \}/);
  assert.match(HTML, /<div class="lounge-legend"><span>👀 읽음 · ✅ 확인\/완료 · 👍 좋아요 · 🔥 응원 · ❤️ 감사<\/span><span id="lounge-v2-note">리액션·답글은 지금 이 화면에만 임시 저장돼<\/span><\/div>/);
});

test('긴 URL도 390px에서 줄바꿈돼 가로 넘침을 만들지 않는다', () => {
  assert.match(HTML, /\.lng-text \{[^}]*overflow-wrap: anywhere;/);
});

test('상단 탭 바 바로 아래 라운지 입력창에 위 여백을 둔다', () => {
  // 여백 붕괴(margin collapse)를 피해 섹션 padding-top 으로 탭 바 아래 숨통을 틔운다
  assert.match(HTML, /#tab-meeting\.section \{ padding-top: 8px; \}/);
  assert.match(HTML, /\.lounge-write \{[^}]*margin: 0 0 14px;/);
});
