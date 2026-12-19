/* ===== MINT Office · 오픈소스 5종 통합 (mint-oss.js v1) =====
   1) tsParticles          겨울 눈송이 (오피스 씬 위, 터치는 통과)
   2) canvas-confetti      목표 달성 축하 폭죽 (세션당 1회 · 은은하게)
   3) Howler.js            캐롤/재즈 BGM + 여성 4인 음성 + BGM 덕킹 (iOS 첫 터치 잠금 해제)
   4) Apache ECharts       숙박사업 호실별 3개월 매출·가동률 비교 (툴팁·자동 리사이즈)
   5) FullCalendar v6      예약·체크아웃 + 청소 배정 통합 달력 (월간/리스트 · 📅 달력 보기)

   원칙
   - 라이브러리가 안 실리거나 실패하면 조용히 기존 화면 그대로 되돌아간다.
   - ENC 데이터 블록·PIN 잠금해제 로직(index.html)은 건드리지 않는다. 데이터는 전역 DATA 를 읽기만 한다.
   - 세나·모찌는 음성 없음(기존 규칙 유지). 384px 모바일에서 가로 스크롤이 생기지 않게 한다. */
(function () {
  'use strict';

  var OSS = window.MINTOSS = window.MINTOSS || {};
  var CDN = {
    tsparticles: 'https://cdn.jsdelivr.net/npm/tsparticles@2.12.0/tsparticles.bundle.min.js',
    confetti: 'https://cdn.jsdelivr.net/npm/canvas-confetti@1.9.3/dist/confetti.browser.min.js',
    howler: 'https://cdn.jsdelivr.net/npm/howler@2.2.4/dist/howler.min.js',
    echarts: 'https://cdn.jsdelivr.net/npm/echarts@5.5.1/dist/echarts.min.js',
    fullcalendar: 'https://cdn.jsdelivr.net/npm/fullcalendar@6.1.15/index.global.min.js',
    fullcalendarKo: 'https://cdn.jsdelivr.net/npm/@fullcalendar/core@6.1.15/locales/ko.global.min.js'
  };
  var S = {
    ts: false, confetti: false, howler: false, snow: null, snowTried: false,
    cal: null, calOpen: false, calView: 'dayGridMonth', calBuilt: false,
    chart: null, cmpMode: 'rev', mounted: false
  };
  var A = {
    ready: false, bgm: null, bgmKey: '', voices: {}, cur: null, curId: null,
    stamp: 0, last: {}, duckFrom: null, duckTimer: null, unlocked: false
  };

  /* ───────── 공용 헬퍼 ───────── */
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
  function D() { try { return (typeof DATA !== 'undefined' && DATA) ? DATA : null; } catch (e) { return null; } }
  function el(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }
  function yen(n) { return '¥' + Math.round(Number(n) || 0).toLocaleString('en-US'); }
  function reducedMotion() {
    try { return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches); } catch (e) { return false; }
  }
  function isMobile() { return (window.innerWidth || 390) <= 480; }
  function jstDay() {
    try { return new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Tokyo' }); } catch (e) { return ''; }
  }
  function isoDay(d) {
    var y = d.getFullYear(), m = d.getMonth() + 1, x = d.getDate();
    return y + '-' + (m < 10 ? '0' : '') + m + '-' + (x < 10 ? '0' : '') + x;
  }
  function xmasActive() {
    try { return !!XMAS.active; } catch (e) {
      return document.documentElement.getAttribute('data-xmas') === '1';
    }
  }
  function note(msg, err) {
    if (err) console.warn('[oss] ' + msg, err); else console.info('[oss] ' + msg);
  }

  /* ───────── 1) tsParticles 눈송이 ───────── */
  function snowOptions() {
    var small = isMobile();
    return {
      fullScreen: { enable: false },
      detectRetina: true,
      fpsLimit: small ? 32 : 45,
      background: { color: 'transparent' },
      interactivity: {
        detectsOn: 'window',
        events: { onHover: { enable: false }, onClick: { enable: false }, resize: true }
      },
      particles: {
        number: { value: small ? 24 : 34, density: { enable: false } },
        color: { value: ['#FFFFFF', '#F1FAF6'] },
        shape: { type: 'circle' },
        opacity: {
          value: { min: 0.18, max: 0.68 },
          animation: { enable: true, speed: 0.45, sync: false, startValue: 'random' }
        },
        size: { value: { min: 0.9, max: 2.8 }, animation: { enable: false } },
        move: {
          enable: true, direction: 'bottom', straight: false,
          speed: { min: 0.25, max: 0.85 }, random: true,
          outModes: { default: 'out' }
        },
        wobble: { enable: true, distance: 6, speed: { min: -2.4, max: 2.4 } }
      }
    };
  }

  function syncSnow() {
    var box = el('oss-snow');
    var cssSnow = el('xmas-snow');
    if (!box) return;
    if (!xmasActive() || reducedMotion()) {
      box.hidden = true;
      if (S.snow) { try { S.snow.pause(); } catch (e) {} }
      if (cssSnow) cssSnow.classList.remove('oss-css-off');
      return;
    }
    if (S.snow) {
      box.hidden = false;
      try { S.snow.play(); } catch (e) {}
      return;
    }
    if (S.snowTried) { box.hidden = false; return; }   // 라이브러리 실패 → 기존 CSS 눈을 그대로 쓴다
    S.snowTried = true;
    loadScript(CDN.tsparticles).then(function () {
      if (!window.tsParticles) throw new Error('no-tsParticles');
      S.ts = true;
      box.hidden = false;
      return window.tsParticles.load('oss-snow', snowOptions());
    }).then(function (container) {
      if (!container) return;
      S.snow = container;
      var cv = box.querySelector('canvas');
      // 장식 눈 캔버스 — 접근성 트리에서 숨긴다(ui-ux-pro-max icon-context).
      if (cv) { cv.style.pointerEvents = 'none'; cv.setAttribute('aria-hidden', 'true'); }
      // 두 겹으로 눈이 내리지 않게 기존 CSS 눈은 잠시 쉰다(라이브러리 실패 시 그대로 남는다)
      if (cssSnow) cssSnow.classList.add('oss-css-off');
      note('snow ready');
    }).catch(function (e) {
      S.snowTried = false;
      if (cssSnow) cssSnow.classList.remove('oss-css-off');
      note('snow fallback (css)', e);
    });
  }

  /* ───────── 2) canvas-confetti 축하 ───────── */
  function goalTotal() {
    var b = (D() || {}).airbnb_board || {};
    return Number(b.goal) || 1000000;
  }
  function monthTotal() {
    var b = (D() || {}).airbnb_board || {};
    var m = (b.months || []).filter(function (x) { return x && x.role === '당월'; })[0];
    return m ? (Number(m.total) || 0) : 0;
  }
  function overdueCount() {
    try {
      var d = D(); if (!d) return -1;
      var today = isoDay(new Date());
      return (d.tickets || []).filter(function (t) {
        if (window.ticketIsDone && ticketIsDone(t)) return false;
        var dd = window.ticketDueDate ? ticketDueDate(t) : '';
        return !!dd && dd < today;
      }).length;
    } catch (e) { return -1; }
  }

  function celebrate(strong) {
    if (!window.confetti || reducedMotion()) return;
    var colors = ['#0F9B7F', '#5FC6A8', '#C89A4B', '#E8D7A8', '#DCF4EC'];
    var base = { disableForReducedMotion: true, colors: colors, ticks: 170, scalar: 0.82, zIndex: 1400 };
    try {
      window.confetti(Object.assign({}, base, {
        particleCount: strong ? 64 : 38, spread: 62, startVelocity: 24,
        gravity: 0.9, origin: { y: 0.92 }
      }));
      setTimeout(function () {
        window.confetti(Object.assign({}, base, {
          particleCount: strong ? 26 : 16, angle: 62, spread: 46, startVelocity: 20,
          origin: { x: 0.02, y: 0.96 }
        }));
        window.confetti(Object.assign({}, base, {
          particleCount: strong ? 26 : 16, angle: 118, spread: 46, startVelocity: 20,
          origin: { x: 0.98, y: 0.96 }
        }));
      }, 150);
    } catch (e) { note('confetti', e); }
  }
  OSS.celebrate = function () { celebrate(true); };

  function syncGoalChip() {
    var chip = el('oss-goal-chip');
    if (!chip) return;
    var total = monthTotal(), goal = goalTotal();
    var hit = total > 0 && total >= goal;
    chip.hidden = !hit;
    if (hit) chip.textContent = '🎉 당월 목표 달성 · ' + yen(total);
  }
  /* 탭 첫 진입 1회만 — 화면을 덮지 않게 화면 아래에서 짧게 */
  function celebrateOnce() {
    if (!(monthTotal() >= goalTotal())) return;   // 달성했을 때만 — 아니면 조용히 넘어간다
    var key = 'sena_oss_confetti_airbnb';
    var mark = jstDay();
    try { if (localStorage.getItem(key) === mark) return; } catch (e) {}
    try { localStorage.setItem(key, mark); } catch (e) {}
    setTimeout(function () { celebrate(false); }, 420);
  }

  /* ───────── 3) Howler.js — BGM·음성·덕킹 ───────── */
  var BGM_OFF_DAY_KEY = 'sena_xmas_bgm_off_day';
  var BGM_OFF_SESSION_KEY = 'sena_xmas_bgm_off';
  function bgmOffSession() {
    try { return sessionStorage.getItem(BGM_OFF_SESSION_KEY) === '1'; } catch (e) { return false; }
  }
  function bgmOff() {
    /* 직접 끈 상태는 오늘 하루만 기억한다(localStorage) — 다음 날 아침엔 캐롤이 다시 흐른다. */
    try {
      var raw = localStorage.getItem(BGM_OFF_DAY_KEY);
      if (raw) {
        var o = JSON.parse(raw);
        if (o && o.day === jstDay() && o.off) return true;
      }
    } catch (e) {}
    return bgmOffSession();
  }
  function setBgmOff(v) {
    try {
      if (v) localStorage.setItem(BGM_OFF_DAY_KEY, JSON.stringify({ off: 1, day: jstDay() }));
      else localStorage.removeItem(BGM_OFF_DAY_KEY);
    } catch (e) {}
    try {
      if (v) sessionStorage.setItem(BGM_OFF_SESSION_KEY, '1');
      else sessionStorage.removeItem(BGM_OFF_SESSION_KEY);
    } catch (e) {}
  }
  function bgmLoud() { try { return Number(BGM_VOL) || 0.35; } catch (e) { return 0.35; } }
  function bgmSoft() { return Math.round(bgmLoud() * 0.3 * 1000) / 1000; }   /* 0.35 → 0.105 */
  function bgmSrcNow() {
    try { return bgmSrc(); } catch (e) { return null; }
  }
  function voiceInfo() {
    try { return { base: VOICE_BASE, ver: VOICE_VER, sets: VOICE_SETS }; } catch (e) { return null; }
  }

  function bgmHowl() {
    if (!window.Howler) return null;
    var src = bgmSrcNow();
    if (!src) return null;
    if (A.bgm && A.bgmKey === src) return A.bgm;
    if (A.bgm) { try { A.bgm.unload(); } catch (e) {} }
    A.bgmKey = src;
    A.bgm = new window.Howl({
      src: [src], format: ['mp3'], html5: true, loop: true, volume: bgmLoud(), preload: true,
      onplay: function () { setBgmState(true); },
      onpause: function () { setBgmState(false); },
      onstop: function () { setBgmState(false); },
      onplayerror: function () { setBgmState(false); armUnlock(); },
      onloaderror: function () {
        setBgmState(false);
        var b = el('bgm-btn');
        if (b) b.title = 'BGM 파일을 불러오지 못했어요';
      }
    });
    return A.bgm;
  }

  function setBgmState(on) {
    var season = xmasActive();
    document.querySelectorAll('[data-bgm]').forEach(function (b) {
      b.classList.toggle('on', !!on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      b.title = (season ? '캐롤 BGM ' : '라운지 BGM ') + (on ? '끄기' : '켜기');
      var lbl = b.querySelector('.bgm-label');
      if (lbl) lbl.textContent = (on ? '⏸ ' : (season ? '🎄 ' : '🎷 ')) + (season ? '캐롤' : 'BGM');
    });
  }

  function duckOn() {
    var h = A.bgm;
    if (!h || !h.playing()) return;
    if (A.duckFrom === null) A.duckFrom = (typeof h.volume() === 'number' ? h.volume() : bgmLoud());
    try { h.fade(h.volume(), bgmSoft(), 140); } catch (e) { try { h.volume(bgmSoft()); } catch (e2) {} }
    clearTimeout(A.duckTimer);
    A.duckTimer = setTimeout(function () { duckOff(); }, 15000);
  }
  function duckOff() {
    clearTimeout(A.duckTimer); A.duckTimer = null;
    var back = (A.duckFrom === null ? bgmLoud() : A.duckFrom);
    A.duckFrom = null;
    var h = A.bgm;
    if (!h) return;
    try { h.fade(h.volume(), back, 280); } catch (e) { try { h.volume(back); } catch (e2) {} }
  }

  function voiceHowl(key) {
    if (A.voices[key]) return A.voices[key];
    var vi = voiceInfo();
    if (!vi) return null;
    /* 재생 id 까지 확인한다 — 같은 파일을 stop() → play() 로 다시 틀면
       앞 재생의 stop 이벤트가 뒤늦게 도착해 새 재생의 덕킹을 풀어 버리기 때문. */
    var done = function (sid) {
      var h = A.voices[key];
      if (A.cur === h && (A.curId == null || A.curId === sid)) { A.cur = null; A.curId = null; duckOff(); }
    };
    var h = new window.Howl({
      src: [vi.base + key + '.mp3?v=' + vi.ver], format: ['mp3'], preload: true, volume: 0.95,
      onend: done, onstop: done,
      onplayerror: function () {
        var hh = A.voices[key];
        if (A.cur === hh) { A.cur = null; A.curId = null; duckOff(); }
      }
    });
    A.voices[key] = h;
    return h;
  }
  function voiceWarm(only) {
    var vi = voiceInfo();
    if (!vi || !A.ready) return;
    var names = only ? [only] : Object.keys(vi.sets);
    names.forEach(function (n) {
      (vi.sets[n] || []).forEach(function (k) {
        var h = voiceHowl(k);
        if (h) { try { h.load(); } catch (e) {} }
      });
    });
  }
  function voiceOnNow() {
    try { return typeof voiceOn === 'function' ? voiceOn() : true; } catch (e) { return true; }
  }
  function playVoice(member) {
    if (!A.ready) return;
    if (!voiceOnNow()) return;
    var vi = voiceInfo();
    if (!vi) return;
    var set = vi.sets[member];
    if (!set || !set.length) return;                 // 세나·모찌는 음성 없이 리액션만
    var now = Date.now();
    if (now - A.stamp < 220) return;                 // 핀·말풍선이 겹쳐 불려도 한 번만
    A.stamp = now;
    var key = set[Math.floor(Math.random() * set.length)];
    if (set.length > 1 && key === A.last[member]) key = set[(set.indexOf(key) + 1) % set.length];
    A.last[member] = key;
    var h = voiceHowl(key);
    if (!h) return;
    var prev = A.cur;
    A.cur = null; A.curId = null;                    // 직전 음성의 stop 이 덕킹을 풀지 않게
    if (prev && prev !== h) { try { prev.stop(); } catch (e) {} }
    try { h.stop(); } catch (e) {}
    var sid = null;
    try { sid = h.play(); } catch (e) { duckOff(); return; }
    A.cur = h; A.curId = sid;
    duckOn();
  }
  function toggleVoice() {
    var on = !voiceOnNow();
    try { localStorage.setItem('sena_office_voice_on', on ? '1' : '0'); } catch (e) {}
    if (!on) {
      if (A.cur) { try { A.cur.stop(); } catch (e) {} }
      A.cur = null; A.curId = null;
      duckOff();
    }
    try { if (typeof setVoiceBtn === 'function') setVoiceBtn(); } catch (e) {}
    if (on) { voiceWarm('미카'); playVoice('미카'); }
  }

  function tryXmasAutoplay() {
    /* BGM 음원은 🎄/🎷 버튼을 처음 누를 때만 받는다(2.9MB lazy).
       아직 Howl 을 만들지 않았으면 내려받지 않고, 이미 켠 경우에만 이어 흐르게 한다. */
    var h = A.bgm;
    if (!h || !xmasActive() || bgmOff()) return;
    if (h.playing()) return;
    try { h.volume(bgmLoud()); h.play(); } catch (e) { armUnlock(); }
  }
  function toggleBgm() {
    var h = bgmHowl();
    if (!h) return;
    if (!h.playing()) {
      setBgmOff(false);
      try { h.volume(bgmLoud()); h.play(); } catch (e) { armUnlock(); }
    } else {
      try { h.pause(); } catch (e) {}
      if (xmasActive()) setBgmOff(true);
    }
    setBgmState(h.playing());
  }
  function setChristmasUI() {
    try { if (origSetChristmasUI) origSetChristmasUI(); } catch (e) {}
    /* 시즌이 바뀌면 BGM 트랙(캐롤 ↔ 재즈)도 같이 갈아 끼운다 */
    var src = bgmSrcNow();
    /* 아직 BGM 을 한 번도 켜지 않았으면(A.bgm 없음) 트랙을 만들지 않는다 — lazy */
    if (src && A.bgm && A.bgmKey !== src) {
      var wasPlaying = !!(A.bgm && A.bgm.playing());
      if (A.bgm) { try { A.bgm.unload(); } catch (e) {} }
      A.bgm = null; A.bgmKey = '';
      var h = bgmHowl();
      if (h && wasPlaying) { try { h.volume(bgmLoud()); h.play(); } catch (e) {} }
      setBgmState(h ? h.playing() : false);
    }
    syncSnow();
    syncGoalChip();
  }

  /* iOS Safari: 첫 터치 안에서 재생을 시작해야 잠금이 풀린다 */
  function armUnlock() {
    if (A.unlocked) return;
    A.unlocked = true;
    var go = function () {
      ['pointerdown', 'touchstart', 'touchend', 'keydown'].forEach(function (t) {
        document.removeEventListener(t, go, true);
      });
      A.unlocked = false;
      try {
        if (window.Howler && window.Howler.ctx && window.Howler.ctx.state !== 'running') window.Howler.ctx.resume();
      } catch (e) {}
      if (xmasActive() && !bgmOff()) {
        /* 이미 켠 BGM(A.bgm)만 이어서 재생한다 — 새 Howl 을 만들면 큰 mp3 를 내려받게 되므로 만들지 않는다 */
        var h = A.bgm;
        if (h && !h.playing()) { try { h.volume(bgmLoud()); h.play(); } catch (e) {} }
      }
    };
    ['pointerdown', 'touchstart', 'touchend', 'keydown'].forEach(function (t) {
      document.addEventListener(t, go, true);
    });
  }

  var origSetChristmasUI = null;
  function installAudio() {
    if (A.ready || !window.Howler) return;
    A.ready = true;
    S.howler = true;
    try { window.Howler.volume(1); } catch (e) {}
    /* 기존 <audio id="bgm-audio"> 가 이미 흐르고 있었으면 그 지점부터 Howler 로 넘겨받는다 */
    var old = el('bgm-audio');
    var wasPlaying = false, pos = 0;
    if (old) {
      try { wasPlaying = !old.paused && !old.ended && old.currentTime > 0; pos = old.currentTime || 0; } catch (e) {}
      try { old.pause(); } catch (e) {}
    }
    origSetChristmasUI = window.setChristmasUI || null;
    window.playVoice = playVoice;
    window.voiceWarm = voiceWarm;
    window.voiceDuck = function (on) { if (on) duckOn(); else duckOff(); };
    window.toggleVoice = toggleVoice;
    window.setBgmState = setBgmState;
    window.toggleBgm = toggleBgm;
    window.tryXmasAutoplay = tryXmasAutoplay;
    window.setChristmasUI = setChristmasUI;
    window.bgmManuallyOff = bgmOff;
    window.setBgmManuallyOff = setBgmOff;

    /* BGM 은 버튼을 누를 때 만들고 받는다(lazy). 여기서는 <audio> 가 이미 흐르던 경우에만 Howler 로 넘겨받는다 */
    var h = null;
    if (wasPlaying) {
      h = bgmHowl();
      if (h) { try { h.volume(bgmLoud()); var id = h.play(); if (pos > 0.4) h.seek(pos, id); } catch (e) {} }
    }
    setBgmState(h ? h.playing() : false);
    try { document.querySelectorAll('[data-bgm]').forEach(function (b) { b.dataset.oss = '1'; }); } catch (e) {}
    armUnlock();
    setTimeout(function () { voiceWarm(); }, 1400);
    document.addEventListener('visibilitychange', function () {
      if (document.hidden && A.cur) { try { A.cur.stop(); } catch (e) {} A.cur = null; A.curId = null; duckOff(); }
    });
    note('howler ready');
  }

  /* ───────── 4) ECharts — 호실별 3개월 비교 ───────── */
  function cmpModel() {
    var b = (D() || {}).airbnb_board || {};
    var ms = (b.months || []).filter(function (m) {
      return m && (m.rooms || []).length && (m.role === '당월' || m.role === '익월' || m.role === '다다음달');
    });
    var rooms = [];
    ms.forEach(function (m) {
      (m.rooms || []).forEach(function (r) {
        var id = String(r.room == null ? '' : r.room);
        if (id && rooms.indexOf(id) < 0) rooms.push(id);
      });
    });
    rooms.sort();
    return { months: ms, rooms: rooms, goal: goalTotal() };
  }

  function mountCmp() {
    if (el('oss-room-compare') || !el('oss-ab-extra')) return;
    S.mounted = true;
    el('oss-ab-extra').innerHTML =
      '<div class="mx-chart-card oss-cmp-card">' +
        '<div class="oss-cmp-hd">' +
          '<b>📊 호실별 3개월 비교</b>' +
          '<span class="oss-seg" id="oss-cmp-seg">' +
            '<button type="button" data-oss-cmp="rev" class="on">매출</button>' +
            '<button type="button" data-oss-cmp="occ">가동률</button>' +
          '</span>' +
        '</div>' +
        '<div id="oss-room-compare" class="mx-chart" data-pm-money="1" style="height:206px;"></div>' +
        '<div class="mx-note">막대를 누르면 호실·달별 매출과 숙박 박수가 나와요 · 목표는 호실당 ¥200,000</div>' +
      '</div>';
    var seg = el('oss-cmp-seg');
    if (seg) {
      seg.addEventListener('click', function (e) {
        var btn = e.target && e.target.closest ? e.target.closest('[data-oss-cmp]') : null;
        if (!btn) return;
        S.cmpMode = btn.getAttribute('data-oss-cmp') === 'occ' ? 'occ' : 'rev';
        seg.querySelectorAll('button').forEach(function (b) { b.classList.toggle('on', b === btn); });
        renderCmp();
      });
    }
  }

  function renderCmp() {
    var node = el('oss-room-compare');
    if (!node || !window.echarts) return;
    var model = cmpModel();
    if (!model.rooms.length) return;
    if (!S.chart || (S.chart.getDom && S.chart.getDom() !== node)) {
      S.chart = window.echarts.getInstanceByDom(node) || window.echarts.init(node, null, { renderer: 'canvas' });
    }
    var palette = ['#0F9B7F', '#5FC6A8', '#C89A4B'];
    var occ = S.cmpMode === 'occ';
    var series = model.months.map(function (m, i) {
      return {
        name: m.label,
        type: 'bar',
        barMaxWidth: 15,
        barGap: '12%',
        itemStyle: { color: palette[i % palette.length], borderRadius: occ ? [4, 4, 0, 0] : [3, 3, 0, 0] },
        data: model.rooms.map(function (rid) {
          var r = (m.rooms || []).filter(function (x) { return String(x.room) === rid; })[0] || {};
          var nights = Number(r.nights) || 0, days = Number(r.available) || 0;
          return occ ? (days ? Math.round(nights * 1000 / days) / 10 : 0) : (Number(r.revenue) || 0);
        })
      };
    });
    var axisLbl = { fontSize: 8.4, fontWeight: 800, color: '#4F6B61' };
    var opt = {
      animationDuration: 700,
      grid: { left: 38, right: 6, top: 24, bottom: 22 },
      legend: {
        show: true, top: 0, right: 0, itemWidth: 8, itemHeight: 8, itemGap: 7,
        textStyle: { fontSize: 8.6, fontWeight: 800, color: '#4F6B61' }
      },
      tooltip: {
        trigger: 'axis', axisPointer: { type: 'shadow' }, confine: true,
        backgroundColor: 'rgba(18,59,51,.94)', borderWidth: 0, padding: [6, 9],
        textStyle: { color: '#F4FBF8', fontSize: 10, fontWeight: 700 },
        formatter: function (ps) {
          if (!ps || !ps.length) return '';
          var rid = ps[0].axisValue;
          var head = '<b>' + esc(rid) + '호</b>';
          var lines = ps.map(function (p) {
            var m = model.months[p.seriesIndex] || {};
            var r = ((m.rooms || []).filter(function (x) { return String(x.room) === rid; })[0]) || {};
            var nights = Number(r.nights) || 0, days = Number(r.available) || 0;
            var pct = days ? Math.round(nights * 1000 / days) / 10 : 0;
            return '<br>' + esc(m.label || p.seriesName) + ' · ' + (Number(r.revenue) ? yen(r.revenue) : '집계 전') +
              ' · ' + nights + '/' + days + '박 (' + pct + '%)';
          }).join('');
          return head + lines;
        }
      },
      xAxis: {
        type: 'category', data: model.rooms,
        axisLine: { lineStyle: { color: '#E7E1D4' } }, axisTick: { show: false },
        axisLabel: Object.assign({}, axisLbl, { formatter: function (v) { return v + '호'; } })
      },
      yAxis: occ ? {
        type: 'value', max: 100, splitNumber: 3,
        splitLine: { lineStyle: { color: '#F2EEE5' } },
        axisLabel: Object.assign({}, axisLbl, { formatter: '{value}%' })
      } : {
        type: 'value', splitNumber: 3,
        splitLine: { lineStyle: { color: '#F2EEE5' } },
        axisLabel: Object.assign({}, axisLbl, {
          formatter: function (v) { return v >= 10000 ? Math.round(v / 1000) + 'k' : v; }
        })
      },
      series: series
    };
    try {
      S.chart.setOption(opt, true);
      node.setAttribute('role', 'img');
      node.setAttribute('aria-label', '📊 호실별 3개월 비교 · ' + (occ ? '가동률' : '매출') + ' · ' + model.rooms.join(', ') + '호 · ' + model.months.map(function (m) { return m.label; }).join(', '));
    } catch (e) { note('cmp chart', e); }
  }

  /* ───────── 5) FullCalendar — 예약·청소 통합 달력 ───────── */
  function cleanColor(total) {
    if (total >= 20) return { bg: '#0A8468', fg: '#FFFFFF' };
    if (total >= 11) return { bg: '#9BD9C6', fg: '#0B3A30' };
    return { bg: '#F0DFB6', fg: '#6B4A12' };
  }
  function calEvents() {
    var d = D() || {};
    var out = [];
    var cal = (d.airbnb_board || {}).calendar || {};
    (cal.stays || []).forEach(function (s) {
      if (!s || !s.in || !s.out) return;
      out.push({
        id: 'stay-' + s.room + '-' + s.in,
        title: '🏠 ' + s.room,
        start: s.in,
        end: s.out,                                   // 체크아웃 날(FullCalendar end 는 제외 경계)
        allDay: true,
        backgroundColor: '#D9F1E8',
        borderColor: '#8FD3BE',
        textColor: '#0B3A30',
        extendedProps: { kind: 'stay', room: String(s.room), amount: Number(s.amount) || 0 }
      });
    });
    /* 원장을 못 읽었을 때는 오늘 체크인·체크아웃만이라도 표시한다 */
    if (!(cal.stays || []).length) {
      var air = (d.today_ops || {}).airbnb || {};
      var todayIso = (d.today_ops || {}).date || isoDay(new Date());
      (air.checkin_rows || []).forEach(function (r) {
        out.push({
          id: 'ci-' + r.room, title: '🧳 ' + r.room, start: todayIso, allDay: true,
          backgroundColor: '#FFD9A8', borderColor: '#E9B36B', textColor: '#6B4212',
          extendedProps: { kind: 'checkin', room: String(r.room) }
        });
      });
      (air.checkout_rows || []).forEach(function (r) {
        out.push({
          id: 'co-' + r.room, title: '🧾 ' + r.room, start: todayIso, allDay: true,
          backgroundColor: '#FBD9D4', borderColor: '#EBA49B', textColor: '#7A2A20',
          extendedProps: { kind: 'checkout', room: String(r.room) }
        });
      });
    }
    ((d.cleaning || {}).days || []).forEach(function (x) {
      var total = Number(x.total) || 0;
      if (!x || !x.date || total <= 0) return;
      var c = cleanColor(total);
      out.push({
        id: 'clean-' + x.date,
        title: '🧹 ' + total + '방',
        start: x.date,
        allDay: true,
        classNames: ['oss-ev-clean'],
        backgroundColor: c.bg,
        borderColor: c.bg,
        textColor: c.fg,
        extendedProps: {
          kind: 'clean', date: x.date, total: total,
          names: (x.staff || []).map(function (s) { return s.name + ' ' + (s.count || '') + '방'; }).join(' · ')
        }
      });
    });
    return out;
  }

  function eventTip(info) {
    var p = info.event.extendedProps || {};
    if (p.kind === 'clean') return p.date + ' · 청소 ' + p.total + '방' + (p.names ? ' · ' + p.names : '');
    if (p.kind === 'stay') {
      var s = info.event.start, e = info.event.end || s;
      var nights = 0;
      try { nights = Math.round((e - s) / 86400000); } catch (x) {}
      var last = new Date(e.getTime() - (nights ? 86400000 : 0));
      return p.room + '호 · ' + isoDay(s) + ' ~ ' + isoDay(last) + ' · ' + nights + '박';
    }
    return info.event.title;
  }

  function onEventClick(info) {
    info.jsEvent && info.jsEvent.preventDefault();
    var p = info.event.extendedProps || {};
    if (p.kind === 'clean') {
      if (window.MINTUX && MINTUX.cleanDay) { MINTUX.cleanDay(p.date); return; }
    }
    var title = p.kind === 'clean' ? '🧹 ' + p.date + ' 청소 배정' : '🏠 ' + (p.room || '') + '호 예약';
    var rows = [];
    if (p.kind === 'stay') {
      var s = info.event.start, e = info.event.end || info.event.start;
      var nights = Math.max(0, Math.round((e - s) / 86400000));
      rows.push(['체크인', isoDay(s)]);
      rows.push(['체크아웃', isoDay(new Date(e.getTime() - (nights ? 86400000 : 0)))]);
      rows.push(['숙박', nights + '박']);
      if (p.amount) rows.push(['정산 매출', yen(p.amount)]);
    } else if (p.kind === 'clean') {
      rows.push(['방 수', p.total + '방']);
      if (p.names) rows.push(['담당', p.names]);
    }
    var html = '<table class="mini-table" style="width:100%;font-size:11.5px;font-weight:800;border-collapse:collapse;">' +
      rows.map(function (r) {
        return '<tr><td style="padding:5px 2px;color:#7E948C;white-space:nowrap;">' + esc(r[0]) + '</td>' +
          '<td style="padding:5px 2px;color:#123B33;">' + esc(r[1]) + '</td></tr>';
      }).join('') + '</table>';
    if (window.MINTUX && MINTUX.openSheet) MINTUX.openSheet(title, html);
  }

  function buildCal() {
    var host = el('oss-cal-fc');
    if (!host) return Promise.resolve(false);
    /* 날짜별 청소 방 수 — 달력 칸 숫자 옆에 늘 보이게 붙인다(예약 막대에 가려지지 않게) */
    var cleanByDate = {};
    (((D() || {}).cleaning || {}).days || []).forEach(function (x) {
      var t = Number((x || {}).total) || 0;
      if (x && x.date && t > 0) cleanByDate[x.date] = t;
    });
    S.cleanByDate = cleanByDate;
    return loadScript(CDN.fullcalendar)
      .then(function () { return loadScript(CDN.fullcalendarKo).catch(function () {}); })
      .then(function () {
        if (!window.FullCalendar) return false;
        if (!S.cal) {
          S.cal = new window.FullCalendar.Calendar(host, {
            initialView: S.calView,
            locale: 'ko',
            height: 'auto',
            firstDay: 0,
            headerToolbar: { left: 'prev,next', center: 'title', right: 'today' },
            buttonText: { today: '오늘' },
            dayMaxEvents: 2,
            eventDisplay: 'block',
            displayEventTime: false,
            navLinks: false,
            dayCellContent: function (arg) {
              var n = (S.cleanByDate || {})[isoDay(arg.date)] || 0;
              return {
                html: '<span class="oss-daynum">' + arg.date.getDate() + '</span>' +
                  (n ? '<span class="oss-dayclean">🧹' + n + '</span>' : '')
              };
            },
            dateClick: function (info) {
              if (window.MINTUX && MINTUX.cleanDay) MINTUX.cleanDay(isoDay(info.date));
            },
            events: calEvents(),
            eventClick: onEventClick,
            eventDidMount: function (info) {
              info.el.setAttribute('title', eventTip(info));
            }
          });
          S.cal.render();
        } else {
          S.cal.removeAllEvents();
          S.cal.addEventSource(calEvents());
          S.cal.updateSize();
        }
        S.calBuilt = true;
        return true;
      })
      .catch(function (e) { note('calendar', e); return false; });
  }

  function openCal() {
    var wrap = el('oss-cal');
    if (!wrap) return;
    wrap.hidden = false;
    S.calOpen = true;
    var btn = el('oss-cal-toggle');
    if (btn) { btn.classList.add('on'); btn.setAttribute('aria-pressed', 'true'); btn.textContent = '🗓 달력 접기'; }
    buildCal().then(function (ok) {
      if (S.cal) { try { S.cal.updateSize(); } catch (e) {} }
    });
  }
  function closeCal() {
    var wrap = el('oss-cal');
    if (wrap) wrap.hidden = true;
    S.calOpen = false;
    var btn = el('oss-cal-toggle');
    if (btn) { btn.classList.remove('on'); btn.setAttribute('aria-pressed', 'false'); btn.textContent = '📅 달력 보기'; }
  }
  OSS.toggleCal = function () { if (S.calOpen) closeCal(); else openCal(); };
  OSS.openCal = openCal;

  function syncCalData() {
    syncGoalChip();
    if (S.calOpen) buildCal();
    if (el('oss-room-compare')) renderCmp();
  }

  /* ───────── 탭 전환 훅 ───────── */
  function onTab(name) {
    if (name === 'airbnb') {
      mountCmp();
      setTimeout(function () {
        if (window.echarts) renderCmp();
        else loadScript(CDN.echarts).then(renderCmp).catch(function () {});
        syncGoalChip();
        if (S.calOpen) buildCal();
      }, 70);
      celebrateOnce();
    }
    if (name === 'map') setTimeout(syncSnow, 60);
  }

  /* ───────── 부트 ───────── */
  function bindUi() {
    var t = el('oss-cal-toggle');
    if (t && !t.dataset.oss) {
      t.dataset.oss = '1';
      t.addEventListener('click', function () { OSS.toggleCal(); });
    }
    var g = el('oss-goal-chip');
    if (g && !g.dataset.oss) {
      g.dataset.oss = '1';
      g.addEventListener('click', function () { celebrate(true); });
    }
    var cal = el('oss-cal');
    if (cal && !cal.dataset.oss) {
      cal.dataset.oss = '1';
      cal.addEventListener('click', function (e) {
        var btn = e.target && e.target.closest ? e.target.closest('[data-oss-view]') : null;
        if (!btn) return;
        var v = btn.getAttribute('data-oss-view') || 'dayGridMonth';
        S.calView = v;
        cal.querySelectorAll('[data-oss-view]').forEach(function (b) { b.classList.toggle('on', b === btn); });
        if (S.cal) { try { S.cal.changeView(v); } catch (x) {} }
        else buildCal();
      });
    }
    /* 탭 전환을 가로채 탭별 라이브러리를 그때그때 살린다 */
    try {
      if (typeof window.showTab === 'function' && !window.showTab.__oss) {
        var orig = window.showTab;
        var wrapped = function (name, btn) {
          var r = orig.apply(this, arguments);
          try { onTab(name); } catch (e) { note('tab hook', e); }
          return r;
        };
        wrapped.__oss = true;
        window.showTab = wrapped;
      }
    } catch (e) { note('showTab hook', e); }
  }

  function boot() {
    bindUi();
    syncSnow();
    syncGoalChip();
    loadScript(CDN.confetti).then(function () { S.confetti = true; }).catch(function () {});
    loadScript(CDN.howler).then(installAudio).catch(function (e) { note('howler', e); });
    /* 자동 갱신으로 DATA 가 갈아 끼워지면(캐시 복원·재렌더) 달력·칩도 따라간다 */
    setInterval(syncCalData, 60000);
    /* 화면 폭이 바뀌면 차트·달력도 다시 잡는다(가로/세로 회전·창 크기) */
    var rzT = null;
    function onResize() {
      clearTimeout(rzT);
      rzT = setTimeout(function () {
        try { if (S.chart) S.chart.resize(); } catch (e) {}
        try { if (S.cal) S.cal.updateSize(); } catch (e) {}
      }, 160);
    }
    window.addEventListener('resize', onResize);
    window.addEventListener('orientationchange', onResize);
    window.addEventListener('oss:stay-rendered', function () {
      if (stayVisible() && cmpModel().rooms.length) {
        mountCmp();
        if (window.echarts) renderCmp();
      }
    });
    try {
      var mo = new MutationObserver(function () { syncSnow(); });
      mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-xmas'] });
    } catch (e) {}
    note('boot');
  }

  /* 검수용 상태(콘솔 에러·라이브러리·렌더 결과) — 화면에는 나오지 않는다 */
  OSS.health = function () {
    var box = el('oss-snow');
    var calHost = el('oss-cal-fc');
    return {
      libs: {
        tsParticles: !!window.tsParticles, confetti: !!window.confetti,
        howler: !!window.Howler, echarts: !!window.echarts, fullcalendar: !!window.FullCalendar
      },
      snow: {
        xmas: xmasActive(), hidden: box ? box.hidden : null,
        canvas: !!(box && box.querySelector('canvas')),
        particles: S.snow ? ((S.snow.particles && S.snow.particles.count) || 0) : 0,
        cssSnowOff: !!(el('xmas-snow') && el('xmas-snow').classList.contains('oss-css-off'))
      },
      confetti: { loaded: !!window.confetti, goal: monthTotal() >= goalTotal(), total: monthTotal(), overdue: overdueCount() },
      audio: {
        ready: A.ready, bgmKey: A.bgmKey, bgmPlaying: !!(A.bgm && A.bgm.playing()),
        bgmVolume: A.bgm ? A.bgm.volume() : null, bgmOff: bgmOff(),
        voices: Object.keys(A.voices).length, ducking: A.duckFrom !== null,
        voiceOn: voiceOnNow()
      },
      chart: { mounted: !!(el('oss-room-compare')), instance: !!S.chart, mode: S.cmpMode },
      calendar: {
        open: S.calOpen, built: S.calBuilt,
        events: S.cal ? S.cal.getEvents().length : 0,
        view: S.cal ? S.cal.view.type : null,
        height: calHost ? Math.round(calHost.getBoundingClientRect().height) : 0
      },
      layout: {
        scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth,
        overflowX: document.documentElement.scrollWidth > window.innerWidth + 1
      },
      errors: (window.__errs || []).slice(0, 20)
    };
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
