/* MINT Office · 비공개(프라이버시) 모드
   ------------------------------------------------------------
   화면을 다른 사람에게 보여줄 때 매출·이익·급여·단가·목표 금액을
   한 번에 가린다. 방 수·인원·%·날짜·제목 같은 운영 정보는 그대로 둔다.

   - 헤더 👁️/🙈 버튼 하나로 켜고 끈다. 상태는 localStorage 에 남는다.
   - DOM: 금액이 들어 있는 글자만 골라 blur(pm-val) 하거나,
          그 칸이 통째로 금액이면 칸 전체를 blur(pm-blur) 한다.
   - 차트(ECharts): 금액 차트 컨테이너에 data-pm-money 를 달아 두면
          값 축 눈금을 감추고 툴팁·막대 라벨·범례 이름의 숫자를 가린다.
          % 축(가동률 등)은 그대로 둔다.
   - [data-pm-mask] 가 붙은 요소는 통째로 blur 한다(예: '목표 1.0M' 안내문).

   node 에서는 순수 함수(findMoneySpans / maskAmounts)만 내보내 테스트한다.
   ------------------------------------------------------------ */
(function (root, factory) {
  'use strict';
  var api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else if (root && root.document) root.MintPrivacy = api.install(root);
  else root.MintPrivacy = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  /* ───────────── 금액 토큰 찾기 (순수 함수) ───────────── */

  /* 통화 기호 + 숫자 : ¥1,119,193 · ￥500 · ₩45,000 · $12.5 · -¥3,000 */
  var RE_SYMBOL = /[¥￥₩$＄]\s*-?\d[\d,]*(?:\.\d+)?/g;
  /* 숫자 + 통화 꼬리 : 5,000엔 · 1,234円 · 810원 · 110만 엔 · 3만원 */
  var RE_SUFFIX = /-?\d[\d,]*(?:\.\d+)?\s*(?:만\s*엔|만엔|만\s*원|만\s*円|엔|円|원)/g;
  /* 숫자 + 한국식 축약 단위 : 68만 · 12천 · 1.2억 (뒤에 한글이 붙으면 '1,200만 조회'처럼 말이므로 제외) */
  var RE_COMPACT = /\d[\d,]*(?:\.\d+)?\s*[만천억](?![가-힣])/g;
  /* 숫자 + K/M 축약 단위 : 9K · 9.5K · 1.2M · 1.35M · 2.91M (청소 달력 하루 수입 표기) */
  var RE_UNIT = /\d[\d,]*(?:\.\d+)?\s*[KM](?![A-Za-z0-9])/g;
  /* 쉼표가 들어간 그냥 숫자 : 1,043,116 · 20,000 (건수·방 수 같은 개수는 제외) */
  var RE_BARE = /\d{1,3}(?:,\d{3})+(?:\.\d+)?/g;
  /* 개수 단위 — 이게 따라붙으면 금액이 아니라 운영 숫자로 본다 */
  var COUNT_UNIT = /^\s*(?:건|명|호|개|방|실|%|회|년|월|일|분|초|주|위|번|편|시간|박|점|표|번째|일차|개월|분기)/;
  var BARE_MIN = 1000;

  function mergeSpans(spans) {
    if (!spans.length) return spans;
    spans.sort(function (a, b) { return a[0] - b[0]; });
    var out = [spans[0]];
    for (var i = 1; i < spans.length; i++) {
      var prev = out[out.length - 1], cur = spans[i];
      if (cur[0] <= prev[1]) { if (cur[1] > prev[1]) prev[1] = cur[1]; }
      else out.push(cur);
    }
    return out;
  }

  function overlaps(spans, s, e) {
    for (var i = 0; i < spans.length; i++) {
      if (s < spans[i][1] && e > spans[i][0]) return true;
    }
    return false;
  }

  function findMoneySpans(text) {
    var src = String(text == null ? '' : text);
    var spans = [];
    var m;
    function collect(re) {
      re.lastIndex = 0;
      while ((m = re.exec(src))) {
        if (!m[0]) { re.lastIndex++; continue; }
        spans.push([m.index, m.index + m[0].length]);
      }
    }
    collect(RE_SYMBOL);
    collect(RE_SUFFIX);
    /* '68만' 같은 축약 금액. 뒤에 조회·회·노출 같은 개수 말이 붙으면 금액이 아니다. */
    RE_COMPACT.lastIndex = 0;
    while ((m = RE_COMPACT.exec(src))) {
      if (!m[0]) { RE_COMPACT.lastIndex++; continue; }
      var cs = m.index, ce = m.index + m[0].length;
      var ctail = src.slice(ce, ce + 6);
      if (/^\s*(?:조회|회|노출|건|명|개|번|편|표|박|시간)/.test(ctail)) continue;
      if (overlaps(spans, cs, ce)) continue;
      spans.push([cs, ce]);
    }
    /* '1.2M'·'9K' 같은 K/M 축약 금액. 단어 중간(1MB·3Km)이나 개수 단위가 붙은 말은 건너뛴다. */
    RE_UNIT.lastIndex = 0;
    while ((m = RE_UNIT.exec(src))) {
      var us = m.index, ue = m.index + m[0].length;
      if (!m[0]) { RE_UNIT.lastIndex++; continue; }
      var uhead = us > 0 ? src.charAt(us - 1) : '';
      if (uhead && /[A-Za-z\d.,]/.test(uhead)) continue;
      if (overlaps(spans, us, ue)) continue;
      spans.push([us, ue]);
    }
    /* 쉼표 숫자는 개수 단위가 붙지 않고 1만 이상일 때만 금액으로 본다 */
    RE_BARE.lastIndex = 0;
    while ((m = RE_BARE.exec(src))) {
      var s = m.index, e = m.index + m[0].length;
      if (overlaps(spans, s, e)) continue;
      var before = s > 0 ? src.charAt(s - 1) : '';
      if (before && /[\d.,]/.test(before)) continue;
      var after = src.slice(e, e + 10);
      if (/^[\d.,]/.test(after)) continue;
      if (/^\s*[만천억]/.test(after)) continue;   /* '1,200만' 은 축약 금액 규칙이 판단한다 */
      if (COUNT_UNIT.test(after)) continue;
      if (Number(m[0].replace(/,/g, '')) < BARE_MIN) continue;
      spans.push([s, e]);
    }
    return mergeSpans(spans);
  }

  /* 남는 글자가 공백·구분 기호뿐이면 "이 칸 전체가 금액" */
  function isOnlyMoney(text) {
    var src = String(text == null ? '' : text);
    var spans = findMoneySpans(src);
    if (!spans.length) return false;
    var rest = '', last = 0;
    spans.forEach(function (sp) { rest += src.slice(last, sp[0]); last = sp[1]; });
    rest += src.slice(last);
    return /^[\s·|/,~+\-–—:()（）\[\]]*$/.test(rest);
  }

  /* 글자에서 금액 숫자만 • 로 바꾼다(차트 툴팁·범례용). HTML 태그 안은 건드리지 않는다. */
  function maskAmounts(text) {
    var src = String(text == null ? '' : text);
    return src.split(/(<[^>]*>)/).map(function (chunk) {
      if (!chunk || chunk.charAt(0) === '<') return chunk;
      var spans = findMoneySpans(chunk);
      if (!spans.length) return chunk;
      var out = '', last = 0;
      spans.forEach(function (sp) {
        out += chunk.slice(last, sp[0]);
        out += chunk.slice(sp[0], sp[1]).replace(/[0-9]/g, '•');
        last = sp[1];
      });
      return out + chunk.slice(last);
    }).join('');
  }

  /* ───────────── 화면(DOM) 마스킹 ───────────── */

  var STORAGE_KEY = 'sena_office_privacy';
  var SKIP = 'script,style,noscript,template,textarea,select,option,.pm-val,.pm-blur,[data-pm-mask]';

  function install(win) {
    var doc = win.document;
    var on = false;
    var observer = null;
    var scheduled = false;
    var queue = [];
    var chartInsts = [];

    function isOn() { return on; }

    function markPure(el) {
      if (!el || el === doc.body || el === doc.documentElement) return;
      if (el.classList.contains('pm-blur')) return;
      el.classList.add('pm-blur');
    }

    function processTextNode(node) {
      var text = node.nodeValue;
      if (!text || text.length < 2) return;
      if (!/\d/.test(text)) return;
      var parent = node.parentElement;
      if (!parent || (parent.closest && parent.closest(SKIP))) return;
      var spans = findMoneySpans(text);
      if (!spans.length) return;
      /* 칸 전체가 금액이면 글자를 쪼개지 않고 그 칸을 통째로 흐리게 (카운트업 애니메이션에도 유지) */
      var whole = parent.textContent || '';
      if (whole.length <= 40 && isOnlyMoney(whole)) { markPure(parent); return; }
      var frag = doc.createDocumentFragment();
      var last = 0;
      spans.forEach(function (sp) {
        if (sp[0] > last) frag.appendChild(doc.createTextNode(text.slice(last, sp[0])));
        var span = doc.createElement('span');
        span.className = 'pm-val';
        span.textContent = text.slice(sp[0], sp[1]);
        frag.appendChild(span);
        last = sp[1];
      });
      if (last < text.length) frag.appendChild(doc.createTextNode(text.slice(last)));
      if (node.parentNode) node.parentNode.replaceChild(frag, node);
    }

    function scan(node) {
      if (!on || !node) return;
      if (node.nodeType === 3) { processTextNode(node); return; }
      if (node.nodeType !== 1) return;
      if (node.closest && node.closest(SKIP)) return;
      var walker = doc.createTreeWalker(node, 4 /* NodeFilter.SHOW_TEXT */, null);
      var batch = [];
      var n;
      while ((n = walker.nextNode())) batch.push(n);
      batch.forEach(processTextNode);
    }

    /* 탭을 열거나 데이터가 다시 그려질 때 가려지기 전 화면이 한 프레임 보이지 않도록
       마이크로태스크(= 같은 작업이 끝나고 그리기 전)에서 바로 처리한다. */
    function flush() {
      scheduled = false;
      var roots = queue; queue = [];
      var app = doc.getElementById('app') || doc.body;
      if (roots.length > 200) { try { scan(app); } catch (e) {} return; }
      var list = [];
      roots.forEach(function (r) {
        if (!r || !r.isConnected) return;
        for (var i = 0; i < list.length; i++) {
          if (list[i] === r || list[i].contains(r)) return;
          if (r.contains(list[i])) { list[i] = r; return; }
        }
        list.push(r);
      });
      list.forEach(function (r) { try { scan(r); } catch (e) {} });
    }

    function enqueue(node) {
      if (!node || !node.isConnected) return;
      queue.push(node);
      if (scheduled) return;
      scheduled = true;
      if (win.queueMicrotask) win.queueMicrotask(flush);
      else win.setTimeout(flush, 0);
    }

    function watch() {
      if (!win.MutationObserver || doc.__pmObserver) return;
      var ob = new win.MutationObserver(function (records) {
        if (!on) return;
        for (var i = 0; i < records.length; i++) {
          var r = records[i];
          if (r.type === 'characterData') { enqueue(r.target.parentElement); continue; }
          for (var j = 0; j < r.addedNodes.length; j++) {
            var a = r.addedNodes[j];
            enqueue(a.nodeType === 1 ? a : a.parentElement);
          }
        }
      });
      ob.observe(doc.body, { childList: true, subtree: true, characterData: true });
      doc.__pmObserver = ob;
      observer = ob;
    }

    function unwatch() {
      if (observer) { try { observer.disconnect(); } catch (e) {} }
      observer = null;
      try { delete doc.__pmObserver; } catch (e) { doc.__pmObserver = null; }
      scheduled = false;
      queue = [];
    }

    /* ───────────── 차트(ECharts) ───────────── */

    function assign(t) {
      var out = {};
      for (var i = 0; i < arguments.length; i++) {
        var s = arguments[i];
        if (!s) continue;
        for (var k in s) if (Object.prototype.hasOwnProperty.call(s, k)) out[k] = s[k];
      }
      return out;
    }

    function pctAxis(ax) {
      var f = ax && ax.axisLabel && ax.axisLabel.formatter;
      if (typeof f === 'string' && f.indexOf('%') >= 0) return true;
      return !!(ax && ax.max === 100 && (ax.min === 0 || ax.min == null) && ax.type === 'value');
    }

    function maskAxis(ax) {
      if (!ax || typeof ax !== 'object') return ax;
      var out = assign(ax);
      if (out.type === 'value' && !pctAxis(out)) {
        out.axisLabel = assign(out.axisLabel || {}, { show: false });
      }
      return out;
    }

    function mapAxes(ax) {
      if (Array.isArray(ax)) return ax.map(maskAxis);
      return maskAxis(ax);
    }

    function wrapFormatter(holder, key) {
      if (!holder || typeof holder[key] !== 'function') return;
      var f = holder[key];
      holder[key] = function () {
        try { return maskAmounts(f.apply(this, arguments)); }
        catch (e) { return ''; }
      };
    }

    function maskOption(opt) {
      if (!opt || typeof opt !== 'object') return opt;
      var out = assign(opt);
      if ('xAxis' in out) out.xAxis = mapAxes(out.xAxis);
      if ('yAxis' in out) out.yAxis = mapAxes(out.yAxis);
      if (out.tooltip && typeof out.tooltip === 'object') {
        out.tooltip = assign(out.tooltip);
        wrapFormatter(out.tooltip, 'formatter');
        wrapFormatter(out.tooltip, 'valueFormatter');
      }
      if (out.legend && typeof out.legend === 'object') {
        out.legend = assign(out.legend);
        if (typeof out.legend.formatter === 'function') wrapFormatter(out.legend, 'formatter');
        else if (typeof out.legend.formatter === 'string') out.legend.formatter = maskAmounts(out.legend.formatter);
      }
      if (out.series) {
        var arr = out.series;
        var list = Array.isArray(arr) ? arr.slice() : [arr];
        out.series = list.map(function (s) {
          if (!s || typeof s !== 'object') return s;
          var o = assign(s);
          if (typeof o.name === 'string') o.name = maskAmounts(o.name);
          if (o.label && typeof o.label === 'object') {
            o.label = assign(o.label);
            if (typeof o.label.formatter === 'function') wrapFormatter(o.label, 'formatter');
            else if (typeof o.label.formatter === 'string') o.label.formatter = maskAmounts(o.label.formatter);
          }
          return o;
        });
      }
      return out;
    }

    function isMoneyChart(inst) {
      var dom = inst && inst.getDom ? inst.getDom() : null;
      return !!(dom && dom.hasAttribute && dom.hasAttribute('data-pm-money'));
    }

    function patchEcharts() {
      var ec = win.echarts;
      if (!ec || !ec.init) return false;
      if (ec.__pmHooked) return true;
      ec.__pmHooked = true;
      var origInit = ec.init;
      ec.init = function () {
        var inst = origInit.apply(this, arguments);
        if (!inst || inst.__pmPatched) return inst;
        inst.__pmPatched = true;
        var origSet = inst.setOption;
        var raw = null, merge = false;
        inst.setOption = function (opt, notMerge) {
          if (opt && typeof opt === 'object') { raw = opt; merge = !!notMerge; }
          if (on && isMoneyChart(inst)) return origSet.call(inst, maskOption(opt), notMerge);
          return origSet.call(inst, opt, notMerge);
        };
        inst.__pmReapply = function () {
          if (!raw) return;
          try {
            if (inst.isDisposed && inst.isDisposed()) return;
            origSet.call(inst, (on && isMoneyChart(inst)) ? maskOption(raw) : raw, merge);
          } catch (e) {}
        };
        chartInsts.push(inst);
        return inst;
      };
      return true;
    }

    function armCharts() {
      if (patchEcharts()) return;
      var tries = 0;
      var iv = win.setInterval(function () {
        if (patchEcharts() || ++tries > 80) win.clearInterval(iv);
      }, 400);
    }

    function reapplyCharts() {
      chartInsts = chartInsts.filter(function (inst) {
        return inst && !(inst.isDisposed && inst.isDisposed());
      });
      chartInsts.forEach(function (inst) { inst.__pmReapply(); });
    }

    /* ───────────── 켜기 / 끄기 ───────────── */

    function button() { return doc.getElementById('privacy-toggle'); }

    function paintButton() {
      var b = button();
      if (!b) return;
      b.textContent = on ? '🙈' : '👁️';
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      if (on) b.classList.add('active'); else b.classList.remove('active');
      b.title = on
        ? '비공개 모드 켜짐 — 매출·이익·급여를 가리는 중 (누르면 보이기)'
        : '비공개 모드 — 매출·이익·급여 가리기';
    }

    function apply(next, opts) {
      opts = opts || {};
      on = !!next;
      try {
        doc.body.classList.toggle('privacy-mode', on);
        win.localStorage.setItem(STORAGE_KEY, on ? '1' : '0');
      } catch (e) {}
      paintButton();
      if (on) {
        watch();
        armCharts();
        scan(doc.getElementById('app') || doc.body);
        reapplyCharts();
      } else {
        unwatch();
        if (!opts.silent) reapplyCharts();
      }
      return on;
    }

    function toggle() {
      return apply(!on);
    }

    function init() {
      var saved = false;
      try { saved = win.localStorage.getItem(STORAGE_KEY) === '1'; } catch (e) {}
      on = false;
      doc.body.classList.toggle('privacy-mode', false);
      paintButton();
      if (saved) apply(true);
      else armCharts();
      /* 헤더 버튼이 늦게 그려지는 경우에도 아이콘 상태를 맞춘다 */
      win.setTimeout(paintButton, 300);
    }

    var apiOut = {
      toggle: toggle,
      set: function (v) { return apply(v); },
      isOn: isOn,
      refresh: function () { if (on) { scan(doc.getElementById('app') || doc.body); reapplyCharts(); } },
      findMoneySpans: findMoneySpans,
      isOnlyMoney: isOnlyMoney,
      maskAmounts: maskAmounts
    };
    win.MintPrivacy = apiOut;
    if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', init);
    else init();
    return apiOut;
  }

  return {
    install: install,
    findMoneySpans: findMoneySpans,
    isOnlyMoney: isOnlyMoney,
    maskAmounts: maskAmounts
  };
});
