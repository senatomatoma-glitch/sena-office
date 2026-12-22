/* 오시스테(推しステ) 출연진 프로필 카드 모달
 * - 공연 카드 안의 출연 칩(.act-chip.team-link[data-team]) 클릭 시 바텀시트 모달 표시
 * - data/idol_teams.json을 클릭 시 1회 fetch 후 메모리 캐시
 * - 사진 없음/로드 실패 → 그라데이션 이니셜 아바타로 자동 폴백
 */
(function () {
  "use strict";

  var DATA_URL = "data/idol_teams.json";
  // 팀·공연 정보 제공(제보) 폼 — JA·KO 분리.
  var SUBMIT_FORM_URLS = {
    ja: "https://docs.google.com/forms/d/e/1FAIpQLSfGY_mfImCZCNV07A-0_dr1XdZcYJvfKLwjx_r_TARjZhWDHw/viewform",
    ko: "https://docs.google.com/forms/d/e/1FAIpQLSd1yY03unu7jd47t-vM6_wJbeZUxZnGIydfYOcnZ_qrkrmQfg/viewform"
  };
  function submitFormUrl() {
    return SUBMIT_FORM_URLS[getLang()] || SUBMIT_FORM_URLS.ja;
  }
  var GENRE_KO = {
    "ロック": "록",
    "ガールズロック": "걸즈록",
    "アイドルロック": "아이돌록",
    "かわいい系": "귀여운 계",
    "王道系": "왕도계",
    "エモ": "에모",
    "ダンス": "댄스",
    "ボーカル": "보컬"
  };
  var LINK_ORDER = ["x", "official", "link", "youtube", "instagram", "tiktok", "shop"];

  var I18N = {
    ko: {
      kicker: "오시스테 · 출연팀 프로필",
      loading: "팀 정보를 불러오는 중…",
      close: "닫기",
      base: "활동 거점",
      members: "멤버",
      count: function (n) { return n + "명"; },
      cta: "이 팀의 다른 공연 보기",
      xSearch: "X에서 검색",
      report: "팀 정보 제보하기",
      note: "공개 공식 정보 기준 · 최신 정보는 공식 링크에서 확인해 주세요.",
      missing: "아직 등록된 공식 프로필 정보가 없어요. 제보해 주시면 반영할게요!",
      error: "팀 정보를 불러오지 못했어요. 잠시 후 다시 시도해 주세요.",
      links: {
        x: "X", official: "공식 사이트", link: "공식 링크", youtube: "YouTube",
        instagram: "Instagram", tiktok: "TikTok", shop: "공식 숍", other: "링크"
      },
      genders: { male: "남성", female: "여성", mixed: "혼성" },
      categories: { underground: "지하", major: "메이저" },
      types: { character: "캐릭터", celebrity: "셀럽" }
    },
    ja: {
      kicker: "推しステ・出演チーム",
      loading: "チーム情報を読み込み中…",
      close: "閉じる",
      base: "活動拠点",
      members: "メンバー",
      count: function (n) { return n + "人"; },
      cta: "このチームの他の公演を見る",
      xSearch: "Xで検索",
      report: "チーム情報を提供",
      note: "公開公式情報をもとに掲載・最新情報は公式リンクで確認してください。",
      missing: "公式プロフィール情報はまだ登録されていません。情報提供お待ちしています！",
      error: "チーム情報を読み込めませんでした。時間をおいて再度お試しください。",
      links: {
        x: "X", official: "公式サイト", link: "公式リンク", youtube: "YouTube",
        instagram: "Instagram", tiktok: "TikTok", shop: "公式ショップ", other: "リンク"
      },
      genders: { male: "男性", female: "女性", mixed: "混成" },
      categories: { underground: "地下", major: "メジャー" },
      types: { character: "キャラクター", celebrity: "セレブ" }
    }
  };

  var overlay = null;
  var sheet = null;
  var content = null;
  var closeBtn = null;
  var hideTimer = null;
  var current = null;
  var lastTrigger = null;
  var teamMap = null;
  var teamsPromise = null;
  var langObserver = null;

  function getLang() {
    return document.documentElement.getAttribute("data-lang") === "ja" ? "ja" : "ko";
  }

  function t() {
    return I18N[getLang()] || I18N.ko;
  }

  /* Python _norm_name 과 같은 규칙: NFKC 소문자 + 문자·숫자만 남김 */
  function normName(text) {
    try {
      return String(text || "")
        .normalize("NFKC")
        .toLowerCase()
        .replace(/[^0-9a-z\u3041-\u30ff\u4e00-\u9fff\uac00-\ud7a3]+/g, "");
    } catch (err) {
      return String(text || "").toLowerCase().replace(/\s+/g, "");
    }
  }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function initialsOf(name) {
    var s = String(name || "").trim();
    if (!s) return "?";
    if (/^[A-Za-z]/.test(s)) {
      var parts = s.replace(/[^A-Za-z0-9\s]/g, " ").split(/\s+/).filter(Boolean);
      if (parts.length >= 2) return (parts[0].charAt(0) + parts[1].charAt(0)).toUpperCase();
      return s.replace(/[^A-Za-z0-9]/g, "").slice(0, 2).toUpperCase() || s.slice(0, 2).toUpperCase();
    }
    var chars = Array.from(s.replace(/\s+/g, ""));
    return chars.slice(0, 2).join("") || "?";
  }

  function splitList(value) {
    if (Array.isArray(value)) {
      return value.map(function (v) { return String(v || "").trim(); }).filter(Boolean);
    }
    if (typeof value === "string") {
      return value.split("|").map(function (v) { return v.trim(); }).filter(Boolean);
    }
    return [];
  }

  function safeUrl(url) {
    var s = String(url || "").trim();
    if (/^https?:\/\//i.test(s)) return s;
    if (/^assets\//.test(s)) return s;
    return "";
  }

  function loadTeams() {
    if (teamMap) return Promise.resolve(teamMap);
    if (!teamsPromise) {
      teamsPromise = fetch(DATA_URL, { cache: "force-cache" })
        .then(function (res) {
          if (!res || !res.ok) throw new Error("HTTP " + (res ? res.status : "?"));
          return res.json();
        })
        .then(function (doc) {
          var map = new Map();
          var teams = (doc && doc.teams) || [];
          for (var i = 0; i < teams.length; i++) {
            var team = teams[i];
            if (!team || !team.name) continue;
            map.set(normName(team.name), team);
          }
          teamMap = map;
          return map;
        })
        .catch(function (err) {
          teamsPromise = null;
          throw err;
        });
    }
    return teamsPromise;
  }

  function ensureModal() {
    if (overlay) return;
    overlay = document.createElement("div");
    overlay.className = "tc-overlay";
    overlay.id = "team-card-overlay";
    overlay.hidden = true;

    sheet = document.createElement("div");
    sheet.className = "tc-sheet";
    sheet.setAttribute("role", "dialog");
    sheet.setAttribute("aria-modal", "true");
    sheet.setAttribute("aria-labelledby", "tc-name");
    sheet.setAttribute("tabindex", "-1");

    var handle = el("div", "tc-handle");
    handle.setAttribute("aria-hidden", "true");

    closeBtn = el("button", "tc-close", "×");
    closeBtn.type = "button";
    closeBtn.setAttribute("aria-label", t().close);

    content = el("div", "tc-content");

    sheet.appendChild(handle);
    sheet.appendChild(closeBtn);
    sheet.appendChild(content);
    overlay.appendChild(sheet);
    document.body.appendChild(overlay);

    overlay.addEventListener("click", function (e) {
      if (e.target === overlay) closeTeamCard();
    });
    closeBtn.addEventListener("click", function () { closeTeamCard(); });

    if (typeof MutationObserver !== "undefined") {
      langObserver = new MutationObserver(function () {
        if (current && overlay && !overlay.hidden) {
          closeBtn.setAttribute("aria-label", t().close);
          renderModal();
        }
      });
      langObserver.observe(document.documentElement, {
        attributes: true,
        attributeFilter: ["data-lang"]
      });
    }
  }

  function onKeydown(e) {
    if (!overlay || overlay.hidden) return;
    if (e.key === "Escape" || e.key === "Esc") {
      e.preventDefault();
      closeTeamCard();
      return;
    }
    if (e.key === "Tab") {
      var nodes = Array.prototype.slice.call(
        sheet.querySelectorAll('button, a[href], [tabindex]:not([tabindex="-1"])')
      ).filter(function (node) { return !node.disabled && node.offsetParent !== null; });
      if (!nodes.length) return;
      var first = nodes[0];
      var last = nodes[nodes.length - 1];
      if (e.shiftKey) {
        if (document.activeElement === first || !sheet.contains(document.activeElement)) {
          e.preventDefault();
          last.focus();
        }
      } else if (document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }
  }

  function openTeamCard(rawName, trigger, fallback) {
    var name = String(rawName || "").trim();
    if (!name) return;
    ensureModal();
    if (!overlay) return;

    if (hideTimer) {
      clearTimeout(hideTimer);
      hideTimer = null;
    }
    lastTrigger = trigger || null;
    current = {
      name: name,
      team: null,
      fallback: fallback || {},
      loading: true,
      error: false
    };
    closeBtn.setAttribute("aria-label", t().close);
    overlay.hidden = false;
    document.documentElement.classList.add("tc-open");
    renderModal();
    // 레이아웃을 한 번 계산한 뒤 열림 트랜지션을 건다.
    void overlay.offsetWidth;
    overlay.classList.add("tc-show");
    document.addEventListener("keydown", onKeydown);
    setTimeout(function () {
      if (closeBtn && overlay && !overlay.hidden) {
        try { closeBtn.focus({ preventScroll: true }); } catch (err) { closeBtn.focus(); }
      }
    }, 60);

    var requestedName = name;
    loadTeams().then(function (map) {
      if (!current || current.name !== requestedName) return;
      current.team = map.get(normName(requestedName)) || null;
      current.loading = false;
      current.error = false;
      renderModal();
    }).catch(function () {
      if (!current || current.name !== requestedName) return;
      current.loading = false;
      current.error = true;
      renderModal();
    });
  }

  function closeTeamCard() {
    if (!overlay || overlay.hidden) return;
    overlay.classList.remove("tc-show");
    document.documentElement.classList.remove("tc-open");
    document.removeEventListener("keydown", onKeydown);
    var trigger = lastTrigger;
    lastTrigger = null;
    current = null;
    if (trigger && document.contains(trigger)) {
      try { trigger.focus({ preventScroll: true }); } catch (err) { trigger.focus(); }
    }
    if (hideTimer) clearTimeout(hideTimer);
    hideTimer = setTimeout(function () {
      if (overlay && !overlay.classList.contains("tc-show")) overlay.hidden = true;
      hideTimer = null;
    }, 260);
  }

  function addBadge(parent, label, cls) {
    if (!label) return;
    parent.appendChild(el("span", "tc-badge" + (cls ? " " + cls : ""), label));
  }

  function renderHero(team, name, badgesBox) {
    var lang = getLang();
    var tr = I18N[lang] || I18N.ko;
    var hero = el("div", "tc-hero");
    // KO 모드에서는 일본어 팀명을 한국어 음역(nameKo)으로 보여 준다.
    var displayName = (lang === "ko" && team && team.nameKo) ? team.nameKo : name;

    var ava = el("div", "tc-ava");
    var photo = team ? safeUrl(team.photo) : "";
    var img = document.createElement("img");
    img.alt = "";
    img.loading = "eager";
    img.decoding = "async";
    if (photo) {
      if (/^https?:\/\//i.test(photo)) img.referrerPolicy = "no-referrer";
      img.addEventListener("error", function () { ava.classList.add("tc-ava-fallback"); });
      img.src = photo;
    } else {
      ava.classList.add("tc-ava-fallback");
    }
    ava.appendChild(img);
    ava.appendChild(el("span", "tc-initials", initialsOf(displayName)));
    hero.appendChild(ava);

    var head = el("div", "tc-head");
    head.appendChild(el("div", "tc-kicker", tr.kicker));
    var title = el("h2", "tc-name", displayName);
    title.id = "tc-name";
    head.appendChild(title);

    var badges = el("div", "tc-badges");
    var genders = splitList(team ? team.gender : current.fallback.gender);
    var categories = splitList(team ? team.category : current.fallback.category);
    var genres = team && Array.isArray(team.genres)
      ? team.genres
      : splitList(current.fallback.genres);
    var targets = team && team.target_type && team.target_type !== "idol"
      ? [team.target_type]
      : splitList(current.fallback.target);

    genders.forEach(function (g) {
      if (tr.genders[g]) addBadge(badges, tr.genders[g],
        g === "female" ? "tc-badge--female" : (g === "male" ? "tc-badge--male" : "tc-badge--mixed"));
    });
    categories.forEach(function (c) {
      if (tr.categories[c]) addBadge(badges, tr.categories[c],
        c === "underground" ? "tc-badge--under" : "tc-badge--major");
    });
    genres.forEach(function (g) {
      var label = lang === "ja" ? g : (GENRE_KO[g] || g);
      addBadge(badges, label, "tc-badge--genre");
    });
    if (team && team.target_type && tr.types[team.target_type]) {
      addBadge(badges, tr.types[team.target_type], "tc-badge--type");
    } else {
      targets.forEach(function (x) {
        if (x !== "idol" && tr.types[x]) addBadge(badges, tr.types[x], "tc-badge--type");
      });
    }
    if (badges.childNodes.length) head.appendChild(badges);
    hero.appendChild(head);
    badgesBox.appendChild(hero);
  }

  function appendAux(body, name) {
    var tr = t();
    var aux = el("div", "tc-aux");

    var xLink = el("a", "tc-aux-btn tc-x-search");
    xLink.href = "https://x.com/search?q=" + encodeURIComponent(name) + "&src=typed_query&f=live";
    xLink.target = "_blank";
    xLink.rel = "noopener noreferrer";
    xLink.appendChild(el("span", null, "𝕏"));
    xLink.appendChild(el("span", null, tr.xSearch));

    var report = el("a", "tc-aux-btn tc-report");
    report.href = submitFormUrl();
    report.target = "_blank";
    report.rel = "noopener noreferrer";
    report.appendChild(el("span", null, "💡"));
    report.appendChild(el("span", null, tr.report));

    aux.appendChild(xLink);
    aux.appendChild(report);
    body.appendChild(aux);
  }

  function renderLinks(body, team) {
    var tr = t();
    var links = (team && team.links && typeof team.links === "object") ? team.links : {};
    var keys = LINK_ORDER.slice();
    Object.keys(links).forEach(function (k) {
      if (keys.indexOf(k) < 0) keys.push(k);
    });
    var box = el("div", "tc-links");
    var count = 0;
    keys.forEach(function (key) {
      var url = safeUrl(links[key]);
      if (!url || !/^https?:\/\//i.test(url)) return;
      var a = document.createElement("a");
      a.className = "tc-link tc-link--" + String(key).replace(/[^a-z0-9_-]/gi, "");
      a.href = url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      var label = (tr.links && tr.links[key]) || key;
      a.appendChild(el("span", null, label));
      a.appendChild(el("span", null, "↗"));
      box.appendChild(a);
      count += 1;
    });
    if (count) body.appendChild(box);
    return count;
  }

  function membersView(members, lang) {
    var countLabel = function (n) { return lang === "ja" ? n + "人" : n + "명"; };
    if (Array.isArray(members)) {
      var names = members.map(function (x) { return String(x || "").trim(); }).filter(Boolean);
      if (!names.length) return null;
      return { count: countLabel(names.length), names: names };
    }
    if (typeof members === "number" && members > 0) {
      return { count: countLabel(members), names: [] };
    }
    if (typeof members === "string" && members.trim()) {
      return { count: members.trim(), names: [] };
    }
    return null;
  }

  function renderModal() {
    if (!content || !current) return;
    var tr = t();
    var lang = getLang();
    var team = current.team || {};
    var name = team.name || current.name;
    content.innerHTML = "";

    renderHero(team, name, content);

    var body = el("div", "tc-body");
    content.appendChild(body);

    if (current.loading) {
      var loading = el("div", "tc-loading");
      loading.appendChild(el("div", "tc-spinner"));
      loading.appendChild(el("span", null, tr.loading));
      body.appendChild(loading);
      return;
    }

    if (current.error) {
      var errBox = el("p", "tc-missing", tr.error);
      body.appendChild(errBox);
      appendAux(body, name);
      var ctaErr = makeCta(name);
      body.appendChild(ctaErr);
      return;
    }

    if (!current.team) {
      body.appendChild(el("p", "tc-missing", tr.missing));
      appendAux(body, name);
      body.appendChild(makeCta(name));
      body.appendChild(el("p", "tc-note", tr.note));
      return;
    }

    var bio = lang === "ja" ? (team.bioJa || team.bio) : (team.bio || team.bioJa);
    if (bio) body.appendChild(el("p", "tc-bio", bio));

    var base = lang === "ja" ? (team.base || team.baseKo) : (team.baseKo || team.base);
    var memberList = (lang === "ko" && Array.isArray(team.membersKo)) ? team.membersKo : team.members;
    var members = membersView(memberList, lang);
    if (base || members) {
      var meta = el("dl", "tc-meta");
      if (base) {
        var row = el("div", "tc-meta-row");
        row.appendChild(el("dt", "tc-meta-key", tr.base));
        row.appendChild(el("dd", "tc-meta-val", base));
        meta.appendChild(row);
      }
      if (members) {
        var mrow = el("div", "tc-meta-row");
        mrow.appendChild(el("dt", "tc-meta-key", tr.members));
        var mval = el("dd", "tc-meta-val");
        var mwrap = el("div", "tc-members");
        mwrap.appendChild(el("span", "tc-member-count", members.count));
        members.names.forEach(function (memberName) {
          mwrap.appendChild(el("span", "tc-member-chip", memberName));
        });
        mval.appendChild(mwrap);
        mrow.appendChild(mval);
        meta.appendChild(mrow);
      }
      body.appendChild(meta);
    }

    var linkCount = renderLinks(body, team);

    body.appendChild(makeCta(name));
    appendAux(body, name);

    if (!bio && !base && !members && !linkCount && !safeUrl(team.photo)) {
      body.appendChild(el("p", "tc-note", tr.missing));
    } else {
      body.appendChild(el("p", "tc-note", tr.note));
    }
  }

  function makeCta(name) {
    var tr = t();
    var btn = el("button", "tc-cta");
    btn.type = "button";
    btn.appendChild(el("span", null, "📅"));
    btn.appendChild(el("span", null, tr.cta));
    btn.addEventListener("click", function () { viewOtherShows(name); });
    return btn;
  }

  /* 「이 팀의 다른 공연 보기」: 모달을 닫고 검색창에 팀명을 넣어 바로 필터링 */
  function viewOtherShows(name) {
    closeTeamCard();
    var input = document.getElementById("search");
    if (!input) return;

    // 페이지 전역 필터 변수 초기화 (모든 예정 공연이 보이도록)
    try {
      if (typeof activeCat !== "undefined") activeCat = "all";
      if (typeof activeRegion !== "undefined") activeRegion = "all";
      if (typeof activeGenders !== "undefined" && activeGenders.clear) activeGenders.clear();
      if (typeof activeCategories !== "undefined" && activeCategories.clear) activeCategories.clear();
      if (typeof activeGenres !== "undefined" && activeGenres.clear) activeGenres.clear();
      if (typeof activeTargets !== "undefined" && activeTargets.clear) activeTargets.clear();
      if (typeof includeAuto !== "undefined") includeAuto = true;
      if (typeof includeUser !== "undefined") includeUser = true;
      if (typeof activeMonth !== "undefined") activeMonth = "";
    } catch (err) { /* 페이지 스크립트가 전역을 노출하지 않아도 검색 자체는 동작 */ }

    document.querySelectorAll("#cat-filters .chip").forEach(function (c) {
      c.classList.toggle("active", c.getAttribute("data-cat") === "all");
    });
    document.querySelectorAll("#region-filters .chip").forEach(function (c) {
      c.classList.remove("active");
    });
    ["gender-filters", "category-filters", "genre-filters", "target-filters"].forEach(function (id) {
      var root = document.getElementById(id);
      if (root) root.querySelectorAll(".chip.active").forEach(function (c) { c.classList.remove("active"); });
    });
    document.querySelectorAll("#month-tabs .month-tab").forEach(function (tab) {
      tab.classList.remove("active");
      tab.setAttribute("aria-selected", "false");
    });

    input.value = name;
    var clearBtn = document.getElementById("clear-search");
    if (clearBtn) clearBtn.classList.add("show");
    input.dispatchEvent(new Event("input", { bubbles: true }));

    setTimeout(function () {
      var target = document.querySelector("#list .ticket:not([hidden])") || document.querySelector(".controls");
      if (!target) return;
      try { target.scrollIntoView({ behavior: "smooth", block: "center" }); }
      catch (err) { target.scrollIntoView(); }
    }, 80);
  }

  /* 출연 칩 클릭 위임 */
  document.addEventListener("click", function (e) {
    var chip = e.target && e.target.closest ? e.target.closest(".act-chip.team-link") : null;
    if (!chip) return;
    e.preventDefault();
    e.stopPropagation();
    var name = (chip.getAttribute("data-team") || chip.textContent || "").replace(/[›\s]+$/g, "").trim();
    if (!name) return;
    var card = chip.closest(".ticket");
    var fallback = {};
    if (card) {
      fallback = {
        gender: card.getAttribute("data-gender") || "",
        category: card.getAttribute("data-category") || "",
        genres: card.getAttribute("data-genres") || "",
        target: card.getAttribute("data-target") || ""
      };
    }
    openTeamCard(name, chip, fallback);
  });

  /* 「다른 공연 보기」로 월 필터를 비운 뒤 검색어까지 지우면 기본 월 탭으로 복귀 */
  function restoreDefaultMonth() {
    var input = document.getElementById("search");
    if (!input || input.value.trim()) return;
    try {
      if (typeof activeMonth !== "undefined" && activeMonth === "") {
        var mt = document.getElementById("month-tabs");
        var def = ((mt && mt.getAttribute("data-default")) || "").slice(0, 7);
        if (!def) return;
        activeMonth = def;
        if (mt) {
          mt.querySelectorAll(".month-tab").forEach(function (tab) {
            var on = tab.getAttribute("data-month") === activeMonth;
            tab.classList.toggle("active", on);
            tab.setAttribute("aria-selected", on ? "true" : "false");
          });
        }
        if (typeof syncFavsAndFilter === "function") syncFavsAndFilter();
      }
    } catch (err) { /* 페이지 스크립트 전역에 접근할 수 없으면 기존 동작 유지 */ }
  }

  function initSearchMonthRestore() {
    var input = document.getElementById("search");
    if (input) {
      input.addEventListener("input", function () {
        if (!input.value.trim()) restoreDefaultMonth();
      });
    }
    var clear = document.getElementById("clear-search");
    if (clear) {
      clear.addEventListener("click", function () {
        setTimeout(restoreDefaultMonth, 0);
      });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initSearchMonthRestore);
  } else {
    initSearchMonthRestore();
  }

  window.OshisteTeamCard = {
    open: openTeamCard,
    close: closeTeamCard,
    _norm: normName,
    _initials: initialsOf
  };
})();
