/* 날씨 카드 4칩 균등 밸런스 + 내일도 오늘과 같은 골격 (2027-01-01 세나님 지시
   "밸런스 조정해줘" · "내일 날씨도 오늘날씨와 동일하개").
   - 칩 줄(.wx-row2)은 4개 균등 폭 그리드, 칩(.wx-chip)은 가운데 정렬·좁은 폰에서도 안 잘림.
   - 내일(.wx-tmr)도 오늘과 같은 골격: 날짜 배지 · 아이콘 · 날씨명 · 최저/최고 · 칩 그리드.
   - weather.json 에 없는 값은 지어내지 않고 있는 항목만 그린다. */
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.join(__dirname, '..');
const HTML = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');

function grabWeatherPanel() {
  const m = HTML.match(/function renderWeatherPanel\(d\) \{[\s\S]*?\n\}/);
  assert.ok(m, 'renderWeatherPanel 구현을 찾지 못했다');
  return m[0];
}

function renderWith(weather) {
  const els = {};
  const ids = ['wx-card', 'wx-ico', 'wx-temp', 'wx-desc', 'wx-min', 'wx-max', 'wx-upd', 'wx-chips', 'wx-tmr'];
  ids.forEach(id => {
    els[id] = {
      id, hidden: false, textContent: '', innerHTML: '', className: '',
      classList: { toggle() {} },
    };
  });
  const document = { getElementById: id => els[id] || null };
  const esc = s => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const wxSetText = (id, txt) => { const el = document.getElementById(id); if (el) el.textContent = txt; };
  const fn = new Function('document', 'esc', 'wxSetText',
    grabWeatherPanel() + '\nreturn renderWeatherPanel;'
  )(document, esc, wxSetText);
  fn(weather);
  return els;
}

const TODAY = {
  updated_at_unix: Math.floor(Date.now() / 1000),
  current: { temp: 6, icon: '🌦️', label_ko: '이슬비', precip_prob: 14, humidity: 49 },
  today: { min: 2, max: 8, sunrise: '07:05', sunset: '16:57' },
};

test('칩 줄은 4개 균등 폭 그리드이고 칩 글자는 가운데 정렬·안 잘림', () => {
  const row2 = HTML.match(/\.wx-row2 \{([^}]*)\}/);
  assert.ok(row2, '.wx-row2 규칙이 없다');
  assert.match(row2[1], /display:\s*grid/);
  assert.match(row2[1], /grid-template-columns:\s*repeat\(4,\s*minmax\(0,\s*1fr\)\)/);
  assert.match(row2[1], /gap:\s*\d+px/);
  const chip = HTML.match(/\.wx-chip \{([^}]*)\}/);
  assert.ok(chip, '.wx-chip 규칙이 없다');
  assert.match(chip[1], /justify-content:\s*center/);
  assert.match(chip[1], /min-width:\s*0/);
  assert.match(chip[1], /overflow:\s*hidden/);
  // 오늘 줄에는 '오늘' 날짜 배지가 있다
  assert.match(HTML, /<div class="wx-row1">\s*<span class="wx-day wx-day-today">오늘<\/span>/);
});

test('오늘 칩 4개면 칩 그리드에 wx-n4 가 붙는다', () => {
  const els = renderWith({ ...TODAY, tomorrow: { icon: '⛅', label_ko: '구름 조금', min: 2, max: 7, precip_prob_max: 0 } });
  assert.equal((els['wx-chips'].innerHTML.match(/<span class="wx-chip">/g) || []).length, 4);
  assert.match(els['wx-chips'].className, /wx-row2/);
  assert.match(els['wx-chips'].className, /wx-n4/);
});

test('내일도 오늘과 같은 골격 — 날짜 배지·아이콘·날씨명·최저/최고·4칩', () => {
  const els = renderWith({
    ...TODAY,
    tomorrow: {
      icon: '⛅', label_ko: '구름 조금', min: 2, max: 7, precip_prob_max: 0,
      humidity: 56, sunrise: '07:05', sunset: '16:58',
    },
  });
  const html = els['wx-tmr'].innerHTML;
  assert.equal(els['wx-tmr'].hidden, false);
  assert.match(html, /<div class="wx-dayrow">/);
  assert.match(html, /<span class="wx-day wx-day-tmr">내일<\/span>/);
  assert.match(html, /⛅/);
  assert.match(html, /구름 조금/);
  assert.match(html, /최저 <b>2°<\/b>/);
  assert.match(html, /최고 <b>7°<\/b>/);
  const chips = html.match(/<span class="wx-chip"[^>]*>/g) || [];
  assert.equal(chips.length, 4, html);
  assert.match(html, /wx-row2 wx-row2-tmr wx-n4/);
  assert.match(html, /강수 <b>0%<\/b>/);
  assert.match(html, /습도 <b>56%<\/b>/);
  assert.match(html, /일출 <b>07:05<\/b>/);
  assert.match(html, /일몰 <b>16:58<\/b>/);
});

test('내일 데이터가 일부만 있으면 있는 항목만 그리고, 그 수에 맞춘 그리드를 쓴다', () => {
  const els = renderWith({
    ...TODAY,
    tomorrow: { icon: '☀️', label_ko: '맑음', min: 1, max: 9, precip_prob_max: 10 },
  });
  const html = els['wx-tmr'].innerHTML;
  assert.equal(els['wx-tmr'].hidden, false);
  assert.equal((html.match(/<span class="wx-chip"[^>]*>/g) || []).length, 1);
  assert.match(html, /wx-n1/);
  assert.match(html, /강수 <b>10%<\/b>/);
  assert.doesNotMatch(html, /습도|일출|일몰/);
});

test('내일 데이터가 없으면 내일 블록을 숨긴다 (지어내지 않는다)', () => {
  const els = renderWith({ ...TODAY, tomorrow: null });
  assert.equal(els['wx-tmr'].hidden, true);
  assert.equal(els['wx-tmr'].innerHTML, '');
});
