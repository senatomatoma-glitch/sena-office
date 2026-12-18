'use strict';
// Read-only evaluator for reviewed search cards. No browser, account or network access.
// Keep all IDs as text. A page miss never implies an exact position of 19.
const ROOMS = ['702', '705', '802', '803', '805', '805(2)'];
const PATHS = new Map([['난바', '오사카-난바'], ['신사이바시', '신사이바시']]);
const SITE = 'https://www.airbnb.co.kr';
const RULE = '성인 2명 | 로그아웃 | 한국어·KRW | 필터 없음 | 기본 정렬 | PC 웹';
const idOK = id => typeof id === 'string' && /^[1-9]\d{0,19}$/.test(id);
const validDate = s => typeof s === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(s)
  && Number.isFinite(Date.parse(s)) && new Date(s).toISOString().slice(0, 10) === s;
const unique18 = xs => Array.isArray(xs) && xs.length === 18 &&
  xs.every(idOK) && new Set(xs).size === 18;

function requestOK(x) {
  if (!x || !PATHS.has(x.area) || !validDate(x.checkin) || !validDate(x.checkout)
    || Date.parse(x.checkout) - Date.parse(x.checkin) !== 86400000
    || typeof x.at !== 'string' || !/^\d{4}-\d\d-\d\d ([01]\d|2[0-3]):[0-5]\d:[0-5]\d$/.test(x.at)
    || !validDate(x.at.slice(0, 10)) || x.at.slice(0, 10) >= x.checkin
    || x.verified !== true || x.adults !== 2 || x.loggedOut !== true || x.currency !== 'KRW'
    || x.language !== 'ko' || x.sort !== 'default' || x.device !== 'desktop'
    || !Array.isArray(x.filters) || x.filters.length || typeof x.searchId !== 'string'
    || !/^[a-zA-Z0-9_-]{8,100}$/.test(x.searchId) || typeof x.url !== 'string') return false;
  try {
    const u = new URL(x.url), p = u.searchParams;
    return u.origin === SITE && !u.username && !u.password && !u.hash
      && decodeURIComponent(u.pathname) === '/s/' + PATHS.get(x.area) + '/homes'
      && p.size === 4 && p.get('checkin') === x.checkin && p.get('checkout') === x.checkout
      && p.get('adults') === '2' && p.get('currency') === 'KRW';
  } catch { return false; }
}

// Supply only visible list cards in visual order, one entry per card. An
// unclassified card, missing link or mixed search session invalidates the read.
function firstPage(current) {
  if (!Array.isArray(current.cards)) return null;
  const ids = new Set();
  for (const card of current.cards) {
    if (!card) return null;
    if (['ad', 'recommendation', 'similar', 'map', 'alternate'].includes(card.kind)) continue;
    if (card.kind !== 'organic' || typeof card.href !== 'string') return null;
    const u = new URL(card.href, SITE);
    const id = /^\/rooms\/(\d+)\/?$/.exec(u.pathname)?.[1];
    if (u.origin !== SITE || u.username || u.password || !idOK(id)) return null;
    const p = u.searchParams;
    if (['check_in', 'check_out', 'adults', 'search_mode'].some(k => p.getAll(k).length !== 1)) return null;
    if (p.get('check_in') !== current.checkin || p.get('check_out') !== current.checkout
      || p.get('adults') !== '2' || p.get('search_mode') !== 'regular_search'
      || ['children','infants','pets'].some(k => p.getAll(k).some(v => v !== '0'))) continue;
    if (p.getAll('federated_search_id').length !== 1 || p.get('federated_search_id') !== current.searchId) return null;
    ids.add(id);
    if (ids.size === 18) break;
  }
  return ids.size === 18 ? [...ids] : null;
}

function positions(targets, ordered) {
  return Object.fromEntries(targets.map(({room, id}) => [room, ordered.indexOf(id) + 1 || null]));
}

function evaluateRank({targets, current, previous, sent = []} = {}) {
  const stop = reason => ({status: 'invalid', reason, events: []});
  if (!Array.isArray(targets) || targets.length !== ROOMS.length
      || targets.some((t, i) => !t || t.room !== ROOMS[i] || !idOK(t.id))
      || new Set(targets.map(t => t.id)).size !== ROOMS.length) return stop('targets');
  if (!requestOK(current)) return stop('conditions');
  if (!Array.isArray(sent) || !sent.every(s => typeof s === 'string')) return stop('ledger');
  let ordered;
  try { ordered = firstPage(current); } catch { return stop('link'); }
  if (!unique18(ordered)) return stop('incomplete');
  const {at, area, checkin, checkout, url, searchId} = current;
  const targetIds = targets.map(t => t.id);
  const snapshot = {at, area, checkin, checkout, url, searchId, verified: true, adults: 2,
    currency:'KRW', language:'ko', sort:'default', loggedOut:true, filters:[], device:'desktop',
    ordered, targetIds};
  const ranks = positions(targets, ordered);
  const physicalCount = new Set(ROOMS.filter(r => ranks[r]).map(r => r === '805(2)' ? '805' : r)).size;
  const out = {status: 'baseline', events: [], snapshot, ranks, physicalCount};
  if (!requestOK(previous) || !unique18(previous.ordered) || previous.area !== area
      || previous.checkin !== checkin || previous.checkout !== checkout
      || !Array.isArray(previous.targetIds) || previous.targetIds.length !== targetIds.length
      || targetIds.some((id,i) => previous.targetIds[i] !== id)) return out;
  if (previous.searchId === searchId) return {status:'duplicate',events:[]};
  if (previous.at >= at) return stop('time');
  const old = positions(targets, previous.ordered);
  out.status = 'compared';
  for (const {room,id} of targets) {
    const before = old[room], after = ranks[room];
    if ((before === null) === (after === null)) continue;
    const change = before === null ? '진입' : '이탈';
    const key = [area, checkin, checkout, id, previous.searchId, searchId, change].join('|');
    if (!sent.includes(key)) out.events.push({key,room,id,change,before,after});
  }
  return out;
}

// Decode a verified A:AP row from the dedicated spreadsheet. Column AH is the
// previous comparable row pointer. Display cells F:K are never used as evidence.
function fromSheet(row, targets) {
  if (!Array.isArray(row) || row[32] !== RULE || row[34] !== row[1]
      || !['기준선','비교'].includes(row[4]) || !Array.isArray(targets)
      || row[41] !== targets.map(t => t?.id).join('|')) return null;
  const [at, area, checkin, checkout] = row;
  const result = {at,area,checkin,checkout,verified:true,adults:2,loggedOut:true,
    currency:'KRW',language:'ko',sort:'default',filters:[],device:'desktop',
    url:row[11],searchId:row[12],ordered:row.slice(14,32),targetIds:row[41].split('|')};
  return requestOK(result) && unique18(result.ordered) ? result : null;
}

// Generate a batch for a confirmed empty row. This helper has no write access.
// Copy the two formula ranges using relative references. Never paste a prior
// capture over a new one or put a rejected read into the observation stream.
function planRow(result, sheetId, row, excluded = '') {
  if (!Number.isSafeInteger(sheetId) || sheetId < 0 || !Number.isSafeInteger(row) || row < 7
    || !['baseline', 'compared'].includes(result?.status) || !requestOK(result.snapshot)
    || !unique18(result.snapshot.ordered)) return [];
  const {at, area, checkin, checkout, url, searchId, ordered, targetIds} = result.snapshot;
  const range = (n, a, b) => ({sheetId, startRowIndex: n-1, endRowIndex: n,
    startColumnIndex: a, endColumnIndex: b});
  const copy = (a,b,pasteType) => ({copyPaste: {source:range(5,a,b),
    destination:range(row,a,b),pasteType}});
  const write = (a, strings) => ({updateCells:{
    range:range(row, a, a + strings.length),fields:'userEnteredValue',
    rows:[{values:strings.map(stringValue => ({userEnteredValue:{stringValue}}))}]}});
  return [
    copy(0,42,'PASTE_FORMAT'), copy(5,11,'PASTE_FORMULA'), copy(33,41,'PASTE_FORMULA'),
    write(0,[at, area, checkin, checkout, result.status === 'baseline' ? '기준선' : '비교']),
    write(11,[url, searchId, String(excluded).slice(0,100), ...ordered, RULE]),
    write(41,[targetIds.join('|')])
  ];
}

module.exports = {evaluateRank, fromSheet, planRow, RULE};
if (require.main === module) {
  const data = JSON.parse(require('node:fs').readFileSync(0,'utf8'));
  if (data.previousRow) data.previous = fromSheet(data.previousRow, data.targets);
  const result = evaluateRank(data);
  if (data.destination) {
    const {sheetId, row, excluded} = data.destination;
    result.requests = planRow(result, sheetId, row, excluded);
  }
  process.stdout.write(JSON.stringify(result) + '\n');
}
