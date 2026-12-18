'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { evaluateRank } = require('./airbnb_rank.cjs');

// Synthetic IDs differ only in digits lost by conversion to Number.
const id = n => `7000000000000000${100 + n}`;
const targets = ['702', '705', '802', '803', '805', '805(2)']
  .map((room, i) => ({ room, id: id(i) }));
const [a, b, c, d, e, f] = targets.map(t => t.id);
const others = Array.from({ length: 18 }, (_, i) => id(10 + i));
const first17 = others.slice(0, 17);

function search(ids, tick = 0, {
  area = '난바', checkin = '2026-12-20', checkout = '2026-12-21',
} = {}) {
  const at = `2026-12-18 1${tick}:00:00`;
  const searchId = `12345678-1234-4567-89ab-12345678900${tick}`;
  const place = encodeURIComponent(area === '난바' ? '오사카-난바' : area);
  const site = 'https://www.airbnb.co.kr';
  return {
    at, area, checkin, checkout, searchId, adults: 2, loggedOut: true,
    currency: 'KRW', language: 'ko', sort: 'default', filters: [],
    device: 'desktop', verified: true,
    url: `${site}/s/${place}/homes?checkin=${checkin}&checkout=${checkout}&adults=2&currency=KRW`,
    cards: ids.map(roomId => ({
      kind: 'organic',
      href: `${site}/rooms/${roomId}?adults=2&check_in=${checkin}&check_out=${checkout}`
        + `&search_mode=regular_search&federated_search_id=${searchId}`,
    })),
  };
}

const run = (current, previous = null, sent = []) =>
  evaluateRank({ targets, current, previous, sent });
const prior = (ids = others) => run(search(ids)).snapshot;

function expectQuiet(result, status) {
  assert.equal(result.status, status);
  assert.deepEqual(result.events, []);
}

test('the first search preserves all six exact IDs and counts five physical rooms', () => {
  const ids = [a, b, c, d, e, f, ...others.slice(0, 12)];
  const result = run(search(ids));
  expectQuiet(result, 'baseline');
  assert.deepEqual(result.snapshot.ordered, ids);
  assert.deepEqual(result.ranks, { 702: 1, 705: 2, 802: 3, 803: 4, 805: 5, '805(2)': 6 });
  assert.equal(result.physicalCount, 5);
});

test('only unique organic cards for the selected dates consume positions', () => {
  const current = search([a, b, c, d, others[0], ...first17, e]);
  ['ad', 'similar', 'recommendation'].forEach((kind, i) => { current.cards[i].kind = kind; });
  current.cards[3].href = current.cards[3].href.replaceAll('2026-12-2', '2026-12-1');
  const result = run(current);
  expectQuiet(result, 'baseline');
  assert.deepEqual(result.snapshot.ordered, [...first17, e]);
  assert.equal(result.ranks['805'], 18);
});

test('incomplete and mixed-session pages cannot trigger an exit', () => {
  const previous = prior([a, ...first17]);
  const current = search([...first17, others[0], b], 1);
  current.cards.at(-1).kind = 'ad';
  expectQuiet(run(current, previous), 'invalid');
  const mixed = search(others, 1);
  mixed.cards[3] = search(others).cards[3];
  expectQuiet(run(mixed, previous), 'invalid');
});

test('swapping ranks 18 and 19 causes exactly one entry and one exit', () => {
  const previous = prior([...first17, a, b]);
  const result = run(search([...first17, b, a], 1), previous);
  assert.equal(result.status, 'compared');
  assert.equal(result.ranks['702'], null);
  assert.equal(result.ranks['705'], 18);
  assert.deepEqual(result.events.map(({ room, id, change, before, after }) =>
    [room, id, change, before, after]).sort(), [
    ['702', a, '이탈', 18, null],
    ['705', b, '진입', null, 18],
  ]);
});

test('moving from rank 1 to 18 while another target stays outside is quiet', () => {
  const previous = prior([a, ...first17, b]);
  expectQuiet(run(search([...first17, a, b], 1), previous), 'compared');
});

test('swapping 805 listings changes both ranks but keeps one physical room', () => {
  const result = run(search([f, ...first17], 1), prior([e, ...first17]));
  assert.equal(result.physicalCount, 1);
  assert.equal(result.events.length, 2);
  assert.deepEqual(Object.fromEntries(result.events.map(event => [event.room, event.change])),
    { 805: '이탈', '805(2)': '진입' });
});

test('sent keys suppress only the corresponding events on replay', () => {
  const previous = prior();
  const current = search([a, b, ...others], 1);
  const keys = run(current, previous).events.map(event => event.key);
  assert.equal(keys.length, 2);
  assert.ok(keys.every(key => typeof key === 'string' && key.length > 0));
  assert.notEqual(keys[0], keys[1]);
  assert.deepEqual(run(current, previous, [keys[0]]).events.map(event => event.key), [keys[1]]);
  expectQuiet(run(current, previous, keys), 'compared');
});

test('a repeated search ID remains a duplicate even at a later time', () => {
  const current = search([a, ...first17]);
  current.at = '2026-12-18 11:00:00';
  expectQuiet(run(current, prior()), 'duplicate');
});

test('different areas start separate baselines', () => {
  const current = search([a, ...first17], 1, { area: '신사이바시' });
  expectQuiet(run(current, prior()), 'baseline');
});

test('changing the stay dates starts a new baseline across a month boundary', () => {
  const current = search([a, ...first17], 1, { checkin: '2026-12-31', checkout: '2027-01-01' });
  expectQuiet(run(current, prior()), 'baseline');
});

test('a previous snapshot must be verified, complete and track the same targets', () => {
  const current = search([a, ...first17], 1);
  for (const change of [{ verified: false }, { ordered: first17 }, { targetIds: [b, a, c, d, e, f] }]) {
    expectQuiet(run(current, { ...prior(), ...change }), 'baseline');
  }
});

test('nonstandard search conditions invalidate the observation', () => {
  for (const change of [
    { loggedOut: false }, { verified: false }, { adults: 3 }, { language: 'en' },
    { currency: 'JPY' }, { sort: 'price' }, { filters: ['wifi'] }, { device: 'mobile' },
  ]) {
    expectQuiet(run({ ...search(others), ...change }), 'invalid');
  }
});

test('the search URL must agree with the observation', () => {
  const current = search(others);
  current.url = current.url.replace('adults=2', 'adults=3');
  expectQuiet(run(current), 'invalid');
});

test('zero-night and multi-night stays are rejected', () => {
  for (const checkout of ['2026-12-20', '2026-12-22']) {
    expectQuiet(run(search(others, 0, { checkout })), 'invalid');
  }
});

test('timestamps must be strictly formatted and represent a real time', () => {
  for (const at of ['2026-12-18T10:00:00', '2026-12-18 9:00:00', '2026-12-18 25:00:00']) {
    expectQuiet(run({ ...search(others), at }), 'invalid');
  }
});

test('equal or earlier observations cannot trigger an alert even with a fresh ID', () => {
  const previous = prior();
  for (const at of [previous.at, '2026-12-18 09:59:59']) {
    expectQuiet(run({ ...search([a, ...first17], 1), at }, previous), 'invalid');
  }
});

const {fromSheet, planRow, RULE} = require('./airbnb_rank.cjs');
function sheetRow() {
  const {at, area, checkin, checkout, url, searchId} = search(others);
  const row = [at, area, checkin, checkout, '기준선', ...Array(6).fill(''),
    url, searchId, '', ...others, RULE, '', area, ...Array(6).fill(''), targets.map(t=>t.id).join('|')];
  return row;
}

test('raw order and mapping in the sheet, not stale display cells, determine rank', () => {
  const row = sheetRow();
  row[5] = 1;
  const current = search([a, ...first17], 1);
  assert.equal(run(current, fromSheet(row, targets)).events[0].change, '진입');
  for (const i of [11, 12, 14, 32, 34, 41]) {
    const bad = row.slice();
    bad[i] = '';
    assert.equal(fromSheet(bad, targets), null);
  }
  assert.equal(fromSheet(row, [...targets].reverse()), null);
});

test('write plan uses text for IDs, reserves formulas, and never writes a failed read', () => {
  assert.deepEqual(planRow(run(search(first17)), 7, 10), []);
  assert.deepEqual(planRow(run(search(others)), 7, 5), []);
  const plan = planRow(run(search([a, ...others],1), fromSheet(sheetRow(),targets)), 7, 9);
  const writes = plan.filter(x => x.updateCells).map(x => x.updateCells);
  assert.deepEqual(writes.map(w => [w.range.startColumnIndex, w.range.endColumnIndex]), [[0,5],[11,33],[41,42]]);
  assert.equal(writes[1].rows[0].values[3].userEnteredValue.stringValue, a);
  assert.equal(writes[0].rows[0].values[4].userEnteredValue.stringValue, '비교');
  assert.ok(writes.every(w=>w.range.startRowIndex===8 && w.range.endRowIndex===9));
  const formulas = plan.filter(p=>p.copyPaste?.pasteType==='PASTE_FORMULA');
  assert.deepEqual(formulas.map(p=>[p.copyPaste.destination.startColumnIndex,p.copyPaste.destination.endColumnIndex]),
    [[5,11],[33,41]]);
});
