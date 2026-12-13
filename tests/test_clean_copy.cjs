const assert = require('node:assert/strict');
const test = require('node:test');
const { build, formatLine, padRoom, displayWidth } = require('../assets/clean-copy.js');

/* 세나님 정본 양식: 총 방 수 → 빈 줄 → `날짜 + 2칸 + 호실(17칸) + 담당자` */

const DAY = {
  date: '2026-12-13',
  total: 17,
  rooms: [
    { room: '103', name: 'ジェフリー', leader: false },
    { room: '1201(Two room)', name: 'ジャン', leader: true }
  ]
};

test('first line is the room count, then a blank line, then one line per room', () => {
  const out = build(DAY);
  assert.equal(out.count, 2);
  assert.equal(
    out.text,
    '2\n\n2026-12-13  103              ジェフリー\n2026-12-13  1201(Two room)   ジャン (Daily Leader)'
  );
});

test('room column is 17 characters wide with at least three spaces before the name', () => {
  assert.equal(padRoom('103'), '103' + ' '.repeat(14));
  assert.equal(padRoom('1201(Two room)'), '1201(Two room)   ');
  assert.equal(padRoom('12345678901234567'), '12345678901234567   ');
  assert.equal(formatLine('2026-12-13', { room: '103', name: 'ジェフリー' }),
    '2026-12-13  103              ジェフリー');
});

test('wide characters in a room name keep the name column aligned', () => {
  assert.equal(displayWidth('龍ビル6D1'), 9);
  assert.equal(padRoom('龍ビル6D1'), '龍ビル6D1' + ' '.repeat(8));
});

test('unassigned rooms show (미배정) in the name column', () => {
  const out = build({ date: '2026-12-14', rooms: [
    { room: '205', name: '', leader: false },
    { room: '410', name: '미배정', leader: false }
  ] });
  assert.equal(out.count, 2);
  assert.equal(out.text, '2\n\n2026-12-14  205              (미배정)\n2026-12-14  410              (미배정)');
});

test('a leader without a room keeps a named line but is not counted as a room', () => {
  const out = build({ date: '2026-12-04', rooms: [
    { room: '201', name: 'IZZIE', leader: false },
    { room: '', name: 'mari', leader: true }
  ] });
  assert.equal(out.count, 1);
  assert.equal(out.text, '1\n\n2026-12-04  201              IZZIE\n2026-12-04                   mari (Daily Leader)');
});

test('a day with no rooms produces no text so the button can say there is nothing', () => {
  assert.deepEqual(build({ date: '2026-12-20', rooms: [] }), { count: 0, text: '' });
  assert.deepEqual(build({ date: '2026-12-20', rooms: [{ room: '', name: 'mari', leader: true }] }),
    { count: 0, text: '' });
});

test('older cached payloads without rooms fall back to each staff room list', () => {
  const out = build({
    date: '2026-12-14',
    staff: [
      { name: 'EVELYN', rooms: ['103', '201'] },
      { name: 'mari', rooms: ['龍ビル6D1'] },
      { name: '미배정', rooms: ['205'] }
    ]
  }, ['mari']);
  assert.equal(out.count, 4);
  assert.equal(out.text, [
    '4', '',
    '2026-12-14  103              EVELYN',
    '2026-12-14  201              EVELYN',
    '2026-12-14  龍ビル6D1        mari (Daily Leader)',
    '2026-12-14  205              (미배정)'
  ].join('\n'));
});
