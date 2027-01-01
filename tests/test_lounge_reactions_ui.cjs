/* 라운지 리액션 뱃지(시트 E열) · 스레드 답글(F열) UI 단위 테스트.
   index.html 안의 실제 함수 본문을 그대로 떼어내 실행한다. */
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

function loadEnv() {
  const consts = HTML.match(/const LOUNGE_RX_EMOJI = [^\n]+/)[0] + '\n'
    + HTML.match(/const LOUNGE_RX_LABEL = [^\n]+/)[0] + '\n';
  const names = ['loungeParseTs', 'loungeRxNorm', 'loungeRxCanon', 'loungeRxParse',
    'loungeRxText', 'loungeRxKey', 'loungeRxEffective', 'loungeThreads'];
  const body = names.map(grab).join('\n') + '\n'
    + 'return { LOUNGE_RX_EMOJI, LOUNGE_RX_LABEL, loungeParseTs, loungeRxNorm, loungeRxCanon,'
    + ' loungeRxParse, loungeRxText, loungeRxKey, loungeRxEffective, loungeThreads };';
  return new Function(consts + '\n' + body)();
}

const L = loadEnv();

test('E열 리액션 문자열을 이모지별 이름/익명 수로 읽는다', () => {
  const g = L.loungeRxParse('👀미유,아카네 ✅세나 👍2');
  assert.deepEqual(g, [
    { emoji: '👀', names: ['미유', '아카네'], anon: 0 },
    { emoji: '✅', names: ['세나'], anon: 0 },
    { emoji: '👍', names: [], anon: 2 },
  ]);
  const n = L.loungeRxParse('👍1 👀2 ✅1');
  assert.deepEqual(n.map(x => [x.emoji, x.names.length + x.anon]), [['👍', 1], ['👀', 2], ['✅', 1]]);
  // ❤️(변형 선택자)와 ❤ 는 같은 이모지로 본다
  assert.equal(L.loungeRxParse('❤세나')[0].emoji, '❤️');
  assert.equal(L.loungeRxParse('❤️세나')[0].emoji, '❤️');
  // 이모지 뒤에 띄어 쓴 이름·숫자도 앞 이모지에 붙인다 ('👀 미유 ✅ 세나')
  assert.deepEqual(L.loungeRxParse('👀 미유,아카네 ✅ 세나 👍 2'), [
    { emoji: '👀', names: ['미유', '아카네'], anon: 0 },
    { emoji: '✅', names: ['세나'], anon: 0 },
    { emoji: '👍', names: [], anon: 2 },
  ]);
  // 글자가 먼저 오는 첫 토큰·빈 값은 무시
  assert.deepEqual(L.loungeRxParse('  '), []);
  assert.deepEqual(L.loungeRxParse('미유'), []);
  assert.deepEqual(L.loungeRxParse(null), []);
});

test('리액션을 다시 시트에 쓸 문자열로 직렬화한다', () => {
  assert.equal(L.loungeRxText(L.loungeRxParse('👀미유,아카네 ✅세나')), '👀미유,아카네 ✅세나');
  assert.equal(L.loungeRxText(L.loungeRxParse('👍1 👀2 ✅1')), '👍1 👀2 ✅1');
  assert.equal(L.loungeRxText(L.loungeRxParse('🔥세나,미유')), '🔥세나,미유');
  // 띄어 쓴 시트 표기도 표준형으로 정리
  assert.equal(L.loungeRxText(L.loungeRxParse('👀 미유 , 아카네 ✅ 세나')), '👀미유,아카네 ✅세나');
});

test('내(세나) 토글이 시트 값과 합쳐진다', () => {
  const msg = { row: 381, reaction: '👀미유' };
  const on = L.loungeRxEffective(msg, { R381: { '👀': true, '🔥': true } });
  assert.deepEqual(on.find(x => x.emoji === '👀').names, ['미유', '세나']);
  assert.deepEqual(on.find(x => x.emoji === '🔥').names, ['세나']);
  const off = L.loungeRxEffective({ row: 382, reaction: '👀미유,세나 ✅아카네' }, { R382: { '👀': false } });
  assert.deepEqual(off.find(x => x.emoji === '👀').names, ['미유']);
  assert.deepEqual(off.find(x => x.emoji === '✅').names, ['아카네']);
  // 화면에 없던 로컬 글도 같은 규칙으로 합쳐진다
  const local = L.loungeRxEffective({ name: '미카', time: '2027-01-01 10:00', text: '글', reaction: '' }, {
    [L.loungeRxKey({ name: '미카', time: '2027-01-01 10:00', text: '글' })]: { '👍': true },
  });
  assert.deepEqual(local.map(x => [x.emoji, x.names]), [['👍', ['세나']]]);
});

test('F열 답글대상이 부모를 가리키면 스레드로 묶고 없으면 일반 글로 둔다', () => {
  const msgs = [
    { row: 381, time: '2027-01-01 10:00', name: '미카', text: '루트' },
    { row: 382, time: '2027-01-01 10:01', name: '유키', text: '답글1', replyTo: 'R381' },
    { row: 383, time: '2027-01-01 10:02', name: '미유', text: '딴 글' },
    { row: 384, time: '2027-01-01 10:03', name: '아카네', text: '답글2', replyTo: 'R383' },
    { row: 385, time: '2027-01-01 10:04', name: '아이미', text: '외톨이', replyTo: 'R999' },
    { time: '2027-01-01 10:05', name: '세나', text: '로컬 답글', replyTo: 'R381' },
    { row: 386, time: '2027-01-01 10:06', name: '미카', text: '답글의 답글', replyTo: 'R382' },
  ];
  // 최신순으로 들어온 목록을 그대로 받는다
  const ordered = [msgs[6], msgs[5], msgs[4], msgs[3], msgs[2], msgs[1], msgs[0]];
  const threads = L.loungeThreads(ordered);
  assert.deepEqual(threads.map(t => t.root.row), [385, 383, 381]);
  const root381 = threads.find(t => t.root.row === 381);
  // R382의 답글(386)과 로컬 답글도 루트 381 아래로 모이고, 시간순으로 정렬된다
  assert.deepEqual(root381.replies.map(r => r.text), ['답글1', '로컬 답글', '답글의 답글']);
  assert.deepEqual(threads.find(t => t.root.row === 383).replies.map(r => r.text), ['답글2']);
  assert.equal(threads.find(t => t.root.row === 385).replies.length, 0);
});

test('렌더러는 뱃지·답글 버튼·접힘/펼침·답글 입력을 그린다', () => {
  const fn = grab('renderLounge');
  assert.match(fn, /rx-badge/);
  assert.match(fn, /loungeClickRx/);
  assert.match(fn, /loungeToggleThread/);
  assert.match(fn, /loungeOpenReply/);
  assert.match(fn, /loungeSendReply/);
  assert.match(fn, /lng-replies/);
  assert.match(fn, /lng-reply-input/);
  assert.match(fn, /loungeThreads\(msgs\)/);
  assert.match(fn, /LOUNGE_SAVE_V2/);
  // CSS · 안내 문구
  assert.match(HTML, /\.rx-badge\s*\{/);
  assert.match(HTML, /\.lng-replies\s*\{/);
  assert.match(HTML, /id="lounge-v2-note"/);
  assert.match(HTML, /👀 읽음 · ✅ 확인\/완료 · 👍 좋아요 · 🔥 응원 · ❤️ 감사/);
});

test('저장 분기가 켜져 있으면(LOUNGE_SAVE_V2=true) 리액션·답글을 시트로 POST한다', () => {
  assert.match(HTML, /const LOUNGE_SAVE_V2 = true;/);
  const send = grab('loungeSendReply');
  assert.match(send, /if \(LOUNGE_SAVE_V2\)/);
  assert.match(send, /postLoungeWebhook\(\{ kind: 'lounge', name: '세나', tag: '답글', text: text, time: time, replyTo: rkey \}\)/);
  const setRx = grab('loungeSetRx');
  assert.match(setRx, /if \(LOUNGE_SAVE_V2 && m\.row\)/);
  assert.match(setRx, /postLoungeWebhook\(\{ kind: 'lounge_reaction', row: m\.row, emoji: emoji, name: '세나', on: next \}\)/);
});
