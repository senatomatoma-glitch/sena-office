/* MINT Office · 청소 리스트 카톡 복사
   ------------------------------------------------------------
   `🧹 청소사업` 탭 위의 [📋 오늘 청소 복사] [📋 내일 청소 복사] 버튼.
   누르면 세나님이 쓰는 정본 양식 그대로 클립보드에 들어간다.

     첫 줄   : 총 방 수 (예: 17)
     둘째 줄 : 빈 줄
     셋째 줄부터 : `날짜 + 두 칸 + 호실(17칸) + 담당자` 한 줄에 한 방, 시트 순서 그대로
                   예) 2026-12-13  103              ジェフリー
                      2026-12-13  1201(Two room)   ジャン (Daily Leader)

   - 데일리 리더는 담당자 뒤에 ` (Daily Leader)` 를 붙인다.
   - 담당이 비어 있는 방은 담당자 자리에 `(미배정)` 을 쓴다.
   - 방이 하나도 없는 날은 글자를 만들지 않고(count 0) 버튼이 토스트로 알린다.
   - 금액이 들어가지 않으므로 비공개 모드(body.privacy-mode)에서도 그대로 보이고 복사된다.

   node 에서는 순수 함수(build / formatLine / padRoom / rowsOf)만 내보내 테스트한다.
   ------------------------------------------------------------ */
(function (root, factory) {
  'use strict';
  var api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else if (root && root.document) root.CleanCopy = api.install(root);
  else root.CleanCopy = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  var ROOM_WIDTH = 17;   // 호실 칸 너비 (세나님 정본 양식)
  var MIN_GAP = 3;       // 호실 이름이 길어도 담당자와 최소 세 칸은 띄운다
  var UNASSIGNED = '(미배정)';
  var LEADER = ' (Daily Leader)';

  /* ───────────── 글자 폭 (전각 문자는 두 칸) ───────────── */

  function charWidth(code) {
    if (code === 0x200B) return 0;
    if ((code >= 0x1100 && code <= 0x115F) ||
        (code >= 0x2E80 && code <= 0x303E) ||
        (code >= 0x3041 && code <= 0x33FF) ||
        (code >= 0x3400 && code <= 0x4DBF) ||
        (code >= 0x4E00 && code <= 0x9FFF) ||
        (code >= 0xA000 && code <= 0xA4CF) ||
        (code >= 0xAC00 && code <= 0xD7A3) ||
        (code >= 0xF900 && code <= 0xFAFF) ||
        (code >= 0xFE30 && code <= 0xFE6F) ||
        (code >= 0xFF00 && code <= 0xFF60) ||
        (code >= 0xFFE0 && code <= 0xFFE6) ||
        (code >= 0x20000 && code <= 0x3FFFD)) return 2;
    return 1;
  }

  function displayWidth(text) {
    var src = String(text == null ? '' : text), w = 0;
    for (var i = 0; i < src.length; i++) {
      var code = src.codePointAt(i);
      if (code > 0xFFFF) i++;              // 서로게이트 쌍
      w += charWidth(code);
    }
    return w;
  }

  function spaces(n) {
    return new Array(Math.max(0, n) + 1).join(' ');
  }

  function padRoom(room) {
    var text = String(room == null ? '' : room).trim();
    return text + spaces(Math.max(MIN_GAP, ROOM_WIDTH - displayWidth(text)));
  }

  /* ───────────── 방 줄 ───────────── */

  function normalize(row) {
    var r = row || {};
    var name = String(r.name == null ? '' : r.name).trim();
    if (name === '미배정') name = '';      // 담당이 비어 있는 방
    return {
      room: String(r.room == null ? '' : r.room).trim(),
      name: name,
      leader: !!r.leader
    };
  }

  /* days[].rooms 가 없던 시절의 캐시 payload 를 위한 대비책:
     담당별 rooms 목록으로 방 줄을 다시 만든다(시트 순서는 담당 안에서만 지켜진다). */
  function rowsOf(day, leaderNames) {
    var d = day || {};
    if (Array.isArray(d.rooms) && d.rooms.length) {
      return d.rooms.map(normalize);
    }
    var leaders = {};
    (Array.isArray(leaderNames) ? leaderNames : []).forEach(function (n) { leaders[String(n || '').trim()] = true; });
    var rows = [];
    (Array.isArray(d.staff) ? d.staff : []).forEach(function (st) {
      var s = st || {};
      var isLeader = !!leaders[String(s.name || '').trim()];
      (Array.isArray(s.rooms) ? s.rooms : []).forEach(function (room, i) {
        rows.push({
          room: String(room == null ? '' : room).trim(),
          name: s.name === '미배정' ? '' : String(s.name || '').trim(),
          leader: isLeader && i === 0
        });
      });
    });
    return rows;
  }

  function formatLine(date, row) {
    var r = normalize(row);
    var name = r.name || UNASSIGNED;
    return String(date == null ? '' : date) + '  ' + padRoom(r.room) + name + (r.leader ? LEADER : '');
  }

  /* build(day) → { count, text }
     count = 방 줄 수(리더 전용 줄은 방이 아니므로 빼고 센다). */
  function build(day, leaderNames) {
    var d = day || {};
    var rows = rowsOf(d, leaderNames);
    var rooms = rows.filter(function (row) { return !!row.room; });
    if (!rooms.length) return { count: 0, text: '' };
    var lines = rows.map(function (row) { return formatLine(d.date, row); });
    return { count: rooms.length, text: String(rooms.length) + '\n\n' + lines.join('\n') };
  }

  /* ───────────── 페이지 연결 (브라우저에서만) ───────────── */

  function install(win) {
    var doc = win.document;

    function data() {
      /* index.html 은 `let DATA` 로 선언해 window.DATA 가 아니다 → 전역 이름을 그대로 본다. */
      try { return (typeof DATA !== 'undefined' && DATA) ? DATA : null; } catch (e) { return null; }
    }
    function toast(msg, type) {
      /* mint-ux.js 가 늦게 뜨면(첫 로딩 직후 두드린 경우) 잠깐 기다렸다 넘긴다. */
      var tries = 0;
      (function attempt() {
        try {
          if (win.MINTUX && win.MINTUX.toast) { win.MINTUX.toast(msg, type || 'success'); return; }
        } catch (e) {}
        if (tries++ < 20) { win.setTimeout(attempt, 100); return; }
        console.log('[clean-copy]', msg);
      })();
    }
    function pad2(n) { return (n < 10 ? '0' : '') + n; }
    function isoOfDate(dt) {
      return dt.getFullYear() + '-' + pad2(dt.getMonth() + 1) + '-' + pad2(dt.getDate());
    }
    function addDays(iso, n) {
      var p = String(iso || '').split('-');
      if (p.length !== 3) return '';
      var dt = new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));
      if (isNaN(dt.getTime())) return '';
      dt.setDate(dt.getDate() + n);
      return isoOfDate(dt);
    }
    function baseIso() {
      var d = data();
      var c = (d && d.cleaning) || {};
      return c.today || (d && d.today) || isoOfDate(new Date());
    }
    /* which: 'today' | 'tomorrow' → { iso, count, text } */
    function payloadFor(which) {
      var d = data();
      var c = (d && d.cleaning) || {};
      var iso = which === 'tomorrow' ? addDays(baseIso(), 1) : baseIso();
      var day = null;
      (c.days || []).forEach(function (x) { if (!day && x && x.date === iso) day = x; });
      if (!day) return { iso: iso, count: 0, text: '' };
      var leaders = (c.leader || []).filter(function (l) { return l && l.d === iso; })
        .map(function (l) { return l.n; });
      var out = build(day, leaders);
      return { iso: iso, count: out.count, text: out.text };
    }

    function legacyCopy(text, ok, fail) {
      var ta;
      try {
        ta = doc.createElement('textarea');
        ta.value = text;
        ta.setAttribute('readonly', '');
        ta.style.position = 'fixed';
        ta.style.top = '0';
        ta.style.left = '-9999px';
        ta.style.opacity = '0';
        doc.body.appendChild(ta);
        ta.select();
        ta.setSelectionRange(0, text.length);
        var done = doc.execCommand('copy');
        doc.body.removeChild(ta);
        if (done) ok(); else fail();
      } catch (e) {
        if (ta && ta.parentNode) ta.parentNode.removeChild(ta);
        fail();
      }
    }

    function copyText(text, ok, fail) {
      if (win.navigator && win.navigator.clipboard && win.navigator.clipboard.writeText) {
        win.navigator.clipboard.writeText(text).then(ok, function () { legacyCopy(text, ok, fail); });
      } else {
        legacyCopy(text, ok, fail);
      }
    }

    function copy(which) {
      var p = payloadFor(which);
      if (!p.count || !p.text) { toast('해당 날짜 배정 방 없음', 'info'); return false; }
      copyText(p.text,
        function () { toast('복사 완료! (' + p.count + '방)', 'success'); },
        function () { toast('복사하지 못했어', 'error'); });
      return true;
    }

    /* 버튼 옆 방 수 배지 — 데이터가 새로 들어오면 다시 칠한다. */
    function refresh() {
      var buttons = doc.querySelectorAll('[data-clean-copy]');
      for (var i = 0; i < buttons.length; i++) {
        var btn = buttons[i];
        var p = payloadFor(btn.getAttribute('data-clean-copy'));
        var badge = btn.querySelector('.cc-n');
        if (badge) {
          badge.textContent = p.count ? p.count + '방' : '';
          badge.hidden = !p.count;
        }
        btn.setAttribute('title', p.iso ? p.iso + (p.count ? ' · ' + p.count + '방' : ' · 배정 없음') : '');
      }
    }

    doc.addEventListener('click', function (e) {
      var btn = e.target && e.target.closest ? e.target.closest('[data-clean-copy]') : null;
      if (!btn) return;
      e.preventDefault();
      e.stopPropagation();
      copy(btn.getAttribute('data-clean-copy'));
    }, true);

    if (doc.readyState === 'loading') {
      doc.addEventListener('DOMContentLoaded', refresh);
    } else {
      refresh();
    }

    return { copy: copy, refresh: refresh, payloadFor: payloadFor };
  }

  return {
    install: install,
    build: build,
    rowsOf: rowsOf,
    formatLine: formatLine,
    padRoom: padRoom,
    displayWidth: displayWidth,
    ROOM_WIDTH: ROOM_WIDTH,
    UNASSIGNED: UNASSIGNED,
    LEADER: LEADER
  };
});
