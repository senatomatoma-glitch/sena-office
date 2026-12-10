/* MINT Office · 살아있는 오피스 (미리보기)
   전신 스프라이트를 통째로 움직인다(바운스·기울기·좌우 플립·그림자).
   외부 라이브러리 없음. requestAnimationFrame + CSS transform only. */
(function () {
  'use strict';

  var IMG_W = 1448, IMG_H = 1086, SPRITE_H = 280;

  /* 배경은 여기만 바꾸면 갈아끼울 수 있다 (낮/저녁/밤).
     ※ 배경을 바꾸면 sprites/living/sofa-front.png(소파 앞면 크롭)도 그 이미지에서
       다시 잘라야 한다. 좌표는 CSS #fg (33.15% / 68.23% / 18.23% / 7.37%)와 짝. */
  var SCENE = {
    bg: 'office-empty.png',
    sofaFront: 'sprites/living/sofa-front.png'
  };

  var CFG = {
    baseH: 0.27,          // depth 계수 1일 때 캐릭터 키 / 스테이지 높이
    dY0: 45, dK: 0.0105, dBase: 0.62, dMin: 0.44, dMax: 1.34,
    walk: 0.20,           // 스테이지 높이 대비 초당 이동량(depth 계수 곱)
    sitShrink: 0.25,      // 앉으면 키를 25% 줄인다
    gap: [10.2, 11.8],    // 장면 간격(초) — 60초에 5~6장면
    cycle: 60,
    first: 0.8
  };

  /* ── 바닥 통로 그래프(배경 이미지 % 좌표) ───────────────── */
  var NODES = {
    A0: [5, 50], A1: [11, 50], A2: [17, 50], A3: [23, 50], A4: [29, 49],
    A5: [35, 49], A6: [41, 48], A7: [47, 48], A8: [53, 48], A9: [59, 48],
    A10: [65, 48], A11: [71, 49], A12: [77, 49], A13: [83, 49], A14: [89, 49],
    L0: [31, 54], L1: [31.5, 60], L2: [31.5, 66], L3: [31.5, 71.5],
    F3: [29, 77], F2: [22, 79.5], F1: [12, 79], F0: [6, 76.5],
    R0: [64.5, 55], R1: [64.5, 62], R2: [65, 69], R3: [66, 76],
    R4: [74, 80], R5: [82, 80],
    C1: [58, 83], C2: [50, 84.5], C3: [42, 84.5], C4: [34, 84],
    SB: [52, 69],
    WA: [31, 41]
  };
  var EDGES = [
    ['A0', 'A1'], ['A1', 'A2'], ['A2', 'A3'], ['A3', 'A4'], ['A4', 'A5'],
    ['A5', 'A6'], ['A6', 'A7'], ['A7', 'A8'], ['A8', 'A9'], ['A9', 'A10'],
    ['A10', 'A11'], ['A11', 'A12'], ['A12', 'A13'], ['A13', 'A14'],
    ['A4', 'L0'], ['L0', 'L1'], ['L1', 'L2'], ['L2', 'L3'],
    ['L3', 'F3'], ['F3', 'F2'], ['F2', 'F1'], ['F1', 'F0'],
    ['A10', 'R0'], ['R0', 'R1'], ['R1', 'R2'], ['R2', 'R3'],
    ['R3', 'R4'], ['R4', 'R5'],
    ['R3', 'C1'], ['C1', 'C2'], ['C2', 'C3'], ['C3', 'C4'], ['C4', 'F3'],
    ['A8', 'SB'], ['L0', 'WA']
  ];
  var ADJ = {};
  (function () {
    for (var i = 0; i < EDGES.length; i++) {
      var a = EDGES[i][0], b = EDGES[i][1];
      (ADJ[a] = ADJ[a] || []).push(b);
      (ADJ[b] = ADJ[b] || []).push(a);
    }
  })();

  var SPOTS = {
    sofa_side: { x: 52, y: 69, node: 'SB' },
    sofa_seat: { x: 44.5, y: 73.2, node: 'SB' },
    window: { x: 31, y: 41, node: 'WA' }
  };

  /* ── 멤버 ─────────────────────────────────────────────── */
  var MEMBERS = [
    {
      id: 'mihyang', name: '미향', face: 1,
      home: { x: 6.8, y: 49.0, node: 'A1' },
      visit: { x: 14.6, y: 48.8, node: 'A1' },
      lines: {
        desk: ['티켓 3건 정리 완료!', '잠깐, 브리핑 한 번 하자', '오늘도 순조로워'],
        chat: ['진행 상황 어때?', '이번 주 일정 확인해 줘', '좋아, 그렇게 가자'],
        reply: ['네, 바로 확인할게요!', '정리해서 보고할게요', '좋아요, 그렇게 해요'],
        visit: ['잠깐 얘기 좀 하자', '이번 건 어떻게 됐어?'],
        sofa: ['잠깐 쉬다 갈게~'],
        sip: ['커피가 딱이네', '한 잔의 여유…'],
        window: ['바깥 날씨 좋다', '오늘 하늘 예쁘네'],
        stretch: ['기지개 한 번!']
      }
    },
    {
      id: 'sena', name: '세나', face: 1,
      home: { x: 50, y: 46.8, node: 'A7' },
      visit: { x: 42.3, y: 47.3, node: 'A7' },
      lines: {
        desk: ['다들 수고했어!', '이번 주도 잘 부탁해', '오늘 분위기 좋네'],
        chat: ['다들 수고했어!', '커피 한 잔 하자', '이번 주도 잘 부탁해'],
        reply: ['좋아, 잘 부탁해!', '고생 많았어', '그렇게 하자'],
        visit: ['잠깐 볼까?', '잘 되고 있어?'],
        sofa: ['여기 앉아 있을게'],
        sip: ['커피 한 잔의 여유', '향 좋다'],
        window: ['오사카 하늘 좋네'],
        stretch: ['잠깐 숨 좀 돌리자']
      }
    },
    {
      id: 'miyu', name: '미유', face: -1,
      home: { x: 85.2, y: 48.8, node: 'A13' },
      visit: { x: 77.8, y: 48.9, node: 'A13' },
      lines: {
        desk: ['블로그 글 올렸어요~', '오늘 트래픽 좋은데?', '사진 좀 봐줘요!'],
        chat: ['블로그 글 올렸어요~', '오늘 트래픽 좋은데?', '사진 좀 봐줘요!'],
        reply: ['헐, 좋아요!', '바로 반영할게요~', '이것도 올려볼까요?'],
        visit: ['이 사진 어때요?', '글 하나만 봐주세요!'],
        sofa: ['잠깐 앉을게요~'],
        sip: ['라떼 맛있다~', '당 충전 완료!'],
        window: ['오늘 사진 잘 나오겠는데요?'],
        stretch: ['어깨 뭉쳤어…']
      }
    },
    {
      id: 'akane', name: '아카네', face: 1,
      home: { x: 9, y: 80.4, node: 'F1' },
      visit: { x: 17.2, y: 80.4, node: 'F1' },
      lines: {
        desk: ['체크인 4건 남았어요', '후기 별 다섯 개!', '키 반납 확인했어요'],
        chat: ['체크인 4건 남았어요', '후기 별 다섯 개!', '키 반납 확인했어요'],
        reply: ['네, 확인했어요!', '바로 정리할게요', '오늘 다 끝낼 수 있어요'],
        visit: ['게스트 문의 왔어요', '이 방 정리 어떻게 할까요?'],
        sofa: ['5분만 쉬었다 갈게요'],
        sip: ['아, 살아난다…', '이 한 잔이 위로예요'],
        window: ['오늘 손님 많겠네요'],
        stretch: ['허리야…']
      }
    },
    {
      id: 'aimi', name: '아이미', face: -1,
      home: { x: 87.6, y: 81.2, node: 'R5' },
      visit: { x: 79.6, y: 81.0, node: 'R5' },
      lines: {
        desk: ['이번 달 목표 달성!', '매출 그래프 봤어요?', '숫자가 예뻐요'],
        chat: ['이번 달 목표 달성!', '매출 그래프 봤어요?', '숫자가 예뻐요'],
        reply: ['좋은데요?', '한 번 더 보죠', '이대로 가면 됩니다'],
        visit: ['숫자 좀 볼까요?', '이번 주 흐름 어때요?'],
        sofa: ['잠깐 정리 좀 하고 올게요'],
        sip: ['이 시간이 제일 좋아요'],
        window: ['이번 달은 좋아 보여요'],
        stretch: ['머리 식히고 올게요']
      }
    }
  ];

  /* ── 상태 ─────────────────────────────────────────────── */
  var app, stage, bgEl, shadows, charsEl, backdrop, loader, toggleBtn, labelEl, captionEl;
  var size = { w: 0, h: 0 };
  var t = 0, paused = false, ready = false;
  var view = { top: 0, bottom: 0 };
  var actors = [];
  var nextSceneAt = 0, cycleStart = 0, recent = [], lastSofa = -99;
  var reduce = false;

  function depthScale(y) {
    var v = CFG.dBase + (y - CFG.dY0) * CFG.dK;
    return Math.max(CFG.dMin, Math.min(CFG.dMax, v));
  }

  /* ── 경로 ─────────────────────────────────────────────── */
  function nearestNode(x, y) {
    var best = null, bd = Infinity;
    for (var id in NODES) {
      var d = Math.hypot(NODES[id][0] - x, NODES[id][1] - y);
      if (d < bd) { bd = d; best = id; }
    }
    return best;
  }

  function shortest(from, to) {
    var dist = {}, prev = {}, done = {}, id;
    for (id in NODES) dist[id] = Infinity;
    dist[from] = 0;
    for (;;) {
      var u = null, best = Infinity;
      for (id in NODES) if (!done[id] && dist[id] < best) { best = dist[id]; u = id; }
      if (!u || u === to) break;
      done[u] = true;
      var nb = ADJ[u] || [];
      for (var i = 0; i < nb.length; i++) {
        var v = nb[i];
        var d = dist[u] + Math.hypot(NODES[v][0] - NODES[u][0], NODES[v][1] - NODES[u][1]);
        if (d < dist[v]) { dist[v] = d; prev[v] = u; }
      }
    }
    if (dist[to] === Infinity) return [to];
    var path = [], cur = to;
    while (cur) { path.unshift(cur); cur = prev[cur]; }
    return path;
  }

  function routeTo(x, y, target) {
    var n0 = nearestNode(x, y);
    var n1 = target.node || nearestNode(target.x, target.y);
    var ids = shortest(n0, n1);
    var pts = [];
    for (var i = 0; i < ids.length; i++) pts.push({ x: NODES[ids[i]][0], y: NODES[ids[i]][1] });
    if (pts.length && Math.abs(pts[0].x - x) < 0.5 && Math.abs(pts[0].y - y) < 0.5) pts.shift();
    pts.push({ x: +target.x, y: +target.y });
    if (pts.length > 1) {
      var a = pts[pts.length - 2], b = pts[pts.length - 1];
      if (Math.abs(a.x - b.x) < 0.45 && Math.abs(a.y - b.y) < 0.45) pts.pop();
    }
    return pts;
  }

  /* ── 배우 ─────────────────────────────────────────────── */
  function Actor(def) {
    this.def = def;
    this.id = def.id;
    this.seed = Math.random() * 6.28;
    this.x = def.home.x;
    this.y = def.home.y;
    this.facing = def.face || 1;
    this.phase = Math.random() * 6.28;
    this.age = 0;
    this.path = null;
    this.job = null;
    this.jobs = [];
    this.jobT = 0;
    this.walking = false;
    this.sit = 0;
    this.sitFrom = null;
    this.sitDur = 0.65;
    this.stretchK = 0;
    this.bubbleT = 0;
    this.iconT = 0;
    this.idleT = 9 + Math.random() * 12;

    var el = document.createElement('div');
    el.className = 'ent';
    var sway = document.createElement('div');
    sway.className = 'sway';
    var img = document.createElement('img');
    img.className = 'body';
    img.src = 'sprites/' + def.id + '.png';
    img.alt = def.name;
    img.draggable = false;
    var icon = document.createElement('span');
    icon.className = 'icon';
    sway.appendChild(img);
    sway.appendChild(icon);
    el.appendChild(sway);
    this.el = el;
    this.sway = sway;
    this.img = img;
    this.iconEl = icon;

    var sh = document.createElement('div');
    sh.className = 'shadow';
    this.shEl = sh;

    var wrap = document.createElement('div');
    wrap.className = 'bwrap';
    var bub = document.createElement('div');
    bub.className = 'bubble';
    wrap.appendChild(bub);
    this.bwrap = wrap;
    this.bubbleEl = bub;

    this.img.addEventListener('load', function () {
      if (img.naturalWidth) el.style.width = (SPRITE_H * img.naturalWidth / img.naturalHeight) + 'px';
    });
    el.style.width = SPRITE_H * 0.43 + 'px';
    el.style.height = SPRITE_H + 'px';
  }

  Actor.prototype.setJobs = function (jobs) {
    this.jobs = jobs.slice();
    this.job = null;
    this.jobT = 0;
    this.path = null;
    this.walking = false;
  };

  Actor.prototype.say = function (text, dur) {
    if (!text) return;
    this.bubbleEl.textContent = text;
    this.bubbleEl.classList.add('on');
    this._bw = this.bubbleEl.offsetWidth;
    this._bh = this.bubbleEl.offsetHeight;
    this.bubbleT = dur || 2.6;
  };

  Actor.prototype.showIcon = function (ch, dur) {
    this.iconEl.textContent = ch;
    this.iconEl.classList.add('on');
    this.iconT = dur || 2.4;
  };

  Actor.prototype.beginJob = function (j) {
    this.jobT = 0;
    switch (j.t) {
      case 'walk':
        var target = j.spot ? SPOTS[j.spot] : { x: j.x, y: j.y, node: j.node };
        this.path = routeTo(this.x, this.y, target);
        this.walking = true;
        break;
      case 'sit':
      case 'stand':
        var s = SPOTS[j.spot || 'sofa_side'];
        this.sitFrom = { x: this.x, y: this.y, k: this.sit };
        this.sitTo = { x: s.x, y: s.y, k: (j.t === 'sit' ? 1 : 0) };
        this.sitDur = j.dur || 0.7;
        break;
      case 'say':
        this.say(j.text, j.s);
        break;
      case 'icon':
        this.showIcon(j.ch, j.s);
        break;
      case 'face':
        this.facing = (j.x >= this.x) ? 1 : -1;
        break;
      case 'faceDir':
        this.facing = j.d;
        break;
      case 'stretch':
        this.stretchK = 0;
        break;
    }
  };

  function ease(k) { return k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2; }

  Actor.prototype.tickJob = function (dt, j) {
    this.jobT += dt;
    switch (j.t) {
      case 'walk': {
        if (!this.path || !this.path.length) { this.walking = false; return true; }
        var p = this.path[0];
        var spd = CFG.walk * size.h * depthScale(this.y);
        var dxp = (p.x - this.x) * size.w / 100;
        var dyp = (p.y - this.y) * size.h / 100;
        var dist = Math.hypot(dxp, dyp);
        var stepPx = spd * dt;
        if (dist <= stepPx || dist < 0.8) {
          this.x = p.x; this.y = p.y;
          this.path.shift();
        } else {
          var r = stepPx / dist;
          var nx = this.x + (p.x - this.x) * r;
          if (Math.abs(p.x - this.x) > 0.2) this.facing = (p.x > this.x) ? 1 : -1;
          this.x = nx;
          this.y += (p.y - this.y) * r;
        }
        if (!this.path.length) { this.walking = false; return true; }
        return false;
      }
      case 'wait':
        return this.jobT >= (j.s || 0);
      case 'say':
        return this.jobT >= (j.s || 2.6) + 0.15;
      case 'sit':
      case 'stand': {
        var k = Math.min(1, this.jobT / this.sitDur);
        var e = ease(k);
        this.x = this.sitFrom.x + (this.sitTo.x - this.sitFrom.x) * e;
        this.y = this.sitFrom.y + (this.sitTo.y - this.sitFrom.y) * e;
        this.sit = this.sitFrom.k + (this.sitTo.k - this.sitFrom.k) * e;
        return k >= 1;
      }
      case 'stretch': {
        var p2 = Math.min(1, this.jobT / (j.s || 2.2));
        this.stretchK = Math.sin(p2 * Math.PI);
        return p2 >= 1;
      }
      case 'icon':
        return true;
      case 'face':
      case 'faceDir':
        return true;
      case 'until':
        return !!(j.cond && j.cond()) || this.jobT > (j.max || 12);
    }
    return true;
  };

  Actor.prototype.update = function (dt) {
    this.age += dt;
    var frameDt = dt;
    var guard = 0;
    while (guard++ < 30) {
      if (!this.job) {
        if (!this.jobs.length) break;
        this.job = this.jobs.shift();
        this.beginJob(this.job);
      }
      var d = this.tickJob(dt, this.job);
      dt = 0;
      if (d) { this.job = null; } else break;
    }
    if (this.walking) this.phase += frameDt * 9.0; else this.phase = 0;

    if (this.bubbleT > 0) {
      this.bubbleT -= frameDt;
      if (this.bubbleT <= 0) this.bubbleEl.classList.remove('on');
    }
    if (this.iconT > 0) {
      this.iconT -= frameDt;
      if (this.iconT <= 0) this.iconEl.classList.remove('on');
    }

    // 한가할 때 가끔 아이콘
    if (!this.job && !this.jobs.length && this.bubbleT <= 0 && this.iconT <= 0) {
      this.idleT -= frameDt;
      if (this.idleT <= 0) {
        this.idleT = 11 + Math.random() * 14;
        var r = Math.random();
        this.showIcon(r < 0.55 ? '💻' : (r < 0.85 ? '✨' : '☕'), 2.6);
      }
    }
  };

  Actor.prototype.heightPx = function () {
    var base = CFG.baseH * depthScale(this.y) * size.h;
    return base * (1 - CFG.sitShrink * this.sit);
  };

  Actor.prototype.render = function () {
    var H = this.heightPx();
    var px = this.x * size.w / 100;
    var py = this.y * size.h / 100;
    var s = H / SPRITE_H;

    this.el.style.transform = 'translate3d(' + px.toFixed(1) + 'px,' + py.toFixed(1) + 'px,0) scale(' +
      s.toFixed(4) + ') translate(-50%,-100%)';
    this.el.style.zIndex = String(Math.round(this.y * 10) + 10);

    var bob = this.walking ? Math.abs(Math.sin(this.phase)) * 0.026 : 0;
    var breathe = Math.sin(this.age * 1.6 + this.seed) * 0.0055;
    var lift = (bob + breathe) * SPRITE_H;
    if (this.stretchK) lift += this.stretchK * SPRITE_H * 0.045;
    var lean = this.walking ? Math.sin(this.phase) * 1.7 : Math.sin(this.age * 0.8 + this.seed) * 0.6;
    if (this.stretchK) lean += this.stretchK * -2.2;
    var squash = 1;
    if (this.sit > 0.02) {
      lean -= 3.2 * this.sit;
      squash = 1 - 0.035 * this.sit;
    }

    this.sway.style.transform = 'translateY(' + (-lift).toFixed(2) + 'px) rotate(' + lean.toFixed(2) +
      'deg) scaleY(' + squash.toFixed(3) + ')';
    this.img.style.transform = this.facing > 0 ? 'scaleX(-1)' : 'scaleX(1)';

    if (this.iconEl.textContent) {
      var fs = Math.round(H * 0.21);
      if (this._fs !== fs) { this.iconEl.style.fontSize = fs + 'px'; this._fs = fs; }
    }

    // 그림자
    var shW = H * 0.62, shH = H * 0.19;
    this.shEl.style.transform = 'translate3d(' + px.toFixed(1) + 'px,' + (py + H * 0.01).toFixed(1) +
      'px,0) translate(-50%,-50%) scale(' + (shW / 100).toFixed(3) + ',' + (shH / 100).toFixed(3) + ')';
    this.shEl.style.opacity = this.sit > 0.15 ? '0' : (this.walking ? '0.85' : '1');

    // 말풍선
    var bx = px, by = py - H - H * 0.03;
    if (this._bw) {
      var half = this._bw / 2 + 6;
      bx = Math.min(Math.max(bx, half), size.w - half);
      var vt = view.top + 8 + this._bh;
      var vb = view.bottom - 8;
      by = Math.min(Math.max(by, vt), Math.max(vt, vb));
    }
    this._bx = bx;
    this._by = by;
    this.bwrap.style.transform = 'translate3d(' + bx.toFixed(1) + 'px,' + by.toFixed(1) + 'px,0)';
  };

  /* 말풍선끼리 겹치면 위로 쌓는다 */
  function resolveBubbles() {
    var list = [], i, j;
    for (i = 0; i < actors.length; i++) {
      if (actors[i].bubbleT > 0 && actors[i]._bw) list.push(actors[i]);
    }
    for (i = 0; i < list.length; i++) {
      var A = list[i];
      for (j = 0; j < i; j++) {
        var B = list[j];
        if (Math.abs(A._bx - B._bx) < (A._bw + B._bw) / 2 + 6) {
          var limit = B._by - B._bh - 7;
          if (A._by > limit) A._by = limit;
        }
      }
      A._by = Math.max(A._by, view.top + A._bh + 8);
      A.bwrap.style.transform = 'translate3d(' + A._bx.toFixed(1) + 'px,' + A._by.toFixed(1) + 'px,0)';
    }
  }

  /* ── 장면 ─────────────────────────────────────────────── */
  function freeActors() {
    var out = [];
    for (var i = 0; i < actors.length; i++) {
      var a = actors[i];
      if (!a.job && !a.jobs.length && a.sit < 0.05) out.push(a);
    }
    return out;
  }
  function pickOne(list) {
    return list.length ? list[Math.floor(Math.random() * list.length)] : null;
  }
  function line(a, key) {
    var arr = a.def.lines[key] || a.def.lines.desk;
    return arr[Math.floor(Math.random() * arr.length)];
  }
  function distPct(a, b) {
    return Math.hypot((a.x - b.x), (a.y - b.y));
  }

  var CHAT_SPOTS = [
    [{ x: 18.5, y: 51.3, node: 'A2' }, { x: 25.8, y: 51.3, node: 'A4' }],
    [{ x: 35.2, y: 52, node: 'A5' }, { x: 42.4, y: 52, node: 'A6' }],
    [{ x: 55.5, y: 50.2, node: 'A9' }, { x: 62.6, y: 50.2, node: 'A10' }],
    [{ x: 73.5, y: 51.3, node: 'A12' }, { x: 80.8, y: 51.3, node: 'A13' }]
  ];

  var SCENES = [
    /* 쇼파에서 커피 한 잔 */
    {
      id: 'sofa', weight: 1.15, solo: true,
      run: function () {
        var a = pickOne(freeActors());
        if (!a) return false;
        var home = a.def.home;
        a.setJobs([
          { t: 'walk', spot: 'sofa_side' },
          { t: 'sit', spot: 'sofa_seat' },
          { t: 'icon', ch: '☕', s: 10 },
          { t: 'wait', s: 1.3 },
          { t: 'say', text: line(a, 'sofa'), s: 2.6 },
          { t: 'wait', s: 2.4 },
          { t: 'say', text: line(a, 'sip'), s: 2.3 },
          { t: 'wait', s: 2.6 },
          { t: 'stand' },
          { t: 'walk', x: home.x, y: home.y, node: home.node }
        ]);
        return true;
      }
    },

    /* 둘이 마주 서서 수다 */
    {
      id: 'chat', weight: 1.7,
      run: function () {
        var free = freeActors();
        if (free.length < 2) return false;
        var a = pickOne(free);
        var b = pickOne(free.filter(function (x) { return x !== a; }));
        if (!a || !b) return false;
        var sp = pickOne(CHAT_SPOTS);
        var ah = a.def.home, bh = b.def.home;
        a.setJobs([
          { t: 'walk', x: sp[0].x, y: sp[0].y, node: sp[0].node },
          { t: 'until', cond: function () { return distPct(a, b) < 7.5; }, max: 14 },
          { t: 'face', x: b.x },
          { t: 'say', text: line(a, 'chat'), s: 2.7 },
          { t: 'wait', s: 2.5 },
          { t: 'face', x: b.x },
          { t: 'say', text: line(a, 'chat'), s: 2.6 },
          { t: 'wait', s: 1.0 },
          { t: 'walk', x: ah.x, y: ah.y, node: ah.node }
        ]);
        b.setJobs([
          { t: 'walk', x: sp[1].x, y: sp[1].y, node: sp[1].node },
          { t: 'until', cond: function () { return distPct(a, b) < 7.5; }, max: 14 },
          { t: 'face', x: a.x },
          { t: 'wait', s: 2.9 },
          { t: 'face', x: a.x },
          { t: 'say', text: line(b, 'reply'), s: 2.6 },
          { t: 'wait', s: 2.3 },
          { t: 'say', text: line(b, 'reply'), s: 2.4 },
          { t: 'wait', s: 0.8 },
          { t: 'walk', x: bh.x, y: bh.y, node: bh.node }
        ]);
        return true;
      }
    },

    /* 다른 사람 자리로 찾아가서 한마디 */
    {
      id: 'visit', weight: 1.25,
      run: function () {
        var free = freeActors();
        if (free.length < 2) return false;
        var atDesk = free.filter(function (a) {
          return Math.abs(a.x - a.def.home.x) < 1.2 && Math.abs(a.y - a.def.home.y) < 1.2;
        });
        if (!atDesk.length) return false;
        var host = pickOne(atDesk);
        var visitor = pickOne(free.filter(function (a) { return a !== host; }));
        if (!visitor) return false;
        var vh = visitor.def.home, hh = host.def.home, vs = host.def.visit;
        visitor.setJobs([
          { t: 'walk', x: vs.x, y: vs.y, node: vs.node },
          { t: 'until', cond: function () { return distPct(visitor, host) < 7; }, max: 14 },
          { t: 'face', x: host.x },
          { t: 'say', text: line(visitor, 'visit'), s: 2.6 },
          { t: 'wait', s: 2.2 },
          { t: 'say', text: line(visitor, 'visit'), s: 2.3 },
          { t: 'wait', s: 0.8 },
          { t: 'walk', x: vh.x, y: vh.y, node: vh.node }
        ]);
        host.setJobs([
          { t: 'until', cond: function () { return distPct(visitor, host) < 7; }, max: 14 },
          { t: 'face', x: visitor.x },
          { t: 'wait', s: 2.7 },
          { t: 'face', x: visitor.x },
          { t: 'say', text: line(host, 'reply'), s: 2.5 },
          { t: 'wait', s: 2.4 },
          { t: 'say', text: line(host, 'reply'), s: 2.2 },
          { t: 'faceDir', d: host.def.face || 1 }
        ]);
        return true;
      }
    },

    /* 창가 구경 */
    {
      id: 'window', weight: 0.85, solo: true,
      run: function () {
        var a = pickOne(freeActors());
        if (!a) return false;
        var home = a.def.home;
        a.setJobs([
          { t: 'walk', spot: 'window' },
          { t: 'icon', ch: '✨', s: 3.4 },
          { t: 'wait', s: 0.6 },
          { t: 'say', text: line(a, 'window'), s: 2.8 },
          { t: 'wait', s: 2.6 },
          { t: 'walk', x: home.x, y: home.y, node: home.node }
        ]);
        return true;
      }
    },

    /* 사무실 한 바퀴 산책 */
    {
      id: 'stroll', weight: 1.0, solo: true,
      run: function () {
        var a = pickOne(freeActors());
        if (!a) return false;
        var home = a.def.home;
        var far = pickOne(['A0', 'A14', 'R5', 'F0', 'C2', 'A11']);
        var n = NODES[far];
        a.setJobs([
          { t: 'walk', x: n[0], y: n[1], node: far },
          { t: 'wait', s: 1.1 },
          { t: 'say', text: line(a, 'chat'), s: 2.4 },
          { t: 'wait', s: 1.0 },
          { t: 'walk', x: home.x, y: home.y, node: home.node }
        ]);
        return true;
      }
    },

    /* 자리에서 기지개 */
    {
      id: 'stretch', weight: 0.8, solo: true,
      run: function () {
        var free = freeActors().filter(function (a) {
          return Math.abs(a.x - a.def.home.x) < 1 &&
            Math.abs(a.y - a.def.home.y) < 1;
        });
        var a = pickOne(free);
        if (!a) return false;
        a.setJobs([
          { t: 'stretch', s: 2.0 },
          { t: 'icon', ch: '🌿', s: 2.4 },
          { t: 'say', text: line(a, 'stretch'), s: 2.4 },
          { t: 'wait', s: 1.4 }
        ]);
        return true;
      }
    }
  ];

  /* ── 연출 ─────────────────────────────────────────────── */
  function weightedScene() {
    var pool = SCENES.filter(function (s) {
      return recent.indexOf(s.id) < 0;
    });
    if (!pool.length) pool = SCENES.slice();
    var total = 0, i;
    for (i = 0; i < pool.length; i++) total += pool[i].weight;
    var r = Math.random() * total;
    for (i = 0; i < pool.length; i++) {
      r -= pool[i].weight;
      if (r <= 0) return pool[i];
    }
    return pool[pool.length - 1];
  }

  function tryScene() {
    var forced = null;
    if (t - lastSofa > 40) {
      for (var q = 0; q < SCENES.length; q++) if (SCENES[q].id === 'sofa') forced = SCENES[q];
    }
    if (forced && forced.run()) {
      recent.push(forced.id);
      if (recent.length > 2) recent.shift();
      lastSofa = t;
      return true;
    }
    if (freeActors().length <= 2) {
      var soloPool = SCENES.filter(function (x) { return x.solo; });
      var solo = pickOne(soloPool);
      if (solo && solo.run()) {
        recent.push(solo.id);
        if (recent.length > 2) recent.shift();
        if (solo.id === 'sofa') lastSofa = t;
        return true;
      }
    }
    var order = [], pool = SCENES.slice();
    while (pool.length) {
      var s = weightedScene();
      order.push(s);
      pool = pool.filter(function (x) { return x !== s; });
      if (order.length > 4) break;
    }
    for (var i = 0; i < order.length; i++) {
      if (order[i].run()) {
        recent.push(order[i].id);
        if (recent.length > 2) recent.shift();
        if (order[i].id === 'sofa') lastSofa = t;
        return true;
      }
    }
    return false;
  }

  function director() {
    if (t - cycleStart >= CFG.cycle) cycleStart = t;
    if (t >= nextSceneAt) {
      var ok = tryScene();
      if (ok) {
        nextSceneAt = t + CFG.gap[0] + Math.random() * (CFG.gap[1] - CFG.gap[0]);
      } else {
        nextSceneAt = t + 1.4;
      }
    }
  }

  /* ── 레이아웃 · 루프 ───────────────────────────────────── */
  function layout() {
    var vw = app.clientWidth;
    var vh = app.clientHeight;
    var ar = vw / vh;
    var cover = Math.max(vw / IMG_W, vh / IMG_H);
    var contain = Math.min(vw / IMG_W, vh / IMG_H);
    var sc;
    var isContain = ar < 1.12;
    if (isContain) {
      // 세로 화면: 사무실 전체를 카드처럼 담고 나머지는 블러
      sc = contain;
    } else {
      // 가로 화면: 위(창·하늘)는 최대 20%만 잘라낸다
      var keep = vh / (IMG_H * 0.80);
      sc = Math.max(contain, Math.min(cover, keep));
    }
    var sw = Math.round(IMG_W * sc);
    var sh = Math.round(IMG_H * sc);

    stage.style.width = sw + 'px';
    stage.style.height = sh + 'px';

    var over = sh - vh;
    var topCut = Math.max(0, Math.min(over, sh * 0.20));
    var top = sh > vh ? -Math.round(topCut) : Math.round((vh - sh) / 2);
    stage.style.top = top + 'px';

    // 캐릭터 좌표계 = 스테이지
    size.w = sw;
    size.h = sh;

    view.top = Math.max(0, -top);
    view.bottom = Math.min(sh, view.top + vh);

    var full = sw >= vw - 1 && sh >= vh - 1;
    backdrop.classList.toggle('on', !full);
    stage.classList.toggle('card', isContain);

    // 화면을 다 채우지 못할 때는 라벨·캡션을 카드에 붙인다
    if (full) {
      labelEl.style.top = '';
      toggleBtn.style.top = '';
      captionEl.style.top = '';
      captionEl.style.bottom = '';
    } else {
      var ty = Math.max(10, top + 10);
      labelEl.style.top = ty + 'px';
      toggleBtn.style.top = ty + 'px';
      captionEl.style.top = Math.min(vh - 26, top + sh + 10) + 'px';
      captionEl.style.bottom = 'auto';
    }
  }

  var last = 0;
  function frame(now) {
    requestAnimationFrame(frame);
    if (!last) last = now;
    var dt = (now - last) / 1000;
    last = now;
    if (dt > 0.08) dt = 0.08;
    if (paused) return;
    t += dt;
    director();
    for (var i = 0; i < actors.length; i++) actors[i].update(dt);
    for (var j = 0; j < actors.length; j++) actors[j].render();
    resolveBubbles();
  }

  function setPaused(p) {
    paused = p;
    toggleBtn.classList.toggle('paused', p);
    toggleBtn.setAttribute('aria-pressed', p ? 'true' : 'false');
    toggleBtn.setAttribute('aria-label', p ? '재생' : '일시정지');
  }

  /* ── 시작 ─────────────────────────────────────────────── */
  function boot() {
    app = document.getElementById('app');
    stage = document.getElementById('stage');
    bgEl = document.getElementById('bg');
    shadows = document.getElementById('shadows');
    charsEl = document.getElementById('chars');
    backdrop = document.getElementById('backdrop');
    bgEl.src = SCENE.bg;
    document.getElementById('fg').src = SCENE.sofaFront;
    backdrop.style.backgroundImage = 'url("' + SCENE.bg + '")';
    loader = document.getElementById('loader');
    toggleBtn = document.getElementById('toggle');
    labelEl = document.getElementById('label');
    captionEl = document.getElementById('caption');

    layout();

    for (var i = 0; i < MEMBERS.length; i++) {
      var a = new Actor(MEMBERS[i]);
      actors.push(a);
      charsEl.appendChild(a.el);
      shadows.appendChild(a.shEl);
      document.getElementById('bubbles').appendChild(a.bwrap);
    }

    var urls = [SCENE.bg, SCENE.sofaFront, 'sprites/mihyang.png', 'sprites/miyu.png',
      'sprites/akane.png', 'sprites/aimi.png', 'sprites/sena.png'];
    var left = urls.length, failed = false;
    function done() {
      if (--left > 0) return;
      loader.classList.add('done');
      ready = true;
      if (failed) {
        charsEl.style.display = 'none';
        document.getElementById('fg').style.display = 'none';
        return;
      }
      for (var k = 0; k < actors.length; k++) actors[k].render();
      nextSceneAt = t + CFG.first;
      cycleStart = 0;
      reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      if (reduce) setPaused(true);
    }
    urls.forEach(function (u) {
      var im = new Image();
      im.onload = done;
      im.onerror = function () { failed = true; done(); };
      im.src = u;
    });

    toggleBtn.addEventListener('click', function () { setPaused(!paused); });
    window.addEventListener('resize', layout);
    window.addEventListener('orientationchange', function () { setTimeout(layout, 120); });
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) last = 0;
    });

    requestAnimationFrame(frame);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
