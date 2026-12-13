const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const html = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');
const start = html.indexOf('function renderSourceHealth() {');
const end = html.indexOf('\nasync function unlock(autoPw)', start);
assert.ok(start >= 0 && end > start, 'source-health renderer present');
const renderer = html.slice(start, end);

function draw(health) {
  const panel = {
    children: [], style: {},
    replaceChildren() { this.children = []; },
    appendChild(child) { this.children.push(child); },
  };
  const document = {
    getElementById(id) { return id === 'source-health-panel' ? panel : null; },
    createElement() { return {textContent:'', title:'', style:{}}; },
  };
  const ctx = { document, DATA: health ? {source_health:health} : {},
    Number, String, Math };
  vm.runInNewContext(renderer + '\nrenderSourceHealth();', ctx);
  return panel;
}

test('renders verified sources and distinguishes stale snapshots', () => {
  const panel = draw({
    lodging:{status:'verified'}, cleaning:{status:'verified'},
    real_estate:{status:'verified'}, homecare:{status:'verified',mismatches:0},
    airbnb_insights:{status:'snapshot',age_days:1}
  });
  assert.equal(panel.style.display,'flex');
  assert.equal(panel.children.length,6);
  assert.ok(panel.children[1].textContent.includes('숙박 ✓ 확인'));
  assert.ok(panel.children[5].textContent.includes('인사이트 ◷ 스냅샷 · 1일 전'));
});

test('homecare discrepancy remains visible rather than a false green success', () => {
  const panel = draw({homecare:{status:'partial',mismatches:2}});
  assert.ok(panel.children.some(x => x.textContent.includes('방문개호 △ 일부 확인 · 대조 2건')));
  assert.equal(panel.children[4].style.color,'#9B6409');
});

test('unknown source is unverified and empty metadata hides the strip', () => {
  const panel=draw({lodging:{status:'unavailable'}});
  assert.ok(panel.children[1].textContent.includes('숙박 ？ 확인 불가'));
  const missing=draw(null);
  assert.equal(missing.style.display,'none');
});

test('renderer only adds safe text elements, not source-provided HTML', () => {
  assert.ok(renderer.includes('chip.textContent ='));
  assert.ok(!renderer.includes('innerHTML'));
  assert.ok(html.includes('renderSourceHealth();'));
  assert.ok(html.indexOf('id="source-health-panel"') > html.indexOf('<div id="app">'));
});
