/* ===== MINT Office · 1차 핵심 업그레이드 (mint-ux.js) =====
   - 원터치 통합 검색(Fuse.js) · ⌘K / Ctrl+K / /
   - 당겨서 새로고침(pulltorefresh.js)
   - 부서 탭 인터랙티브 차트(Apache ECharts) + 숫자 카운트업(countUp.js)
   - 청소 배정 월간 달력(FullCalendar standard/MIT)
   - 모바일 바텀시트 스와이프 닫기 · PhotoSwipe 확대 · canvas-confetti · Notyf 토스트
   - 마크다운(Marked.js) · 원터치 복사(Clipboard.js) · Day.js 마감 표기
   - IndexedDB(idb) 캐시 · 이미지 지연 로딩(vanilla-lazyload) · autosize · hotkeys-js
   모든 기능은 라이브러리 로드 실패 시 기존 동작으로 조용히 되돌아간다. */
(function () {
  'use strict';
  var MX = window.MINTUX = window.MINTUX || {};
  var V = '?v=1';
  var CDN = {
    fuse: 'https://cdn.jsdelivr.net/npm/fuse.js@7.0.0/dist/fuse.min.js',
    dayjs: 'https://cdn.jsdelivr.net/npm/dayjs@1.11.13/dayjs.min.js',
    dayjsRT: 'https://cdn.jsdelivr.net/npm/dayjs@1.11.13/plugin/relativeTime.js',
    dayjsPF: 'https://cdn.jsdelivr.net/npm/dayjs@1.11.13/plugin/customParseFormat.js',
    dayjsKO: 'https://cdn.jsdelivr.net/npm/dayjs@1.11.13/locale/ko.js',
    marked: 'https://cdn.jsdelivr.net/npm/marked@12.0.2/marked.min.js',
    notyfJs: 'https://cdn.jsdelivr.net/npm/notyf@3.10.0/notyf.min.js',
    notyfCss: 'https://cdn.jsdelivr.net/npm/notyf@3.10.0/notyf.min.css',
    confetti: 'https://cdn.jsdelivr.net/npm/canvas-confetti@1.9.3/dist/confetti.browser.min.js',
    clipboard: 'https://cdn.jsdelivr.net/npm/clipboard@2.0.11/dist/clipboard.min.js',
    hotkeys: 'https://cdn.jsdelivr.net/npm/hotkeys-js@3.13.7/dist/hotkeys.min.js',
    autosize: 'https://cdn.jsdelivr.net/npm/autosize@6.0.1/dist/autosize.min.js',
    countup: 'https://cdn.jsdelivr.net/npm/countup.js@2.8.0/dist/countUp.umd.js',
    lazyload: 'https://cdn.jsdelivr.net/npm/vanilla-lazyload@17.8.8/dist/lazyload.min.js',
    idb: 'https://cdn.jsdelivr.net/npm/idb@7.1.1/build/umd.js',
    ptr: 'https://cdn.jsdelivr.net/npm/pulltorefreshjs@0.1.22/dist/index.umd.js',
    pswpCss: 'https://cdn.jsdelivr.net/npm/photoswipe@5.4.4/dist/photoswipe.css',
    pswp: 'https://cdn.jsdelivr.net/npm/photoswipe@5.4.4/dist/umd/photoswipe.umd.min.js',
    pswpLb: 'https://cdn.jsdelivr.net/npm/photoswipe@5.4.4/dist/umd/photoswipe-lightbox.umd.min.js',
    echarts: 'https://cdn.jsdelivr.net/npm/echarts@5.5.1/dist/echarts.min.js',
    fullcalendar: 'https://cdn.jsdelivr.net/npm/fullcalendar@6.1.15/index.global.min.js',
    fullcalendarKo: 'https://cdn.jsdelivr.net/npm/@fullcalendar/core@6.1.15/locales/ko.global.min.js'
  };

  var G = { notyf: null, charts: {}, lazy: null, fuse: null, idbDb: null, cal: null, calReady: false, calPeriod: null, clipboard: null, busy: false, abDirty: false, reDirty: false, hcDirty: false };

  function D() { try { return (typeof DATA !== 'undefined' && DATA) ? DATA : null; } catch (e) { return null; } }
  function el(id) { return document.getElementById(id); }
  function esc(s) { return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }
  function yen(n) { return '¥' + Math.round(Number(n) || 0).toLocaleString('en-US'); }

  /* ───────── 공용 로더 ───────── */
  var pending = {};
  function loadScript(src) {
    if (!src) return Promise.reject(new Error('no-src'));
    if (pending[src]) return pending[src];
    pending[src] = new Promise(function (resolve, reject) {
      var s = document.createElement('script');
      s.src = src; s.async = true;
      s.onload = function () { resolve(); };
      s.onerror = function () { reject(new Error('load-fail ' + src)); };
      document.head.appendChild(s);
    });
    return pending[src];
  }
  function loadStyle(href) {
    if (!href) return;
    if (pending[href]) return pending[href];
    pending[href] = new Promise(function (resolve) {
      var l = document.createElement('link');
      l.rel = 'stylesheet'; l.href = href;
      l.onload = l.onerror = function () { resolve(); };
      document.head.appendChild(l);
    });
    return pending[href];
  }
  function series() {
    return Array.prototype.reduce.call(arguments, function (p, fn) { return p.then(fn); }, Promise.resolve());
  }

  /* ───────── 토스트 ───────── */
  var toastQueue = [];
  function toast(msg, type) {
    msg = String(msg == null ? '' : msg).replace(/^✅\s*/, '').replace(/^⚠️\s*/, '');
    if (G.notyf) {
      /* Notyf 는 success/error 만 메서드로 주고 info 는 타입 정의만 된다 → 없으면 open() 으로 띄운다. */
      var kind = type === 'error' ? 'error' : (type === 'info' ? 'info' : 'success');
      if (typeof G.notyf[kind] === 'function') { G.notyf[kind](msg); return; }
      if (typeof G.notyf.open === 'function') { G.notyf.open({ type: kind, message: msg }); return; }
      if (typeof G.notyf.success === 'function') { G.notyf.success(msg); return; }
    }
    toastQueue.push([msg, type]);                       // Notyf 준비 전이면 쌓아 두었다가 한 번에
    if (toastQueue.length > 4) toastQueue.shift();
    console.log('[mint]', msg);
  }
  MX.toast = toast;

  function initNotyf() {
    return loadStyle(CDN.notyfCss).then(function () { return loadScript(CDN.notyfJs); }).then(function () {
      if (!window.Notyf) return;
      G.notyf = new window.Notyf({
        duration: 2300, ripple: false, dismissible: false,
        position: { x: 'center', y: 'bottom' },
        types: [
          { type: 'success', background: '#0A8468' },
          { type: 'error', background: '#C7382F' },
          { type: 'info', background: '#123B33' }
        ]
      });
      while (toastQueue.length) {
        var q = toastQueue.shift();
        toast(q[0], q[1]);
      }
    }).catch(function () {});
  }

  /* ───────── Day.js 마감 표기 ───────── */
  var dayReady = false;
  function loadDay() {
    return series(
      function () { return loadScript(CDN.dayjs); },
      function () { return Promise.all([loadScript(CDN.dayjsPF), loadScript(CDN.dayjsRT), loadScript(CDN.dayjsKO)]); }
    ).then(function () {
      var d = window.dayjs;
      if (!d) return;
      try {
        d.extend(window.dayjs_plugin_customParseFormat || window.customParseFormat || window.dayjsPluginCustomParseFormat);
      } catch (e) {}
      try { d.extend(window.dayjs_plugin_relativeTime || window.relativeTime || window.dayjsPluginRelativeTime); } catch (e) {}
      try { d.locale('ko'); } catch (e) {}
      dayReady = true;
      try {
        if (D()) { renderQueue(); renderBriefing(); }
      } catch (e) {}
    }).catch(function () {});
  }
  function parseDue(raw) {
    if (!dayReady || !window.dayjs) return null;
    var s = String(raw || '').trim();
    if (!s) return null;
    var fmts = ['YYYY-MM-DD HH:mm', 'YYYY-MM-DD H:mm', 'YYYY-MM-DD', 'YYYY.MM.DD HH:mm', 'MM/DD HH:mm', 'YYYY/MM/DD HH:mm'];
    for (var i = 0; i < fmts.length; i++) {
      var d = window.dayjs(s, fmts[i], true);
      if (d.isValid()) return d;
    }
    var d2 = window.dayjs(s);
    return d2.isValid() ? d2 : null;
  }
  /* `보류`는 기한이 지나도 지연 표시를 달지 않는다(2026-12-13 세나 승인). 마감 전 표시는 그대로 둔다. */
  function duePill(raw, done, status) {
    if (done) return '';
    var held = /보류/.test(String(status || ''));
    var d = parseDue(raw);
    if (!d) return '';
    var now = window.dayjs();
    var diffMin = d.diff(now, 'minute');
    var cls = '', label = '';
    if (diffMin < 0) {
      if (held) return '';
      var overH = Math.round(-diffMin / 60);
      cls = 'over';
      label = overH >= 24 ? Math.floor(overH / 24) + '일 지남' : (overH >= 1 ? overH + '시간 지남' : Math.abs(diffMin) + '분 지남');
    } else if (diffMin < 60) {
      cls = 'today'; label = diffMin <= 1 ? '곧 마감' : diffMin + '분 남음';
    } else if (diffMin < 60 * 24) {
      cls = 'soon'; label = Math.floor(diffMin / 60) + '시간 남음';
    } else {
      cls = ''; label = 'D-' + Math.floor(diffMin / (60 * 24));
    }
    return '<span class="due-pill ' + cls + '" data-due="' + esc(raw) + '">⏳ ' + esc(label) + '</span>';
  }
  MX.duePill = duePill;

  /* ───────── 인라인 마크다운(브리핑 표/줄) ───────── */
  function mdInline(txt) {
    var s = esc(txt).replace(/\r/g, '');
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a class="bf-link" href="$2" target="_blank" rel="noopener">🔗 $1</a>');
    s = s.replace(/`([^`]+)`/g, '<code style="background:#F1F8F4;border-radius:5px;padding:0 3px;font-size:.94em;">$1</code>');
    s = s.replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>');
    s = s.replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s).,]|$)/g, '$1<i>$2</i>');
    s = s.replace(/~~([^~]+)~~/g, '<s>$1</s>');
    return s;
  }

  /* ───────── 블록 마크다운(티켓 메모) ───────── */
  var markedReady = false;
  function loadMarked() {
    return loadScript(CDN.marked).then(function () {
      if (!window.marked) return;
      markedReady = true;
      try {
        var r = new window.marked.Renderer();
        r.html = function (html) { return esc(html); };            // 원문 태그는 글자로만
        r.link = function (href, title, text) {
          var safe = /^https?:\/\//i.test(String(href || '')) ? href : '#';
          return '<a href="' + esc(safe) + '" target="_blank" rel="noopener">' + text + '</a>';
        };
        r.image = function (href, title, text) { return esc(text || ''); };
        window.marked.setOptions({ renderer: r, breaks: true, gfm: true, mangle: false, headerIds: false });
      } catch (e) {}
    }).catch(function () {});
  }
  function mdBlock(txt) {
    var raw = String(txt || '');
    if (!markedReady || !window.marked) return esc(raw).replace(/\n/g, '<br>');
    try {
      var src = esc(raw);                                        // 먼저 이스케이프 → XSS 차단
      return window.marked.parse(src);
    } catch (e) { return esc(raw).replace(/\n/g, '<br>'); }
  }
  MX.mdBlock = mdBlock;

  /* ───────── ECharts 차트 ───────── */
  /* 차트 래퍼에 role="img"와 요약 라벨을 붙여 캔버스만으로 남지 않게 한다(접근성). */
  function chartAriaLabel(node, opt) {
    var parts = [];
    try {
      if (opt && opt.title) {
        var ttl = Array.isArray(opt.title) ? opt.title[0] : opt.title;
        if (ttl && ttl.text) parts.push(String(ttl.text));
      }
      var card = node && node.closest ? node.closest('.mx-chart-card, .mx-gauge-card, .fcard, .cv-card, .hc-chart-card, .fregcard') : null;
      if (card) {
        var hd = card.querySelector('.mx-chart-hd b, .oss-cmp-hd b, .fcard-hd .t, .cv-hd .cv-nm, .g-lbl, h3');
        if (hd) parts.push((hd.textContent || '').replace(/\s+/g, ' ').trim());
        var rng = card.querySelector('.mx-chart-hd span, .fcard-hd .m');
        if (rng) parts.push((rng.textContent || '').replace(/\s+/g, ' ').trim());
        var val = card.querySelector('.g-val');
        if (val) parts.push((val.textContent || '').replace(/\s+/g, ' ').trim());
        var sub = card.querySelector('.g-sub');
        if (sub) parts.push((sub.textContent || '').replace(/\s+/g, ' ').trim());
      }
      var room = node && node.closest ? node.closest('.rm-roomgroup') : null;
      if (room) {
        var rb = room.querySelector('.rm-roomhd .rb');
        if (rb) parts.unshift((rb.textContent || '').replace(/\s+/g, ' ').trim());
      }
      var wrap = node && node.closest ? node.closest('.rm-next-wrap') : null;
      if (wrap) {
        var wt = wrap.querySelector('.rm-sec-hd .t');
        if (wt) parts.unshift((wt.textContent || '').replace(/\s+/g, ' ').trim());
      }
      var srs = opt && opt.series ? (Array.isArray(opt.series) ? opt.series : [opt.series]) : [];
      var names = [];
      srs.forEach(function (s) { if (s && s.name) names.push(String(s.name)); });
      if (names.length) parts.push(names.join(', '));
    } catch (e) {}
    var out = parts.filter(Boolean).join(' · ').replace(/\s+/g, ' ').trim();
    return out || '차트';
  }
  /* 모든 ECharts 차트에 공통 생동감: 등장 애니메이션(막대가 차례로), 호버 시 살짝 떠오름.
     echarts.init 을 감싸서 이 파일·index.html 어디서 만든 차트든 똑같이 적용된다. */
  function installChartMotion() {
    if (!window.echarts || window.echarts.__mxMotion) return;
    window.echarts.__mxMotion = true;
    var origInit = window.echarts.init;
    window.echarts.init = function () {
      var dom = arguments[0];
      var inst = origInit.apply(this, arguments);
      if (!inst || inst.__mxPatched) return inst;
      inst.__mxPatched = true;
      if (dom && dom.setAttribute) {
        dom.setAttribute('role', 'img');
        if (!dom.getAttribute('aria-label')) dom.setAttribute('aria-label', chartAriaLabel(dom, null));
      }
      var origSet = inst.setOption;
      inst.setOption = function (opt, notMerge) {
        opt = opt || {};
        if (opt.animation === undefined) opt.animation = true;
        if (opt.animationDuration === undefined) opt.animationDuration = 700;
        if (opt.animationEasing === undefined) opt.animationEasing = 'cubicOut';
        var arr = opt.series ? (Array.isArray(opt.series) ? opt.series : [opt.series]) : [];
        arr.forEach(function (sr) {
          if (!sr || !sr.type) return;
          if (sr.type === 'pie' || sr.type === 'map' || sr.type === 'gauge') return;
          if (sr.animationDuration === undefined) sr.animationDuration = 700;
          if (sr.animationEasing === undefined) sr.animationEasing = 'backOut';
          if (sr.animationDelay === undefined) sr.animationDelay = function (idx) { return Math.min(idx * 32, 420); };
          if (sr.cursor === undefined) sr.cursor = 'pointer';
          if (sr.emphasis === undefined) sr.emphasis = { itemStyle: { shadowBlur: 12, shadowColor: 'rgba(15,155,127,.35)' } };
        });
        try {
          if (dom && dom.setAttribute) {
            dom.setAttribute('role', 'img');
            dom.setAttribute('aria-label', chartAriaLabel(dom, opt));
          }
        } catch (e) {}
        return origSet.call(inst, opt, notMerge);
      };
      return inst;
    };
  }
  function loadEcharts() { return loadScript(CDN.echarts).then(function () { installChartMotion(); }); }
  function chartEl(id) { return document.getElementById(id); }
  function chart(id) {
    if (!window.echarts) return null;
    installChartMotion();
    var node = chartEl(id);
    if (!node) return null;
    var inst = window.echarts.getInstanceByDom(node);
    if (!inst) { inst = window.echarts.init(node, null, { renderer: 'canvas' }); }
    G.charts[id] = inst;
    return inst;
  }
  function disposeCharts() {
    Object.keys(G.charts).forEach(function (id) {
      try {
        var node = chartEl(id);
        if (!node || !node.isConnected) { G.charts[id].dispose(); delete G.charts[id]; }
      } catch (e) {}
    });
  }
  function resizeCharts() {
    Object.keys(G.charts).forEach(function (id) {
      try { if (chartEl(id)) G.charts[id].resize(); } catch (e) {}
    });
    try { if (G.cal) G.cal.updateSize(); } catch (e) {}
  }
  MX.resizeCharts = resizeCharts;

  var AXIS = { axisLine: { lineStyle: { color: '#E7E1D4' } }, axisTick: { show: false }, axisLabel: { fontSize: 8.6, fontWeight: 800, color: '#4F6B61' } };
  var TOOLTIP = {
    backgroundColor: 'rgba(18,59,51,.94)', borderWidth: 0, padding: [6, 9],
    textStyle: { color: '#F4FBF8', fontSize: 10, fontWeight: 700 }, confine: true
  };
  function parseYen2(detail) {
    var s = String(detail || '');
    var num = function (re) { var m = s.match(re); return m ? parseInt(m[1].replace(/[^\d]/g, ''), 10) : 0; };
    var confirmed = num(/확정매출\s*¥([\d,]+)/), expected = num(/예상매출\s*¥([\d,]+)/);
    return { confirmed: confirmed, expected: expected, total: confirmed + expected, rate: (s.match(/예약률\s*([^/\s]+)/) || [])[1] || '', vacancy: (s.match(/공실률\s*([^/\s]+)/) || [])[1] || '' };
  }

  function gaugeOption(pct, color, shown, centerY, radius, opts) {
    var shownVal = (shown == null ? pct : shown);
    opts = opts || {};
    var fmt = opts.fmt;
    return {
      animationDuration: 900,
      series: [{
        type: 'gauge', startAngle: 215, endAngle: -35, min: 0, max: 100,
        radius: radius || '100%', center: ['50%', (centerY == null ? 0.6 : centerY) * 100 + '%'],
        progress: {
          show: true, width: 11, roundCap: true,
          itemStyle: { color: new window.echarts.graphic.LinearGradient(0, 0, 1, 0, [{ offset: 0, color: '#7FD9BE' }, { offset: 1, color: color }]) }
        },
        axisLine: { lineStyle: { width: 11, color: [[1, '#EDF2EF']] } },
        pointer: { show: false }, axisTick: { show: false }, splitLine: { show: false }, axisLabel: { show: false },
        anchor: { show: false },
        detail: {
          valueAnimation: true, offsetCenter: [0, '-4%'], fontSize: opts.fontSize || 24, fontWeight: 900,
          color: '#123B33', fontFamily: 'inherit',
          formatter: function () { return fmt ? fmt(shownVal) : (Math.round(shownVal) + '%'); }
        },
        title: { show: false },
        data: [{ value: pct }]
      }]
    };
  }

  /* 사업 탭(🏢 부동산사업 · 🛏️ 숙박사업): ECharts 카드로 교체.
     숨은 탭에서 차트를 만들면 폭이 0px로 굳어 버리므로, 탭이 보일 때만 그린다. */
  function tabOpen(name) { var n = el('tab-' + name); return !!(n && n.classList.contains('active')); }

  /* 📈 월별 총매출 그래프 줄: 백엔드 `airbnb_board.chart_months`(전월 + 당월 + 향후 5개월 = 향후 6개월 포함 7개월)를
     그대로 읽는다. 금액은 확정(수령 완료)과 예상(수령 예정)을 한 숫자에 섞지 않고 나눠 둔다.
     chart_months 가 없는 예전 캐시는 전달·당월·익월·다다음달 4개월로, 그것도 없으면 월 요약 4줄로 되돌아간다. */
  function abChartRows(bd, ab) {
    bd = bd || {};
    ab = ab || [];
    var pctTxt = function (v) {
      var n = Number(v);
      if (!isFinite(n) || v === null || v === undefined || v === '' || n < 0) return '';
      var r = Math.round(n * 10) / 10;
      return (Math.abs(r - Math.round(r)) < 0.05 ? String(Math.round(r)) : r.toFixed(1)) + '%';
    };
    var rateByLabel = {};
    ab.forEach(function (m) {
      var reg = /예약률\s*([^/\s]+)/.exec(String(m.detail || ''));
      if (m.month) rateByLabel[String(m.month)] = reg ? reg[1] : '';
    });
    var chart = bd.chart_months || [];
    if (chart.length) {
      return chart.map(function (m) {
        var has = m.has_rev !== false;
        var lbl = String(m.label || '');
        return {
          key: String(m.key || ''), year: m.year || null, label: lbl, role: String(m.role || ''),
          confirmed: has ? (Number(m.confirmed) || 0) : 0,
          expected: has ? (Number(m.expected) || 0) : 0,
          total: has ? (Number(m.total) || 0) : 0,
          hasRev: has, rate: pctTxt(m.occ) || rateByLabel[lbl] || '', vacancy: m.vac,
          source: String(m.revenue_source || '')
        };
      }).filter(function (r) { return !!r.label; });
    }
    var byRole = function (r) {
      return (bd.months || []).find(function (m) { return m.role === r; }) || null;
    };
    var rowsFromBoard = ['전달', '당월', '익월', '다다음달'].map(function (r) {
      var m = byRole(r);
      if (!m) return null;
      var lbl = String(m.label || '');
      return {
        key: String(m.key || ''), year: m.year || null, label: lbl, role: String(m.role || r),
        confirmed: Number(m.confirmed) || 0, expected: Number(m.expected) || 0,
        total: Number(m.total) || 0, hasRev: m.has_rev !== false,
        rate: pctTxt(m.occ) || rateByLabel[lbl] || '', vacancy: m.vac, source: String(m.revenue_source || '')
      };
    }).filter(Boolean);
    if (rowsFromBoard.length) return rowsFromBoard;
    return [ab[0], ab[1], ab[2], ab[3]].filter(Boolean).map(function (m) {
      var p = parseYen2(m.detail);
      return { key: '', year: null, label: String(m.month || ''), role: '', confirmed: p.confirmed,
               expected: p.expected, total: p.total, hasRev: true, rate: p.rate, vacancy: p.vacancy, source: '' };
    });
  }

  function paintAirbnb() {
    var d = D(); if (!d) return;
    if (!window.echarts || !tabOpen('airbnb')) { G.abDirty = true; return; }
    G.abDirty = false;
    var ab = d.airbnb_monthly || [];
    var bd = d.airbnb_board || {};
    var byRole = function (r) {
      return (bd.months || []).find(function (m) { return m.role === r; }) || null;
    };
    var target = 1000000;
    /* 달이 바뀌어도 굴러가도록: 그래프 줄은 백엔드 chart_months(전월~향후 5개월)를 읽고,
       예약률 문구만 월 요약(airbnb_monthly)의 같은 달 라벨에서 가져와 덧붙인다. */
    var rateByLabel = {};
    ab.forEach(function (m) {
      var pp = parseYen2(m.detail);
      if (m.month) rateByLabel[String(m.month)] = pp.rate;
    });
    var rows = abChartRows(bd, ab);
    var curM = byRole('당월');
    var cur = curM
      ? { label: String(curM.label || ''), confirmed: Number(curM.confirmed) || 0, expected: Number(curM.expected) || 0, total: Number(curM.total) || 0, rate: rateByLabel[String(curM.label || '')] || '', vacancy: curM.vac }
      : (rows[1] || { total: 0, confirmed: 0, expected: 0, label: '' });
    var pctRaw = (cur.total || 0) * 100 / target;
    var pct = Math.max(0, Math.min(100, pctRaw));

    /* 이번 달 가동률 카드: 호스트 캘린더(당월) → 월 요약(예약률·공실률) 순으로 읽는다. */
    var bmCur = curM;
    var numOr = function (v) { var n = Number(v); return (isFinite(n) && n >= 0) ? n : null; };
    var boardOcc = bmCur ? numOr(bmCur.occ) : null;
    var boardVac = bmCur ? numOr(bmCur.vac) : null;
    var dRate = parseFloat(String(cur.rate || '').replace(/[^\d.]/g, ''));
    var dVac = parseFloat(String(cur.vacancy || '').replace(/[^\d.]/g, ''));
    var occNum = boardOcc !== null ? boardOcc : (isFinite(dRate) ? dRate : -1);
    var vacNum = boardVac !== null ? boardVac : (isFinite(dVac) ? dVac : -1);
    var occLbl = (bmCur && bmCur.label) || cur.label;
    var occNights = (bmCur && bmCur.available) ? ((bmCur.nights || 0) + '/' + bmCur.available + '박') : '';
    var pctTxt = function (v) { var r = Math.round(v * 10) / 10; return (Math.abs(r - Math.round(r)) < 0.05 ? String(Math.round(r)) : r.toFixed(1)) + '%'; };
    var occValTxt = occNum >= 0 ? (occNights || pctTxt(occNum)) : '집계 전';
    var occSub = occNum >= 0
      ? [vacNum >= 0 ? '공실 ' + pctTxt(vacNum) : '공실 집계 전', (bmCur && bmCur.bookings) ? '예약 ' + bmCur.bookings + '건' : ''].filter(Boolean).join(' · ')
      : '호스트 캘린더 집계 전';

    var gb = el('goal-board');
    if (gb && !gb.dataset.mxPainted) {
      var gauges = gb.querySelector('.gh-gauges');
      if (gauges) {
        gauges.className = 'mx-gauges';
        gauges.innerHTML =
          '<div class="mx-gauge-card">' +
            '<div id="mx-gauge" class="mx-chart" style="height:112px;"></div>' +
            '<div class="g-lbl">🔑 에어비앤비 ' + esc(cur.label) + '</div>' +
            '<div class="g-val" data-mx-count="' + (cur.total || 0) + '" data-mx-prefix="¥">' + yen(cur.total) + '</div>' +
            '<div class="g-sub">목표 ' + yen(target) + ' · ' + Math.round(pctRaw) + '% 달성</div>' +
          '</div>' +
          '<div class="mx-gauge-card mx-gold">' +
            '<div id="mx-occ-top" class="mx-chart" style="height:112px;"></div>' +
            '<div class="g-lbl">📅 ' + esc(occLbl) + ' 가동률</div>' +
            '<div class="g-val">' + esc(occValTxt) + '</div>' +
            '<div class="g-sub">' + esc(occSub) + '</div>' +
          '</div>';
      }
      var bars = gb.querySelectorAll('.gh-bars');
      if (bars && bars[0] && !bars[0].dataset.mxDone) {
        bars[0].dataset.mxDone = '1';
        var opsAll = (d.tickets || []).filter(function (t) { return /숙소|청소|에어비앤비|운영/.test(t.area || ''); });
        var opsDone = (d.done_recent || []).filter(function (t) { return /숙소|청소|에어비앤비|운영/.test(t.area || ''); });
        var opsPct = (opsAll.length + opsDone.length) ? Math.round(opsDone.length * 100 / (opsAll.length + opsDone.length)) : 0;
        bars[0].outerHTML =
          '<div class="mx-chart-card" style="margin-top:0;">' +
            '<div class="mx-chart-hd"><b>📈 월별 총매출</b><span data-pm-mask="1">점선 = 목표 1.0M · 최소 50만</span></div>' +
            '<div id="mx-ab-months" class="mx-chart" data-pm-money="1" style="height:186px;"></div>' +
          '</div>' +
          '<div class="mx-note">총매출 = 확정매출(수령 완료) + 예상매출(수령 예정)</div>';
      }
    }
    if (gb) gb.dataset.mxPainted = '1';
    disposeCharts();

    var gauge = chart('mx-gauge');
    if (gauge) gauge.setOption(gaugeOption(pct, '#0F9B7F', pctRaw), true);

    var occTop = chart('mx-occ-top');
    if (occTop) occTop.setOption(gaugeOption(occNum > 0 ? Math.min(100, occNum) : 0, '#C89A4B', occNum > 0 ? occNum : 0), true);

    /* 호실별·익월/다다음달 요약은 이제 게이지 캔버스가 아니라 index.html 의 CSS 컴팩트 행(불릿 막대)이다.
       (ui-ux-pro-max charts.csv: 3개 이상 KPI 는 게이지 대신 Bullet grid · 2026-12-19)
       게이지 캔버스는 맨 위 당월 히어로 2개(mx-gauge · mx-occ-top)만 남긴다. */

    var barsCh = chart('mx-ab-months');
    if (barsCh) {
      var labels = rows.map(function (r) { return r.label; });
      barsCh.setOption({
        animationDuration: 800,
        grid: { left: 34, right: 8, top: 26, bottom: 20 },
        tooltip: Object.assign({}, TOOLTIP, {
          trigger: 'axis', axisPointer: { type: 'shadow' },
          formatter: function (ps) {
            var i = ps[0].dataIndex, r = rows[i];
            return '<b>' + esc(r.label) + '</b>' + (r.year ? ' · ' + esc(r.year) + '년' : '') + (r.role ? ' · ' + esc(r.role) : '') +
              '<br>확정 ' + yen(r.confirmed) + '<br>예상 ' + yen(r.expected) +
              '<br><b>총 ' + yen(r.total) + '</b>' + (r.rate ? ('<br>예약률 ' + esc(r.rate)) : '');
          }
        }),
        legend: { show: true, top: 0, right: 0, itemWidth: 8, itemHeight: 8, itemGap: 8, textStyle: { fontSize: 8.6, fontWeight: 800, color: '#4F6B61' } },
        /* 향후 6개월(7개 막대)이 390px 폭에 들어가도 달 라벨을 하나씩 다 보여 준다(겹침은 폰트로 막는다). */
        xAxis: Object.assign({ type: 'category', data: labels }, AXIS, {
          axisLabel: Object.assign({}, AXIS.axisLabel, { interval: 0, fontSize: rows.length > 5 ? 8 : 8.6 })
        }),
        yAxis: {
          type: 'value', splitLine: { lineStyle: { color: '#F2EEE5' } },
          axisLabel: { fontSize: 8, fontWeight: 800, color: '#8AA096', formatter: function (v) { return v >= 1000000 ? (v / 1000000).toFixed(1) + 'M' : Math.round(v / 1000) + 'k'; } }
        },
        /* 막대 색(2026-12-20 세나님 선택): 선명한 민트(확정) + 밝은 앰버 골드(예상).
           기존 올리브(#0F9B7F)·황토(#C89A4B)는 칙칙해 보여 교체. 범례 색은 ECharts 가 시리즈 색을 따라간다. */
        series: [
          { name: '확정', type: 'bar', stack: 'rev', barWidth: rows.length > 5 ? '54%' : '46%', data: rows.map(function (r) { return r.confirmed; }), itemStyle: { color: '#10B981' } },
          { name: '예상', type: 'bar', stack: 'rev', data: rows.map(function (r) { return r.expected; }), itemStyle: { color: '#FBBF24', borderRadius: [6, 6, 0, 0] } },
          { name: '목표', type: 'line', data: labels.map(function () { return target; }), symbol: 'none', silent: true, color: '#C7382F', lineStyle: { type: 'dashed', color: '#C7382F', width: 1, opacity: .6 } },
          /* 최소 보더라인 ¥500,000 — 목표(빨간 점선)와 눈으로 구분되게 주황 점선으로. */
          { name: '최소 50만', type: 'line', data: labels.map(function () { return 500000; }), symbol: 'none', silent: true, color: '#E08A1E', lineStyle: { type: 'dotted', color: '#E08A1E', width: 1.4, opacity: .9 } }
        ]
      }, true);
    }

    runCountUp();
  }

  /* ───────── 설문 접수: 전체·지역별 [일별|주별|월별|분기별|연도별] ─────────
     민트부동산 탭의 설문 카드(전체 1장 + 지역 6장)가 같이 쓴다.
     - 탭 상태(전체 1개 + 지역별 6개)는 FST 에 두고, 5분 자동 갱신으로 HTML 이 다시 그려져도 되살린다.
     - 숨은 탭에서 차트를 만들면 폭이 0 으로 굳으므로 보이는 순간에만 그린다.
     - 분기별(2026-12-14 추가)은 월별·연도별과 같이 FY24관리용시트 집계를 쓴다 — 라벨 FY25Q1,
       툴팁은 FY2025 Q1 (24/12~25/02)처럼 기간까지 적는다. */
  var FST = { all: 'day', regions: {} };
  var FNAME = { day: '일별', week: '주별', month: '월별', quarter: '분기별', year: '연도별' };

  function formData() {
    var d = D(); if (!d) return null;
    var f = (d.real_estate || {}).form || {};
    return (f.periods && f.periods.day && f.regions && f.regions.length) ? f : null;
  }

  function formAxis(kind, buckets) {
    // 390px 폭에 12칸을 넣으면 5글자 라벨이 붙는다 → 주/일은 한 칸씩 건너서 적고, 월은 숫자만 적는다.
    // (월의 연도는 카드 머리말 26/01~26/12 와 툴팁이 알려 준다.)
    return {
      type: 'category',
      data: buckets.map(function (b) { return b.label; }),
      axisLine: { lineStyle: { color: '#E7E1D4' } },
      axisTick: { show: false },
      axisLabel: {
        fontSize: kind === 'quarter' ? 7.4 : 7.8, fontWeight: 800, color: '#8AA096',
        interval: (kind === 'day' || kind === 'week') ? 1 : 0,
        margin: 5,
        // 분기 라벨(FY25Q1)은 카드 폭을 아끼려고 'FY'를 빼 '25Q1'로 적는다 — 머리말·툴팁은 FY25Q1 그대로.
        formatter: kind === 'quarter'
          ? function (v) { return String(v).replace(/^FY/, ''); }
          : function (v) { return v; }
      }
    };
  }

  /* 세로축 자동 맞춤: 지금 고른 기간·지역 데이터의 실제 최댓값에서 0부터 눈금을 다시 잡는다.
     예) 최대 3 → 0~4 · 11 → 0~15 · 450 → 0~500 · 전부 0이면 0~5.
     탭을 바꾸거나 데이터가 갱신될 때마다 setOption(notMerge)로 통째로 갈아 끼우므로 이전 눈금이 남지 않는다. */
  function niceAxis(maxVal) {
    if (!(maxVal > 0)) return { max: 5, interval: 1 };
    var target = maxVal * 1.06;                 // 막대 위 숫자 라벨 자리
    var rough = target / 5;
    var mag = Math.pow(10, Math.floor(Math.log(rough) / Math.LN10));
    var mults = [1, 2, 5, 10], step = Math.max(1, mag * 10);
    for (var i = 0; i < mults.length; i++) {
      var s = mults[i] * mag;
      if (s >= 1 && rough <= s) { step = s; break; }
    }
    step = Math.max(1, Math.round(step));
    return { max: Math.ceil(target / step) * step, interval: step };
  }

  function formAllOption(p, kind) {
    var buckets = p.buckets, vals = p.series.all;
    var y = niceAxis(Math.max(0, Math.max.apply(null, vals)));
    return {
      animationDuration: 700,
      grid: { left: 2, right: 6, top: 18, bottom: 2, containLabel: true },
      tooltip: Object.assign({}, TOOLTIP, {
        trigger: 'axis', axisPointer: { type: 'shadow' },
        formatter: function (ps) {
          var b = buckets[ps[0].dataIndex];
          return '<b>' + esc(b.full) + '</b><br>' + (p.src === 'fy24' ? '관리시트 ' : '설문 ') + '<b>' + (ps[0].value || 0) + '건</b>';
        }
      }),
      xAxis: formAxis(kind, buckets),
      yAxis: {
        type: 'value', max: y.max, interval: y.interval, minInterval: 1,
        splitLine: { lineStyle: { color: '#F2EEE5' } },
        axisLabel: { fontSize: 7.6, fontWeight: 800, color: '#9DB0A7' }
      },
      series: [{
        type: 'bar', barMaxWidth: 20, barCategoryGap: '34%',
        data: vals.map(function (v, i) {
          return {
            value: v,
            itemStyle: {
              color: i === vals.length - 1 ? '#0F9B7F' : '#9BD9C6',
              borderRadius: [4, 4, 0, 0]
            }
          };
        }),
        label: {
          show: buckets.length <= 14, position: 'top', distance: 2,
          fontSize: 7.8, fontWeight: 900, color: '#5A7770',
          formatter: function (o) { return o.value ? Number(o.value).toLocaleString('en-US') : ''; }
        }
      }]
    };
  }

  /* 지역 카드 한 장 = 지역 1곳의 막대. Y축은 그 카드에 지금 고른 기간의 실제 최댓값에 맞춰 다시 잡는다. */
  function formRegionCardOption(r, p, kind) {
    var buckets = p.buckets;
    var vals = (p.series[r.key] || buckets.map(function () { return 0; }));
    var y = niceAxis(Math.max(0, Math.max.apply(null, vals)));
    var psum = Number(p['sum'] || 0);
    return {
      animationDuration: 620,
      grid: { left: 2, right: 8, top: 17, bottom: 2, containLabel: true },
      tooltip: Object.assign({}, TOOLTIP, {
        trigger: 'axis', axisPointer: { type: 'shadow' },
        formatter: function (ps) {
          var b = buckets[ps[0].dataIndex], v = ps[0].value || 0;
          var pc = (psum && v) ? Math.round(v * 1000 / psum) / 10 + '%' : '';
          return '<b>' + esc(b.full) + '</b><br>' + esc(r.name) + ' <b>' + v + '건</b>' + (pc ? ' · 기간의 ' + pc : '');
        }
      }),
      xAxis: formAxis(kind, buckets),
      yAxis: brackety(y),
      series: [{
        type: 'bar', barMaxWidth: 18, barCategoryGap: '36%',
        data: vals.map(function (v, i) {
          return {
            value: v,
            itemStyle: {
              color: r.color,
              opacity: i === vals.length - 1 ? 1 : 0.42,
              borderRadius: [4, 4, 0, 0]
            }
          };
        }),
        label: {
          show: true, position: 'top', distance: 2,
          fontSize: 7.6, fontWeight: 900, color: '#5A7770',
          formatter: function (o) { return o.value ? Number(o.value).toLocaleString('en-US') : ''; }
        }
      }]
    };
  }

  function brackety(y) {
    return {
      type: 'value', max: y.max, interval: y.interval, minInterval: 1,
      splitLine: { lineStyle: { color: 'rgba(122,146,136,.16)' } },
      axisLabel: { fontSize: 7.4, fontWeight: 800, color: '#9DB0A7' }
    };
  }

  function setSeg(scope, kind) {
    var box = el('fseg-' + scope);
    if (!box) return;
    Array.prototype.forEach.call(box.querySelectorAll('[data-fp]'), function (b) {
      var p = String(b.getAttribute('data-fp') || '').split(':');
      b.classList.toggle('on', p[p.length - 1] === kind);
    });
  }

  function paintForm() {
    var f = formData(); if (!f) return;
    if (!window.echarts || !tabOpen('realestate')) return;
    var pAll = f.periods[FST.all] || f.periods.day;
    var comma = function (v) { return Number(v || 0).toLocaleString('en-US'); };
    var rangeAll = el('fall-range');
    if (rangeAll) rangeAll.textContent = pAll.span + ' · 합 ' + comma(pAll['sum']) + '건' + (pAll.src === 'fy24' ? ' · 관리시트' : '');

    // ① 전체: 일별은 기존 14일 스트립, 주/월/연은 차트
    setSeg('all', FST.all);
    var dayPane = el('fv-all-day'), chartPane = el('fv-all-chart');
    if (dayPane && chartPane) {
      var isDay = FST.all === 'day';
      dayPane.classList.toggle('mx-hide', !isDay);
      chartPane.classList.toggle('mx-hide', isDay);
      if (!isDay) {
        var ca = chart('mx-form-all');
        if (ca) ca.setOption(formAllOption(pAll, FST.all), true);
      }
    }

    // ② 지역별: 지역마다 독립 카드 · 독립 기간 탭 · 그 기간에 맞는 Y축
    (f.regions || []).forEach(function (r) {
      var kind = FST.regions[r.key] || 'day';
      var p = f.periods[kind] || f.periods.day;
      setSeg('r-' + r.key, kind);
      var rsum = (p.series[r.key] || []).reduce(function (a, v) { return a + (v || 0); }, 0);
      var box = el('freg-range-' + r.key);
      if (box) box.textContent = p.span + ' · 합 ' + comma(rsum) + '건' + (p.src === 'fy24' ? ' · 관리시트' : '');
      // 카드 머리말의 '누적 N건(%)' 은 설문지 응답 전체 기준 — 월별·분기별·연도별 탭에서는 그 기간 합·비율로 바꾼다.
      var sumEl = el('freg-sum-' + r.key);
      if (sumEl) {
        if (kind === 'month' || kind === 'quarter' || kind === 'year') {
          var psum = Number(p['sum'] || 0);
          var pc = psum ? Math.round(rsum * 1000 / psum) / 10 : 0;
          sumEl.textContent = '기간 ' + comma(rsum) + '건 (' + pc + '%)';
        } else {
          sumEl.textContent = sumEl.getAttribute('data-cum') || ('누적 ' + comma(r.total) + '건 (' + r.share + '%)');
        }
      }
      var cr = chart('mx-form-r-' + r.key);
      if (cr) cr.setOption(formRegionCardOption(r, p, kind), true);
    });
  }

  function formBind() {
    if (formBind.done) return;
    formBind.done = true;
    document.addEventListener('click', function (e) {
      var t = e.target;
      if (!t || !t.closest) return;
      var seg = t.closest('[data-fp]');
      if (seg) {
        var parts = String(seg.getAttribute('data-fp') || '').split(':');
        if (parts[0] === 'all') FST.all = parts[1];
        else if (parts[0] === 'r' && parts[1]) FST.regions[parts[1]] = parts[2];
        try { paintForm(); } catch (err) {}
      }
    }, false);
  }

  /* ───────── 멤버별 성약률: 멤버 카드마다 [지역별 | 월별 | 연도별] ─────────
     탭 순서·기본값은 지역별(사용자 지시 2026-12-05). 카드마다 탭 상태를 따로 기억하고(멤버 이름 기준), 숨은 탭에서는 그리지 않는다.
     세로축은 남은 항목의 최댓값에 맞춰 0~80%처럼 다시 잡는다(100% 상한) — 100%·0% 막대는 그리지 않는다.
     연도별은 회계연도(12/1~익년 11/30) — 막대 라벨은 FY2025, 툴팁에 기간(2024.12~2025.11)을 적는다(설문 추이와 같은 기준).
     누적·지역별·월별도 같은 24/12 이후 대상이다(24/11 이전 95건은 집계에서 빠짐, 세나님 지시 2026-12-08 01:13). */
  var CVT = {};
  var CVK = { year: 'years', month: 'months', region: 'regions' };

  function convMembers() {
    var d = D(); if (!d) return [];
    var c = (d.real_estate || {}).staff_conversion || {};
    var ms = c.members || [];
    // 퇴사자(04 ジウォン·06 天)는 이름 뒤에 (퇴사)를 붙이고 카드 맨 아래로 내린다(사용자 지시 2026-12-05).
    // index.html의 카드 렌더와 같은 순서를 써야 카드 i와 차트 i가 맞는다.
    var left = function (n) { return /ジウォン|天/.test(String(n || '')); };
    return ms.map(function (m) {
      return left(m.name) ? Object.assign({}, m, { name: m.name + ' (퇴사)' }) : m;
    }).sort(function (a, b) {
      return (left(a.name) ? 1 : 0) - (left(b.name) ? 1 : 0);
    });
  }

  function cvPctTxt(v) {
    var n = Number(v) || 0;
    return (Math.abs(n - Math.round(n)) < 0.05 ? String(Math.round(n)) : n.toFixed(1)) + '%';
  }

  function cvSetSeg(i, kind) {
    var box = el('cvseg-' + i);
    if (!box) return;
    Array.prototype.forEach.call(box.querySelectorAll('[data-cv]'), function (b) {
      var p = String(b.getAttribute('data-cv') || '').split(':');
      b.classList.toggle('on', p[p.length - 1] === kind);
    });
  }

  // 지역별 차트는 5대 지역만 — 5대 밖(교토·카나가와·효고·공란 등)을 묶은 '기타'는 그리지 않는다(사용자 지시 2026-12-05).
  var CV_ETC = '기타';

  /* 멤버별 매출 표기(2026-12-18): 카드 머리는 원단위, 탭 아래 칸은 '¥1,338만'처럼 줄여 쓴다.
     비공개 모드에서는 ¥가 붙은 글자를 mint-privacy 가 알아서 가린다. */
  function cvMoneyShort(n) {
    var v = Math.round(Number(n) || 0);
    if (!v) return '—';
    var sign = v < 0 ? '-' : '';
    v = Math.abs(v);
    if (v >= 100000000) {
      var eok = v / 100000000;
      return sign + '¥' + (eok >= 10 ? String(Math.round(eok)) : eok.toFixed(2).replace(/\.?0+$/, '')) + '억';
    }
    if (v >= 10000) return sign + '¥' + Math.round(v / 10000).toLocaleString('en-US') + '만';
    return sign + '¥' + v.toLocaleString('en-US');
  }

  /* 탭(지역·월·연도)마다 그 기준의 매출을 막대 아래 칸으로 붙인다.
     차트는 성약률이 0%·100%인 항목을 빼지만, 매출은 빠지면 안 되므로 '배정이 있는 항목' 전부를 보여준다.
     매출이 차트(함께·매출 모드)에 그려질 때는 같은 숫자가 두 번 보이지 않도록 이 칸은 숨긴다.
     성약률 모드(차트에 매출이 없을 때)에만 다시 보여준다. */
  function paintConvRev(i, m, kind, mode) {
    var node = el('cvrv-' + i);
    if (!node) return;
    if (mode && mode !== 'rate') { node.style.display = 'none'; node.innerHTML = ''; return; }
    node.style.display = '';
    var rv = m.revenue;
    if (!rv) { node.innerHTML = ''; return; }
    // 지역 탭도 '기타'를 남긴다 — 성약률 막대는 5대 지역만 그리지만(2026-12-05 지시),
    // 매출은 기타(교토·효고·공란 등)까지 더해야 누적 매출·합계가 맞는다.
    var list = (m[CVK[kind]] || []).filter(function (b) {
      return (Number(b.total) || 0) > 0 || (Number(b.revenue) || 0) > 0;
    });
    if (!list.length) { node.innerHTML = ''; return; }
    var sum = list.reduce(function (a, b) { return a + (Number(b.revenue) || 0); }, 0);
    var sumLbl = kind === 'month' ? '최근 12개월 합계' : '합계';
    node.innerHTML = '<div class="cv-rv-hd"><span>💰 매출</span><span>' + esc(sumLbl) + ' ' + esc(cvMoneyShort(sum)) +
      '</span></div><div class="cv-rv-grid">' + list.map(function (b) {
        var etc = kind === 'region' && String(b.label || '') === CV_ETC ? ' etc' : '';
        return '<span class="cv-rvc' + etc + '"><i>' + esc(String(b.label || '')) + '</i><b>' + esc(cvMoneyShort(b.revenue)) + '</b></span>';
      }).join('') + '</div>';
  }

  /* 차트 모드(2026-12-18): 함께(성약률 막대 + 매출 선) · 매출 · 성약률. 기본은 함께.
     세나님 요청 "매출 고마워 근데 그래프로 나오게 해줘여" — 카드를 열자마자 매출이 그래프로 보이고,
     기존 성약률 막대도 같은 화면에 남는다. 매출·성약률 모드에서는 한 가지만 크게 본다. */
  var CVM = {};
  var CVMODES = { both: 1, rev: 1, rate: 1 };

  function cvSetMode(i, mode) {
    var box = el('cvmode-' + i);
    if (!box) return;
    Array.prototype.forEach.call(box.querySelectorAll('[data-cvm]'), function (b) {
      var p = String(b.getAttribute('data-cvm') || '').split(':');
      b.classList.toggle('on', p[p.length - 1] === mode);
    });
  }

  /* 성약률 막대를 그릴 항목인지 — 배정이 있고, 0%·100%가 아니고, 지역별은 5대 지역만(기타 제외, 2026-12-05 지시). */
  function cvRateOk(b, kind) {
    if (!b) return false;
    if (kind === 'region' && String(b.label || '') === CV_ETC) return false;
    if (!(Number(b.total) > 0)) return false;
    var r = Number(b.rate);
    if (!isFinite(r)) return false;
    return r < 100 && r > 0;
  }

  function cvRevOk(b) { return !!(b && Number(b.revenue) > 0); }

  function cvBuckets(m, kind) {
    // 배정 자체가 없는 연도·월·지역은 축에 남기지 않고 통째로 뺀다 (0 항목 숨김).
    // 성약률 100%(전부 성약)와 0%(전부 실패·진행중) 항목도 축에서 아예 뺀다(사용자 지시 2026-12-05).
    // → 차트에는 '중간' 성약률만 남는다. 카드 머리의 누적 성약률은 전체 데이터 그대로.
    return (m[CVK[kind]] || []).filter(function (b) { return cvRateOk(b, kind); });
  }

  /* 매출 모드·함께 모드의 항목 고르기.
     매출은 '매출이 있는 항목'을 하나도 빠뜨리지 않는다 — 기타 지역(교토·효고·공란 등)과
     성약률 100%·0%라 성약률 막대에서는 빠지는 항목도 매출이 있으면 축에 들어간다.
     함께 모드는 두 기준의 합집합을 원래 순서 그대로 쓴다. */
  function cvRevBuckets(m, kind) {
    return (m[CVK[kind]] || []).filter(cvRevOk);
  }

  function cvBothBuckets(m, kind) {
    return (m[CVK[kind]] || []).filter(function (b) { return cvRateOk(b, kind) || cvRevOk(b); });
  }

  function cvPicked(m, kind, mode) {
    if (mode === 'rate') return cvBuckets(m, kind);
    if (mode === 'rev') return cvRevBuckets(m, kind);
    return cvBothBuckets(m, kind);
  }

  /* 성약률 세로축: 남은 항목의 최댓값에서 0부터 깔끔한 % 눈금을 다시 잡는다(상한 100%).
     예) 최대 69.2% → 0~75%(25씩) · 57.1% → 0~75% · 33.3% → 0~40% · 12.5% → 0~15% · 4% → 0~5%. */
  function cvAxis(maxRate) {
    var top = Math.min(100, Math.max(0.1, Number(maxRate) || 0));
    var target = top * 1.08;                     // 막대 위 % 라벨 자리
    if (target > 100) return { max: 100, interval: 25 };   // 93% 이상은 0~100% 그대로
    var steps = [5, 10, 20, 25, 50], best = null;
    for (var i = 0; i < steps.length; i++) {
      var s = steps[i];
      var mx = Math.ceil(target / s) * s;
      var cnt = mx / s;
      if (mx > 100 || cnt < 3 || cnt > 6) continue;   // 눈금 3~6칸: 390px 폭에서 읽히는 선
      if (!best || mx < best.max || (mx === best.max && s > best.interval)) best = { max: mx, interval: s };
    }
    if (!best) {                                 // 아주 작은 값(최대 4% 등)은 5% 눈금으로
      best = { max: Math.max(5, Math.ceil(target / 5) * 5), interval: 5 };
    }
    return best;
  }

  /* 매출 세로축 눈금 글자: 1,234만 · 50만 · 5천 같은 짧은 표기. (비공개 모드가 이 축 글자를 감춘다.) */
  function cvMoneyTick(v) {
    v = Number(v) || 0;
    if (!v) return '0';
    var neg = v < 0 ? '-' : ''; v = Math.abs(v);
    if (v >= 100000000) {
      var eok = v / 100000000;
      return neg + (eok >= 10 ? String(Math.round(eok)) : String(Math.round(eok * 10) / 10)) + '억';
    }
    if (v >= 10000) return neg + Math.round(v / 10000).toLocaleString('en-US') + '만';
    if (v >= 1000) return neg + Math.round(v / 1000) + '천';
    return neg + String(Math.round(v));
  }

  /* 매출 세로축 위쪽: 최댓값의 1.22배 이상에서 깔끔한 숫자(1·1.2·1.5·2·2.5·3·4·5·6·8·10 × 10^n)로 올림.
     1.22배 여유는 막대·점 위 금액 라벨 두 줄(월별 엇갈림)이 차트 위로 잘리지 않게 남기는 자리다. */
  function cvMoneyTop(maxRev) {
    var target = Math.max(1000, (Number(maxRev) || 0) * 1.22);
    var mag = Math.pow(10, Math.floor(Math.log10(target)));
    var steps = [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10];
    for (var i = 0; i < steps.length; i++) if (mag * steps[i] >= target) return mag * steps[i];
    return mag * 10;
  }

  function cvLabels(buckets) {
    return buckets.map(function (b) { return String(b.label || ''); });
  }

  function cvXAxis(kind, labels, narrow) {
    return {
      type: 'category', data: labels,
      axisLine: { lineStyle: { color: '#E7E1D4' } }, axisTick: { show: false },
      axisLabel: {
        interval: 0, margin: 6, color: '#8AA096', fontWeight: 800,
        fontSize: kind === 'month' ? 7.2 : (kind === 'year' ? 8.4 : 7.6),
        lineHeight: 8.4,
        // 390px 폭에 12칸을 넣으면 '26/01'이 붙는다 → 첫 칸만 연도를 위에 쓰고 나머지는 월 두 자리만.
        formatter: function (v, i) {
          var s = String(v || '');
          if (kind !== 'month' || s.indexOf('/') < 0) {
            // 320px 폭에서는 지역 이름 4글자('후쿠오카'·'홋카이도')가 이웃과 붙는다 → 두 줄로 나눈다.
            if (narrow && kind === 'region' && s.length >= 4) return s.slice(0, 2) + '\n' + s.slice(2);
            return s;
          }
          var yy = s.slice(0, 2), mm = s.slice(3);
          var prev = i > 0 ? String(labels[i - 1] || '') : '';
          return (i === 0 || prev.slice(0, 2) !== yy) ? (yy + '\n' + mm) : mm;
        }
      }
    };
  }

  /* 툴팁: 어느 모드든 성약률과 매출(총액·건수·건당)을 같이 보여준다. */
  function cvTooltip(m, buckets) {
    return Object.assign({}, TOOLTIP, {
      trigger: 'axis', axisPointer: { type: 'shadow' },
      formatter: function (ps) {
        var idx = ps && ps.length ? ps[0].dataIndex : 0;
        var b = buckets[idx] || {};
        var out = '<b>' + esc(b.full || b.label || '') + ' · ' + esc(m.name) + '</b>';
        if (!(Number(b.total) > 0) && !cvRevOk(b)) return out + '<br>기록 없음';
        if (Number(b.total) > 0) {
          out += '<br>성약률 <b>' + cvPctTxt(b.rate) + '</b> (' + b.won + '/' + b.total + '건)' +
            '<br>성약 ' + b.won + ' · 실패·이탈 ' + (b.lost || 0) + (b.open ? ' · 진행중 ' + b.open + '건' : '');
        }
        if (cvRevOk(b)) {
          out += '<br>매출 <b>' + esc(yen(b.revenue)) + '</b> (' + (b.rev_cases || 0) + '건 · 건당 ' +
            esc(yen((b.rev_cases ? b.revenue / b.rev_cases : 0))) + ')';
        }
        return out;
      }
    });
  }

  function cvRateAxisObj(y) {
    return {
      type: 'value', min: 0, max: y.max, interval: y.interval,
      splitLine: { lineStyle: { color: 'rgba(122,146,136,.14)' } },
      // formatter 는 반드시 '%'가 든 문자열이어야 비공개 모드가 % 축을 그대로 둔다(mint-privacy pctAxis).
      axisLabel: { fontSize: 7.2, fontWeight: 800, color: '#9DB0A7', formatter: '{value}%' }
    };
  }

  function cvMoneyAxisObj(top, withLines) {
    return {
      type: 'value', min: 0, max: top, position: 'right', splitNumber: 3,
      axisLine: { show: false }, axisTick: { show: false },
      splitLine: withLines ? { lineStyle: { color: 'rgba(122,146,136,.14)' } } : { show: false },
      axisLabel: { fontSize: 6.8, fontWeight: 800, color: '#9DB0A7', formatter: cvMoneyTick }
    };
  }

  /* 성약률 막대 시리즈 — 성약률 모드와 함께 모드가 같이 쓴다. 함께 모드에서는 막대 위 글자를 끈다
     (같은 X 자리에 매출 금액 라벨이 서로 겹치지 않게. 비율은 % 축·툴팁·성약률 모드가 말한다). */
  function cvRateSeries(kind, col, buckets, withLabels) {
    var n = buckets.length;
    var showCnt = n <= 6;                     // 연도·지역은 막대 위에 비율과 건수를 같이
    return {
      name: '성약률', type: 'bar', yAxisIndex: 0,
      barMaxWidth: kind === 'year' ? 26 : (kind === 'region' ? 20 : 13),
      barCategoryGap: '38%',
      cursor: 'pointer',
      animationEasing: 'backOut',
      animationDelay: function (idx) { return idx * 45; },
      emphasis: { itemStyle: { shadowBlur: 14, shadowColor: 'rgba(15,155,127,.38)' } },
      data: buckets.map(function (b, i) {
        if (!cvRateOk(b, kind)) return { value: null };
        var last = kind === 'month' ? i === n - 1 : (kind === 'year' ? i === n - 1 : false);
        return {
          value: Number(b.rate) || 0,
          itemStyle: { color: col, opacity: last ? 1 : (kind === 'month' ? 0.42 : 0.78), borderRadius: [4, 4, 0, 0] }
        };
      }),
      label: {
        show: !!withLabels, position: 'top', distance: 3, fontSize: kind === 'month' ? 7.0 : 7.4, fontWeight: 900,
        color: '#3E5F55', lineHeight: 8.2,
        formatter: function (o) {
          var b = buckets[o.dataIndex] || {};
          if (!Number(b.total)) return '';                // 배정이 없는 달은 숫자를 비운다
          if (!Number(b.won) || !(Number(b.rate) > 0)) return '';   // 성약 0건(0%)은 0% 라벨을 찍지 않는다
          return showCnt ? (cvPctTxt(b.rate) + '\n' + b.won + '/' + b.total) : cvPctTxt(b.rate);
        }
      }
    };
  }

  /* 매출 막대 위 금액 라벨. 12칸 월별처럼 촘촘할 때는 홀수 칸 라벨을 한 줄 위로 올려 엇갈리게 적는다. */
  function cvMoneyLabel(kind, buckets, many) {
    return {
      show: true, position: 'top', distance: 2,
      fontSize: many ? 6.8 : (kind === 'region' ? 7.4 : 8.2), fontWeight: 900,
      color: '#33564D', lineHeight: 7.4,
      textBorderColor: 'rgba(255,255,255,.95)', textBorderWidth: 2,
      formatter: function (o) {
        var b = buckets[o.dataIndex] || {};
        var v = Number(b.revenue) || 0;
        if (!v) return '';
        return (many && o.dataIndex % 2 === 1 ? '\n' : '') + cvMoneyShort(v);
      }
    };
  }

  /* ① 성약률 모드 — 기존 그대로: 성약률 막대만, 막대 위에 비율·건수 */
  function convRateOption(m, kind, col, buckets, narrow) {
    var labels = cvLabels(buckets);
    var y = cvAxis(Math.max.apply(null, buckets.map(function (b) { return cvRateOk(b, kind) ? (Number(b.rate) || 0) : 0; }).concat([0])));
    return {
      animationDuration: 640,
      grid: { left: 2, right: 8, top: 24, bottom: 2, containLabel: true },
      tooltip: cvTooltip(m, buckets),
      xAxis: cvXAxis(kind, labels, narrow),
      yAxis: cvRateAxisObj(y),
      series: [cvRateSeries(kind, col, buckets, true)]
    };
  }

  /* ② 매출 모드 — 매출 막대 + 금액 라벨 + 오른쪽 매출 축 */
  function convRevOption(m, kind, col, buckets, narrow) {
    var n = buckets.length;
    var many = n >= 10;
    var labels = cvLabels(buckets);
    var maxRev = Math.max.apply(null, buckets.map(function (b) { return Number(b.revenue) || 0; }).concat([0]));
    var cur = (kind === 'month' && m.months && m.months.length) ? String(m.months[m.months.length - 1].label || '') : '';
    return {
      animationDuration: 680,
      grid: { left: 2, right: 4, top: many ? 28 : 24, bottom: 2, containLabel: true },
      tooltip: cvTooltip(m, buckets),
      xAxis: cvXAxis(kind, labels, narrow),
      yAxis: cvMoneyAxisObj(cvMoneyTop(maxRev), true),
      series: [{
        name: '매출', type: 'bar',
        barMaxWidth: kind === 'year' ? 30 : (kind === 'region' ? 24 : 15),
        barCategoryGap: many ? '30%' : '40%',
        cursor: 'pointer',
        animationEasing: 'backOut',
        animationDelay: function (idx) { return idx * 42; },
        emphasis: { itemStyle: { shadowBlur: 14, shadowColor: 'rgba(15,155,127,.38)' } },
        data: buckets.map(function (b) {
          var isCur = kind === 'month' && String(b.label || '') === cur;
          return {
            value: Number(b.revenue) || 0,
            itemStyle: { color: col, opacity: (cur && !isCur) ? 0.58 : 0.92, borderRadius: [4, 4, 0, 0] }
          };
        }),
        label: cvMoneyLabel(kind, buckets, many)
      }]
    };
  }

  /* ③ 함께 모드 — 성약률 막대(왼쪽 % 축) + 매출 선·점(오른쪽 ¥ 축, 점 위 금액 라벨) */
  function convBothOption(m, kind, col, buckets, narrow) {
    var n = buckets.length;
    var many = n >= 10;
    var labels = cvLabels(buckets);
    var maxRate = Math.max.apply(null, buckets.map(function (b) { return cvRateOk(b, kind) ? (Number(b.rate) || 0) : 0; }).concat([0]));
    var maxRev = Math.max.apply(null, buckets.map(function (b) { return Number(b.revenue) || 0; }).concat([0]));
    return {
      animationDuration: 680,
      grid: { left: 2, right: 4, top: many ? 34 : 26, bottom: 2, containLabel: true },
      tooltip: cvTooltip(m, buckets),
      xAxis: cvXAxis(kind, labels, narrow),
      yAxis: [cvRateAxisObj(cvAxis(maxRate)), cvMoneyAxisObj(cvMoneyTop(maxRev), false)],
      series: [
        cvRateSeries(kind, col, buckets, false),
        {
          name: '매출', type: 'line', yAxisIndex: 1,
          data: buckets.map(function (b) { var v = Number(b.revenue) || 0; return v > 0 ? v : null; }),
          showSymbol: true, symbol: 'circle', symbolSize: many ? 5 : 6.5,
          connectNulls: false,
          lineStyle: { width: 2, color: '#1B4D43', cap: 'round' },
          itemStyle: { color: '#1B4D43', borderColor: '#FFFFFF', borderWidth: 1.2 },
          emphasis: { scale: 1.5, itemStyle: { shadowBlur: 10, shadowColor: 'rgba(18,59,51,.35)' } },
          cursor: 'pointer',
          animationDuration: 760,
          animationDelay: function (idx) { return idx * 45 + 120; },
          label: Object.assign(cvMoneyLabel(kind, buckets, many), { distance: 4, color: '#123B33' })
        }
      ]
    };
  }

  function convOption(m, kind, col, mode, buckets, narrow) {
    mode = CVMODES[mode] ? mode : 'both';
    buckets = buckets || cvPicked(m, kind, mode);
    var hasRate = buckets.some(function (b) { return cvRateOk(b, kind); });
    var hasRev = buckets.some(cvRevOk);
    if (mode === 'both') {
      if (hasRate && hasRev) return convBothOption(m, kind, col, buckets, narrow);
      if (hasRev) return convRevOption(m, kind, col, buckets, narrow);
      return convRateOption(m, kind, col, buckets, narrow);
    }
    if (mode === 'rev' && hasRev) return convRevOption(m, kind, col, buckets, narrow);
    return convRateOption(m, kind, col, buckets, narrow);
  }

  function paintConvOne(i) {
    var ms = convMembers();
    var m = ms[i];
    if (!m) return;
    var kind = CVT[m.name] || 'region';
    if (!CVK[kind]) kind = 'region';
    var mode = CVMODES[CVM[m.name]] ? CVM[m.name] : 'both';
    cvSetSeg(i, kind);
    cvSetMode(i, mode);
    try { paintConvRev(i, m, kind, mode); } catch (err) {}
    var card = el('cvcard-' + i);
    var col = (card && card.style.getPropertyValue('--cv-ln')) || '#0F9B7F';
    var node = chartEl('mx-cv-' + i);
    var buckets = cvPicked(m, kind, mode);
    if (node) node.style.height = (mode === 'rate' ? 152 : 178) + 'px';
    if (!buckets.length && node) {                        // 남는 항목이 없으면 차트 대신 안내 문구만
      if (window.echarts) {
        var old = window.echarts.getInstanceByDom(node);
        if (old) { try { old.dispose(); } catch (err) {} }
      }
      delete G.charts['mx-cv-' + i];
      node.innerHTML = '<div class="mx-empty" style="padding:52px 12px;">데이터 없음</div>';
      return;
    }
    if (node) {
      var ph = node.querySelector('.mx-empty');
      if (ph) node.removeChild(ph);                    // 지난번 안내 문구가 남아 있으면 지운다
    }
    var ch = chart('mx-cv-' + i);
    if (ch) {
      try { ch.resize(); } catch (err) {}              // 모드마다 차트 높이가 달라진다
      var narrow = !!(node && node.clientWidth && node.clientWidth < 272);   // 320px 폭 카드
      ch.setOption(convOption(m, kind, col.trim(), mode, buckets, narrow), true);
    }
  }

  function paintConv() {
    var ms = convMembers();
    if (!ms.length) return;
    if (!window.echarts || !tabOpen('realestate')) return;
    disposeCharts();
    for (var i = 0; i < ms.length; i++) paintConvOne(i);
  }

  function convBind() {
    if (convBind.done) return;
    convBind.done = true;
    document.addEventListener('click', function (e) {
      var t = e.target;
      if (!t || !t.closest) return;
      var modeSeg = t.closest('[data-cvm]');
      if (modeSeg) {
        var q = String(modeSeg.getAttribute('data-cvm') || '').split(':');
        var mi = Number(q[0]), md = q[1];
        var mm = convMembers()[mi];
        if (!mm || !CVMODES[md]) return;
        CVM[mm.name] = md;
        try { paintConvOne(mi); } catch (err) { console.warn('[mint] conv', err); }
        return;
      }
      var seg = t.closest('[data-cv]');
      if (!seg) return;
      var p = String(seg.getAttribute('data-cv') || '').split(':');
      var i = Number(p[0]), kind = p[1];
      var m = convMembers()[i];
      if (!m || !CVK[kind]) return;
      CVT[m.name] = kind;
      try { paintConvOne(i); } catch (err) { console.warn('[mint] conv', err); }
    }, false);
  }

  /* ──── 💰 매출 추이: 월별 | 분기별 | 연도별 ────
     카드와 탭·요약 칩은 index.html 이 그린다(차트가 늦게 떠도 숫자는 먼저 보이게).
     여기서는 탭 상태만 기억하고(RVT, 5분 갱신으로 HTML이 다시 그려져도 유지), 차트·요약·기간 표기를 채운다.
     진행 중인 당월·당분기·당회계연도는 진한 에메랄드로 강조한다. */
  var RVT = 'month';
  var RVK = { month: '월별', quarter: '분기별', year: '연도별' };

  function revpData() {
    var d = D(); if (!d) return null;
    var rp = (d.real_estate || {}).rev_periods;
    if (!rp || !rp.month || !(rp.month.buckets || []).length) return null;
    return rp;
  }

  function wonShort(v) {
    var n = Math.round(Number(v) || 0);
    if (!n) return '';
    if (n >= 100000000) {
      var e = n / 100000000;
      return (e >= 10 ? String(Math.round(e)) : String(Math.round(e * 100) / 100)) + '억';
    }
    if (n >= 10000) return Math.round(n / 10000) + '만';
    return Math.round(n / 1000) + '천';
  }
  function wonFull(v) { return '¥' + Math.round(Number(v) || 0).toLocaleString('en-US'); }

  /* 눈금 글자는 달지 않는다(막대 위 금액 라벨·요약 칩이 값을 말한다) — 세로축은 탭 데이터의
     최댓값에 맞춰 0부터 다시 잡는다. 12개 막대가 좁은 폭을 다 쓰도록 축 폭을 아낀다. */
  function revpMax(maxVal) {
    return maxVal > 0 ? Math.ceil(maxVal * 1.14) : 5;
  }

  function revpOption(p) {
    var bs = p.buckets || [];
    var many = bs.length >= 10;                        // 월별 12개만 라벨을 작게·한 칸 건너 표기(분기 9개·연도 3개는 전부 적는다)
    var vals = bs.map(function (b) { return b.revenue || 0; });
    var ymax = revpMax(Math.max.apply(null, vals.concat([0])));
    var fs = many ? 7.4 : 8.6;
    // 12칸에서는 한 칸 건너서 적되, 마지막(당월)은 꼭 남기고 바로 앞 라벨은 뺀다(둘이 붙는 것 방지).
    var xShown = {};
    bs.forEach(function (b, i) { if (i % 2 === 0) xShown[i] = 1; });
    if (bs.length) {
      xShown[bs.length - 1] = 1;
      if (bs.length % 2 === 0) delete xShown[bs.length - 2];
    }
    return {
      animationDuration: 620,
      animationDurationUpdate: 460,
      animationEasingUpdate: 'cubicOut',
      grid: { left: 4, right: 6, top: 20, bottom: 2, containLabel: true },
      tooltip: Object.assign({}, TOOLTIP, {
        trigger: 'axis', axisPointer: { type: 'shadow' },
        formatter: function (ps) {
          var i = ps[0].dataIndex, b = bs[i] || {};
          return '<b>' + esc(b.full || b.label || '') + '</b>' +
            '<br>매출 <b>' + wonFull(b.revenue) + '</b>' +
            '<br>확정 <b>' + (b.cases || 0) + '건</b> · 평균 ' + wonFull(b.avg_unit) + '/건' +
            (b.current ? '<br><span style="color:#7FE0C4;font-weight:900;">진행 중</span>' : '');
        }
      }),
      xAxis: {
        type: 'category',
        data: bs.map(function (b) { return b.label; }),
        axisLine: { lineStyle: { color: '#E7E1D4' } },
        axisTick: { show: false },
        axisLabel: {
          // 월별 12칸은 라벨이 붙으므로 한 칸씩 건너서 적되 마지막(당월)은 꼭 남긴다.
          // 분기 라벨(FY25Q1)은 두 줄로 나눠 이웃과 겹치지 않게 한다.
          fontSize: fs, fontWeight: 900, color: '#8AA096', margin: 6, lineHeight: 9,
          interval: many ? function (i) { return !!xShown[i]; } : 0,
          formatter: function (v, i) {
            var b = bs[i] || {};
            var t = p.key === 'quarter' ? String(v).replace('Q', '\nQ') : v;
            return b.current ? '{now|' + t + '}' : t;
          },
          rich: { now: { color: '#0A6F5B', fontWeight: 900, fontSize: fs, lineHeight: 9 } }
        }
      },
      yAxis: {
        type: 'value', max: ymax, min: 0,
        axisLine: { show: false }, axisTick: { show: false }, axisLabel: { show: false },
        splitLine: { show: false }
      },
      series: [{
        type: 'bar', barMaxWidth: many ? 16 : 30, barCategoryGap: many ? '26%' : '40%',
        cursor: 'pointer',
        animationEasing: 'backOut',
        animationDelay: function (idx) { return idx * 42; },
        emphasis: { itemStyle: { shadowBlur: 16, shadowColor: 'rgba(15,155,127,.45)' } },
        data: bs.map(function (b) {
          var cur = !!b.current;
          return {
            value: b.revenue || 0,
            itemStyle: {
              color: cur
                ? new window.echarts.graphic.LinearGradient(0, 0, 0, 1, [
                    { offset: 0, color: '#2FB798' }, { offset: 1, color: '#0B7C64' }])
                : new window.echarts.graphic.LinearGradient(0, 0, 0, 1, [
                    { offset: 0, color: '#CDEDE3' }, { offset: 1, color: '#9AD8C6' }]),
              borderRadius: [5, 5, 0, 0],
              shadowBlur: cur ? 9 : 0, shadowColor: 'rgba(15,155,127,.30)'
            }
          };
        }),
        label: {
          show: true, position: 'top', distance: 1,
          fontSize: many ? 7.2 : 8.4, fontWeight: 900,
          color: '#55726A',
          formatter: function (o) {
            var b = bs[o.dataIndex] || {};
            return wonShort(b.revenue);
          },
          rich: {}
        }
      }]
    };
  }

  function revpKpis(p) {
    var box = el('revp-kpis');
    if (!box || !p) return;
    box.innerHTML =
      '<div class="revp-kpi"><span>총 매출</span><b>' + wonFull(p.sum_revenue) + '</b></div>' +
      '<div class="revp-kpi"><span>확정 건수</span><b>' + Number(p.sum_cases || 0).toLocaleString('en-US') + '<small>건</small></b></div>' +
      '<div class="revp-kpi"><span>평균 단가</span><b>' + wonFull(p.avg_unit) + '<small>/건</small></b></div>';
  }

  function paintRevPeriod() {
    var rp = revpData();
    if (!rp) return;
    var kind = RVK[RVT] ? RVT : 'month';
    var p = rp[kind] || rp.month;
    var seg = el('revp-seg');
    if (seg) {
      Array.prototype.forEach.call(seg.querySelectorAll('[data-rp]'), function (b) {
        b.classList.toggle('on', b.getAttribute('data-rp') === kind);
      });
    }
    var rng = el('revp-range');
    if (rng) rng.textContent = p.span || '';
    var lg = el('revp-legend');
    if (lg && p.note) lg.textContent = p.note;
    revpKpis(p);
    if (!window.echarts || !tabOpen('realestate')) return;
    var fb = el('revp-fallback');
    if (fb) fb.classList.add('mx-hide');            // 차트가 그려지면 막대 목록은 숨긴다
    var node = el('mx-re-period');
    if (node) node.style.height = '186px';          // 그릴 수 있을 때만 높이를 준다(차트가 없을 때 빈 공간 방지)
    var ch = chart('mx-re-period');
    if (!ch) return;
    var opt = revpOption(p);
    if (!ch.__mxRev) { ch.setOption(opt, true); ch.__mxRev = kind; }
    else { ch.setOption(opt, false); ch.__mxRev = kind; }   // 탭 전환은 기존 막대에서 부드럽게 이어 그린다
  }

  function revpBind() {
    if (revpBind.done) return;
    revpBind.done = true;
    document.addEventListener('click', function (e) {
      var t = e.target;
      if (!t || !t.closest) return;
      var b = t.closest('[data-rp]');
      if (!b) return;
      var k = b.getAttribute('data-rp');
      if (!RVK[k]) return;
      RVT = k;
      try { paintRevPeriod(); } catch (err) { console.warn('[mint] revp', err); }
    }, false);
  }

  function paintRealEstate() {
    var d = D(); if (!d) return;
    if (!window.echarts || !tabOpen('realestate')) { G.reDirty = true; return; }
    G.reDirty = false;

    /* 민트부동산 실적 차트 */
    var reb = el('real-estate-board');
    if (reb && !reb.dataset.mxPainted) {
      var re = d.real_estate || {};
      // ① 매출 추이 (월별·분기별·연도별) — 카드 골격은 index.html
      try { paintRevPeriod(); } catch (e0) { console.warn('[mint] revp', e0); }
      // 담당자별 매출: 당월 + 과거 2개월을 달마다 묶어 나란히 비교한다.
      var smRaw = (re.staff_months && re.staff_months.length)
        ? re.staff_months
        : [{ month: re.staff_month || '', staff: re.staff || [] }];
      var sm = smRaw.filter(function (m) { return (m.staff || []).length; });
      var smTotal = {};
      sm.forEach(function (m) {
        (m.staff || []).forEach(function (s) { smTotal[s.name] = (smTotal[s.name] || 0) + (s.revenue || 0); });
      });
      var staffNames = Object.keys(smTotal).sort(function (a, b) { return smTotal[b] - smTotal[a]; });
      var stBlock = el('re-staff-block');
      if (stBlock && !stBlock.dataset.mxDone && staffNames.length) {
        stBlock.dataset.mxDone = '1';
        var smLabels = sm.map(function (m) { return String(m.month || ''); });
        stBlock.outerHTML =
          '<div class="mx-chart-card">' +
            '<div class="mx-chart-hd"><b>👥 담당자별 매출</b><span>' + esc(smLabels[0] || '') + '~' + esc(smLabels[smLabels.length - 1] || '') + ' · ' + sm.length + '개월 비교</span></div>' +
            '<div id="mx-re-staff" class="mx-chart" data-pm-money="1" style="height:262px;"></div>' +
            '<div class="mx-note" id="mx-re-staff-note" style="margin-top:2px;"></div>' +
          '</div>';
      }
      var reStaff = chart('mx-re-staff');
      if (reStaff && staffNames.length) {
        var smColors = ['#CBE3DA', '#6FC7AD', '#0F9B7F', '#0284C7', '#C89A4B'];
        var smColor = function (i) { return smColors[Math.min(i, smColors.length - 1)]; };
        var shortWon = function (v) { return v >= 10000 ? Math.round(v / 10000) + '만' : (v ? Math.round(v / 1000) + '천' : ''); };
        var seriesOf = function (m, i) {
          var byName = {};
          (m.staff || []).forEach(function (s) { byName[s.name] = s; });
          var last = i === sm.length - 1;
          return {
            name: String(m.month || ''),
            type: 'bar',
            barMaxWidth: 13,
            barGap: '22%',
            data: staffNames.map(function (n) {
              var s = byName[n] || {};
              return { value: s.revenue || 0, cases: s.cases || 0 };
            }),
            itemStyle: { color: smColor(i), borderRadius: [4, 4, 0, 0] },
            cursor: 'pointer',
            emphasis: { itemStyle: { shadowBlur: 12, shadowColor: 'rgba(15,155,127,.38)' } },
            // 세 달 금액을 모두 막대 위에 적는다. 당월은 진하게, 지난달은 연한 회색.
            label: {
              show: true, position: 'top', distance: 2,
              fontSize: last ? 7.4 : 6.6, fontWeight: 900,
              color: last ? '#0A6F5B' : '#7B948B',
              textBorderColor: 'rgba(255,255,255,.95)', textBorderWidth: 2,
              formatter: function (p) { return p.value ? shortWon(p.value) : ''; }
            }
          };
        };
        reStaff.setOption({
          animationDuration: 800,
          grid: { left: 6, right: 10, top: 40, bottom: 6, containLabel: true },
          legend: {
            show: sm.length > 1, top: 0, left: 'center', itemWidth: 9, itemHeight: 8, itemGap: 12,
            textStyle: { fontSize: 9, fontWeight: 800, color: '#4F6B61' }
          },
          tooltip: Object.assign({}, TOOLTIP, {
            trigger: 'axis', axisPointer: { type: 'shadow' },
            formatter: function (ps) {
              var name = ps[0].axisValue, out = '<b>' + esc(name) + '</b>';
              ps.forEach(function (p) {
                out += '<br>' + esc(p.seriesName) + ' ' + yen(p.value) + ' · ' + (p.data.cases || 0) + '건';
              });
              return out;
            }
          }),
          xAxis: Object.assign({}, AXIS, {
            type: 'category', data: staffNames,
            // 이름이 길면 두 줄로 나눠 이옷 이름과 겹치지 않게 한다 (예: '08チウォン' → '08 / チウォン')
            axisLabel: {
              fontSize: 8.6, fontWeight: 900, color: '#33564D', interval: 0, rotate: 0, margin: 6, lineHeight: 10,
              formatter: function (v) {
                var s = String(v == null ? '' : v);
                var parts = s.split(/\s+/);
                if (parts.length > 1) return parts[0] + '\n' + parts.slice(1).join(' ');
                return s.length > 3 ? s.slice(0, 2) + '\n' + s.slice(2) : s;
              }
            }
          }),
          yAxis: {
            type: 'value', splitLine: { lineStyle: { color: '#F2EEE5' } },
            axisLabel: { fontSize: 8, fontWeight: 800, color: '#8AA096', formatter: function (v) { return v >= 1000000 ? (v / 1000000).toFixed(1) + 'M' : Math.round(v / 1000) + 'k'; } }
          },
          series: sm.map(seriesOf)
        }, true);
        var smNote = el('mx-re-staff-note');
        if (smNote) {
          smNote.innerHTML = sm.map(function (m, i) {
            return '<span style="color:' + (i === sm.length - 1 ? '#0A6F5B' : '#8AA096') + ';font-weight:900;">' + esc(m.month || '') + ' ' + shortWon(m.revenue || 0) + ' · ' + (m.rev_cases || 0) + '건</span>';
          }).join('<span style="color:#D8D2C4;"> | </span>') + (sm.length && sm[sm.length - 1].current ? '<br>당월은 진행분(오늘까지 입력된 건)' : '');
        }
        var curChips = el('re-cur-chips');
        if (curChips) curChips.style.display = 'none';
      }
    }
    if (reb) reb.dataset.mxPainted = '1';
    try { paintForm(); } catch (e) { console.warn('[mint] form', e); }
    try { paintConv(); } catch (e) { console.warn('[mint] conv', e); }
    runCountUp();
  }

  /* ───────── 🏥 개호사업부 탭 ─────────
     데이터는 office-sync 가 DATA.homecare_board 로 내려 준다(統計照合 · 請求データ · 月別集計 · 訪問介護利用者).
     화면은 전체 → 개별 위계: ① 상단 요약 ② 입금월 추이 + 신청·부담·예정·실입금 표 ③ 매출 분석 ④ 이용자별 매출
     ⑤ 이용자 파이프라인·분포 ⑥ 입금월별 상세. 숫자는 시트 값만 쓰고, 비어 있으면 비었다고 적는다. */
  function hcDate(s) {
    var m = String(s || '').match(/^(\d{4})-(\d{2})-(\d{2})$/);
    return m ? (m[1] + '.' + m[2] + '.' + m[3]) : '';
  }
  function hcShort(s) {
    var m = String(s || '').match(/^(\d{4})-(\d{2})-(\d{2})$/);
    return m ? (m[2] + '/' + m[3]) : '–';
  }
  function hcPct(v) {
    var n = Number(v);
    if (!isFinite(n)) return '–';
    return (Math.abs(n - Math.round(n)) < 0.05 ? String(Math.round(n)) : n.toFixed(1)) + '%';
  }
  function hcBar(pct, cls) {
    var w = Math.max(0, Math.min(100, Number(pct) || 0));
    return '<div class="hc-bar"><i class="' + (cls || '') + '" style="width:' + w + '%"></i></div>';
  }
  /* 이번 달 입금 기준 — 入金予定日이 이번 달인 利用月(예: 2026-12 → 2026/09, 12/14 입금).
     入金予定日이 없으면 이번 달-3개월 利用月, 그것도 없으면 최신 利用月로 폴백한다.
     표시 금액은 실입금(入金額)이 있으면 그 값, 아직이면 給付費請求額(benefit)이다. */
  function hcDepositBasis(hc) {
    var months = (hc && hc.months) || [];
    var now = new Date();
    var ym = now.getFullYear() + '-' + (now.getMonth() + 1 < 10 ? '0' : '') + (now.getMonth() + 1);
    var srv = (hc && hc.deposit_basis) || null;
    var target = null, source = 'pay_due';
    if (srv && srv.month === ym && srv.key) {
      target = months.filter(function (m) { return m.key === srv.key; })[0] || null;
      source = srv.source || 'pay_due';
    }
    if (!target) {
      for (var i = 0; i < months.length; i++) {
        if (String((months[i].deposit || {}).date || '').slice(0, 7) === ym) { target = months[i]; break; }
      }
    }
    if (!target) {
      var pd = new Date(now.getFullYear(), now.getMonth() - 3, 1);
      var pk = pd.getFullYear() + '/' + (pd.getMonth() + 1 < 10 ? '0' : '') + (pd.getMonth() + 1);
      target = months.filter(function (m) { return m.key === pk; })[0] || null;
      source = 'fallback';
    }
    if (!target && months.length) { target = months[0]; source = 'latest'; }
    var dep = (target && target.deposit) || {};
    var actual = (dep.amount === null || dep.amount === undefined) ? null : Number(dep.amount);
    var benefit = (target && target.benefit !== undefined) ? target.benefit : null;
    return {
      month: ym, key: (target && target.key) || '', label: (target && target.label) || '',
      monthObj: target, due: dep.date || '', status: dep.status || '확인 불가', source: source,
      actual: actual, benefit: benefit, value: actual !== null ? actual : benefit,
      total_cost: (target && target.total_cost !== undefined) ? target.total_cost : null,
      returned: (dep.returned === undefined ? null : dep.returned),
      rate_pct: (dep.rate_pct === undefined ? null : dep.rate_pct),
      count: (target && target.count !== undefined) ? target.count : null,
      users: (target && target.users !== undefined) ? target.users : null,
      isActual: actual !== null
    };
  }

  function paintHomecare() {
    var d = D(); if (!d) return;
    var box = el('hc-board');
    if (!box) return;
    /* 이용자별 매출 토글(현재 달 / 누적) — 다시 그려도 선택은 유지 */
    if (!paintHomecare.hcuBound) {
      paintHomecare.hcuBound = true;
      document.addEventListener('click', function (e) {
        var t = e.target;
        var b = (t && t.closest) ? t.closest('[data-hcu]') : null;
        if (b) {
          var mode = b.getAttribute('data-hcu') === 'all' ? 'all' : 'cur';
          MX.hcUserMode = mode;
          var bx = el('hc-board');
          if (!bx) return;
          bx.querySelectorAll('[data-hcu]').forEach(function (n) {
            n.classList.toggle('on', n.getAttribute('data-hcu') === mode);
          });
          bx.querySelectorAll('[data-hcu-p]').forEach(function (n) {
            n.hidden = n.getAttribute('data-hcu-p') !== mode;
          });
          return;
        }
        var bprint = (t && t.closest) ? t.closest('#hc-btn-print-ja') : null;
        if (bprint) {
          MX.printHomecareJa();
          return;
        }
        var bper = (t && t.closest) ? t.closest('[data-hc-period]') : null;
        if (bper) {
          var per = bper.getAttribute('data-hc-period') || 'recent';
          MX.hcPeriodMode = per;
          var bx2 = el('hc-board');
          if (!bx2) return;
          bx2.querySelectorAll('[data-hc-period]').forEach(function (n) {
            n.classList.toggle('on', n.getAttribute('data-hc-period') === per);
          });
          bx2.querySelectorAll('[data-hc-p]').forEach(function (n) {
            n.hidden = n.getAttribute('data-hc-p') !== per;
          });
          if (typeof MX.paintHcChart === 'function') MX.paintHcChart(per);
        }
      }, false);
    }
    var hc = d.homecare_board || {};
    if (!hc.months && !hc.pipeline && !hc.error) {
      box.innerHTML = '<div class="hc-empty">🏥 개호사업 데이터를 아직 받지 못했어요. — 확인 불가<br><span>다음 동기화(5분) 뒤에 채워져요.</span></div>';
      return;
    }
    if (!(hc.months || []).length && !((hc.pipeline || {}).total) && hc.error) {
      box.innerHTML = '<div class="hc-empty">⚠️ 統計照合·請求データ·月別集計를 읽지 못했어요. — 확인 불가<br><span>'
        + esc(hc.error) + '</span></div>';
      return;
    }

    var months = hc.months || [];
    var byUser = hc.by_user || [];
    var an = hc.analytics || {};
    var lm = hc.latest_month || {};
    var pl = hc.pipeline || {};
    var rep = hc.monthly_report || {};
    var upd = String((d && d.updated) || '').replace(/^\d{4}-(\d{2})-(\d{2})\s*/, '$1/$2 ').replace(/\s*JST$/, '').trim();
    var total = Number(hc.total_sales) || 0;
    var cnt = Number(hc.total_count) || 0;
    var html = '';

    /* 숫자·금액 표기: 값이 없으면 0이 아니라 '–'/'확인 불가' */
    var fmt = function (n) {
      if (n === null || n === undefined || n === '') return '–';
      var v = Number(n);
      return isFinite(v) ? v.toLocaleString('en-US') : '–';
    };
    var yfmt = function (n) {
      if (n === null || n === undefined || n === '') return '확인 불가';
      var v = Number(n);
      return isFinite(v) ? '¥' + v.toLocaleString('en-US') : '확인 불가';
    };
    var monthKeyOf = function (m) { return String((m && (m.key || m.month)) || '—'); };

    /* 차트는 당년만 — 올해(JST) 利用月. 올해 행이 없으면(연초 등) 최신 利用月의 해를 쓴다. */
    var yearOf = function (m) { return String((m && (m.key || m.month)) || '').slice(0, 4); };
    var perMode = MX.hcPeriodMode || 'recent';
    if (perMode !== 'recent' && perMode !== 'early' && perMode !== 'all') perMode = 'recent';
    var perBtnsHtml = function () {
      return '<div style="margin:6px 0 8px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;"><span class="hc-seg">'
        + '<button type="button" class="hc-seg-b' + (perMode === 'recent' ? ' on' : '') + '" data-hc-period="recent">26.06~현재</button>'
        + '<button type="button" class="hc-seg-b' + (perMode === 'early' ? ' on' : '') + '" data-hc-period="early">~26.05</button>'
        + '<button type="button" class="hc-seg-b' + (perMode === 'all' ? ' on' : '') + '" data-hc-period="all">전체</button>'
        + '</span><button type="button" class="hc-seg-b" id="hc-btn-print-ja" style="font-weight:900;background:#EBF7F4;color:#0B5A4B;border:1px solid #BFE3DA;padding:3px 9px;border-radius:6px;cursor:pointer;">📄 日本語印刷/PDF</button></div>';
    };
    var filterByPeriod = function (list, mode) {
      if (mode === 'recent') return list.filter(function (m) { return String(m.key || '') >= '2026/06'; });
      if (mode === 'early') return list.filter(function (m) { return String(m.key || '') <= '2026/05'; });
      return list.slice();
    };
    var chartMonthsAll = months.slice().reverse();  // 오래된 달(개호 시작) → 최신 달
    var chartAsc0 = filterByPeriod(chartMonthsAll, perMode);
    var hcDue = function (iso) {
      var m = String(iso || '').match(/^(\d{4})-(\d{2})-(\d{2})$/);
      if (!m) return '';
      return (m[1] !== String(new Date().getFullYear()) ? m[1].slice(2) + '/' : '') + Number(m[2]) + '/' + Number(m[3]);
    };

    /* ① 상단 요약 — 이번 달 입금 기준(入金予定日이 이번 달인 利用月) + 누계 */
    var dbs = hcDepositBasis(hc);
    var dm = dbs.monthObj || {};
    var depKnown = dbs.value !== null && dbs.value !== undefined;
    var dueTxt = hcDue(dbs.due);
    var depState = dbs.isActual ? '입금완료' : (dbs.status === '입금 전' ? '입금예정' : '입금 확인 불가');
    var heroWarn = (!depKnown || (!dbs.isActual && dbs.status && dbs.status !== '입금 전')) ? ' warn' : '';
    var monN = Number(String(dbs.month || '').slice(5, 7)) || 0;
    /* 하단 3칸 — 실무 숫자. ① 다음 달 14일 입금예정 ② 최근 신청(総費用) ③ 미회수 반려(입금완료 달 누계) */
    var nextYm = (function () {
      var d = new Date(), y = d.getFullYear(), m = d.getMonth() + 2;
      if (m > 12) { y++; m -= 12; }
      return y + '-' + ('0' + m).slice(-2);
    })();
    var nextDep = months.filter(function (m) {
      var dp0 = m.deposit || {};
      return String(dp0.date || '').slice(0, 7) === nextYm;
    })[0] || null;
    var lmObj = months.filter(function (m) { return String(m.key || '') === String(lm.key || lm.month || ''); })[0] || {};
    var lmShort = String(lm.key || lm.month || '').replace(/^(\d{4})\//, function (_, y) { return y.slice(2) + '/'; });
    var retNet = 0, depDoneN = 0;
    months.forEach(function (m) {
      var dp0 = m.deposit || {};
      if (dp0.amount === null || dp0.amount === undefined) return;
      depDoneN++;
      retNet += (dp0.returned === null || dp0.returned === undefined) ? 0 : (Number(dp0.returned) || 0);
    });
    html += '<div class="hc-hero' + heroWarn + '">'
      + '<div class="hc-hero-hd"><span class="hc-tag">' + (monN ? monN + '월 입금분' : '입금분') + '</span>'
      + '<span class="hc-as">' + esc(upd ? '조회 ' + upd : String(hc.generated || '').replace(/^\d{4}-/, '')) + '</span></div>'
      + '<div class="hc-hero-lbl">' + esc((dbs.key || '利用月') + ' 利用月'
        + (dueTxt ? ' · ' + dueTxt + ' ' + depState : '')) + '</div>'
      + '<div class="hc-hero-val">' + esc(yfmt(dbs.value)) + '</div>'
      + '<div class="hc-hero-sub">' + (dbs.count === null || dbs.count === undefined ? '건수 확인 불가' : dbs.count + '건')
      + ' · 이용자 ' + (dbs.users === null || dbs.users === undefined ? '확인 불가' : dbs.users + '명')
      + (dbs.isActual
        ? ' · 입금예정 ' + esc(yfmt(dbs.benefit))
          + (dbs.returned !== null && dbs.returned !== undefined && Number(dbs.returned) !== 0 ? ' · 반려 ' + esc(yfmt(dbs.returned)) : '')
          + (dbs.rate_pct !== null && dbs.rate_pct !== undefined ? ' · 회수 ' + esc(String(dbs.rate_pct)) + '%' : '')
        : ' · 신청(総費用) ' + esc(yfmt(dbs.total_cost))) + '</div>'
      + '<div class="hc-hero-foot">'
      + '<div><span>' + Number(nextYm.slice(5, 7)) + '월 입금예정</span><b>' + esc((nextDep && nextDep.benefit !== null && nextDep.benefit !== undefined) ? yfmt(nextDep.benefit) : '–') + '</b></div>'
      + '<div><span>최근 신청(' + esc(lmShort || '–') + ')</span><b>' + esc((lmObj.total_cost !== null && lmObj.total_cost !== undefined) ? yfmt(lmObj.total_cost) : '–') + '</b></div>'
      + '<div><span>미회수 반려</span><b class="ret">' + esc(depDoneN ? yfmt(retNet) : '–') + '</b></div>'
      + '</div></div>';

    if (hc.error) {
      html += '<div class="hc-empty" style="margin-top:8px;">⚠️ 일부 탭 읽기 실패 — 화면 숫자 일부가 확인 불가일 수 있어요.<br><span>' + esc(hc.error) + '</span></div>';
    }

    /* Show actual source cells without exposing client-level ledger contents.
       Reconciliation is a different concept from a successful sync run. */
    var differences = ((hc.reconcile || {}).items || []);
    if (differences.length) {
      var sourceLink = function (value) {
        var m = String(value || '').match(/^(統計照合|月別集計|請求データ)!([A-L])(\d{1,5})(?::([A-L])(\d{1,5}))?$/);
        if (!m) return '';
        var gid = (m[1] === '統計照合') ? '465273040' : m[1] === '請求データ' ? '211983886' : '1588845899';
        var href = 'https://docs.google.com/spreadsheets/d/1kGX_ZK9QYhZk90ThHKWKoGnAeHiegWCBf6FU_PnTp7k/edit#gid='
          + gid + '&range=' + m[2] + m[3] + (m[4] ? ':' + m[4] + m[5] : '');
        return '<a href="' + href + '" target="_blank" rel="noopener noreferrer">'
          + esc(m[1] + ' ' + m[2] + m[3] + (m[4] ? ':' + m[4] + m[5] : '')) + '</a>';
      };
      html += '<section class="hc-empty" style="text-align:left;margin-top:10px;border:1px solid #DAB56B;">'
        + '<b>⚠️ 원본 대조 차이 ' + differences.length + '건</b>'
        + '<div style="font-size:12px;margin-top:5px;">원본 숫자는 수정하지 않았습니다. 아래의 출처를 확인해 주세요.</div>';
      differences.forEach(function (it) {
        var refs = [sourceLink(it.a_cell), sourceLink(it.b_cell), sourceLink(it.billing_range)].filter(Boolean);
        html += '<div style="padding:7px 0;border-top:1px solid #E8DDD1;margin-top:6px;">'
          + '<b>' + esc(it.month || '') + ' · ' + esc(it.what || '') + '</b>'
          + '<div style="font-size:12px;">' + esc(it.a_label || '') + ': ' + esc(yfmt(it.a))
          + ' / ' + esc(it.b_label || '') + ': ' + esc(yfmt(it.b))
          + ' / 차이 ' + esc(yfmt(Math.abs(Number(it.diff) || 0))) + '</div>'
          + (it.review_note ? '<div style="font-size:11px;margin-top:3px;">' + esc(it.review_note) + '</div>' : '')
          + (refs.length ? '<div style="font-size:11px;margin-top:3px;">원본 셀: ' + refs.join(' ↔ ') + '</div>' : '')
          + '</div>';
      });
      html += '</section>';
    }

    /* ② 利用月별 신청·실입금 추이 (ECharts) — 선택 기간 연동, 달마다 봉 2개(신청·실입금) */
    var chartSpan0 = chartAsc0.length
      ? (String(chartAsc0[0].key || '').replace('/', '.').slice(2) + ' ~ ' + String(chartAsc0[chartAsc0.length - 1].key || '').replace('/', '.').slice(2) + ' · ' + chartAsc0.length + '개월')
      : '데이터 없음';
    html += '<div class="hc-sec"><h3>📈 利用月별 신청·실입금 추이</h3><span id="hc-chart-span">' + esc(chartSpan0) + '</span></div>'
      + perBtnsHtml()
      + '<div class="mx-chart-card hc-chart-card"><div id="hc-chart" class="hc-chart" data-pm-money="1"></div>'
      + '<div class="hc-chart-cap">막대 = 신청(総費用) · 실입금 + 반려 · 입금 전은 막대 없음</div>'
      + '<div id="hc-chart-fb" class="hc-chart-fb" hidden></div></div>';

    /* ②-2 신청 · 부담 · 예정 · 실입금 + 월간 보고 통합 — 선택 기간 연동(26.06~현재 / ~26.05 / 전체). */
    var repByKey = {};
    (rep.months || []).forEach(function (rm) { if (rm && rm.key) repByKey[rm.key] = rm; });
    var payRowsAll = months.filter(function (m) {
      return (m.total_cost !== null && m.total_cost !== undefined) || (m.benefit !== null && m.benefit !== undefined);
    });
    var renderPayPanel = function (rows, key) {
      var sumApply = 0, sumDue = 0, sumDueDone = 0, sumIn = 0, sumCopay = 0, inN = 0, pendN = 0;
      var retPos = 0, retNeg = 0, retN = 0, totCnt = 0, uSet = {};
      rows.forEach(function (m) {
        if (m.total_cost !== null && m.total_cost !== undefined) sumApply += Number(m.total_cost) || 0;
        if (m.benefit !== null && m.benefit !== undefined) sumDue += Number(m.benefit) || 0;
        if (m.copay !== null && m.copay !== undefined) sumCopay += Number(m.copay) || 0;
        totCnt += Number(m.count) || 0;
        (m.items || []).forEach(function (it) { if (it && it.user) uSet[it.user] = 1; });
        var dp0 = m.deposit || {};
        if (dp0.amount !== null && dp0.amount !== undefined) {
          sumIn += Number(dp0.amount) || 0; inN++;
          if (m.benefit !== null && m.benefit !== undefined) sumDueDone += Number(m.benefit) || 0;
          var rv = (dp0.returned === null || dp0.returned === undefined) ? 0 : (Number(dp0.returned) || 0);
          if (rv > 0) { retPos += rv; retN++; } else if (rv < 0) { retNeg += -rv; }
        } else if (dp0.status === '입금 전') pendN++;
      });
      var payRecover = sumDueDone ? Math.round(sumIn * 1000 / sumDueDone) / 10 : null;
      var sumRet = retPos - retNeg;
      var avgApply = rows.length ? Math.round(sumApply / rows.length) : 0;
      var uCnt = Object.keys(uSet).length || (key === 'all' ? (an.user_count || 0) : 0);
      var out = '<div data-hc-p="' + key + '"' + (perMode === key ? '' : ' hidden') + '>';
      if (!rows.length) {
        out += '<div class="hc-empty">이 기간 데이터가 아직 없어요.</div></div>';
        return out;
      }
      out += '<div class="hc-pay-chips">'
        + '<span class="hc-chip">월평균 <b>' + esc(yfmt(avgApply)) + '</b></span>'
        + (inN ? '<span class="hc-chip ret">반려 미회수 <b>' + esc(yfmt(sumRet)) + '</b>' + (retN ? ' <em>' + retN + '개월</em>' : '') + '</span>' : '')
        + (inN ? '<span class="hc-chip">회수율 <b>' + (payRecover === null ? '–' : payRecover + '%') + '</b></span>' : '')
        + (inN && retNeg ? '<span class="hc-chip up">추후입금 <b>+' + esc(yfmt(retNeg)) + '</b></span>' : '')
        + '</div>';
      out += '<div class="hc-tbl hc-tbl-pay">'
        + '<div class="hc-tbl-hd"><span>利用月</span><span class="n">신청<em>総費用</em></span><span class="n">부담<em>利用者</em></span><span class="n">예정<em>給付費</em></span><span class="n">실입금</span></div>'
        + rows.map(function (m) {
          var dp = m.deposit || {};
          var rm = repByKey[m.key] || {};
          var done = dp.amount !== null && dp.amount !== undefined;
          var payCell, sub = '';
          if (done) {
            payCell = '<span class="n">' + fmt(dp.amount) + '</span>';
            var rv = (dp.returned === null || dp.returned === undefined) ? 0 : (Number(dp.returned) || 0);
            var rt = (dp.rate_pct === null || dp.rate_pct === undefined) ? null : Number(dp.rate_pct);
            if (rv > 0) {
              var lv = (rt !== null && rt < 60) ? ' ww' : ((rt !== null && rt < 80) ? ' w' : ' m');
              sub = '<em class="hc-pay-sub' + lv + '"><span>반려 −' + yfmt(rv) + '</span>'
                + (rt === null ? '' : '<b>회수 ' + rt + '%</b>') + '</em>';
            } else if (rv < 0) {
              sub = '<em class="hc-pay-sub up"><span>추후 +' + yfmt(-rv) + '</span></em>';
            } else {
              sub = '<em class="hc-pay-sub z"><span>전액 회수</span></em>';
            }
          } else if (dp.status === '입금 전') {
            var dueTxt = '';
            if (/^\d{4}-\d{2}-\d{2}$/.test(String(dp.date || ''))) {
              dueTxt = (String(dp.date).slice(0, 4) !== String(m.key || '').slice(0, 4) ? String(dp.date).slice(2, 4) + '/' : '')
                + Number(String(dp.date).slice(5, 7)) + '/' + Number(String(dp.date).slice(8, 10));
            }
            payCell = '<span class="n pend">' + esc((dueTxt || '–') + ' 예정') + '</span>';
          } else {
            payCell = '<span class="n miss">미입금</span>';
          }
          var cTxt = (m.count !== null && m.count !== undefined) ? (m.count + '건') : '';
          var uTxt = (m.users !== null && m.users !== undefined) ? (m.users + '명') : '';
          var cuTxt = (cTxt && uTxt) ? (cTxt + '·' + uTxt) : (cTxt || uTxt);
          var mom = rm.mom_pct, momHtml = '';
          if (mom !== null && mom !== undefined) {
            momHtml = ' <b class="' + (mom >= 0 ? 'up' : 'down') + '">' + (mom > 0 ? '+' : '') + mom + '%</b>';
          }
          var ymSub = (cuTxt || momHtml) ? '<em class="hc-ym-sub">' + esc(cuTxt) + momHtml + '</em>' : '';
          return '<div class="hc-tbl-r">'
            + '<span class="k">' + esc(String(m.key || '').replace(/^(\d{4})\//, function (_, y) { return y.slice(2) + '.'; }))
            + (m.state === '集計中' ? '<em class="hc-tbl-tag">集計中</em>' : '')
            + ymSub + '</span>'
            + '<span class="n">' + (m.total_cost === null || m.total_cost === undefined ? '–' : fmt(m.total_cost)) + '</span>'
            + '<span class="n cp">' + (m.copay === null || m.copay === undefined ? '–' : fmt(m.copay)) + '</span>'
            + '<span class="n">' + (m.benefit === null || m.benefit === undefined ? '–' : fmt(m.benefit)) + '</span>'
            + payCell + sub + '</div>';
        }).join('')
        + '<div class="hc-tbl-r tot"><span class="k">누계<em class="hc-tot-m">' + rows.length + '개월'
        + (totCnt ? ' · ' + totCnt + '건' : '') + (uCnt ? '·' + uCnt + '명' : '') + '</em></span>'
        + '<span class="n">' + fmt(sumApply) + '</span><span class="n cp">' + fmt(sumCopay) + '</span><span class="n">' + fmt(sumDue) + '</span>'
        + '<span class="n">' + fmt(sumIn) + '</span></div>'
        + '</div>'
        + '<div class="hc-tbl-foot">신청 総費用 = 부담 利用者負担額 + 예정 給付費請求額 · 실입금은 2개월 뒤(14일) 입금액(入金+返戻 = 예정액)'
        + (pendN ? ' · 입금 전 <b>' + pendN + '개월</b>' : '')
        + (payRecover !== null ? ' · 회수율은 입금 완료 ' + inN + '개월 기준 <b>' + payRecover + '%</b>' : '') + '</div>'
        + '</div>';
      return out;
    };
    html += '<div class="hc-sec"><h3>📑 신청 · 부담 · 예정 · 실입금</h3><span>신청 2개월 뒤 입금</span></div>';
    if (!payRowsAll.length) {
      html += '<div class="hc-empty">月別集計의 総費用額·給付費請求額·入金額을 읽지 못했어요 — 확인 불가</div>';
    } else {
      html += renderPayPanel(filterByPeriod(payRowsAll, 'recent'), 'recent');
      html += renderPayPanel(filterByPeriod(payRowsAll, 'early'), 'early');
      html += renderPayPanel(payRowsAll, 'all');
    }

    /* ③ 매출 분석 지표 — 2026/06 이후(현재 사업 규모 기준) */
    var m2606 = months.filter(function (m) { return String(m && m.key || '') >= '2026/06'; });
    var cnt2606 = 0, sales2606 = 0, uMap2606 = {};
    m2606.forEach(function (m) {
      cnt2606 += Number(m.count) || 0;
      sales2606 += Number(m.sales) || 0;
      (m.items || []).forEach(function (it) {
        if (!it || !it.user) return;
        var u = uMap2606[it.user];
        if (!u) {
          u = { user: it.user, sales: 0, count: 0, latest_month: m.key };
          uMap2606[it.user] = u;
        }
        u.sales += Number(it.sales) || 0;
        u.count += Number(it.count) || 0;
        if (!u.latest_month || String(m.key) > String(u.latest_month)) u.latest_month = m.key;
      });
    });
    var users2606 = Object.keys(uMap2606).map(function (k) {
      var u = uMap2606[k];
      u.share_pct = sales2606 ? Math.round(u.sales * 1000 / sales2606) / 10 : null;
      return u;
    }).sort(function (a, b) { return (b.sales - a.sales) || String(a.user).localeCompare(String(b.user)); });
    var avg2606 = cnt2606 ? Math.round(sales2606 / cnt2606) : an.avg_per_case;
    var top2606 = users2606[0] || an.top_user || {};
    var top3_2606 = users2606.slice(0, 3);
    var top3Sum2606 = top3_2606.reduce(function (s2, u) { return s2 + (Number(u.sales) || 0); }, 0);
    var top3Share2606 = sales2606 ? Math.round(top3Sum2606 * 1000 / sales2606) / 10 : an.top3_share_pct;

    var mom = an.mom || {};
    var momVal, momSub, momCls = '';
    if (mom.ok) {
      var up = Number(mom.diff) >= 0;
      momVal = (up ? '+' : '−') + yen(Math.abs(Number(mom.diff) || 0));
      momSub = (mom.pct === null || mom.pct === undefined ? '' : (up ? '+' : '') + hcPct(mom.pct) + ' · ') + esc(mom.prev_label || '') + ' ' + yen(mom.prev_sales || 0);
      momCls = up ? 'up' : 'down';
    } else {
      momVal = '—';
      momSub = esc(mom.reason || '전월 비교 데이터 축적 중');
    }
    html += '<div class="hc-sec"><h3>🔎 매출 분석</h3><span>' + (m2606.length ? '26.06~ · ' + m2606.length + '개월 기준' : '利用月 기준 · 시트 값') + '</span></div>'
      + '<div class="hc-kpi">'
      + '<div class="hc-kpi-c"><span class="k">건당 평균 (객단가)</span><b>' + esc(avg2606 === null || avg2606 === undefined ? '–' : yen(avg2606)) + '</b><small>' + (m2606.length ? cnt2606 : cnt) + '건 기준</small></div>'
      + '<div class="hc-kpi-c"><span class="k">최고 매출 이용자</span><b class="nm">' + esc(top2606.user || '–') + '</b><small>' + (top2606.user ? yen(top2606.sales || 0) + ' · ' + hcPct(top2606.share_pct) : '–') + '</small></div>'
      + '<div class="hc-kpi-c"><span class="k">상위 3명 집중도</span><b>' + hcPct(top3Share2606) + '</b><small>' + top3_2606.map(function (u) { return esc(String(u.user || '').split(' ')[0]); }).join(' · ') + '</small></div>'
      + '<div class="hc-kpi-c ' + momCls + '"><span class="k">전월 대비</span><b>' + momVal + '</b><small>' + momSub + '</small></div>'
      + '</div>';

    /* ④ 이용자별 매출 — 기본은 최신 利用月의 현역 이용자, 누적(26.06~)은 토글로 */
    var accN = m2606.length || rep.month_n || months.length;
    var accUsers = users2606.length ? users2606 : byUser;
    var curUsers = ((lmObj.items) || []).filter(function (u) {
      return u && u.user && (Number(u.sales) || 0) > 0;
    }).slice().sort(function (a, b) { return (Number(b.sales) || 0) - (Number(a.sales) || 0); });
    var curSum = curUsers.reduce(function (s2, u) { return s2 + (Number(u.sales) || 0); }, 0);
    var userMode = (MX.hcUserMode === 'all') ? 'all' : 'cur';
    var userCard = function (u, i, maxS, withLatest) {
      var w = (Number(u.sales) || 0) * 100 / (maxS || 1);
      var share = (u.share_pct === null || u.share_pct === undefined)
        ? (curSum ? Math.round((Number(u.sales) || 0) * 1000 / curSum) / 10 : null)
        : u.share_pct;
      return '<div class="hc-user">'
        + '<div class="hc-user-hd"><b class="rk">' + (i + 1) + '</b><span class="nm">' + esc(u.user) + '</span>'
        + '<span class="v">' + yen(u.sales) + '</span></div>'
        + hcBar(w)
        + '<div class="hc-user-s">' + (u.count || 0) + '건 · 비중 ' + hcPct(share)
        + (withLatest && u.latest_month ? ' · 최근 ' + esc(u.latest_month) + ' 利用月' : '') + '</div></div>';
    };
    html += '<div class="hc-sec"><h3>👤 이용자별 매출</h3>'
      + '<span class="hc-seg">'
      + '<button type="button" class="hc-seg-b' + (userMode === 'cur' ? ' on' : '') + '" data-hcu="cur">현재 달</button>'
      + '<button type="button" class="hc-seg-b' + (userMode === 'all' ? ' on' : '') + '" data-hcu="all">' + accN + '개월 누적</button>'
      + '</span></div>';
    /* 현재 달 = 최신 利用月에 실제 청구가 있는 현역 이용자 */
    html += '<div class="hc-users" data-hcu-p="cur"' + (userMode === 'cur' ? '' : ' hidden') + '>';
    if (!curUsers.length) {
      html += '<div class="hc-empty">최신 利用月(' + esc(lm.label || lmShort || '–') + ')에 청구된 이용자가 없어요.</div>';
    } else {
      var maxCur = Math.max.apply(null, curUsers.map(function (u) { return Number(u.sales) || 0; })) || 1;
      html += '<div class="hc-users-note">' + esc(lm.label || lmShort) + ' · ' + curUsers.length + '명 · 매출순</div>'
        + curUsers.slice(0, 12).map(function (u, i) { return userCard(u, i, maxCur, false); }).join('');
      if (curUsers.length > 12) {
        html += '<div class="hc-dist-more">외 ' + (curUsers.length - 12) + '명 더</div>';
      }
    }
    html += '</div>';
    /* 누적 = 2026/06 이후 누적(비중 분석용) */
    html += '<div class="hc-users" data-hcu-p="all"' + (userMode === 'all' ? '' : ' hidden') + '>';
    if (!accUsers.length) {
      html += '<div class="hc-empty">請求データ에 매출 행이 아직 없어요.</div>';
    } else {
      var maxSales = Math.max.apply(null, accUsers.map(function (u) { return Number(u.sales) || 0; })) || 1;
      html += '<div class="hc-users-note">' + accUsers.length + '명 · 26.06~ ' + accN + '개월 누적 · 매출순</div>'
        + accUsers.slice(0, 8).map(function (u, i) { return userCard(u, i, maxSales, true); }).join('');
      if (accUsers.length > 8) {
        html += '<div class="hc-dist-more">외 ' + (accUsers.length - 8) + '명 — ' + accUsers.slice(8)
          .map(function (u) { return esc(String(u.user).split(' ')[0]) + ' ' + yen(u.sales); }).join(' · ') + '</div>';
      }
    }
    html += '</div>';

    /* ⑦ 利用月별 상세 내역 — 최신 2달만 펼치고 옛날 달은 기본 접힘 */
    html += '<div class="hc-sec"><h3>利用月별 상세</h3><span>' + (months.length ? '최신 2달 펼침 · ' + cnt + '건' : '내역 없음') + '</span></div>';
    if (!months.length) {
      html += '<div class="hc-empty">利用月이 적힌 행이 아직 없어요 — 확인 불가</div>';
    } else {
      html += months.map(function (m, idx) {
        var dep = m.deposit || {};
        var depLine = dep.status === '입금 완료'
          ? '입금(2개월 후) ' + yfmt(dep.amount) + ' · 返戻 ' + yfmt(dep.returned) + ' · 회수 ' + hcPct(dep.rate_pct)
          : (dep.status === '입금 전'
            ? '입금 전' + (dep.date ? '(' + esc(dep.date.slice(0, 7)) + ' 예정)' : '')
            : '입금 확인 불가' + (dep.date ? '(' + esc(dep.date.slice(0, 7)) + ' 예정일 경과)' : ''));
        var rows = (m.items || []).map(function (it) {
          var sds = it.service_details || [];
          var detailHtml = '';
          if (sds.length > 1) {
            detailHtml = sds.map(function (sd) {
              return '<div class="hc-row-d"><span><b style="color:#16483C">' + esc(sd.name) + '</b> ' + yen(sd.sales) + '</span>'
                + '<span>給付費 ' + yen(sd.benefit) + '</span><span>負担 ' + yen(sd.copay) + '</span></div>';
            }).join('');
          } else {
            var svcTxt = (it.services || []).map(function (s) {
              return (s === '移動支援' && Number(it.mobile) > 0) ? ('移動支援 ' + yen(it.mobile)) : s;
            }).join(' · ');
            detailHtml = '<div class="hc-row-d"><span>給付費 ' + yen(it.benefit) + '</span><span>負担 ' + yen(it.copay) + '</span>'
              + '<span>' + esc(svcTxt) + '</span></div>';
          }
          return '<div class="hc-row">'
            + '<div class="hc-row-l"><b>' + esc(it.user) + '</b><span>' + yen(it.sales) + '</span></div>'
            + detailHtml
            + '</div>';
        }).join('');
        return '<details class="hc-month"' + (idx < 2 ? ' open' : '') + '>'
          + '<summary class="hc-month-sum"><div class="hc-month-hd"><b>' + esc(m.label) + '</b><span>'
          + (m.count === null || m.count === undefined ? '–' : m.count + '건') + ' · ' + yfmt(m.sales)
          + ' <em class="hc-fold-ico">▾</em></span></div></summary>'
          + '<div class="hc-row-d" style="margin:4px 0 4px;">'
          + '<span>総費用 ' + yfmt(m.total_cost) + '</span><span>給付費請求 ' + yfmt(m.benefit) + '</span>'
          + '<span>負担 ' + yfmt(m.copay) + '</span>'
          + (Number(m.mobile) > 0 ? '<span>移動支援 ' + yfmt(m.mobile) + '</span>' : '')
          + '<span class="' + (dep.status === '입금 완료' ? '' : 'hc-dim') + '">' + depLine + '</span>'
          + '</div>'
          + rows + '</details>';
      }).join('');
    }

    html += '<details class="foot-more"><summary>기준 보기</summary><div class="mx-note">※ 介護グループ　管理シート의 統計照合(月별 売上)·請求データ(利用者×サービス)·月別集計(입금·返戻)를 5분마다 읽어요. '
      + '매출은 利用月(이용한 달) 기준 하나로 통일하고, 입금은 신청 2개월 뒤 정산이라 같은 달 매출에 더하지 않아요. '
      + '읽지 못한 값은 0이 아니라 확인 불가로 남겨요.</div></details>';
    box.innerHTML = html;

    /* 차트: 탭이 보일 때만 그린다(숨은 탭에서 그리면 폭이 0px 로 굳음) */
    MX.paintHcChart = function (mode) {
      var chartAsc = filterByPeriod(chartMonthsAll, mode || 'recent');
      var spEl = el('hc-chart-span');
      if (spEl) {
        spEl.textContent = chartAsc.length
          ? (String(chartAsc[0].key || '').replace('/', '.').slice(2) + ' ~ ' + String(chartAsc[chartAsc.length - 1].key || '').replace('/', '.').slice(2) + ' · ' + chartAsc.length + '개월')
          : '데이터 없음';
      }
      var fb = el('hc-chart-fb');
      if (!chartAsc.length) {
        if (fb) { fb.hidden = false; fb.innerHTML = '<div class="hc-empty">이 기간 利用月이 아직 없어요.</div>'; }
        return;
      }
      if (fb) fb.hidden = true;
      if (!window.echarts) {
        if (fb) {
          fb.hidden = false;
          fb.innerHTML = chartAsc.map(function (m) {
            var dp = m.deposit || {};
            var inTxt = (dp.amount === null || dp.amount === undefined)
              ? (dp.status === '입금 전' ? '실입금 입금 전' + (hcDue(dp.date) ? '(' + hcDue(dp.date) + ' 예정)' : '') : '실입금 확인 불가')
              : '실입금 ' + yfmt(dp.amount)
                + (dp.returned !== null && dp.returned !== undefined && Number(dp.returned) > 0 ? ' + 반려 ' + yfmt(dp.returned) : '');
            return '<div class="hc-fb-row"><span>' + esc(m.key || m.label) + '</span><b>신청 ' + yfmt(m.total_cost) + ' · ' + inTxt + '</b></div>';
          }).join('');
        }
        return;
      }
      var node = el('hc-chart');
      if (!node) return;
      var chart = window.echarts.getInstanceByDom(node) || window.echarts.init(node, null, { renderer: 'canvas' });
      G.charts['hc-chart'] = chart;
      var bw = chartAsc.length > 12 ? 10 : 18;
      var br = chartAsc.length > 12 ? 3 : 4;
      var apply = chartAsc.map(function (m) {
        return (m.total_cost === null || m.total_cost === undefined) ? null : Number(m.total_cost);
      });
      var got = chartAsc.map(function (m) {
        var dp = m.deposit || {};
        if (dp.amount === null || dp.amount === undefined) return null;
        var rv = (dp.returned === null || dp.returned === undefined) ? 0 : (Number(dp.returned) || 0);
        return { value: Number(dp.amount), itemStyle: { borderRadius: rv > 0 ? [0, 0, 0, 0] : [br, br, 0, 0] } };
      });
      var ret = chartAsc.map(function (m) {
        var dp = m.deposit || {};
        if (dp.amount === null || dp.amount === undefined) return null;
        var rv = (dp.returned === null || dp.returned === undefined) ? 0 : (Number(dp.returned) || 0);
        return rv > 0 ? rv : null;
      });
      chart.setOption({
        animationDuration: 500,
        legend: {
          top: 0, left: 0, itemWidth: 9, itemHeight: 9, itemGap: 12, icon: 'roundRect',
          textStyle: { fontSize: 9.6, fontWeight: 900, color: '#3A6357' },
          data: ['신청금액', '실입금', '반려(미회수)']
        },
        grid: { left: 2, right: 6, top: 25, bottom: 0, containLabel: true },
        tooltip: {
          trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(15,155,127,.07)' } }, confine: true,
          backgroundColor: 'rgba(18,59,51,.95)', borderWidth: 0, padding: [7, 10],
          textStyle: { color: '#F4FBF8', fontSize: 10.4, fontWeight: 700, lineHeight: 15 },
          formatter: function (ps) {
            var p = ps && ps[0]; if (!p) return '';
            var m = chartAsc[p.dataIndex] || {};
            var dp = m.deposit || {};
            var out = ['<b>' + esc(String(m.key || '').replace('/', '.'))
              + (m.state === '集計中' ? ' <span style="opacity:.65">集計中</span>' : '') + '</b>'];
            out.push('<span style="color:#5FDAba">●</span> 신청 ' + yfmt(m.total_cost));
            out.push('<span style="color:#C9D9D3">○</span> 입금예정 ' + yfmt(m.benefit));
            if (dp.amount !== null && dp.amount !== undefined) {
              out.push('<span style="color:#60A5FA">●</span> 실입금 ' + yfmt(dp.amount));
              var tail = [];
              if (dp.returned !== null && dp.returned !== undefined && Number(dp.returned) !== 0) tail.push('반려 ' + yfmt(dp.returned));
              if (dp.rate_pct !== null && dp.rate_pct !== undefined) tail.push('회수 ' + dp.rate_pct + '%');
              if (tail.length) out.push('<span style="opacity:.75">' + tail.join(' · ') + '</span>');
            } else if (dp.status === '입금 전') {
              out.push('<span style="color:#60A5FA">●</span> 실입금 <span style="opacity:.8">입금 전'
                + (hcDue(dp.date) ? ' · ' + esc(hcDue(dp.date)) + ' 예정' : '') + '</span>');
            } else {
              out.push('<span style="color:#60A5FA">●</span> 실입금 <span style="opacity:.8">확인 불가</span>');
            }
            return out.join('<br>');
          }
        },
        xAxis: {
          type: 'category',
          data: chartAsc.map(function (m, i) {
            var parts = String(m.key || m.label || '').split('/');
            if (parts.length === 2) return (i === 0 || parts[1] === '01') ? (parts[0].slice(2) + '.' + parts[1]) : parts[1];
            return String(m.key || m.label || '').slice(-2);
          }),
          axisLine: { lineStyle: { color: '#E7E1D4' } }, axisTick: { show: false },
          axisLabel: { fontSize: chartAsc.length > 12 ? 7.8 : 8.8, fontWeight: 800, color: '#4F6B61', interval: 0, hideOverlap: true }
        },
        yAxis: {
          type: 'value', splitLine: { lineStyle: { color: '#F2EEE5' } },
          axisLabel: {
            fontSize: 8, fontWeight: 800, color: '#8AA096',
            formatter: function (v) { return v >= 10000 ? Math.round(v / 10000) + '만' : Math.round(v); }
          }
        },
        series: [
          {
            name: '신청금액', type: 'bar', barMaxWidth: bw, barGap: '14%', barCategoryGap: chartAsc.length > 12 ? '26%' : '36%',
            data: apply,
            itemStyle: {
              borderRadius: [br, br, 0, 0],
              color: new window.echarts.graphic.LinearGradient(0, 0, 0, 1, [
                { offset: 0, color: '#2FC19D' }, { offset: 1, color: '#0A6F5C' }
              ])
            },
            emphasis: { focus: 'series' }
          },
          {
            name: '실입금', type: 'bar', stack: 'actual', barMaxWidth: bw,
            data: got,
            itemStyle: {
              color: new window.echarts.graphic.LinearGradient(0, 0, 0, 1, [
                { offset: 0, color: '#60A5FA' }, { offset: 1, color: '#2563EB' }
              ])
            },
            emphasis: { focus: 'series' }
          },
          {
            name: '반려(미회수)', type: 'bar', stack: 'actual', barMaxWidth: bw,
            data: ret,
            itemStyle: { color: '#EF4444', borderRadius: [br, br, 0, 0] },
            emphasis: { focus: 'series' }
          }
        ]
      }, true);
    };
    if (!tabOpen('homecare')) { G.hcDirty = true; return; }
    G.hcDirty = false;
    MX.paintHcChart(perMode);
  }

  MX.paintHomecare = paintHomecare;

  MX.printHomecareJa = function () {
    var d = G.data; if (!d) return;
    var hc = d.homecare_board || {};
    var months = (hc.months || []).slice();
    if (!months.length) { alert('印刷可能なデータがありません。'); return; }
    var per = MX.hcPeriodMode || 'recent';
    var filtered = months;
    var perTitle = '全期間 (2025.07〜2026.11)';
    if (per === 'recent') {
      filtered = months.filter(function (m) { return String(m.key || '') >= '2026/06'; });
      perTitle = '現体制 (2026.06〜現在)';
    } else if (per === 'early') {
      filtered = months.filter(function (m) { return String(m.key || '') <= '2026/05'; });
      perTitle = '初期 (2025.07〜2026.05)';
    }
    var sumApply = 0, sumCopay = 0, sumDue = 0, sumIn = 0, sumDueDone = 0;
    var inN = 0, pendN = 0, retPos = 0, retNeg = 0, retN = 0, totCnt = 0, uSet = {};
    filtered.forEach(function (m) {
      if (m.total_cost != null) sumApply += Number(m.total_cost) || 0;
      if (m.copay != null) sumCopay += Number(m.copay) || 0;
      if (m.benefit != null) sumDue += Number(m.benefit) || 0;
      totCnt += Number(m.count) || 0;
      (m.items || []).forEach(function (it) { if (it && it.user) uSet[it.user] = 1; });
      var dp = m.deposit || {};
      if (dp.amount != null) {
        sumIn += Number(dp.amount) || 0; inN++;
        if (m.benefit != null) sumDueDone += Number(m.benefit) || 0;
        var rv = (dp.returned == null) ? 0 : Number(dp.returned) || 0;
        if (rv > 0) { retPos += rv; retN++; } else if (rv < 0) { retNeg += -rv; }
      } else if (dp.status === '입금 전') pendN++;
    });
    var sumRet = retPos - retNeg;
    var payRecover = sumDueDone ? Math.round(sumIn * 1000 / sumDueDone) / 10 : 0;
    var avgApply = filtered.length ? Math.round(sumApply / filtered.length) : 0;
    var uCnt = Object.keys(uSet).length || (hc.analytics || {}).user_count || 0;

    var chartNode = document.getElementById('hc-chart');
    var chartImg = '';
    if (chartNode && window.echarts) {
      var cInstance = window.echarts.getInstanceByDom(chartNode);
      if (cInstance) {
        try { chartImg = '<div style="margin-bottom:12px;border:1px solid #E5EBE8;border-radius:8px;padding:8px 10px;background:#FAFBFB;"><img src="' + cInstance.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: '#FAFBFB' }) + '" style="width:100%;max-height:190px;object-fit:contain;display:block;"/></div>'; } catch (_) {}
      }
    }

    var trs = filtered.map(function (m) {
      var yy = String(m.key || '').slice(2, 4), mm = String(m.key || '').slice(5, 7);
      var dp = m.deposit || {};
      var inMain = '', inSub = '';
      if (dp.amount != null) {
        inMain = '<b>' + Number(dp.amount).toLocaleString('en-US') + '</b>';
        var rv = dp.returned == null ? 0 : Number(dp.returned) || 0;
        var rt = dp.rate_pct;
        if (rv > 0) {
          var clr = rt < 60 ? '#DC2626' : (rt < 80 ? '#D97706' : '#6B7280');
          inSub = '<div style="font-size: 10px;color:' + clr + ';font-weight:700;">返戻 −¥' + rv.toLocaleString('en-US') + ' · 回収 ' + (rt != null ? rt + '%' : '') + '</div>';
        } else if (rv < 0) {
          inSub = '<div style="font-size: 10px;color:#2563EB;font-weight:700;">追加入金 +¥' + (-rv).toLocaleString('en-US') + '</div>';
        } else {
          inSub = '<div style="font-size: 10px;color:#059669;font-weight:700;">全額回収</div>';
        }
      } else if (dp.status === '입금 전') {
        var dStr = String(dp.date || '');
        var dTxt = dStr ? (dStr.slice(5, 7) + '/' + dStr.slice(8, 10)) : '入金待ち';
        inMain = '<span style="color:#B45309;font-weight:700;font-size: 10px;">' + dTxt + ' 入金予定</span>';
      }
      var cTxt = m.count != null ? (m.count + '件') : '';
      var uTxt = m.users != null ? (m.users + '名') : '';
      var cu = (cTxt && uTxt) ? (cTxt + '·' + uTxt) : (cTxt || uTxt);
      return '<tr>'
        + '<td style="padding:4px;border-bottom:1px solid #EEF2EF;"><div style="font-weight:800;color:#0E4D3F;">' + yy + '.' + mm + '</div><div style="font-size: 10px;color:#6B857C;">' + cu + '</div></td>'
        + '<td style="padding:4px;border-bottom:1px solid #EEF2EF;text-align:right;">' + (m.total_cost != null ? Number(m.total_cost).toLocaleString('en-US') : '–') + '</td>'
        + '<td style="padding:4px;border-bottom:1px solid #EEF2EF;text-align:right;color:#1E6B58;font-weight:700;">' + (m.copay != null ? Number(m.copay).toLocaleString('en-US') : '–') + '</td>'
        + '<td style="padding:4px;border-bottom:1px solid #EEF2EF;text-align:right;">' + (m.benefit != null ? Number(m.benefit).toLocaleString('en-US') : '–') + '</td>'
        + '<td style="padding:4px;border-bottom:1px solid #EEF2EF;text-align:right;">' + inMain + inSub + '</td>'
        + '</tr>';
    }).join('');

    var printHtml = '<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8">'
      + '<title>介護事業 請求・入金推移レポート</title>'
      + '<style>'
      + '@page { size: A4 portrait; margin: 12mm; }'
      + '* { box-sizing: border-box; }'
      + 'body { font-family: -apple-system, BlinkMacSystemFont, "Hiragino Kaku Gothic ProN", "Yu Gothic", sans-serif; color: #16332C; margin: 0; padding: 0; font-size: 10px; }'
      + '.hd { display: flex; justify-content: space-between; align-items: flex-end; border-bottom: 2px solid #0F9B7F; padding-bottom: 6px; margin-bottom: 8px; }'
      + '.hd h1 { margin: 0; font-size: 14px; color: #0B4F41; }'
      + '.chips { display: flex; gap: 6px; margin-bottom: 8px; flex-wrap: wrap; }'
      + '.chip { background: #EFF8F5; border: 1px solid #CBE7DD; border-radius: 99px; padding: 2px 8px; font-size: 10px; font-weight: 700; color: #245144; }'
      + '.chip.ret { background: #FEF2F2; border-color: #FECACA; color: #B91C1C; }'
      + '.chip.up { background: #EFF6FF; border-color: #BFDBFE; color: #1D4ED8; }'
      + 'table { width: 100%; border-collapse: collapse; font-size: 10px; }'
      + 'th { text-align: left; font-size: 10px; color: #5B796F; border-bottom: 1.5px solid #D3DFDA; padding: 4px; background: #F5F9F7; }'
      + 'th.r { text-align: right; }'
      + 'tr.tot td { background: #EEF7F4; border-top: 1.5px solid #0F9B7F; font-weight: 800; color: #0B4F41; padding: 5px 4px; text-align: right; }'
      + 'tr.tot td:first-child { text-align: left; }'
      + '.foot { margin-top: 6px; font-size: 10px; color: #6D857D; }'
      + '</style></head><body>'
      + '<div class="hd"><h1>🏥 介護事業 · 請求・入金推移レポート（' + perTitle + '）</h1><div style="font-size: 10px;color:#4F6B61;font-weight:700;">株式会社ワ / ミント介護</div></div>'
      + '<div class="chips">'
      + '<span class="chip">月平均 ¥' + avgApply.toLocaleString('en-US') + '</span>'
      + '<span class="chip ret">返戻未回収 ¥' + sumRet.toLocaleString('en-US') + '（' + retN + 'ヶ月）</span>'
      + '<span class="chip">回収率 ' + payRecover + '%</span>'
      + (retNeg ? '<span class="chip up">追加入金 +¥' + retNeg.toLocaleString('en-US') + '</span>' : '')
      + '</div>'
      + chartImg
      + '<table><thead><tr>'
      + '<th>利用月</th><th class="r">請求額 <span style="font-size: 10px;color:#87A097;">総費用</span></th><th class="r">負担額 <span style="font-size: 10px;color:#87A097;">利用者負担</span></th><th class="r">入金予定 <span style="font-size: 10px;color:#87A097;">給付費請求額</span></th><th class="r">実入金額 <span style="font-size: 10px;color:#87A097;">2ヶ月後入金</span></th>'
      + '</tr></thead><tbody>' + trs
      + '<tr class="tot"><td>合計 (' + filtered.length + 'ヶ月·' + totCnt + '件·' + uCnt + '名)</td><td>¥' + sumApply.toLocaleString('en-US') + '</td><td style="color:#1E6B58;">¥' + sumCopay.toLocaleString('en-US') + '</td><td>¥' + sumDue.toLocaleString('en-US') + '</td><td>¥' + sumIn.toLocaleString('en-US') + '</td></tr>'
      + '</tbody></table>'
      + '<div class="foot">※ 請求額（総費用）＝ 利用者負担額 ＋ 入金予定（給付費請求額）。実入金は利用月の2ヶ月後に入金され、入金＋返戻＝給付費請求額となります。</div>'
      + '</body></html>';

    var pw = window.open('', '_blank');
    if (!pw) { alert('ポップアップがブロックされました。ポップアップを許可してください。'); return; }
    pw.document.open();
    pw.document.write(printHtml);
    pw.document.close();
    setTimeout(function () { try { pw.focus(); pw.print(); } catch (_) {} }, 400);
  };

  /* 호환용: 지금 화면에 보이는 사업 탭만 그린다. */
  function paintDept() {
    paintAirbnb();
    paintRealEstate();
    paintHomecare();
  }

  function runCountUp() {
    if (!window.countUp) return;
    var C = window.countUp.CountUp || window.CountUp;
    if (!C) return;
    document.querySelectorAll('[data-mx-count]').forEach(function (node) {
      if (node.dataset.mxCounted) return;
      node.dataset.mxCounted = '1';
      var v = Number(node.getAttribute('data-mx-count')) || 0;
      if (!v) return;
      try {
        new C(node, v, {
          duration: 1.1, useEasing: true, separator: ',', decimal: '.',
          prefix: node.getAttribute('data-mx-prefix') || '', suffix: node.getAttribute('data-mx-suffix') || ''
        }).start();
      } catch (e) {}
    });
  }

  /* ───────── 청소 배정 달력 ───────── */
  function cleaningColors(total, past) {
    if (past) {
      // 지난 날짜는 연한 민트·회색 톤. 방 개수는 또렷하게 읽히도록 글자색을 진하게 둔다.
      if (total >= 20) return { bg: '#C3DDD4', fg: '#0B3A30' };
      if (total >= 11) return { bg: '#DCE9E4', fg: '#22544A' };
      if (total >= 1) return { bg: '#EDF2EF', fg: '#4C635B' };
      return { bg: '#F4F6F5', fg: '#8B9A94' };
    }
    if (total >= 20) return { bg: '#0F9B7F', fg: '#FFFFFF' };
    if (total >= 11) return { bg: '#9BD9C6', fg: '#0B3A30' };
    if (total >= 1) return { bg: '#F0DFB6', fg: '#6B4A12' };
    return { bg: '#F1F5F3', fg: '#7E948C' };
  }
  /* ───────── 청소 달력: 정산 기간 = 전월 25일 ~ 당월 24일 ─────────
     제목 '2026년 12월'은 11/25~12/24 정산 구간을 뜻한다.
     오늘이 25일~말일이면 다음 달, 1일~24일이면 이번 달이 그 날짜의 정산월이다. */
  var DOW_KO = ['월', '화', '수', '목', '금', '토', '일'];
  function isoOfDate(date) {
    var y = date.getFullYear(), m = date.getMonth() + 1, d = date.getDate();
    return y + '-' + (m < 10 ? '0' : '') + m + '-' + (d < 10 ? '0' : '') + d;
  }
  function dateFromIso(iso) {
    var p = String(iso || '').split('-');
    if (p.length !== 3) return null;
    return new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));
  }
  function settleAnchor(date) {            // 그 날짜가 속한 정산월의 1일
    var y = date.getFullYear(), m = date.getMonth();
    return date.getDate() >= 25 ? new Date(y, m + 1, 1) : new Date(y, m, 1);
  }
  function periodOf(anchor) {              // 정산월 1일 → 전월 25일 ~ 당월 24일
    var y = anchor.getFullYear(), m = anchor.getMonth();
    var start = new Date(y, m - 1, 25);
    var last = new Date(y, m, 24);
    return {
      anchor: anchor,
      start: start,
      last: last,
      startIso: isoOfDate(start),
      endIso: isoOfDate(new Date(y, m, 25)),   // 끝은 제외 경계(당월 25일)
      lastIso: isoOfDate(last),
      title: y + '년 ' + (m + 1) + '월',
      label: (start.getMonth() + 1) + '/' + start.getDate() + ' ~ ' + (last.getMonth() + 1) + '/' + last.getDate()
    };
  }
  function calPeriod() {
    if (!G.calPeriod || !G.calPeriod.anchor) G.calPeriod = periodOf(settleAnchor(new Date()));
    return G.calPeriod;
  }
  function cleanPeriodStats(period) {
    var d = D();
    var out = { total: 0, activeDays: 0 };   // activeDays = 방 수가 1 이상인 날 수
    if (!d || !period) return out;
    var days = (d.cleaning || {}).days || [];
    days.forEach(function (day) {
      var ds = String((day || {}).date || '');
      if (ds < period.startIso || ds >= period.endIso) return;   // 전월 25일 ~ 당월 24일만
      var t = Number(day.total);
      if (!isFinite(t)) {
        // total 이 비어 있는 예외 데이터는 담당별 방 수로 대신 센다.
        t = (day.staff || []).reduce(function (a, st) { return a + (Number(st && st.count) || 0); }, 0);
      }
      if (t > 0) { out.total += t; out.activeDays += 1; }   // 호실 배정 없이 'OK N명' 일정만 있는 날은 0방
    });
    return out;
  }
  function cleanPeriodTotal(period) {
    return cleanPeriodStats(period).total;
  }
  /* 정산월 일 평균 방 수 = 총 방 수 ÷ 방이 있는 날 수 (예: 2026년 12월 264방 ÷ 18일 = 14.7방) */
  function cleanAvgHtml(stats) {
    if (!stats || !stats.total || !stats.activeDays) return '';
    var avg = stats.total / stats.activeDays;
    var txt = Math.abs(avg - Math.round(avg)) < 0.05 ? String(Math.round(avg)) : avg.toFixed(1);
    return '<b class="mc-avg" title="' + stats.total + '방 ÷ 방 있는 ' + stats.activeDays + '일 = 일 평균 ' + txt + '방">'
      + '<span class="mc-avg-wide">일 평균 </span><span class="mc-avg-mid">일 </span>' + txt + '방</b>';
  }

  /* ───────── 전달 대비 부족 방 수 · 일평균 필요 방 수 ─────────
     직전 정산월(예: 2026년 12월 → 2026년 11월 10/25~11/24) 총 방 수와 비교해
     부족/초과 방 수를 알려주고, 진행 중인 정산월이면 마감(24일)까지 하루 몇 방이 필요한지 계산한다. */
  function dayGap(from, to) {               // 두 날짜의 일수 차(시각 무시)
    var a = new Date(from.getFullYear(), from.getMonth(), from.getDate());
    var b = new Date(to.getFullYear(), to.getMonth(), to.getDate());
    return Math.round((b - a) / 86400000);
  }
  function cleanCompareHtml(period, curTotal) {
    var prev = periodOf(new Date(period.anchor.getFullYear(), period.anchor.getMonth() - 1, 1));
    var prevTotal = cleanPeriodTotal(prev);
    if (!prevTotal) return '';               // 직전 달 기록이 없으면 배지 생략
    var diff = prevTotal - curTotal;
    var cmp = diff > 0
      ? '<span class="mc-cmp-pill mc-short">전달(' + prevTotal + '방) 대비 <b>' + diff + '방 부족</b></span>'
      : (diff < 0
        ? '<span class="mc-cmp-pill mc-over">전달(' + prevTotal + '방) 대비 <b>+' + (-diff) + '방 초과</b></span>'
        : '<span class="mc-cmp-pill mc-over">전달(' + prevTotal + '방)과 <b>동일</b></span>');

    var need = '';
    var today = new Date();
    var todayIso = isoOfDate(today);
    if (todayIso > period.lastIso) {
      /* 이미 끝난 정산월 — 전달 대비 +/-N방만 */
    } else if (diff <= 0) {
      need = '<span class="mc-cmp-pill mc-done">✔ 달성 완료</span>';
    } else {
      var remDays = todayIso < period.startIso
        ? dayGap(period.start, period.last) + 1      // 아직 시작 전인 미래 정산월 → 전체 일수
        : dayGap(today, period.last);               // 내일 ~ 24일
      if (remDays > 0) {
        var per = diff / remDays;
        var perTxt = Math.abs(per - Math.round(per)) < 0.05 ? String(Math.round(per)) : per.toFixed(1);
        need = '<span class="mc-cmp-pill mc-need">남은 ' + remDays + '일 · 하루 약 <b>' + perTxt + '방 필요</b></span>';
      } else if (todayIso === period.lastIso) {
        need = '<span class="mc-cmp-pill mc-need">오늘 마감 · <b>' + diff + '방 필요</b></span>';
      }
    }
    return '<div class="mc-cmp">' + cmp + need + '</div>';
  }

  /* ───────── 달력 날짜 칸의 하루 수입(확정·예정) ─────────
     하루 금액 = cleaning_revenue.days 의 shiwa(s) + cleaning_pay.transport(a).
     매출·방 수 집계는 shiwa(시아와세)만 — safe(f)·OOKINI(o)는 합계에 넣지 않는다(2026-12-30 세나님 지시).
     이 합은 revOf(period) 의 총 매출(s + tr)과 같은 식이라, 정산월 합계가
     '정산월 매출·비용 요약'(paintRevenue) 및 사무실 탭 확정·예상과 100% 맞는다.
     확정 = 데이터 기준 오늘(DATA.today, 없으면 JST 오늘)까지 = revOf(period, todayIso),
     예정 = 아직 오지 않은 날의 입력분 = revOf(period) 전체 − 확정. */
  function dataTodayIso() {
    var d = D() || {};
    var t = String(d.today || '').slice(0, 10);
    return /^\d{4}-\d{2}-\d{2}$/.test(t) ? t : isoOfDate(new Date());
  }
  function cleanRevByDate() {
    var d = D() || {};
    var out = {};
    function add(ds, v) {
      if (!ds || !(v > 0)) return;
      out[ds] = (out[ds] || 0) + v;
    }
    ((d.cleaning_revenue || {}).days || []).forEach(function (x) {
      add(String((x && x.d) || ''), Number(x && x.s) || 0);   // shiwa만 — safe(f)·OOKINI(o) 제외
    });
    ((d.cleaning_pay || {}).transport || []).forEach(function (x) {
      add(String((x && x.d) || ''), Number(x && x.a) || 0);
    });
    return out;
  }
  /* 금액 축약: 1,000,000 이상 1.05M · 1,000 이상 25.8K · 그 아래는 숫자만 · 0은 빈칸
     K = 1,000엔, M = 1,000,000엔. (2026-12-30 수정: 이전엔 1만 엔을 'M'으로 붙여 100배로 보였다.) */
  function revShort(v) {
    var n = Number(v) || 0;
    if (!(n > 0)) return '';
    if (n >= 999500) return (Math.round(n / 10000) / 100) + 'M';   // 1,000,000 = 1M (1,046,245 → 1.05M)
    if (n >= 1000) return (Math.round(n / 10) / 100) + 'K';        // 1,000 = 1K (25,800 → 25.8K)
    return String(Math.round(n));
  }

  function calCellHtml(date, period, byDate, todayIso, revByDate, revTodayIso) {
    var iso = isoOfDate(date);
    var dow = (date.getDay() + 6) % 7;              // 월=0 … 일=6
    var inPeriod = iso >= period.startIso && iso <= period.lastIso;
    var day = (inPeriod && byDate[iso]) ? byDate[iso] : null;
    var cls = ['mc-cell'];
    if (!inPeriod) cls.push('mc-out');              // 앞뒤 주 채우기 날짜는 흐리게
    if (dow === 5) cls.push('mc-sat');
    if (dow === 6) cls.push('mc-sun');
    if (iso === todayIso) cls.push('mc-today');
    var total = day ? (Number(day.total) || 0) : 0;
    var names = day ? (day.staff || []).map(function (s) { return s.name; }).join(', ') : '';
    var revAmt = inPeriod && revByDate ? (Number(revByDate[iso]) || 0) : 0;
    var revConf = iso <= (revTodayIso || todayIso);
    var tip = iso + (day && day.past ? ' (지난 배정)' : '')
      + (total > 0 ? ' · ' + total + '방' : (day && day.mint_ok ? ' · OK ' + day.mint_ok + '명' : ''))
      + (revAmt > 0 ? ' · ' + (revConf ? '확정 ' : '예정 ') + yen(revAmt) : '')
      + (names ? ' · ' + names : '');
    var html = '<div class="' + cls.join(' ') + '"' + (day ? ' data-date="' + iso + '" title="' + esc(tip) + '"' : '') + '>';
    html += '<div class="mc-num">' + date.getDate() + '</div>';
    if (total > 0) {
      var c = cleaningColors(total, !!day.past);
      html += '<div class="mc-ev" style="background:' + c.bg + ';color:' + c.fg + ';' + (day.past ? ' border:1px dashed #BFCFC9;' : '') + '">' + total + '방</div>';
    } else if (day && day.mint_ok) {
      /* 호실 배정은 아직 없고 MINT 일정표에 담당 확정(OK)만 있는 날짜 */
      html += '<div class="mc-ev mc-sched">OK ' + day.mint_ok + '명</div>';
    }
    if (revAmt > 0) {
      /* 좁은 칸: 넓으면 '확정 3.5M', 좁으면 '확 3.5M' (CSS 가 줄임) */
      html += '<div class="mc-rev ' + (revConf ? 'mc-rev-c' : 'mc-rev-p') + '" title="'
        + esc(iso + ' ' + (revConf ? '확정' : '예정') + ' 수입 ' + yen(revAmt)) + '">'
        + '<span class="mc-rl mc-rl-f">' + (revConf ? '확정' : '예정') + '</span>'
        + '<span class="mc-rl mc-rl-s">' + (revConf ? '확' : '예') + '</span>'
        + '<b>' + revShort(revAmt) + '</b></div>';
    }
    return html + '</div>';
  }

  function paintCalendar() {
    var box = el('mx-calendar');
    if (!box) return false;
    var period = calPeriod();
    var data = D() || {};
    var byDate = {};
    ((data.cleaning || {}).days || []).forEach(function (x) { if (x && x.date) byDate[x.date] = x; });
    var todayIso = isoOfDate(new Date());
    var revByDate = cleanRevByDate();
    var revTodayIso = dataTodayIso();
    var revConfSum = 0, revPlanSum = 0;   // 정산월 확정·예정 하루 수입 합
    Object.keys(revByDate).forEach(function (ds) {
      if (ds < period.startIso || ds >= period.endIso) return;
      if (ds <= revTodayIso) revConfSum += revByDate[ds];
      else revPlanSum += revByDate[ds];
    });
    var stats = cleanPeriodStats(period);
    var total = stats.total;

    // 월~일 7열: 전월 25일이 속한 주의 월요일 ~ 당월 24일이 속한 주의 일요일
    var from = new Date(period.start.getFullYear(), period.start.getMonth(), period.start.getDate());
    from.setDate(from.getDate() - ((from.getDay() + 6) % 7));
    var to = new Date(period.last.getFullYear(), period.last.getMonth(), period.last.getDate());
    to.setDate(to.getDate() + (6 - ((to.getDay() + 6) % 7)));

    var cells = '';
    var cursor = new Date(from.getFullYear(), from.getMonth(), from.getDate());
    while (cursor <= to) {
      cells += calCellHtml(cursor, period, byDate, todayIso, revByDate, revTodayIso);
      cursor.setDate(cursor.getDate() + 1);
    }
    var dowRow = DOW_KO.map(function (name, i) {
      return '<span class="mc-dow-i' + (i === 5 ? ' mc-sat' : (i === 6 ? ' mc-sun' : '')) + '">' + name + '</span>';
    }).join('');

    box.classList.add('mc-cal');
    box.innerHTML =
      '<div class="mc-bar">' +
        '<button type="button" class="mc-nav" data-mc="prev" aria-label="이전달">‹</button>' +
        '<div class="mc-head">' +
          '<div class="mc-title">' + period.title + '<b class="mc-total' + (total ? '' : ' mc-zero') + '">' + total + '방</b>' + cleanAvgHtml(stats) + '</div>' +
          '<div class="mc-range">' + period.label + ' 정산</div>' +
        '</div>' +
        '<button type="button" class="mc-nav" data-mc="next" aria-label="다음달">›</button>' +
        '<button type="button" class="mc-today-btn" data-mc="today">오늘</button>' +
      '</div>' +
      cleanCompareHtml(period, total) +
      (revConfSum + revPlanSum > 0
        ? '<div class="mc-revsum">' +
            '<span class="mc-rs mc-rs-c">확정 <b>' + revShort(revConfSum) + '</b></span>' +
            '<span class="mc-rs mc-rs-p">예정 <b>' + revShort(revPlanSum) + '</b></span>' +
            '<span class="mc-rs mc-rs-t" title="확정 ' + yen(revConfSum) + ' + 예정 ' + yen(revPlanSum) + '">합계 <b>' + revShort(revConfSum + revPlanSum) + '</b></span>' +
          '</div>'
        : '') +
      '<div class="mc-dow">' + dowRow + '</div>' +
      '<div class="mc-grid">' + cells + '</div>';

    if (!box.getAttribute('data-mc-bound')) {
      box.setAttribute('data-mc-bound', '1');
      box.addEventListener('click', function (e) {
        var t = e.target;
        var btn = t && t.closest ? t.closest('[data-mc]') : null;
        if (btn) {
          var act = btn.getAttribute('data-mc');
          if (act === 'prev') { calGo(-1); return; }
          if (act === 'next') { calGo(1); return; }
          if (act === 'today') { calToday(); return; }
        }
        var cell = t && t.closest ? t.closest('.mc-cell[data-date]') : null;
        if (cell) MX.cleanDay(cell.getAttribute('data-date'));
      });
    }
    G.calReady = true;
    try { paintTrend(period); } catch (e) { console.warn('[mint] trend', e); }
    try { paintRevenue(period); } catch (e) { console.warn('[mint] revenue', e); }
    try { paintPay(period); } catch (e) { console.warn('[mint] pay', e); }
    return true;
  }

  function calGo(delta) {
    var a = calPeriod().anchor;
    G.calPeriod = periodOf(new Date(a.getFullYear(), a.getMonth() + delta, 1));
    paintCalendar();
  }
  function calToday() {
    G.calPeriod = periodOf(settleAnchor(new Date()));
    paintCalendar();
  }

  /* ───────── 청소 급료: 정산 기간 멤버별 예상 급료 ─────────
     방 실적 = shiwa 탭 방만(days[].staff.units, F=0 별도청구 제외 · Two room 2실)
     단가 = 개인별 실적 구간(0~29 ¥600 / 30~59 ¥650 / 60~89 ¥700 / 90~119 ¥750 / 120+ ¥800)
     + 데일리 리더 수당(days[].staff.leader) + 교통비(급여 계산 시트 H·K)
     이 표는 월말 성과급 정산용이라 EVELYN(주급)·mari(비용 ¥0)는 뺀다.
     EVELYN 주급은 위 매출·비용 요약의 shiwa 비용에 따로 넣는다(evelynPay). */
  var PAY_EXCLUDE = { 'EVELYN': 1, 'mari': 1 };
  /* 담당(D열)이 비어 있는 호실을 묶은 이름 — 방 수에는 들어가지만 급여·리더 계산에는 넣지 않는다. */
  var UNASSIGNED_NAME = '미배정';
  function payRate(units) {
    if (units >= 120) return 800;
    if (units >= 90) return 750;
    if (units >= 60) return 700;
    if (units >= 30) return 650;
    return 600;
  }
  function payMembers(period) {
    var d = D() || {};
    if (!period) return [];
    var by = {};
    function get(name) {
      if (!by[name]) by[name] = { name: name, units: 0, rooms: 0, leader: 0, tr: 0 };
      return by[name];
    }
    ((d.cleaning || {}).days || []).forEach(function (day) {
      var ds = String((day && day.date) || '');
      if (ds < period.startIso || ds >= period.endIso) return;
      (day.staff || []).forEach(function (s) {
        var nm = String((s && s.name) || '').trim();
        if (!nm || PAY_EXCLUDE[nm] || nm === UNASSIGNED_NAME) return;
        var e = get(nm);
        e.units += Number(s.units) || 0;
        e.rooms += Number(s.count) || 0;
      });
    });
    /* 데일리 리더 수당은 호실이 빈 리더 전용 행도 있어 따로 받은 목록에서 더한다. */
    ((d.cleaning || {}).leader || []).forEach(function (x) {
      var ds = String((x && x.d) || '');
      var nm = String((x && x.n) || '').trim();
      if (!nm || PAY_EXCLUDE[nm] || ds < period.startIso || ds >= period.endIso) return;
      get(nm).leader += Number(x.a) || 0;
    });
    ((d.cleaning_pay || {}).transport || []).forEach(function (x) {
      var ds = String((x && x.d) || '');
      var nm = String((x && x.n) || '').trim();
      if (!nm || PAY_EXCLUDE[nm] || ds < period.startIso || ds >= period.endIso) return;
      get(nm).tr += Number(x.a) || 0;
    });
    var out = [];
    Object.keys(by).forEach(function (k) {
      var e = by[k];
      if (!(e.units > 0 || e.leader > 0 || e.tr > 0)) return;
      e.rate = payRate(e.units);
      e.roomPay = e.units * e.rate;
      e.total = e.roomPay + e.leader + e.tr;
      out.push(e);
    });
    out.sort(function (a, b) { return b.total - a.total || String(a.name).localeCompare(String(b.name)); });
    return out;
  }

  /* 정산월 매출 합계 — cleanRevByDate() 의 날짜별 수입을 정산 기간(전월 25일 ~ 당월 24일)만 더한다.
     upToIso 를 주면 그날까지만(확정분) 더하므로 revOf(period, upToIso).total 과 같은 값이 된다. */
  function cleanRevOfPeriod(revByDate, period, upToIso) {
    if (!period) return 0;
    var map = revByDate || {};
    var sum = 0;
    Object.keys(map).forEach(function (ds) {
      if (ds < period.startIso || ds >= period.endIso) return;
      if (upToIso && ds > upToIso) return;
      sum += Number(map[ds]) || 0;
    });
    return sum;
  }

  /* 정산월 영업이익률(%) — '정산월 매출·비용 요약'(paintRevenue)과 같은 식.
     매출 = shiwa(최종청구+교통비 실비), 비용 = 멤버 급여 + EVELYN 주급.
     safe·OOKINI는 매출·비용 모두 합계에서 빼요(원본 금액은 참고용 표에 그대로 보여줌).
     지급 비용이 아직 입력되지 않은 달은 비율을 낼 수 없으므로 null. */
  function cleanMonthMargin(period, rev) {
    if (!period || !(rev > 0)) return null;
    var cost = 0;
    payMembers(period).forEach(function (m) { cost += Number(m.total) || 0; });
    cost += evelynPay(period).total;
    if (!(cost > 0)) return null;
    return (rev - cost) / rev * 100;
  }

  /* ───────── 청소 방 수 추이: 정산월(전월 25일~당월 24일)별 월 합계 ─────────
     shiwa(시아와세)만 센다(2026-12-30 세나님 지시) — 방 수 = cleaning_revenue.days 의 sn
     (shiwa 청구 방 수 · 7·8층 제외), 매출 = cleanRevByDate 합(s + 실비 교통비).
     safe·OOKINI 는 방 수·매출 어디에도 넣지 않는다.
     각 달 막대 아래에 그 달 매출도 K/M 으로 함께 보여준다. */
  /* ───────── EVELYN 주급: 위 매출·비용 요약의 shiwa 비용용 ─────────
     방 수 = shiwa 탭 F>0 행을 호실 수 그대로 센다(Two room도 1방). × ¥600
     + 데일리 리더 수당(있으면) + 교통비 실비(급여 계산 시트 Shiwa H·K).
     mari는 무료 협조라 비용 ¥0이라 넣지 않는다. */
  var EVELYN_NAME = 'EVELYN';
  var EVELYN_RATE = 600;
  function evelynPay(period) {
    var d = D() || {};
    var out = { rooms: 0, rate: EVELYN_RATE, roomPay: 0, leader: 0, tr: 0, total: 0 };
    if (!period) return out;
    ((d.cleaning || {}).days || []).forEach(function (day) {
      var ds = String((day && day.date) || '');
      if (ds < period.startIso || ds >= period.endIso) return;
      (day.staff || []).forEach(function (s) {
        if (String((s && s.name) || '').trim() !== EVELYN_NAME) return;
        /* charged = F>0 호실 수. 예전 데이터(charged 없음)는 units으로 대신한다. */
        out.rooms += Number(s.charged != null ? s.charged : s.units) || 0;
      });
    });
    ((d.cleaning || {}).leader || []).forEach(function (x) {
      if (String((x && x.n) || '').trim() !== EVELYN_NAME) return;
      var ds = String((x && x.d) || '');
      if (ds < period.startIso || ds >= period.endIso) return;
      out.leader += Number(x.a) || 0;
    });
    ((d.cleaning_pay || {}).transport || []).forEach(function (x) {
      if (String((x && x.n) || '').trim() !== EVELYN_NAME) return;
      var ds = String((x && x.d) || '');
      if (ds < period.startIso || ds >= period.endIso) return;
      out.tr += Number(x.a) || 0;
    });
    out.roomPay = out.rooms * out.rate;
    out.total = out.roomPay + out.leader + out.tr;
    return out;
  }

  function paintTrend(period) {
    var box = el('mx-clean-trend');
    if (!box || !period || !period.anchor) return false;
    var d = D() || {};
    var sums = {};   // 날짜별 shiwa 방 수(sn) — safe(fn)·OOKINI(on) 합계 제외 · 7·8층 제외
    ((d.cleaning_revenue || {}).days || []).forEach(function (x) {
      var ds = String((x && x.d) || '');
      var n = Number(x && x.sn) || 0;
      if (!ds || !isFinite(n) || n <= 0) return;
      sums[ds] = (sums[ds] || 0) + n;
    });
    var anchor = period.anchor;
    var revByDate = cleanRevByDate();
    var todayIso = dataTodayIso();
    var cols = [];
    for (var k = 11; k >= 0; k--) {
      var p = periodOf(new Date(anchor.getFullYear(), anchor.getMonth() - k, 1));
      var total = 0, has = false;
      Object.keys(sums).forEach(function (ds) {
        if (ds >= p.startIso && ds <= p.lastIso) { total += sums[ds]; has = true; }
      });
      var rev = cleanRevOfPeriod(revByDate, p);
      cols.push({ p: p, total: total, has: has, rev: rev, revConf: cleanRevOfPeriod(revByDate, p, todayIso) });
    }
    // 데이터가 있는 첫 달부터 보여준다(시트에 기록이 없는 앞 달은 접는다).
    var first = -1;
    cols.forEach(function (c, i) { if (first < 0 && (c.has || c.rev > 0)) first = i; });
    var shown = first < 0 ? [] : cols.slice(first);
    var max = 0, sum = 0, revSum = 0;
    shown.forEach(function (c) { if (c.total > max) max = c.total; sum += c.total; revSum += c.rev; });

    var head = '<div class="mct-head">' +
        '<span class="mct-title">📈 월별 청소 방 수 · 매출</span>' +
        '<span class="mct-sub">' + (shown.length ? '최근 ' + shown.length + '개월 · ' + esc(shown[shown.length - 1].p.title) + '까지 · shiwa만 · 7·8층 제외' : '기록 없음') + '</span>' +
      '</div>';

    var chart;
    if (!shown.length) {
      chart = '<p class="mct-empty">아직 청소 기록이 없어요.</p>';
    } else {
      chart = '<div class="mct-chart">' + shown.map(function (c) {
        var h = max ? Math.max(3, Math.round(c.total / max * 100)) : 0;
        var cur = c.p.anchor.getFullYear() === anchor.getFullYear() && c.p.anchor.getMonth() === anchor.getMonth();
        var running = c.p.lastIso >= todayIso;              // 진행 중인 정산월 = 확정·예정을 나눠 툴팁에
        var margin = cleanMonthMargin(c.p, c.rev);
        var tip = c.p.title + ' · ' + c.p.label + ' · ' + (c.has ? c.total + '방' : '방 기록 없음');
        if (c.rev > 0) {
          tip += ' · 매출 ' + yen(c.rev);
          if (running && c.revConf < c.rev) {
            tip += ' (확정 ' + yen(c.revConf) + ' · 예정 ' + yen(c.rev - c.revConf) + ')';
          }
        }
        if (margin !== null) tip += ' · 영업이익률 ' + margin.toFixed(1) + '%';
        return '<div class="mct-col' + (cur ? ' mct-cur' : '') + '" title="' + esc(tip) + '">' +
            '<div class="mct-track"><div class="mct-bar" style="height:' + h + '%"></div></div>' +
            '<span class="mct-val">' + (c.has ? c.total : '–') + '</span>' +
            '<span class="mct-rev">' + (c.rev > 0 ? revShort(c.rev) : '–') + '</span>' +
            '<span class="mct-m">' + (c.p.anchor.getMonth() + 1) + '월</span>' +
          '</div>';
      }).join('') + '</div>' +
      '<div class="mct-foot">' +
        '<span class="mct-frow">해당 정산월 합계 <b>' + sum + '방</b> · 월 평균 <b>' + Math.round(sum / shown.length) + '방</b> · 최고 <b>' + max + '방</b></span>' +
        (revSum > 0
          ? '<span class="mct-frow mct-frev">매출 합계 <b>' + revShort(revSum) + '</b> · 월 평균 <b>' + revShort(revSum / shown.length) + '</b></span>'
          : '') +
        '<span class="mct-frow">※ shiwa(시아와세)만 — safe·OOKINI 합계 제외</span>' +
        '<span class="mct-frow">※ 7·8층 호실(702·705·802·803·805) 매출 제외</span>' +
      '</div>';
    }
    box.innerHTML = head + chart;
    return true;
  }

  function paintPay(period) {
    var box = el('mx-clean-pay');
    if (!box) return false;
    var d = D() || {};
    var payData = d.cleaning_pay || {};
    var rows = payMembers(period);
    var total = 0, units = 0;
    rows.forEach(function (r) { total += r.total; units += r.units; });

    var head = '<div class="mcp-head">' +
        '<span class="mcp-title">💰 shiwa 멤버별 예상 급료</span>' +
        '<span class="mcp-period">' + esc(period.label) + '</span>' +
      '</div>' +
      '<div class="mcp-sum"><b>' + yen(total) + '</b><span>' + units + '실 · ' + rows.length + '명</span></div>';

    var body;
    if (!rows.length) {
      body = '<p class="mcp-empty">이 정산 기간 배정이 아직 없어요.</p>';
    } else {
      body = '<div class="mcp-grid mcp-h">' +
          '<span>이름</span><span>방</span><span>단가</span><span>방 급여</span><span>리더</span><span>교통</span><span>합계</span>' +
        '</div>' +
        rows.map(function (r) {
          return '<div class="mcp-grid">' +
            '<span class="mcp-name">' + esc(r.name) + '</span>' +
            '<span class="mcp-u">' + r.units + '</span>' +
            '<span class="mcp-rate">' + yen(r.rate).replace('¥', '') + '</span>' +
            '<span class="mcp-pay">' + yen(r.roomPay) + '</span>' +
            '<span class="mcp-sub">' + (r.leader ? yen(r.leader) : '–') + '</span>' +
            '<span class="mcp-sub">' + (r.tr ? yen(r.tr) : '–') + '</span>' +
            '<span class="mcp-tot">' + yen(r.total) + '</span>' +
          '</div>';
        }).join('');
    }

    var notes = [];   // 늘 보이는 상태 줄
    var more = [];    // 접어 두는 기준 각주(F12)
    if (payData.ok === false) {
      notes.push('⚠️ 교통비 시트를 못 읽어 방 급여·리더 수당만 보여줘요' + (payData.error ? ' (' + esc(String(payData.error).slice(0, 40)) + ')' : ''));
    } else if (payData.last_date) {
      var ld = String(payData.last_date);
      notes.push('교통비는 급여 계산 시트 입력분(' + ld.slice(5).replace('-', '/') + '까지)');
    }
    more.push('shiwa 방만 · 별도 청구(F=0) 제외 · Two room 2실 계산');
    more.push('EVELYN 주급(방당 ¥600)은 위 매출·비용 요약의 shiwa 비용에 포함 · mari 비용 ¥0(무료 협조) — 이 표는 월말 성과급 정산용이라 둘 다 빠져요');
    if (period.lastIso >= isoOfDate(new Date())) {
      notes.unshift('진행 중인 정산월 — 지금까지 배정된 방까지만 반영');
    }

    box.innerHTML = head + body
      + (notes.length ? '<div class="mcp-note">' + notes.map(esc).join('<br>') + '</div>' : '')
      + '<details class="foot-more"><summary>기준 보기</summary><div class="mcp-note">' + more.map(esc).join('<br>') + '</div></details>';
    return true;
  }

  /* ───────── 청소 매출·비용: 정산 기간 클라이언트별(shiwa·safe·OOKINI) ─────────
     매출·방 수 집계는 shiwa(시아와세)만 센다(2026-12-30 세나님 지시 "시이와세만 카운트해줘").
     safe·OOKINI의 금액(f·fe·fl·o·oe·ol)과 건수(fn·on)는 참고용으로 그대로 모으되
     total·방 수·차액·영업이익률 어디에도 합산하지 않는다.
     매출(고객 청구)은 파랑, 비용(실제 지급)은 빨강, 차액은 초록으로 나눠 보여준다.
     - shiwa 매출 = 최종청구금액 Z(방 청구 = 단가·추가금, + 데일리 리더 수당) + 실비 교통비.
       교통비 열이 없어 급여 계산 시트의 실비 교통비(H·K)를 그대로 고객 청구에 더한다.
       7·8층 호실(702·705·802·803·805)은 서버(build_cleaning_revenue)가 매출에서만 빼고
       뺀 금액·건수를 날마다 x78·n78에 남긴다(배정·급여·리더 수당은 그대로).
     - shiwa 비용 = 멤버 급여(방 급여 + 리더 수당, 월말 정산 대상) + EVELYN 주급(방당 ¥600 · 리더 수당 · 교통비)
       + 교통비 실비(지급분). mari는 비용 ¥0(무료 협조)이라 비용에 없다. 매출은 mari·EVELYN이 청소한 방도
       고객에게 청구되는 실제 매출이므로 한 푼도 빼지 않고 전액 계산한다(청소 + 리더 수당 + 교통비 실비).
     - safe·OOKINI 매출 = 청소 관리 시트의 청구액(교통비가 이미 포함 — 이중 합산 금지). 합계 제외(참고용).
     - safe·OOKINI 비용 = 급여 시트 같은 이름 탭의 실제 지급액(급여 + 교통 + 세탁 + 그 외). 합계 제외(참고용). */
  function revOf(period, upToIso) {
    var d = D() || {};
    var out = {
      s: 0, sr: 0, sl: 0, sv: 0, f: 0, fe: 0, fl: 0, o: 0, oe: 0, ol: 0, tr: 0,
      sn: 0, fn: 0, on: 0, x78: 0, n78: 0, has: false, last: ''
    };
    if (!period) return out;
    ((d.cleaning_revenue || {}).days || []).forEach(function (x) {
      var ds = String((x && x.d) || '');
      if (!ds || ds < period.startIso || ds >= period.endIso) return;
      if (upToIso && ds > upToIso) return;   // 확정분: 오늘까지만
      var s = Number(x.s) || 0, f = Number(x.f) || 0, o = Number(x.o) || 0;
      out.s += s; out.sr += Number(x.sr) || 0; out.sl += Number(x.sl) || 0;
      out.sv += Number(x.sv) || 0;
      out.f += f; out.fe += Number(x.fe) || 0; out.fl += Number(x.fl) || 0;
      out.o += o; out.oe += Number(x.oe) || 0; out.ol += Number(x.ol) || 0;
      out.sn += Number(x.sn) || 0; out.fn += Number(x.fn) || 0; out.on += Number(x.on) || 0;
      out.x78 += Number(x.x78) || 0; out.n78 += Number(x.n78) || 0;
      if (s > 0) out.has = true;   // shiwa만 — safe·OOKINI만 있는 날은 '기록 없음'
      if (ds > out.last) out.last = ds;
    });
    ((d.cleaning_pay || {}).transport || []).forEach(function (x) {
      var ds = String((x && x.d) || '');
      if (!ds || ds < period.startIso || ds >= period.endIso) return;
      if (upToIso && ds > upToIso) return;   // 확정분: 오늘까지만
      var a = Number(x.a) || 0;
      if (a > 0) out.has = true;
      out.tr += a;
    });
    out.total = out.s + out.tr;   // shiwa만 — safe(f)·OOKINI(o)는 합계 제외
    return out;
  }

  /* 사무실 탭 🧹 청소 사업부 카드용 — 정산월(전월 25일 ~ 당월 24일) 확정·예상 매출.
     - 확정 = 정산 시작일 ~ 오늘(DATA.today, 없으면 JST 오늘)까지 시트에 입력된 청구 합계
     - 예상 = 정산월 전체(전월 25일 ~ 당월 24일)에 시트에 입력된 청구 합계 — 아직 오지 않은 날의
       예정·배정분까지 포함한다(시트에 아직 없으면 확정과 같은 값이 된다).
     계산식은 청소사업 탭 '정산월 매출·비용 요약'의 총 매출(revOf)과 같다:
     shiwa 최종청구금액 + 실비 교통비 (safe·OOKINI는 합계 제외). 방 수는 shiwa 청구 방 수(sn)만 센다. */
  function cleanRevenue() {
    var d = D() || {};
    var rev = d.cleaning_revenue || {};
    if (rev.ok === false && !((rev.days || []).length)) return { ok: false, error: rev.error || '' };
    var todayIso = String(d.today || '').slice(0, 10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(todayIso)) todayIso = isoOfDate(new Date());
    var td = dateFromIso(todayIso) || new Date();
    var period = periodOf(settleAnchor(td));
    var conf = revOf(period, todayIso);
    var exp = revOf(period);
    function roomsOf(o) { return Number(o.sn) || 0; }   // shiwa 방 수만 — safe(fn)·OOKINI(on) 제외
    var pct = exp.total > 0 ? Math.max(0, Math.min(100, conf.total * 100 / exp.total)) : 0;
    function md(iso) { return String(iso || '').slice(5).replace('-', '/'); }
    var remain = todayIso > period.lastIso ? 0 : Math.max(0, dayGap(dateFromIso(todayIso), period.last));
    return {
      ok: true,
      has: exp.has,
      todayIso: todayIso,
      startIso: period.startIso,
      lastIso: period.lastIso,
      label: period.label,
      title: period.title,
      confFrom: md(period.startIso),
      confTo: md(todayIso),
      expTo: md(period.lastIso),
      conf: conf,
      exp: exp,
      confRooms: roomsOf(conf),
      expRooms: roomsOf(exp),
      pct: Math.round(pct),
      remain: remain
    };
  }

  /* 급여 시트 safe·OOKINI 탭의 실제 지급 비용(정산 기간 합계). */
  function costOf(period, client) {
    var d = D() || {};
    var out = { sal: 0, tr: 0, la: 0, ot: 0, tot: 0, n: 0, has: false };
    if (!period) return out;
    ((d.cleaning_pay || {}).costs || []).forEach(function (x) {
      if (String((x && x.c) || '') !== client) return;
      var ds = String((x && x.d) || '');
      if (!ds || ds < period.startIso || ds >= period.endIso) return;
      out.has = true;
      out.n += Number(x.n) || 1;
      out.sal += Number(x.sal) || 0;
      out.tr += Number(x.tr) || 0;
      out.la += Number(x.la) || 0;
      out.ot += Number(x.ot) || 0;
      out.tot += Number(x.tot) || 0;
    });
    return out;
  }

  /* 음수는 '−¥1,234'로 보여준다(차액·차감 줄). */
  function syen(v) {
    var n = Math.round(Number(v) || 0);
    return (n < 0 ? '−' : '') + '¥' + Math.abs(n).toLocaleString('en-US');
  }

  function paintRevenue(period) {
    var box = el('mx-clean-revenue');
    if (!box || !period) return false;
    var d = D() || {};
    var revData = d.cleaning_revenue || {};
    var payData = d.cleaning_pay || {};
    var r = revOf(period);

    var shiwaPay = 0, shiwaTr = 0;
    payMembers(period).forEach(function (m) {
      shiwaPay += Number(m.total) || 0;
      shiwaTr += Number(m.tr) || 0;
    });
    var shiwaWage = shiwaPay - shiwaTr;   // 방 급여 + 리더 수당(월말 정산 대상 멤버)
    var ev = evelynPay(period);           // EVELYN 주급(방당 ¥600 + 리더 + 교통)
    var shiwaTrPaid = shiwaTr + ev.tr;    // 실제 지급한 shiwa 교통비 실비
    var shiwaTrOther = Math.max(0, r.tr - shiwaTrPaid);   // mari 교통비: 매출엔 포함, 지급은 별도(비용 ¥0)
    var safeC = costOf(period, 'safe');
    var kokC = costOf(period, 'OOKINI');

    var shiwaRev = r.sr + r.sl + r.sv + r.tr;
    var shiwaCost = shiwaPay + ev.total;
    /* 합계(총 매출·총 비용·차액·영업이익률)는 shiwa만 — safe·OOKINI는 참고용(합계 제외, 2026-12-30). */
    var totalRev = shiwaRev;
    var totalCost = shiwaCost;
    var net = totalRev - totalCost;

    var head = '<div class="mcr-head">' +
        '<span class="mcr-title">💵 정산월 매출 · 비용 요약</span>' +
        '<span class="mcr-period">' + esc(period.label) + '</span>' +
      '</div>';

    if (!r.has && !(safeC.has || kokC.has)) {
      box.innerHTML = head + '<p class="mcr-empty">이 정산 기간 청구·지급 기록이 아직 없어요.</p>';
      return true;
    }

    /* vcls: rev(파랑) · cost(빨강) · adj(회색) · none(미입력) */
    function row(label, hint, val, cls, vcls) {
      return '<div class="mcr-row' + (cls ? ' ' + cls : '') + '">' +
          '<span class="mcr-l">' + label + (hint ? '<i>' + hint + '</i>' : '') + '</span>' +
          '<span class="mcr-v' + (vcls ? ' ' + vcls : '') + '">' + val + '</span>' +
        '</div>';
    }
    function sec(kind) {
      return '<div class="mcr-sec ' + kind + '">' + (kind === 'rev' ? '매출' : '비용') + '</div>';
    }
    function blockHead(name, revV, costV, extra, excl) {
      return '<div class="mcr-bh">' +
          '<b class="mcr-bn">' + esc(name) + '</b>' + (extra ? '<span class="mcr-bx">' + esc(extra) + '</span>' : '') +
          (excl ? '<span class="mcr-bx excl">합계 제외</span>' : '') +
          '<span class="mcr-bt rev">매출 ' + syen(revV) + '</span>' +
          '<span class="mcr-bt cost">비용 ' + syen(costV) + '</span>' +
        '</div>';
    }
    function diffLine(v) {
      return '<div class="mcr-diff"><span>차액</span><b class="' + (v < 0 ? 'neg' : '') + '">' + syen(v) + '</b></div>';
    }
    function diffMissing() {
      return '<div class="mcr-diff"><span>차액</span><b class="none">비용 미입력</b></div>';
    }

    var missing = [];   // 매출은 있는데 지급 비용 줄이 없는 클라이언트(차액 표시 주의) — 합계에 드는 shiwa만

    /* ── shiwa ── */
    var shiwa = blockHead('shiwa', shiwaRev, shiwaCost, r.sn + '방') + sec('rev');
    shiwa += row('청소', r.sn + '방', yen(r.sr), '', 'rev');
    if (r.sl > 0) shiwa += row('데일리 리더 수당', '', yen(r.sl), '', 'rev');
    if (r.sv > 0) shiwa += row('그 외 청구', '', yen(r.sv), '', 'rev');
    if (r.tr > 0) shiwa += row('교통비 실비', '고객 청구', yen(r.tr), '', 'rev');
    shiwa += row('매출 소계', '', yen(shiwaRev), 'mcr-tot', 'rev') + sec('cost');
    shiwa += row('멤버 급여', '방 급여+리더 수당 · mari ¥0', yen(shiwaWage), '', 'cost');
    if (ev.total > 0) {
      var evHint = ev.rooms + '방 × ¥600' + (ev.leader > 0 ? ' + 리더 ' + yen(ev.leader) : '') + (ev.tr > 0 ? ' + 교통 ' + yen(ev.tr) : '');
      shiwa += row('EVELYN 주급', evHint, yen(ev.total), '', 'cost');
    }
    if (shiwaTrPaid > 0) shiwa += row('교통비 실비', shiwaTrOther > 0 ? '고객 청구분 지급 · mari 별도' : '고객 청구분 지급 · EVELYN 포함', yen(shiwaTrPaid), '', 'cost');
    shiwa += row('비용 소계', '', yen(shiwaCost), 'mcr-tot', 'cost');
    var shiwaMissing = (shiwaCost <= 0 && shiwaRev > 0);
    shiwa += shiwaMissing ? diffMissing() : diffLine(shiwaRev - shiwaCost);

    /* ── safe · OOKINI (참고용 · 합계 제외) ── */
    function clientBlock(name, revV, cnt, c, extraNote) {
      var h = blockHead(name, revV, c.tot, cnt, true);
      h += sec('rev');
      h += row('청소', extraNote, yen(revV), '', 'rev');
      h += row('매출 소계', '', yen(revV), 'mcr-tot', 'rev') + sec('cost');
      if (!c.has) {
        h += row('급여·교통·세탁', '시트 입력 없음', '미입력', '', 'none');
      } else if (c.tot <= 0) {
        h += row('급여·교통·세탁', '', '¥0', '', 'cost');
      } else {
        if (c.sal > 0) h += row('급여', '', yen(c.sal), '', 'cost');
        if (c.tr > 0) h += row('교통비', '', yen(c.tr), '', 'cost');
        if (c.la > 0) h += row('세탁비', '', yen(c.la), '', 'cost');
        if (c.ot > 0) h += row('그 외 비용', '', yen(c.ot), '', 'cost');
      }
      h += row('비용 소계', '', c.has ? yen(c.tot) : '미입력', 'mcr-tot', 'cost');
      /* 비용 줄이 아직 없는 달은 매출만 남아 차액이 부풀려 보이므로 숫자 대신 '비용 미입력'으로 둔다. */
      h += c.has ? diffLine(revV - c.tot) : diffMissing();
      /* safe·OOKINI는 참고용 블록이라 합계 경고(missing)에는 넣지 않는다. */
      return h;
    }

    if (shiwaMissing) missing.push('shiwa');

    var safeHtml = clientBlock('safe', r.f, r.fn + '건', safeC, '교통·세탁 포함');
    var kokHtml = clientBlock('OOKINI', r.o, r.on + '건', kokC, '교통 포함');

    var notes = [];   // 늘 보이는 상태·경고 줄
    var more = [];    // 접어 두는 기준 각주(F12)
    /* 영업이익률 = 차액 ÷ 총 매출 (총 매출이 0이면 '-') */
    var margin = totalRev > 0 ? (net / totalRev) * 100 : null;
    var marginTxt = margin === null ? '-'
      : (margin < 0 ? '−' : '') + Math.abs(margin).toFixed(1) + '%';
    var marginTip = margin === null
      ? 'shiwa 매출이 없어 영업이익률을 낼 수 없어요'
      : '영업이익률 = 차액 ' + syen(net) + ' ÷ shiwa 매출 ' + syen(totalRev) + ' = ' + marginTxt;
    if (period.lastIso >= isoOfDate(new Date())) {
      notes.push('진행 중인 정산월 — 지금까지 입력된 배정·청구까지' + (r.last ? ' (' + r.last.slice(5).replace('-', '/') + ')' : ''));
    }
    if (r.n78 > 0) {
      notes.push('🚫 7·8층 호실(702·705·802·803·805)은 매출에서 빼요 — 이 기간 ' + yen(r.x78) + ' · ' + r.n78 + '방 제외 (배정·급여·리더 수당은 그대로)');
    }
    if (revData.ok === false) {
      notes.push('⚠️ 매출 시트 일부를 못 읽었어요' + (revData.error ? ' (' + esc(String(revData.error).slice(0, 40)) + ')' : ''));
    }
    if (payData.cost_error) {
      notes.push('⚠️ 지급 비용 시트를 못 읽었어요 (' + esc(String(payData.cost_error).slice(0, 40)) + ')');
    }
    if (missing.length) {
      notes.push('⚠️ ' + missing.join('·') + ' 지급 비용이 아직 입력되지 않았어요 — 그 몫의 차액은 매출만 반영돼 있어요');
    }
    more.push('shiwa 교통비 실비는 급여 시트 입력분 그대로 고객 청구에 더했어요' +
      (payData.last_date ? ' (' + String(payData.last_date).slice(5).replace('-', '/') + '까지)' : ''));
    more.push('매출·방 수·차액·영업이익률 합계는 shiwa(시아와세)만 — safe·OOKINI는 합계 제외(아래 참고 블록)');
    more.push('7·8층 호실(702·705·802·803·805)은 매출에서만 빼요 — 청소 배정·방 수 달력·급여·데일리 리더 수당은 그대로예요');
    more.push('mari 청소 비용 ¥0(무료 협조) · EVELYN 주급(방당 ¥600 · 별도 청구 F=0 방 제외)은 위 shiwa 비용에 포함 — 아래 월말 정산 표에서는 빠져요');
    if (shiwaTrOther > 0) {
      more.push('shiwa 교통비 실비 중 mari 몫 ' + yen(shiwaTrOther) + '은 매출에만 들어가고 지급은 별도(비용 ¥0) — 그래서 매출 교통비와 지급 교통비가 그만큼 차이 나요');
    }
    more.push('safe·OOKINI 비용은 급여 시트 해당 탭의 실제 지급액(급여+교통+세탁+그 외) — 합계 제외 참고용');
    if (r.fe > 0 || r.oe > 0) {
      more.push('safe·OOKINI 청구액엔 교통비가 이미 포함 — 이중 합산 없음' +
        ' (safe ' + yen(r.fe) + ' · OOKINI ' + yen(r.oe) + ')');
    } else {
      more.push('safe·OOKINI 청구액엔 교통비가 이미 포함 — 이중 합산 없음');
    }
    if (r.ol > 0) {
      more.push('OOKINI 청구식은 세탁비(L열)를 빼고 계산돼요 — 이번 기간 ' + yen(r.ol) + '은 청구서에서 빠져 있어요');
    }

    box.innerHTML = head +
      '<div class="mcr-kpi">' +
        '<div class="mcr-k rev" title="shiwa 매출 — safe·OOKINI 합계 제외"><span class="mcr-kk">shiwa 매출</span><b>' + syen(totalRev) + '</b></div>' +
        '<div class="mcr-k cost" title="shiwa 비용 — safe·OOKINI 합계 제외"><span class="mcr-kk">shiwa 비용</span><b>' + syen(totalCost) + '</b></div>' +
        '<div class="mcr-k marg' + (margin !== null && margin < 0 ? ' neg' : '') + '" title="' + esc(marginTip) + '">' +
          '<span class="mcr-kk">영업이익률</span><b>' + marginTxt + '</b></div>' +
      '</div>' +
      '<div class="mcr-net' + (net < 0 ? ' neg' : '') + '"><span>차액 (shiwa)</span><b>' + syen(net) + '</b></div>' +
      '<div class="mcr-block">' + shiwa + '</div>' +
      '<div class="mcr-block">' + safeHtml + '</div>' +
      '<div class="mcr-block">' + kokHtml + '</div>' +
      (notes.length ? '<div class="mcr-note">' + notes.map(esc).join('<br>') + '</div>' : '') +
      '<details class="foot-more"><summary>기준 보기</summary><div class="mcr-note">' + more.map(esc).join('<br>') + '</div></details>';
    return true;
  }

  function cleanDayModal(day) {
    var html = '<div class="mx-cal-detail">' +
      '<div style="display:flex;gap:6px;align-items:center;margin-bottom:8px;flex-wrap:wrap;">' +
        ((day.total || 0) > 0
          ? '<span class="badge b-run">총 ' + (day.total || 0) + '방</span>'
          : (day.mint_ok ? '<span class="badge b-hold">일정만 · OK ' + day.mint_ok + '명</span>' : '<span class="badge b-hold">총 0방</span>')) +
        '<span class="t-meta" style="margin:0;">' + esc(day.date) + ' (' + esc(day.dow) + ')' + (day.label ? ' · ' + esc(day.label) : '') + (day.past ? ' · 지난 배정' : '') + '</span>' +
      '</div>' +
      ((day.staff || []).map(function (st) {
        return '<div class="cl-row">' +
          '<div class="cl-who">' + (st.name === UNASSIGNED_NAME ? '<span style="color:#B45309;">🕓 미배정</span>' : esc(st.name)) + (st.warn ? ' ⚠️' : '') + (st.status ? '<div style="font-size: 10px;color:#8AA096;font-weight:800;">' + esc(st.status) + '</div>' : '') + '</div>' +
          '<div class="cl-cnt">' + (st.count || 0) + '방</div>' +
          '<div class="cl-rooms">' + ((st.rooms || []).map(function (r) { return '<span class="rm-tag">' + esc(r) + '</span>'; }).join('') || '<span class="t-meta">호실 미기재</span>') + '</div>' +
        '</div>';
      }).join('') || (day.mint_ok ? '' : '<p class="t-meta">배정 없음</p>')) +
      (day.mint_ok ? '<p class="t-meta" style="margin-top:6px;">MINT 일정표 담당 확정(OK) ' + day.mint_ok + '명 · 호실/담당 상세는 아직 입력 전</p>' : '') +
      ((day.off || []).length ? '<div style="margin-top:8px;font-size:10.5px;font-weight:800;color:#8A5A12;">🌙 휴무 ' + day.off.length + '명 · ' + day.off.map(esc).join(' · ') + '</div>' : '') +
      '</div>';
    openSheet('🧹 ' + day.date + ' 청소 배정', html);
  }

  /* 청소 달력은 외부 라이브러리 없이 직접 그린다(정산 기간 25일~24일 · 앞뒤 주 흐림 처리). */
  function ensureCalendar() {
    try { paintCalendar(); } catch (e) { console.warn('[mint] cal', e); return Promise.resolve(false); }
    return Promise.resolve(true);
  }

  function cleanRefresh() {
    paintCalendar();
  }

  function syncCleanCalendar() {
    // 표/달력 전환을 없애고 달력 + 7일 표를 한 화면에 같이 보여준다(2026-12-05).
    return ensureCalendar();
  }

  MX.cleanView = function () {
    return syncCleanCalendar();
  };
  MX.cleanSync = syncCleanCalendar;
  MX.cleanRevenue = cleanRevenue;   // 사무실 탭 청소 카드의 정산월 확정·예상 매출
  MX.cleanDay = function (date) {
    var d = D();
    var day = ((d && d.cleaning && d.cleaning.days) || []).filter(function (x) { return x.date === date; })[0];
    if (day) cleanDayModal(day);
  };

  /* ───────── 모달 시트 헬퍼 ───────── */
  function openSheet(title, html) {
    var t = el('modal-title'), b = el('modal-body'), bg = el('modal-bg');
    if (!t || !b || !bg) return;
    t.innerText = title;
    b.innerHTML = html;
    bg.classList.add('open');
    initSheet();
    try { if (window.autosize) window.autosize.update(b.querySelectorAll('textarea')); } catch (e) {}
  }
  MX.openSheet = openSheet;

  function initSheet() {
    var modal = document.querySelector('#modal-bg .modal');
    if (!modal || modal.dataset.mxSheet) return;
    modal.dataset.mxSheet = '1';
    var startY = 0, dy = 0, dragging = false;
    modal.addEventListener('touchstart', function (e) {
      if (window.innerWidth > 640 || !e.touches || !e.touches.length) return;
      var body = modal.querySelector('#modal-body');
      if (body && body.scrollTop > 0) { dragging = false; return; }
      startY = e.touches[0].clientY; dy = 0; dragging = true;
      modal.classList.add('mx-dragging');
    }, { passive: true });
    modal.addEventListener('touchmove', function (e) {
      if (!dragging) return;
      dy = e.touches[0].clientY - startY;
      if (dy < 0) dy = 0;
      modal.style.transform = 'translateY(' + dy + 'px)';
    }, { passive: true });
    modal.addEventListener('touchend', function () {
      if (!dragging) return;
      dragging = false;
      modal.classList.remove('mx-dragging');
      modal.classList.add('mx-snap-back');
      modal.style.transform = '';
      if (dy > 110) { try { if (typeof closeModal === 'function') closeModal(); } catch (e) {} }
      setTimeout(function () { modal.classList.remove('mx-snap-back'); }, 220);
      dy = 0;
    });
    modal.addEventListener('touchcancel', function () {
      dragging = false; dy = 0; modal.classList.remove('mx-dragging'); modal.style.transform = '';
    });
  }

  /* ───────── PhotoSwipe ───────── */
  var pswpReady = null;
  function ensurePswp() {
    if (pswpReady) return pswpReady;
    pswpReady = loadStyle(CDN.pswpCss)
      .then(function () { return loadScript(CDN.pswp); })
      .then(function () { return loadScript(CDN.pswpLb); })
      .then(function () { return !!(window.PhotoSwipe); })
      .catch(function () { return false; });
    return pswpReady;
  }
  MX.openPhoto = function (src, alt) {
    if (!src) return;
    ensurePswp().then(function (ok) {
      if (!ok || !window.PhotoSwipe) { window.open(src, '_blank'); return; }
      var probe = new Image();
      var go = function (w, h) {
        try {
          var pswp = new window.PhotoSwipe({
            dataSource: [{ src: src, width: Math.max(600, w || 1200), height: Math.max(600, h || 1600), alt: alt || '' }],
            bgOpacity: 0.94,
            showHideAnimationType: 'zoom',
            pswpModule: window.PhotoSwipe
          });
          pswp.init();
        } catch (e) { window.open(src, '_blank'); }
      };
      probe.onload = function () { go(probe.naturalWidth, probe.naturalHeight); };
      probe.onerror = function () { go(1200, 1600); };
      probe.src = src;
      if (probe.complete && probe.naturalWidth) go(probe.naturalWidth, probe.naturalHeight);
    });
  };

  /* ───────── confetti ───────── */
  function burst() {
    if (!window.confetti) return;
    var colors = ['#0F9B7F', '#5FC6A8', '#C89A4B', '#E8D7A8', '#DCF4EC'];
    try {
      window.confetti({ particleCount: 80, spread: 68, startVelocity: 32, origin: { y: 0.72 }, colors: colors, scalar: 0.9, ticks: 150 });
      setTimeout(function () {
        window.confetti({ particleCount: 34, angle: 60, spread: 52, origin: { x: 0, y: 0.8 }, colors: colors, scalar: 0.8 });
        window.confetti({ particleCount: 34, angle: 120, spread: 52, origin: { x: 1, y: 0.8 }, colors: colors, scalar: 0.8 });
      }, 130);
    } catch (e) {}
  }
  MX.burst = burst;

  /* ───────── 복사 ───────── */
  function copyText(text) {
    text = String(text || '');
    if (!text) return;
    var done = function () { toast(text + ' 복사했어'); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(function () { legacyCopy(text, done); });
    } else legacyCopy(text, done);
  }
  function legacyCopy(text, done) {
    try {
      var ta = document.createElement('textarea');
      ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove(); done();
    } catch (e) { toast('복사하지 못했어', 'error'); }
  }
  document.addEventListener('click', function (e) {
    var t = e.target.closest ? e.target.closest('[data-copy]') : null;
    if (!t) return;
    /* 카드의 onclick(openTicket)보다 먼저 잡아야 모달이 같이 열리지 않는다 → 캡처 단계 */
    e.preventDefault(); e.stopPropagation();
    copyText(t.getAttribute('data-copy'));
  }, true);

  /* 이미지 확대: 비밀 탭 사진 · 오피스 일러스트 */
  document.addEventListener('click', function (e) {
    if (!e.target || !e.target.closest) return;
    var img = e.target.closest('#secret-list img.s-img');
    if (img) {
      e.preventDefault();
      MX.openPhoto(img.currentSrc || img.getAttribute('data-src') || img.getAttribute('src'), img.alt || '사진');
      return;
    }
    var office = e.target.closest('#office-img');
    if (office) {
      var src = office.currentSrc || office.getAttribute('src') || office.getAttribute('data-src');
      if (src) MX.openPhoto(src, 'MINT Office');
    }
  });

  /* ───────── 통합 검색 ───────── */
  var TABS = [
    { key: 'map', label: '사무실', icon: '🏢', sub: '오피스 · 실시간 접수 큐' },
    { key: 'briefing', label: '브리핑', icon: '📰', sub: 'CEO 데스크 · 아카네 브리핑' },
    { key: 'queue', label: '접수큐', icon: '📋', sub: '티켓 · 의견 정리' },
    { key: 'meeting', label: '라운지', icon: '💬', sub: '팀 실시간 수다' },
    { key: 'realestate', label: '부동산사업', icon: '🏘️', sub: '민트부동산 접수 · 매출 · 미수금' },
    { key: 'airbnb', label: '숙박사업', icon: '🛏️', sub: '에어비앤비 목표 달성 · 예약 현황' },
    { key: 'clean', label: '청소사업', icon: '🧹', sub: '7일 배정 · 월간 달력' },
    { key: 'secret', label: '비밀', icon: '🤫', sub: '비밀놀이 9종 카드' }
  ];

  function buildIndex() {
    var d = D(); if (!d) return [];
    var out = TABS.map(function (t) {
      return { type: 'tab', icon: t.icon, title: t.label, sub: t.sub, badge: '이동', keys: t.label + ' ' + t.sub + ' ' + t.key, run: function () { goTab(t.key); } };
    });
    (d.tickets || []).forEach(function (t, i) {
      var tk = (t.ticket || '').trim();
      out.push({
        type: 'ticket', icon: '🎫',
        title: (tk ? tk + ' · ' : '') + (t.title || '-'),
        sub: [t.area, t.status, t.owner ? '실행 ' + t.owner : ''].filter(Boolean).join(' · '),
        badge: t.status || '티켓',
        keys: [tk, t.title, t.memo, t.area, t.owner, t.verifier, t.status, t.deadline].join(' '),
        ticket: tk,
        run: function () { showTab('queue', document.querySelector('.tab-btn[data-tab="queue"]')); try { openTicket(i); } catch (e) {} }
      });
    });
    ['미카', '미유', '아카네', '아이미', '유키'].forEach(function (name) {
      var r = (typeof ROLES !== 'undefined' && ROLES[name]) || {};
      out.push({
        type: 'member', icon: r.emoji || '👤', title: name,
        sub: (r.dept || '') + (r.title && r.title !== r.dept ? ' · ' + r.title : ''),
        badge: '멤버', keys: name + ' ' + (r.dept || '') + ' ' + (r.title || '') + ' ' + (r.desc || ''),
        run: function () { try { openMember(name); } catch (e) {} }
      });
    });
    var days = ((d.cleaning || {}).days || []).filter(function (day) { return !day.past && ((day.total || 0) > 0 || day.mint_ok); });
    days.forEach(function (day) {
      var names = (day.staff || []).map(function (s) { return s.name; }).join(' ');
      var rooms = (day.staff || []).reduce(function (a, s) { return a.concat(s.rooms || []); }, []).join(' ');
      var head = (day.total || 0) > 0 ? ((day.total || 0) + '방') : ('OK ' + (day.mint_ok || 0) + '명');
      out.push({
        type: 'clean', icon: '🧹',
        title: (day.date || '').slice(5).replace('-', '/') + ' (' + (day.dow || '') + ') · ' + head,
        sub: (day.staff || []).map(function (s) { return s.name + ' ' + s.count + '방'; }).join(' · ') || '배정 없음',
        badge: '청소',
        keys: [day.date, day.label, day.dow, names, rooms, '청소사업 청소 배정'].join(' '),
        run: function () {
          goTab('clean');
          setTimeout(function () {
            var card = null;
            var cards = document.querySelectorAll('#clean-list .clean-day');
            for (var i = 0; i < cards.length; i++) {
              if (cards[i].getAttribute('data-mx-date') === day.date) { card = cards[i]; break; }
            }
            if (!card) { try { cleanDayModal(day); } catch (e) {} return; }
            card.scrollIntoView({ behavior: 'smooth', block: 'center' });
            card.style.transition = 'box-shadow .3s';
            card.style.boxShadow = '0 0 0 3px rgba(15,155,127,.35)';
            setTimeout(function (c) { c.style.boxShadow = ''; }, 1600, card);
          }, 150);
        }
      });
    });
    try {
      if (typeof SEC_DATA !== 'undefined' && SEC_DATA && SEC_DATA.cards) {
        SEC_DATA.cards.forEach(function (c) {
          (c.items || []).forEach(function (x) {
            out.push({
              type: 'secret', icon: '🤫', title: x.name || '-', sub: [x.shop, x.area, x.today].filter(Boolean).join(' · '), badge: '비밀',
              keys: [x.name, x.shop, x.area, x.cup, x.tag, c.title].join(' '),
              run: function () {
                goTab('secret');
                setTimeout(function () {
                  var s = el('s-search');
                  if (s) { s.value = x.name || ''; try { renderSecret(); } catch (e) {} s.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
                }, 150);
              }
            });
          });
        });
      }
    } catch (e) {}
    return out;
  }

  var searchState = { items: [], results: [], idx: 0 };

  function buildSearchDom() {
    if (el('mx-search')) return;
    var wrap = document.createElement('div');
    wrap.id = 'mx-search';
    wrap.className = 'mx-search';
    wrap.innerHTML =
      '<div class="mx-panel" role="dialog" aria-modal="true" aria-label="통합 검색">' +
        '<div class="mx-inwrap"><span class="ico">🔍</span>' +
          '<input id="mx-q" type="text" autocomplete="off" enterkeyhint="search" placeholder="티켓 번호·제목·멤버·호실·탭 검색 (예: T-198, 1105)">' +
          '<button class="mx-esc" type="button" onclick="MINTUX.closeSearch()">ESC</button>' +
        '</div>' +
        '<div class="mx-results" id="mx-res"></div>' +
        '<div class="mx-foot"><span><kbd>↑</kbd><kbd>↓</kbd> 이동</span><span><kbd>Enter</kbd> 열기</span><span><kbd>Esc</kbd> 닫기</span><span style="margin-left:auto;">⌘K · Ctrl+K · /</span></div>' +
      '</div>';
    document.body.appendChild(wrap);
    wrap.addEventListener('click', function (e) { if (e.target === wrap) MX.closeSearch(); });
    var q = el('mx-q');
    q.addEventListener('input', function () { runSearch(q.value); });
    q.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown') { e.preventDefault(); moveSel(1); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); moveSel(-1); }
      else if (e.key === 'Enter') { e.preventDefault(); pickSel(); }
      else if (e.key === 'Escape') { e.preventDefault(); MX.closeSearch(); }
    });
  }

  function ensureFuse() {
    if (window.Fuse) {
      if (!G.fuse) G.fuse = new window.Fuse([], { keys: [{ name: 'title', weight: 0.6 }, { name: 'sub', weight: 0.25 }, { name: 'keys', weight: 0.15 }], threshold: 0.36, ignoreLocation: true, includeScore: true, minMatchCharLength: 1 });
      return Promise.resolve(G.fuse);
    }
    return loadScript(CDN.fuse).then(function () {
      if (!window.Fuse) return null;
      G.fuse = new window.Fuse([], { keys: [{ name: 'title', weight: 0.6 }, { name: 'sub', weight: 0.25 }, { name: 'keys', weight: 0.15 }], threshold: 0.36, ignoreLocation: true, includeScore: true, minMatchCharLength: 1 });
      return G.fuse;
    }).catch(function () { return null; });
  }

  function hl(text, q) {
    var s = esc(text);
    var k = String(q || '').trim();
    if (k.length < 1) return s;
    try {
      var idx = text.toLowerCase().indexOf(k.toLowerCase());
      if (idx < 0) return s;
      var before = esc(text.slice(0, idx)), hit = esc(text.slice(idx, idx + k.length)), after = esc(text.slice(idx + k.length));
      return before + '<mark>' + hit + '</mark>' + after;
    } catch (e) { return s; }
  }

  function runSearch(q) {
    var box = el('mx-res');
    if (!box) return;
    q = String(q || '').trim();
    var items = searchState.items;
    var res;
    if (!q) {
      res = items.filter(function (x) { return x.type === 'tab'; }).slice(0, 7);
      var dec = items.filter(function (x) { return x.type === 'ticket' && /결정 필요/.test(x.badge || ''); }).slice(0, 3);
      res = res.concat(dec);
    } else {
      var digits = q.replace(/^[Tt][-\s]?/, '').replace(/[^\d]/g, '');
      var explicitTicket = /^[Tt#]/.test(q);
      var isTicketNo = /^(t[-\s]?|#)?\d{2,5}$/i.test(q.replace(/\s/g, ''));
      res = null;
      if (isTicketNo && digits) {
        res = items.filter(function (x) { return x.type === 'ticket' && String(x.ticket || '').replace(/[^\d]/g, '') === digits; });
      }
      if (!res || (!res.length && !explicitTicket)) {
        var kk = q.toLowerCase();
        var direct = items.filter(function (x) { return String(x.keys || x.title || '').toLowerCase().indexOf(kk) >= 0; });
        var fuzz = [];
        if (G.fuse) {
          G.fuse.setCollection(items);
          fuzz = G.fuse.search(q, { limit: 24 }).map(function (r) { return r.item; });
        }
        if (!direct.length && !fuzz.length) {
          var k = kk;
          fuzz = items.filter(function (x) { return (x.keys || '').toLowerCase().indexOf(k) >= 0; }).slice(0, 20);
        }
        /* 키에 검색어가 그대로 있는 항목 먼저, 오타 허용 결과는 그 뒤에 */
        res = direct.length
          ? direct.concat(fuzz.filter(function (r) { return direct.indexOf(r) < 0; }))
          : fuzz;
      }
    }
    searchState.results = res.slice(0, 22);
    searchState.idx = 0;
    if (!searchState.results.length) {
      var hint = /^[Tt#]/.test(q)
        ? '<b>' + esc(q) + '</b> 번호의 티켓은 지금 큐에 없어<br><span style="font-size:10px;color:#A9BCB3;">완료 보관으로 넘어갔거나 다른 번호일 수 있어</span>'
        : '‘' + esc(q) + '’ 에 맞는 게 없어<br><span style="font-size:10px;color:#A9BCB3;">티켓 번호 · 제목 · 멤버 · 호실 · 탭 이름으로 검색해 봐</span>';
      box.innerHTML = '<div class="mx-empty">' + hint + '</div>';
      return;
    }
    box.innerHTML = searchState.results.map(function (r, i) {
      return '<div class="mx-row' + (i === 0 ? ' active' : '') + '" data-i="' + i + '">' +
        '<span class="mx-ico">' + r.icon + '</span>' +
        '<span class="mx-txt"><span class="mx-t">' + hl(r.title, q) + '</span><span class="mx-s">' + esc(r.sub || '') + '</span></span>' +
        (r.badge ? '<span class="mx-badge">' + esc(r.badge) + '</span>' : '') +
      '</div>';
    }).join('');
    box.querySelectorAll('.mx-row').forEach(function (row) {
      row.addEventListener('click', function () { searchState.idx = Number(row.getAttribute('data-i')); pickSel(); });
    });
  }

  function moveSel(delta) {
    var rows = document.querySelectorAll('#mx-res .mx-row');
    if (!rows.length) return;
    searchState.idx = (searchState.idx + delta + rows.length) % rows.length;
    rows.forEach(function (r, i) { r.classList.toggle('active', i === searchState.idx); });
    var act = rows[searchState.idx];
    if (act && act.scrollIntoView) act.scrollIntoView({ block: 'nearest' });
  }
  function pickSel() {
    var item = searchState.results[searchState.idx];
    if (!item) return;
    MX.closeSearch();
    setTimeout(function () { try { item.run(); } catch (e) { console.warn(e); } }, 60);
  }

  MX.openSearch = function () {
    buildSearchDom();
    var wrap = el('mx-search');
    if (!wrap) return;
    ensureFuse().then(function () {
      searchState.items = buildIndex();
      runSearch('');
    });
    wrap.classList.add('open');
    var q = el('mx-q');
    if (q) { q.value = ''; setTimeout(function () { try { q.focus(); } catch (e) {} }, 40); }
  };
  MX.closeSearch = function () {
    var wrap = el('mx-search');
    if (wrap) wrap.classList.remove('open');
  };

  /* ───────── IndexedDB 캐시 ───────── */
  function hashPin(pw) {
    var s = 'mx' + String(pw || ''), h = 5381;
    for (var i = 0; i < s.length; i++) h = ((h * 33) ^ s.charCodeAt(i)) >>> 0;
    return h.toString(36);
  }
  function openDb() {
    if (G.idbDb) return Promise.resolve(G.idbDb);
    if (!window.idb) return Promise.resolve(null);
    return window.idb.openDB('mint-office', 1, {
      upgrade: function (db) { if (!db.objectStoreNames.contains('kv')) db.createObjectStore('kv'); }
    }).then(function (db) { G.idbDb = db; return db; }).catch(function () { return null; });
  }
  function cacheSave(data, pw) {
    openDb().then(function (db) {
      if (!db) return;
      return db.put('kv', { data: data, ts: Date.now(), pin: hashPin(pw) }, 'DATA');
    }).catch(function () {});
  }
  function cacheLoad() {
    return openDb().then(function (db) {
      if (!db) return null;
      return db.get('kv', 'DATA');
    }).catch(function () { return null; });
  }
  function cacheClear() {
    openDb().then(function (db) {
      if (!db) return;
      try { var tx = db.transaction('kv', 'readwrite'); tx.objectStore('kv').delete('DATA'); } catch (e) {}
    }).catch(function () {});
  }
  MX.clearCache = cacheClear;

  function paintAll() {
    try {
      if (typeof applyTod === 'function') applyTod((typeof todOverride !== 'undefined' && todOverride) || todForNow());
      renderBriefing(); renderMapBubbles(); renderApproval(); renderQueue(); renderLounge();
      renderOpinions(); renderMembers(); renderCleaning(); renderRealEstateBoard(); renderAirbnbBoard(); renderTodayOps();
      if (typeof window.renderOfficeHomecare === 'function') window.renderOfficeHomecare();
      if (typeof window.renderHomecareTab === 'function') window.renderHomecareTab();
      if (typeof window.renderMapCard === 'function') window.renderMapCard();
    } catch (e) { console.warn('[mint] paint', e); }
  }

  /* ───────── 패치 대상 ───────── */
  function patch(name, maker) {
    var orig = window[name];
    if (typeof orig !== 'function' || orig.__mx) return;
    var wrapped = maker(orig);
    wrapped.__mx = true;
    window[name] = wrapped;
  }

  function installPatches() {
    patch('renderMembers', function (orig) {
      return function () {
        try {
          var gb0 = el('goal-board'), reb0 = el('real-estate-board');
          if (gb0) delete gb0.dataset.mxPainted;
          if (reb0) delete reb0.dataset.mxPainted;
        } catch (e) {}
        var r = orig.apply(this, arguments);
        try { paintDept(); } catch (e) { console.warn('[mint] dept', e); }
        return r;
      };
    });

    patch('renderCleaning', function (orig) {
      return function () {
        var r = orig.apply(this, arguments);
        try {
          var d = D();
          var byDate = {};
          ((d && d.cleaning && d.cleaning.days) || []).forEach(function (x) { byDate[x.date] = x; });
          var cards = document.querySelectorAll('#clean-list .clean-day');
          cards.forEach(function (c) {
            var day = byDate[c.getAttribute('data-mx-date')];
            if (day) {
              c.style.cursor = 'pointer';
              c.onclick = function () { cleanDayModal(day); };
            }
          });
          cleanRefresh();
        } catch (e) { console.warn('[mint] clean', e); }
        return r;
      };
    });

    patch('renderSecret', function (orig) {
      return function () {
        var r = orig.apply(this, arguments);
        try {
          var imgs = document.querySelectorAll('#secret-list img.s-img');
          imgs.forEach(function (img) {
            var cur = img.getAttribute('src');
            if (cur && !img.getAttribute('data-src')) {
              img.setAttribute('data-src', cur);
              img.removeAttribute('src');
              img.classList.add('lazy');
            }
          });
          if (G.lazy) G.lazy.update(); else ensureLazy();
        } catch (e) {}
        return r;
      };
    });

    patch('showTab', function (orig) {
      return function (name, btn) {
        var r = orig.apply(this, arguments);
        try {
          if (name === 'airbnb') { if (G.abDirty) { try { paintAirbnb(); } catch (e) {} } }
          if (name === 'realestate') { if (G.reDirty) { try { paintRealEstate(); } catch (e) {} } }
          if (name === 'homecare') { try { paintHomecare(); } catch (e) { console.warn('[mint] homecare', e); } }
          if (name === 'airbnb' || name === 'realestate' || name === 'homecare') { setTimeout(resizeCharts, 40); setTimeout(resizeCharts, 260); }
          if (name === 'clean') { setTimeout(function () { try { syncCleanCalendar(); } catch (e) {} resizeCharts(); }, 40); }
        } catch (e) {}
        return r;
      };
    });

    patch('openTicket', function (orig) {
      return function () {
        var r = orig.apply(this, arguments);
        try {
          var d = D();
          var t = (d && d.tickets || [])[arguments[0]];
          var memo = document.querySelector('#modal-body .memo-full');
          if (memo && t) memo.innerHTML = mdBlock(t.memo || '기록된 상세 메모가 없어.');
          var meta = document.querySelector('#modal-body .t-meta');
          if (meta && t && !meta.querySelector('.due-pill')) {
            var pill = duePill(t.deadline, /완료/.test(t.status || ''), t.status);
            if (pill) meta.insertAdjacentHTML('afterbegin', pill + ' ');
          }
          if (t && t.ticket) {
            var h = document.querySelector('#modal-body .t-title');
            if (h && !h.querySelector('.tk-copy')) h.insertAdjacentHTML('beforeend', ' <button class="tk-copy" data-copy="' + esc(t.ticket) + '">📋 ' + esc(t.ticket) + ' 복사</button>');
          }
          initSheet();
          if (window.autosize) window.autosize(document.querySelectorAll('#modal-body textarea'));
        } catch (e) { console.warn('[mint] ticket', e); }
        return r;
      };
    });

    patch('sendSenaFeedback', function (orig) {
      return function (kind, id) {
        var res = orig.apply(this, arguments);
        try {
          var d = D();
          var t = (d && d.tickets || []).find(function (x) { return (x.ticket || '').trim() === (id || '').trim(); });
          if (kind === 'ticket' && t && /결정/.test(t.status || '')) setTimeout(burst, 240);
        } catch (e) {}
        return res;
      };
    });

    patch('mochiTreat', fnMochi);
    function fnMochi(orig) {
      return function () {
        var r = orig.apply(this, arguments);
        setTimeout(burst, 180);
        return r;
      };
    }

    patch('formatMdRich', function (orig) {
      return function (txt) { return mdInline(txt); };
    });

    patch('unlock', function (orig) {
      return function () {
        var self = this, args = arguments;
        var p = orig.apply(self, args);
        if (p && p.then) {
          return p.then(function (r) {
            try {
              if (D() && el('app') && el('app').style.display === 'block') {
                var pw = (typeof args[0] === 'string' && args[0]) || (el('pin-input') && el('pin-input').value) || '';
                cacheSave(D(), pw);
                afterUnlock();
              } else if (!D() && window.__mxCache) {
                window.__mxCache = false;
                cacheClear();
                if (el('app')) el('app').style.display = 'none';
                if (el('lock-screen')) el('lock-screen').style.display = 'flex';
              }
            } catch (e) {}
            return r;
          });
        }
        return p;
      };
    });

    patch('lockNow', function (orig) {
      return function () {
        try {
          if (typeof closeModal === 'function') closeModal();
          MX.closeSearch();
        } catch (e) {}
        cacheClear();
        return orig.apply(this, arguments);
      };
    });
  }

  var unlockedOnce = false;
  function compactHeader() {
    try {
      var s = el('hdr-sub');
      if (!s) return;
      var t = s.innerText || '';
      if (window.innerWidth <= 430 && t.indexOf('한 층 오픈 오피스') === 0) {
        s.innerText = t.replace(/^한 층 오픈 오피스\s*·\s*/, '');
      }
    } catch (e) {}
  }
  function afterUnlock() {
    if (unlockedOnce) { compactHeader(); return; }
    unlockedOnce = true;
    compactHeader();
    ensureFuse();
    ensureLazy();
    if (window.autosize) { try { window.autosize(document.querySelectorAll('textarea')); } catch (e) {} }
    paintDept();
  }

  /* ───────── 이미지 지연 로딩 ───────── */
  function ensureLazy() {
    if (G.lazy) { G.lazy.update(); return Promise.resolve(G.lazy); }
    return loadScript(CDN.lazyload).then(function () {
      if (!window.LazyLoad) return null;
      G.lazy = new window.LazyLoad({ elements_selector: 'img.lazy', threshold: 260, callback_loaded: function (img) { img.classList.add('lazy-loaded'); } });
      return G.lazy;
    }).catch(function () { return null; });
  }

  /* ───────── 당겨서 새로고침 ───────── */
  function refreshNow() {
    location.replace(location.pathname + '?t=' + Date.now());
  }
  MX.refresh = refreshNow;

  function initPTR() {
    var coarse = false;
    try { coarse = window.matchMedia('(pointer: coarse)').matches || window.innerWidth <= 820; } catch (e) {}
    if (!coarse) return;
    loadScript(CDN.ptr).then(function () {
      if (!window.PullToRefresh) return;
      window.PullToRefresh.init({
        mainElement: 'body',
        triggerElement: null,
        distThreshold: 64,
        distMax: 96,
        distReload: 64,
        resistance: 2.4,
        instructionsPullToRefresh: '당겨서 새로고침',
        instructionsReleaseToRefresh: '놓으면 새로고침',
        instructionsRefreshing: '새로고침 중…',
        onRefresh: function () { setTimeout(refreshNow, 260); },
        shouldPullToRefresh: function () {
          try {
            if (window.scrollY > 0 || document.documentElement.scrollTop > 0) return false;
            var bg = el('modal-bg');
            if (bg && bg.classList.contains('open')) return false;
            var s = el('mx-search');
            if (s && s.classList.contains('open')) return false;
            var a = document.activeElement;
            if (a && /input|textarea|select/i.test(a.tagName)) return false;
            var ps = document.querySelector('.pswp--open');
            if (ps) return false;
            return true;
          } catch (e) { return false; }
        }
      });
    }).catch(function () {});
  }

  /* ───────── 단축키 ───────── */
  function initHotkeys() {
    loadScript(CDN.hotkeys).then(function () {
      if (!window.hotkeys) return;
      try {
        window.hotkeys.filter = function (e) {
          var t = e.target || {};
          var tag = (t.tagName || '').toLowerCase();
          if (tag === 'input' || tag === 'textarea' || tag === 'select' || t.isContentEditable) return false;
          if (el('mx-search') && el('mx-search').classList.contains('open')) return false;
          return true;
        };
        window.hotkeys('1,2,3,4,5,6,7,8', function (e, h) {
          var i = Number(h.key) - 1;
          if (TABS[i]) { goTab(TABS[i].key); }
        });
        window.hotkeys('r', function (e) { e.preventDefault(); refreshNow(); });
        window.hotkeys('/', function (e) { e.preventDefault(); MX.openSearch(); });
        window.hotkeys('ctrl+k,meta+k', function (e) { e.preventDefault(); MX.openSearch(); });
      } catch (e) {}
    }).catch(function () {});
  }

  /* ───────── 라운지 textarea · autosize ───────── */
  function initAutosize() {
    loadScript(CDN.autosize).then(function () {
      if (!window.autosize) return;
      var li = el('lounge-input');
      if (li) window.autosize(li);
      window.autosize(document.querySelectorAll('textarea'));
    }).catch(function () {});
  }

  /* ───────── 부팅 ───────── */
  function installAlertBridge() {
    var native = window.alert;
    window.alert = function (msg) {
      try {
        var s = String(msg == null ? '' : msg);
        var bad = /(오류|실패|맞지 않|비워졌|error)/i.test(s);
        toast(s, bad ? 'error' : 'success');
      } catch (e) { try { native.call(window, msg); } catch (e2) {} }
    };
  }

  installPatches();
  installAlertBridge();

  function bootLibs() {
    initNotyf();
    loadDay();
    loadMarked();
    loadScript(CDN.confetti).catch(function () {});
    loadScript(CDN.hotkeys).catch(function () {});
    loadScript(CDN.countup).then(runCountUp).catch(function () {});
    loadScript(CDN.idb).then(function () { return cacheLoad(); }).then(function (row) {
      try {
        var saved = localStorage.getItem('sena_office_pin') || '';
        if (!row || !saved || row.pin !== hashPin(saved)) return;
        if (Date.now() - (row.ts || 0) > 7 * 864e5) return;
        if (D()) return;                                  // 이미 복호화 완료
        if (row.data) {
          window.__mxCache = true;
          DATA = row.data;                                // 전역 let — 다른 스크립트에서 대입 가능
          if (el('lock-screen')) el('lock-screen').style.display = 'none';
          if (el('app')) el('app').style.display = 'block';
          paintAll();
          toast('캐시에서 먼저 열었어 · 최신 확인 중', 'info');
        }
      } catch (e) {}
    }).catch(function () {});
  }

  function start() {
    buildSearchDom();
    bootLibs();
    initPTR();
    initHotkeys();
    initAutosize();
    loadEcharts().then(function () { if (D()) paintDept(); }).catch(function () {});
    formBind();
    convBind();
    revpBind();
    if (D()) afterUnlock();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();

  /* ── 사무실 탭 카드 한 번 더 그리기 ──
     index.html 의 💰 사업부별 매출·🧹 청소 사업부·🏥 개호 사업부 카드는 잠금 해제(unlock) 순간에 그려진다.
     이 스크립트가 그 뒤에 실리거나 느리게(캐시) 오면 그때는 MINTUX.cleanRevenue 가 없어
     청소 매출이 '집계 전'으로 굳어 버린다. 로딩이 끝난 뒤 세 카드를 한 번 더 그려 최신 값을 반영한다. */
  function repaintOfficeCards() {
    if (!D()) return;
    try { if (typeof window.renderBizSummary === 'function') window.renderBizSummary(); } catch (e) { console.warn('[mint] biz-sum', e); }
    try { if (typeof window.renderOfficeClean === 'function') window.renderOfficeClean(); } catch (e) { console.warn('[mint] clean-board', e); }
    try { if (typeof window.renderOfficeHomecare === 'function') window.renderOfficeHomecare(); } catch (e) { console.warn('[mint] homecare-board', e); }
  }
  MX.repaintOfficeCards = repaintOfficeCards;
  if (document.readyState === 'complete') setTimeout(repaintOfficeCards, 0);
  else window.addEventListener('load', function () { setTimeout(repaintOfficeCards, 60); });

  /* 창 크기 변화 */
  var rt;
  window.addEventListener('resize', function () {
    clearTimeout(rt);
    rt = setTimeout(function () { compactHeader(); resizeCharts(); }, 180);
  });
  window.addEventListener('beforeunload', function () { try { Object.keys(G.charts).forEach(function (k) { G.charts[k].dispose(); }); } catch (e) {} });
})();
