/* 날씨 카드 바람 칩 제거 (2027-01-01 세나님 지시 "바람은 빼자").
   - 화면 표시 칩은 강수 · 습도 · 일출 · 일몰 4개만 남는다.
   - 바람 데이터 수집(fetch_weather.py / data/weather.json)은 그대로 유지된다. */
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
      id, hidden: false, textContent: '', innerHTML: '',
      classList: { toggle() {} },
    };
  });
  const document = { getElementById: id => els[id] || null };
  const esc = s => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const wxSetText = (id, txt) => { const el = document.getElementById(id); if (el) el.textContent = txt; };
  const fn = new Function('document', 'esc', 'wxSetText',
    grabWeatherPanel().replace('function renderWeatherPanel', 'function renderWeatherPanel') + '\nreturn renderWeatherPanel;'
  )(document, esc, wxSetText);
  fn(weather);
  return els;
}

const WEATHER = {
  updated_at: '2027-01-01T13:45:10+09:00',
  updated_at_unix: 1767242710,
  current: {
    temp: 6, icon: '🌦️', label_ko: '이슬비',
    precip_prob: 6, humidity: 47,
    wind_speed: 19.6, wind_dir: '서북서', wind_dir_deg: 290,
  },
  today: { min: 2, max: 8, sunrise: '07:05', sunset: '16:57' },
  tomorrow: { icon: '☀️', label_ko: '맑음', min: 1, max: 9, precip_prob_max: 10 },
};

test('날씨 카드 칩은 강수·습도·일출·일몰 4개만 — 바람(풍향·풍속) 칩은 그리지 않는다', () => {
  const els = renderWith(WEATHER);
  const html = els['wx-chips'].innerHTML;
  const chips = html.match(/<span class="wx-chip">/g) || [];
  assert.equal(chips.length, 4, html);
  assert.match(html, /강수 <b>6%<\/b>/);
  assert.match(html, /습도 <b>47%<\/b>/);
  assert.match(html, /일출 <b>07:05<\/b>/);
  assert.match(html, /일몰 <b>16:57<\/b>/);
  assert.doesNotMatch(html, /💨|km\/h|서북서/);
});

test('바람 데이터 수집은 유지된다 — weather.json 에 wind_dir·wind_speed 가 남아 있다', () => {
  const w = JSON.parse(fs.readFileSync(path.join(ROOT, 'data', 'weather.json'), 'utf8'));
  assert.ok(w.current && 'wind_speed' in w.current && 'wind_dir' in w.current, 'weather.json 바람 필드 누락');
  const py = fs.readFileSync(path.join(ROOT, 'scripts', 'fetch_weather.py'), 'utf8');
  assert.match(py, /wind_speed_10m/);
  assert.match(py, /wind_direction_10m/);
});
