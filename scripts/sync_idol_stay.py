#!/usr/bin/env python3
"""아이돌 공연 × 숙소 — Nook 빈방 자동 계산 → data/idol_availability.json + idol-stay.html.

입력
  data/idol_events.json            공연 일정 원장 (손으로 큐레이션한 공개용. 호실 번호·iCal 주소 없음)
  config/nook_listings.json        방 설정 (slug·공개명·공개 Airbnb URL)
  config/idol_stay_template.html   페이지 틀 (<!--IDOL_CARDS--> 자리에 카드 생성)

출력
  data/idol_availability.json      공연별 빈방 상태·예약 링크
  data/idol_events_auto.json       아메무라 라이브하우스(DROP · BEYOND) 공식 스케줄 자동 수집분
  idol-stay.html                   정적 페이지 (수동 일정 + 자동 수집 일정 카드)

빈방 출처 (우선순위)
  1) ics : GOOGLE_SA_JSON 비밀값으로 비공개 시트 'Nook 달력 ics 설정'의 ics 탭을 읽어
           각 리스팅 iCal을 직접 받아 계산한다. 3개월 시트 창 밖의 3~4월 일정까지 정확하다.
           토큰·iCal 읽기는 scripts/sync_blog_calendar.py 의 함수를 그대로 재사용한다.
  2) csv : 공개 시트 'Nook 예약가능일'의 gviz CSV(링크 열람 전용)를 읽어 계산한다.
           시트 창(이번 달 1일~다다음 달 말일) 밖 날짜는 unknown 으로 남긴다.

라이브하우스 자동 수집 (선택, 기본 켜짐 · IDOL_LIVEHOUSE=0 이면 끔)
  미국村 DROP(clubdrop.jp) · BEYOND(beyond-osaka.jp) 공식 월별 달력 페이지를 HTTP GET으로 읽어
  날짜·공연명을 뽑는다. 실패(타임아웃·구조 변경)하면 직전 data/idol_events_auto.json 을 그대로 두고
  수동 일정만으로 계속 진행한다. 수동 일정과 날짜·공연명이 겹치는 항목은 자동 수집에서 뺀다.

공개 안전 규칙
  출력(JSON·HTML)에는 공개명(누쿠하우스 1~5)·slug·공개 Airbnb URL만 쓴다.
  호실 번호(내부 room 값)와 .ics 주소는 절대 넣지 않으며, 쓰기 전에 검사해 위반이면 멈춘다.

환경변수
  IDOL_SOURCE     auto(기본) | ics | csv
  IDOL_LIVEHOUSE  1(기본) | 0 — 라이브하우스 자동 수집 끄기
  IDOL_GATE_MINUTES  같은 실행을 건너뛸 최소 간격(분, 기본 25 · 0=게이트 없음)
  IDOL_FORCE=1    게이트 무시
  GOOGLE_SA_JSON  서비스 계정 키 JSON (Secret) — ics 모드에 필요
  DRY_RUN=1       파일을 쓰지 않고 결과만 출력

종료코드: 0 정상 / 2 설정·원본 실패 / 3 파일 쓰기 실패
"""
from __future__ import annotations

import csv
import datetime
import hashlib
import html
import io
import json
import os
import re
import sys
import unicodedata
import urllib.request
from urllib.parse import quote

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

JST = datetime.timezone(datetime.timedelta(hours=9))
UA = "Mozilla/5.0 (compatible; idol-stay-sync/1.0)"

EVENTS_PATH = os.path.join(BASE, "data", "idol_events.json")
CONFIG_PATH = os.path.join(BASE, "config", "nook_listings.json")
TEMPLATE_PATH = os.path.join(BASE, "config", "idol_stay_template.html")
OUT_JSON = os.path.join(BASE, "data", "idol_availability.json")
OUT_HTML = os.path.join(BASE, "idol-stay.html")
AUTO_EVENTS_PATH = os.path.join(BASE, "data", "idol_events_auto.json")

CAT_LABEL = {"kpop": "K-POP", "jidol": "일본 아이돌", "chika": "지하아이돌", "oshi": "오시카츠"}
DOW = ["월", "화", "수", "목", "금", "토", "일"]

# 라이브하우스 공식 월별 달력 (같은 CMS 템플릿: <td data-date="YYYYMMDD"> 안에
# <a class="schedule schedule_category_N subject">공연명</a>). night 표시 이벤트는 뺀다.
LIVEHOUSES = (
    {"key": "clubdrop", "name": "アメリカ村 DROP", "venue": "아메리카무라 DROP",
     "calendar_url": "https://www.clubdrop.jp/schedule/calendar/{year}/{month:02d}/",
     "detail_base": "https://www.clubdrop.jp/schedule/detail/"},
    {"key": "beyond", "name": "アメリカ村 BEYOND", "venue": "아메리카무라 BEYOND",
     "calendar_url": "https://www.beyond-osaka.jp/schedule/calendar/{year}/{month:02d}/",
     "detail_base": "https://www.beyond-osaka.jp/schedule/detail/"},
)
LIVEHOUSE_BY_KEY = {v["key"]: v for v in LIVEHOUSES}
LIVEHOUSE_QUERY = "Amerikamura Shinsaibashi Osaka Japan"
LIVEHOUSE_TRANSIT = "🚇 막차·짐: 미도스지선 신사이바시/난바 막차 23:45~23:55 · 심야 특전회 땐 도보권 숙소 필수"

# 공개 출력에 들어가면 안 되는 내부 식별자(호실 번호)와 iCal 흔적.
# 날짜(20270202 등) 안의 숫자열은 잡지 않도록 앞뒤 숫자를 배제한다.
_ROOM_NO = re.compile(r"(?<![0-9])(?:705|802|803|805|702)(?![0-9])")
_ICS_TRACE = re.compile(r"BEGIN:VCALENDAR|\.ics(?![a-z0-9])|/ical/|calendar/ical", re.I)


class SourceError(RuntimeError):
    """빈방 원본(시트/iCal)을 믿을 수 없을 때. 시트·파일을 건드리지 않고 멈춘다."""


def scrub(text) -> str:
    """로그에 URL·토큰이 새지 않게 지운다."""
    s = str(text or "")
    s = re.sub(r"https?://\S+", "<url>", s)
    return s[:300]


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def load_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


# --------------------------------------------------------------------------- rooms

def load_rooms(cfg: dict) -> list:
    """config/nook_listings.json → 내부 계산용 방 목록.

    공개 config 에는 호실 번호가 없다. 비공개 ics 시트의 calendar 열쇠(호실 번호)는
    ics 시트 URL 안의 공개 리스팅 ID로 load_blocked_ics 에서 찾는다. 출력에는 내보내지 않는다.
    """
    rooms = []
    seen = set()
    for r in cfg.get("rooms") or []:
        slug = r["slug"]
        if slug in seen:
            raise SourceError("duplicate room slug %r" % slug)
        seen.add(slug)
        extras = []
        for extra in r.get("extra_listings") or []:
            url = extra.get("rooms_url")
            if not url:
                raise SourceError("extra listing url missing for room %r" % slug)
            extras.append({
                "calendar": extra.get("calendar"),
                "listing_id": str(extra.get("listing_id") or _listing_id_from_url(url)),
                "url": url,
            })
        label = r["label"]
        rooms.append({
            "slug": slug,
            "label": label,
            "short": label.split(" · ")[0],
            "url": r["rooms_url"],
            "calendar": r.get("room"),
            "listing_id": str(r.get("listing_id") or _listing_id_from_url(r.get("rooms_url"))),
            "extras": extras,
        })
    if not rooms:
        raise SourceError("no rooms in config/nook_listings.json")
    return rooms


def _listing_id_from_url(url: str) -> str:
    m = re.search(r"/rooms/(\d+)", str(url or ""))
    return m.group(1) if m else ""


def public_room(room: dict) -> dict:
    return {"slug": room["slug"], "label": room["label"], "short": room["short"], "url": room["url"]}


# --------------------------------------------------------------------------- stay

def resolve_stay(ev: dict, today: datetime.date):
    """(checkin, checkout, nights, ended) 를 돌려준다.

    stay.mode == 'rolling' (장기 팝업, 1박 연동) 은 당일을 기준으로 체크인을 굴린다.
    일정이 끝난 뒤에는 마지막 날 1박으로 고정한다.
    """
    st = ev.get("stay") or {}
    start = datetime.date.fromisoformat(ev["start"])
    end = datetime.date.fromisoformat(ev["end"])
    if st.get("mode") == "rolling":
        ci = max(today, start)
        if ci > end:
            return end, end + datetime.timedelta(days=1), 1, True
        return ci, ci + datetime.timedelta(days=1), 1, False
    ci = datetime.date.fromisoformat(st["checkin"])
    co = datetime.date.fromisoformat(st["checkout"])
    nights = int(st.get("nights") or (co - ci).days)
    if nights <= 0 or (co - ci).days != nights:
        raise SourceError("stay dates inconsistent for event %r" % ev.get("id"))
    return ci, co, nights, end < today


def nights_of(ci: datetime.date, co: datetime.date):
    return [ci + datetime.timedelta(days=i) for i in range((co - ci).days)]


# --------------------------------------------------------------------------- availability: ics

def _expand_spans(spans, lo: datetime.date, hi: datetime.date) -> set:
    """(start, end_exclusive) 목록을 [lo, hi] 안의 날짜 집합으로 펼친다."""
    out = set()
    last = hi + datetime.timedelta(days=1)
    for s, e in spans:
        a = max(s, lo)
        b = min(e, last)
        d = a
        while d < b:
            out.add(d)
            d += datetime.timedelta(days=1)
    return out


def load_blocked_ics(rooms: list, lo: datetime.date, hi: datetime.date) -> dict:
    """비공개 ics 시트 → 리스팅 iCal → 일자별 '예약 불가' 집합. {calendar_name: set(date)}."""
    sa_raw = (os.environ.get("GOOGLE_SA_JSON") or "").strip()
    if not sa_raw:
        raise SourceError("GOOGLE_SA_JSON is empty")
    try:
        sa_info = json.loads(sa_raw)
    except Exception:
        raise SourceError("GOOGLE_SA_JSON is not valid JSON")

    import sync_blog_calendar as nook  # 같은 scripts/ 폴더. cryptography 는 ics 모드에서만 필요.

    cfg = load_json(CONFIG_PATH)
    ics_sheet_id = (os.environ.get("ICS_SHEET_ID") or cfg.get("ics_sheet_id") or "").strip()
    ics_tab = cfg.get("ics_tab", "ics")
    if not ics_sheet_id:
        raise SourceError("ICS_SHEET_ID is empty")
    try:
        token = nook.get_token(sa_info, nook.SCOPE)
        ics_map = nook.load_ics_map(token, ics_sheet_id, ics_tab)
    except Exception as exc:
        raise SourceError("ics config read: %s" % type(exc).__name__)
    if not ics_map:
        raise SourceError("ics sheet has no rows")

    blocked = {}
    empties = []
    for room in rooms:
        base_cal = nook.resolve_calendar_name(ics_map, room.get("calendar"), room.get("listing_id"))
        if not ics_map.get(base_cal):
            raise SourceError("ics url missing for listing %s" % (room.get("listing_id") or base_cal))
        room["calendar"] = base_cal
        cals = [base_cal]
        for extra in room["extras"]:
            extra_cal = nook.resolve_calendar_name(ics_map, extra.get("calendar"), extra.get("listing_id"))
            if not ics_map.get(extra_cal):
                raise SourceError("ics url missing for listing %s" % (extra.get("listing_id") or extra_cal))
            extra["calendar"] = extra_cal
            cals.append(extra_cal)
        for cal in cals:
            url = ics_map.get(cal)
            if not url:
                raise SourceError("ics url missing for calendar %r" % cal)
            try:
                raw = nook.fetch_ics(url)
                spans = nook.parse_ics(raw)
            except Exception as exc:
                raise SourceError("ics fetch/parse failed %r: %s" % (cal, type(exc).__name__))
            if not spans:
                # 빈 캘린더는 정상일 수 있지만 장애로 비었을 수도 있다. 두 번 확인한 뒤에만 받아들인다.
                try:
                    again = nook.fetch_ics(url)
                    if nook.parse_ics(again):
                        raise SourceError("empty iCal changed between confirmations")
                except SourceError:
                    raise
                except Exception as exc:
                    raise SourceError("empty iCal confirmation failed %r: %s" % (cal, type(exc).__name__))
                empties.append(cal)
            blocked[cal] = _expand_spans(spans, lo, hi)
    return {"blocked": blocked, "empties": empties}


def free_rooms_ics(rooms: list, blocked: dict, ci, co, adults: int):
    """기본 리스팅이 모든 밤 비어 있으면 기본 링크, 아니면 보조 리스팅(예: 같은 방 두 번째 리스팅)으로."""
    nights = nights_of(ci, co)
    out = []
    for room in rooms:
        base = blocked[room["calendar"]]
        if all(n not in base for n in nights):
            out.append(_free_entry(room, room["url"], ci, co, adults))
            continue
        for extra in room["extras"]:
            if all(n not in blocked[extra["calendar"]] for n in nights):
                out.append(_free_entry(room, extra["url"], ci, co, adults))
                break
    return out


# --------------------------------------------------------------------------- availability: sheet csv

SHEET_CSV_URL = "https://docs.google.com/spreadsheets/d/%s/gviz/tq?tqx=out:csv&gid=0"


def load_sheet_codes(cfg: dict) -> dict:
    """공개 시트 'Nook 예약가능일' CSV → {slug: {date_iso: code}} (0 가능 / 1 불가 / 2 보조 리스팅만 가능)."""
    url = SHEET_CSV_URL % cfg["sheet_id"]
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            text = resp.read().decode("utf-8", "replace")
    except Exception as exc:
        raise SourceError("sheet csv fetch failed: %s" % type(exc).__name__)
    rows = list(csv.reader(io.StringIO(text)))
    if not rows or [c.strip().lower() for c in rows[0][:3]] != ["room", "date", "blocked"]:
        raise SourceError("unexpected sheet csv header")
    codes = {}
    for row in rows[1:]:
        if len(row) < 3:
            continue
        slug, day, val = row[0].strip(), row[1].strip(), row[2].strip()
        if not slug or not day:
            continue
        try:
            code = int(float(val))
        except ValueError:
            raise SourceError("bad blocked code in sheet csv")
        codes.setdefault(slug, {})[day] = code
    if not codes:
        raise SourceError("sheet csv is empty")
    return codes


def free_rooms_csv(rooms: list, codes: dict, ci, co, adults: int):
    """시트 코드 기준. 창 밖(어느 방이든 값이 없음)이면 None(=unknown).

    코드에는 '기본 리스팅이 막혔는지'만 있고 보조 리스팅의 그날 상태는 없다.
    그래서 한 숙박의 모든 밤이 0(기본 가능)일 때 기본 링크, 모든 밤이 2일 때만 보조 링크로 본다.
    """
    nights = [n.isoformat() for n in nights_of(ci, co)]
    out = []
    for room in rooms:
        table = codes.get(room["slug"]) or {}
        vals = [table.get(n) for n in nights]
        if any(v is None for v in vals):
            return None
        if all(v == 0 for v in vals):
            out.append(_free_entry(room, room["url"], ci, co, adults))
        elif room["extras"] and all(v == 2 for v in vals):
            out.append(_free_entry(room, room["extras"][0]["url"], ci, co, adults))
    return out


# --------------------------------------------------------------------------- urls

def room_booking_url(base_url: str, ci, co, adults: int) -> str:
    return "%s?check_in=%s&check_out=%s&adults=%d" % (base_url, ci.isoformat(), co.isoformat(), adults)


def search_url(query: str, ci, co, adults: int) -> str:
    return "https://www.airbnb.co.kr/s/%s/homes?checkin=%s&checkout=%s&adults=%d" % (
        quote(query), ci.isoformat(), co.isoformat(), adults)


def _free_entry(room: dict, base_url: str, ci, co, adults: int) -> dict:
    return {
        "slug": room["slug"],
        "label": room["label"],
        "short": room["short"],
        "bookingUrl": room_booking_url(base_url, ci, co, adults),
    }


# --------------------------------------------------------------------------- compute

def build_availability(events: list, rooms: list, source: str, avail, today: datetime.date) -> list:
    """공연별 빈방 상태. status: open | full | unknown | ended | na(난바 연계 아님)."""
    out = []
    for ev in events:
        ci, co, nights, ended = resolve_stay(ev, today)
        adults = int((ev.get("stay") or {}).get("adults") or 2)
        rec = {"id": ev["id"], "stay": {"checkin": ci.isoformat(), "checkout": co.isoformat(), "nights": nights}}
        eligible = bool(ev.get("nook")) and ev.get("region") == "osaka"
        if not eligible:
            rec["status"] = "na"
        elif ended:
            rec["status"] = "ended"
        else:
            if source == "ics":
                free = free_rooms_ics(rooms, avail["blocked"], ci, co, adults)
            else:
                free = free_rooms_csv(rooms, avail["codes"], ci, co, adults)
            if free is None:
                rec["status"] = "unknown"
            elif free:
                rec["status"] = "open"
            else:
                rec["status"] = "full"
            if free is not None:
                rec["freeCount"] = len(free)
                rec["freeRooms"] = free
                rec["bookingUrl"] = free[0]["bookingUrl"] if free else None
        rec["nearbySearchUrl"] = search_url(ev.get("searchQuery") or ev["venue"], ci, co, adults)
        out.append(rec)
    return out


def summarize(events: list, availability: list) -> dict:
    counts = {"events": len(events), "open": 0, "full": 0, "unknown": 0, "ended": 0, "na": 0}
    for rec in availability:
        counts[rec["status"]] += 1
    return counts


# --------------------------------------------------------------------------- livehouse auto

_TD_RE = re.compile(r'<td[^>]*\bdata-date="(\d{8})"[^>]*>(.*?)</td>', re.S)
_CAL_LINK_RE = re.compile(
    r'<a\b[^>]*href="([^"]*/schedule/detail/(\d+))"[^>]*class="([^"]*)"[^>]*>(.*?)</a>', re.S)


def _norm_name(text: str) -> str:
    """공연명 비교용: NFKC 소문자로 바꾸고 문자·숫자만 남긴다."""
    s = unicodedata.normalize("NFKC", text or "").lower()
    return re.sub(r"[^0-9a-z\u3041-\u30ff\u4e00-\u9fff\uac00-\ud7a3]+", "", s)


def month_list(today: datetime.date, last: datetime.date):
    y, m = today.year, today.month
    out = []
    while (y, m) <= (last.year, last.month):
        out.append((y, m))
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def fetch_livehouse_calendar(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.getcode() != 200:
            raise SourceError("http %s" % resp.getcode())
        raw = resp.read().decode("utf-8", "replace")
    if "data-date" not in raw:
        raise SourceError("unexpected calendar page")
    return raw


def parse_livehouse_calendar(text: str, site: str) -> list:
    """월별 달력 HTML → [{site, date, title, detailUrl, detailId}]. night 이벤트는 뺀다."""
    out = []
    for td in _TD_RE.finditer(text):
        day = td.group(1)
        iso = "%s-%s-%s" % (day[:4], day[4:6], day[6:8])
        try:
            datetime.date.fromisoformat(iso)
        except ValueError:
            continue
        for link in _CAL_LINK_RE.finditer(td.group(2)):
            classes = link.group(3).split()
            if "schedule" not in classes or "night" in classes:
                continue
            title = html.unescape(re.sub(r"<[^>]+>", "", link.group(4)))
            title = re.sub(r"\s+", " ", title).strip()
            if not title:
                continue
            out.append({"site": site, "date": iso, "title": title,
                        "detailUrl": link.group(1), "detailId": link.group(2)})
    return out


def date_span(ev: dict):
    start = datetime.date.fromisoformat(ev["start"])
    end = datetime.date.fromisoformat(ev["end"])
    d = start
    while d <= end:
        yield d
        d += datetime.timedelta(days=1)


def _curated_chika_index(curated: list) -> dict:
    idx = {}
    for ev in curated:
        if ev.get("cat") != "chika":
            continue
        for d in date_span(ev):
            idx.setdefault(d.isoformat(), []).append(ev)
    return idx


def curated_match(date_iso: str, title_norm: str, index: dict):
    """수동 일정과 같은 날·같은 이름(대표명 토큰 포함)이면 그 수동 일정 id. 아니면 None.

    숫자만인 토큰(연도·회차)과 2글자 이하는 이름 매칭에서 뺀다(예: '2027', 'in').
    """
    for ev in index.get(date_iso, []):
        artist = ev.get("artist") or ""
        primary = artist.split("(")[0].split("（")[0].strip() or artist
        tokens = [_norm_name(t) for t in re.split(r"[\s·,/]+", primary)]
        tokens.append(_norm_name(primary))
        for token in tokens:
            if len(token) >= 3 and not token.isdigit() and token in title_norm:
                return ev["id"]
    return None


def build_auto_events(entries: list, curated: list, today: datetime.date, now: datetime.datetime):
    """라이브하우스 달력 항목 → 지난 날·수동 일정과 겹치는 것·같은 날 같은 이름을 뺀 자동 일정."""
    index = _curated_chika_index(curated)
    seen = set()
    events = []
    dropped_past = 0
    dropped_curated = 0
    dropped_same = 0
    for ent in entries:
        title_norm = _norm_name(ent["title"])
        if not title_norm:
            continue
        if ent["date"] < today.isoformat():
            dropped_past += 1
            continue
        if curated_match(ent["date"], title_norm, index):
            dropped_curated += 1
            continue
        key = (ent["date"], title_norm)
        if key in seen:
            dropped_same += 1
            continue
        seen.add(key)
        site = LIVEHOUSE_BY_KEY[ent["site"]]
        day = datetime.date.fromisoformat(ent["date"])
        nxt = day + datetime.timedelta(days=1)
        events.append({
            "id": "auto-%s-%s" % (site["key"], ent["detailId"]),
            "cat": "chika",
            "catLabel": CAT_LABEL["chika"],
            "region": "osaka",
            "regionLabel": "아메무라",
            "nook": True,
            "auto": True,
            "sourceSite": site["key"],
            "detailUrl": ent["detailUrl"],
            "artist": ent["title"],
            "tour": "아메무라 라이브하우스 공식 스케줄 자동 수집",
            "venue": site["venue"],
            "start": day.isoformat(),
            "end": day.isoformat(),
            "dateLabel": "%d.%d.%d(%s)" % (day.year, day.month, day.day, DOW[day.weekday()]),
            "time": "공식 스케줄 확인",
            "ticketNote": "자동 수집 · 최신 정보는 공식 페이지에서 확인",
            "tipTitle": "추천 숙소 · 이동 포인트",
            "tip": "아메무라 라이브하우스 공식 스케줄에서 자동 수집한 일정이야. 난바 숙소에서 신사이바시·아메무라 도보권!",
            "transit": LIVEHOUSE_TRANSIT,
            "overlapNote": None,
            "stay": {"mode": "fixed", "checkin": day.isoformat(), "checkout": nxt.isoformat(),
                     "nights": 1, "adults": 2},
            "searchQuery": LIVEHOUSE_QUERY,
            "search": ("%s %s 아메무라 osaka %s 지하아이돌 자동수집"
                       % (ent["title"], site["venue"], day.isoformat())).lower(),
        })
    events.sort(key=lambda e: (e["start"], e["id"]))
    return events, {"dropped_past": dropped_past, "dropped_curated": dropped_curated,
                    "dropped_same": dropped_same, "kept": len(events)}


def collect_livehouse_auto(curated: list, today: datetime.date, now: datetime.datetime):
    """라이브하우스 공식 달력 2곳 수집 → (auto_events, report). 실패해도 예외를 밖으로 내지 않는다."""
    last = max([datetime.date.fromisoformat(e["end"]) for e in curated] + [today])
    months = month_list(today, last)
    report = {"months": len(months), "pages_ok": 0, "pages_failed": 0, "entries": 0,
              "errors": [], "status": "ok"}
    entries = []
    for site in LIVEHOUSES:
        for y, m in months:
            url = site["calendar_url"].format(year=y, month=m)
            try:
                text = fetch_livehouse_calendar(url)
                got = parse_livehouse_calendar(text, site["key"])
                report["pages_ok"] += 1
                entries.extend(got)
            except Exception as exc:  # noqa: BLE001 - 사이트 구조 변경·타임아웃은 수집만 건너뛴다
                report["pages_failed"] += 1
                report["errors"].append("%s %04d-%02d %s" % (site["key"], y, m, type(exc).__name__))
    report["entries"] = len(entries)
    if report["pages_ok"] == 0 or not entries:
        report["status"] = "failed"
        return [], report
    events, stats = build_auto_events(entries, curated, today, now)
    report.update(stats)
    return events, report


def load_auto_events() -> list:
    """직전에 저장된 자동 수집분(실패 시 대체용)."""
    try:
        doc = load_json(AUTO_EVENTS_PATH)
        return [e for e in (doc.get("events") or []) if isinstance(e, dict) and e.get("id")]
    except Exception:
        return []


def merge_events(curated: list, auto_events: list) -> list:
    """수동 일정을 먼저, 같은 날 자동 수집은 그 뒤에. 날짜 순."""
    merged = list(curated) + list(auto_events)
    merged.sort(key=lambda e: (e["start"], 1 if e.get("auto") else 0))
    return merged


# --------------------------------------------------------------------------- render

def dday_of(ev: dict, today: datetime.date):
    start = datetime.date.fromisoformat(ev["start"])
    end = datetime.date.fromisoformat(ev["end"])
    ds = (start - today).days
    de = (end - today).days
    if de < 0:
        return "종료", "past"
    if ds <= 0 <= de:
        return ("D-DAY" if start == end else "진행 중"), "live"
    return "D-%d" % ds, ("soon" if ds <= 14 else "")


def md(day: datetime.date) -> str:
    return "%d/%d" % (day.month, day.day)


# 아이돌 관련 키워드(공연명이 아이돌 무대임을 알려 주는 단서) — 시각적 구분용.
_IDOL_KW = re.compile(
    r"(?<![A-Za-z])(?:idol|live|fes|sp|girls|oneman|one[\s\-]?man)(?![A-Za-z])"
    r"|アイドル|아이돌|生誕|対バン|ワンマン|フェス|ガールズ|ライブ|推し|定期公演|単独公演|単独|단독",
    re.I,
)


def has_idol_keyword(ev: dict) -> bool:
    return bool(_IDOL_KW.search("%s %s" % (ev.get("artist") or "", ev.get("tour") or "")))


def highlight_idol_keyword(text) -> str:
    """공연명 안의 아이돌 키워드만 <mark class="kw-mark"> 로 감싸고 나머지는 HTML escape."""
    s = "" if text is None else str(text)
    out, pos = [], 0
    for m in _IDOL_KW.finditer(s):
        out.append(esc(s[pos:m.start()]))
        out.append('<mark class="kw-mark">%s</mark>' % esc(m.group(0)))
        pos = m.end()
    out.append(esc(s[pos:]))
    return "".join(out)


# --------------------------------------------------------------------------- affiliate strips

# 공연 카드 사이에 끼워 넣는 인라인 제휴 스트립 3종. 미니앱(idol-stay)의 검증된
# Travelpayouts 링크 7종을 그대로 쓴다(marker=810526 · sub_id=idol-stay).
AFF_STRIPS = {
    "train": {
        "after": 3,
        "title_ko": "🚄 간사이공항 → 시내 특급열차",
        "title_ja": "🚄 関空 → 市内 空港特急",
        "note_ko": "제휴 링크 예약 시 일정 수수료를 제공받습니다.",
        "note_ja": "提携リンク経由のご予約で報酬を受け取る場合があります。",
        "links": (
            ("rapit", "", "Klook 라피트 (공항→난바)",
             "https://tp.media/r?campaign_id=137&marker=810526&p=4110&sub_id=idol-stay&trs=605563&u=https%3A%2F%2Fwww.klook.com%2Fko%2Factivity%2F599-kansai-airport-namba-train-ticket-osaka%2F"),
            ("haruka", "", "Klook 하루카 (공항→오사카)",
             "https://tp.media/r?campaign_id=137&marker=810526&p=4110&sub_id=idol-stay&trs=605563&u=https%3A%2F%2Fwww.klook.com%2Fko%2Fjapan-rail%2Fkansai-airport-station%2F29-osaka%2F"),
        ),
    },
    "esim": {
        "after": 9,
        "title_ko": "📶 공연장 데이터 걱정 끝 · 일본 eSIM",
        "title_ja": "📶 会場でも快適 · 日本eSIM",
        "note_ko": "제휴 링크 구매 시 일정 수수료를 제공받습니다.",
        "note_ja": "提携リンク経由のご購入で報酬を受け取る場合があります。",
        "links": (
            ("airalo", "esim", "Airalo 일본 eSIM",
             "https://airalo.tpx.lu/uiZa2jXY?u=https%3A%2F%2Fwww.airalo.com%2Fko%2Fjapan-esim"),
            ("yesim", "yesim", "Yesim 일본 eSIM",
             "https://yesim.tpx.lu/kVoUK8R2?u=https%3A%2F%2Fyesim.tech%2Fko%2Fcountry%2Fjapan%2F"),
        ),
    },
    "hotel": {
        "after": 16,
        "title_ko": "🏨 숙소 마감됐을 때 · 호텔 & 패스",
        "title_ja": "🏨 満室時の予備プラン · ホテル＆パス",
        "note_ko": "제휴 링크 예약 시 일정 수수료를 제공받습니다.",
        "note_ja": "提携リンク経由のご予約で報酬を受け取る場合があります。",
        "links": (
            ("ohotel", "", "Klook 오사카 호텔",
             "https://tp.media/r?campaign_id=137&marker=810526&p=4110&sub_id=idol-stay&trs=605563&u=https%3A%2F%2Fwww.klook.com%2Fko%2Fhotels%2Fcity%2F28-osaka%2F"),
            ("thotel", "", "Klook 도쿄 호텔",
             "https://tp.media/r?campaign_id=137&marker=810526&p=4110&sub_id=idol-stay&trs=605563&u=https%3A%2F%2Fwww.klook.com%2Fko%2Fhotels%2Fcity%2F26-tokyo%2F"),
            ("otrans", "", "Klook 오사카 교통·패스",
             "https://tp.media/r?campaign_id=137&marker=810526&p=4110&sub_id=idol-stay&trs=605563&u=https%3A%2F%2Fwww.klook.com%2Fko%2Fcity%2F28-osaka-things-to-do%2Fcate%2F1-transport%2F"),
        ),
    },
}
AFF_STRIP_AFTER = {spec["after"]: key for key, spec in AFF_STRIPS.items()}


def render_aff_strip(kind: str) -> str:
    """공연 카드 사이에 끼우는 인라인 제휴 스트립. 제목·PR·고지·버튼 모두 KO↔JA 전환 대상."""
    spec = AFF_STRIPS[kind]
    links = "\n".join(
        '          <a class="aff-btn%s" data-aff="%s" href="%s" rel="sponsored nofollow noopener">%s</a>'
        % ((" " + cls) if cls else "", key, href, esc(label))
        for key, cls, label, href in spec["links"]
    )
    return (
        '      <aside class="aff-inline" data-aff-strip="%s" aria-label="%s">\n'
        '        <div class="aff-inline-head">\n'
        '          <p class="aff-inline-title" data-ko="%s" data-ja="%s">%s</p>\n'
        '          <span class="aff-inline-pr" data-ko="제휴 링크" data-ja="PR">제휴 링크</span>\n'
        '        </div>\n'
        '        <div class="aff-grid">\n%s\n        </div>\n'
        '        <p class="aff-inline-note" data-ko="%s" data-ja="%s">%s</p>\n'
        '      </aside>'
    ) % (kind, esc(spec["title_ko"]),
         esc(spec["title_ko"]), esc(spec["title_ja"]), esc(spec["title_ko"]),
         links,
         esc(spec["note_ko"]), esc(spec["note_ja"]), esc(spec["note_ko"]))


def render_nook_status(ev: dict, av: dict, today: datetime.date) -> str:
    """카드 안 빈방 안내 블록. 난바 연계(오사카) 일정이 아니면 빈 문자열."""
    status = av["status"]
    if status not in ("open", "full", "unknown"):
        return ""
    ci = datetime.date.fromisoformat(av["stay"]["checkin"])
    co = datetime.date.fromisoformat(av["stay"]["checkout"])
    span = "%s~%s" % (md(ci), md(co))
    if status == "open":
        chips = " ".join(
            '<a class="mini-room-link" href="%s">%s</a>' % (esc(r["bookingUrl"]), esc(r["label"]))
            for r in av["freeRooms"]
        )
        return ('<div class="nook-status open-room"><strong>난바 추천 숙소 가능 %d실 (%s):</strong>'
                '<div class="mini-room-list">%s</div></div>' % (av["freeCount"], esc(span), chips))
    if status == "full":
        return ('<div class="nook-status full-room">추천 숙소는 해당 날짜(%s)에 예약 마감됐어. '
                '옆 버튼으로 주변 숙소를 볼 수 있어.</div>' % esc(span))
    return ('<div class="nook-status unknown-room">추천 숙소 빈방은 아직 확인 범위 밖이야(%s). '
            '옆 버튼으로 주변 숙소를 볼 수 있어.</div>' % esc(span))


def render_actions(ev: dict, av: dict, today: datetime.date) -> str:
    eid = esc(ev["id"])
    nights = av["stay"]["nights"]
    nearby = esc(av["nearbySearchUrl"])
    detail = '<button class="btn-detail" type="button" data-toggle="%s">상세 · 팁</button>' % eid
    status = av["status"]
    if status == "open":
        return (detail + "\n"
                '            <a class="btn-airbnb nook-direct" href="%s">★ 추천 숙소 (%d실 가능)</a>\n'
                '            <a class="btn-airbnb sub-search" href="%s">주변 검색</a>'
                % (esc(av["bookingUrl"]), av["freeCount"], nearby))
    if status == "full":
        return (detail + "\n"
                '            <span class="btn-airbnb full-badge">추천 숙소 마감</span>\n'
                '            <a class="btn-airbnb" href="%s">에어비앤비 (%d박)</a>' % (nearby, nights))
    return (detail + "\n"
            '            <a class="btn-airbnb" href="%s">에어비앤비 (%d박)</a>' % (nearby, nights))


def render_card(ev: dict, av: dict, today: datetime.date) -> str:
    eid = esc(ev["id"])
    cat = esc(ev["cat"])
    cat_label = esc(ev.get("catLabel") or CAT_LABEL.get(ev["cat"], ev["cat"]))
    dd_label, dd_class = dday_of(ev, today)
    nook_pill = '\n              <span class="nook-pill">난바 연계</span>' if ev.get("nook") else ""
    overlap_pill = '\n              <span class="overlap-pill">🔥 동시 개최</span>' if ev.get("overlapNote") else ""
    is_auto = bool(ev.get("auto"))
    auto_pill = ('\n              <span class="auto-pill" data-ko="자동 수집" data-ja="自動収集">자동 수집</span>'
                 if is_auto else "")
    kw_kw = has_idol_keyword(ev)
    kw_pill = ('\n              <span class="kw-pill" data-ko="🎤 아이돌 키워드" data-ja="🎤 アイドル系">🎤 아이돌 키워드</span>'
               if kw_kw else "")
    official_link = ""
    if ev.get("detailUrl"):
        official_link = ('<a class="official-link" href="%s" target="_blank" rel="noopener" '
                         'data-ko="🔗 공식 스케줄 페이지에서 확인" data-ja="🔗 公式スケジュールページで確認">'
                         '🔗 공식 스케줄 페이지에서 확인</a>\n            ' % esc(ev["detailUrl"]))

    overlap_box = ""
    if ev.get("overlapNote"):
        overlap_box = ('<div class="overlap-box">🔥 <strong>같은 날 동시 개최 · 수요 집중:</strong> %s</div>\n            '
                       % esc(ev["overlapNote"]))

    tip_title = ev.get("tipTitle")
    if tip_title:
        tip_box = ('<div class="access-box namba">\n'
                   '              <div class="access-title">%s</div>\n'
                   '              <div>%s</div>\n'
                   '            </div>\n            ' % (esc(tip_title), esc(ev.get("tip"))))
    else:
        tip_box = ('<div class="access-box">\n'
                   '              <div>%s</div>\n'
                   '            </div>\n            ' % esc(ev.get("tip")))

    nook_status = render_nook_status(ev, av, today)
    if nook_status:
        nook_status += "\n            "

    ci = datetime.date.fromisoformat(av["stay"]["checkin"])
    co = datetime.date.fromisoformat(av["stay"]["checkout"])
    nights = av["stay"]["nights"]
    stay_txt = "%s → %s (%d박, 성인 2명 기본)" % (ci.isoformat(), co.isoformat(), nights)

    alt_btn = ""
    if nights > 1:
        alt_url = search_url(ev.get("searchQuery") or ev["venue"], ci, ci + datetime.timedelta(days=1), 2)
        alt_btn = ('<a class="btn-airbnb alt" href="%s">첫날 1박 (%s)</a>\n            '
                   % (esc(alt_url), md(ci)))

    transit_box = '<div class="transit-box">%s</div>' % esc(ev.get("transit"))

    return """      <article class="ticket%(auto_cls)s" data-id="%(eid)s" data-cat="%(cat)s" data-region="%(region)s" data-nook="%(nook_flag)s" data-auto="%(auto_flag)s" data-search="%(search)s">
        <div class="ticket-main" data-toggle="%(eid)s">
          <div class="ticket-row-top">
            <div class="tags">
              <span class="dday %(dd_class)s">%(dd_label)s</span>
              <span class="cat-pill %(cat)s">%(cat_label)s</span>
              <span class="region-pill">%(region_label)s</span>%(nook_pill)s%(overlap_pill)s%(auto_pill)s%(kw_pill)s
            </div>
            <button class="star-btn" type="button" data-fav="%(eid)s" aria-label="관심 일정 찜하기">☆</button>
          </div>
          <h2 class="artist">%(artist)s</h2>
          <p class="tour">%(tour)s</p>
          <div class="meta-grid">
            <div class="meta-item">
              <div class="meta-lbl">날짜 · 기간</div>
              <div class="meta-val mono">%(date_label)s</div>
            </div>
            <div class="meta-item">
              <div class="meta-lbl">장소</div>
              <div class="meta-val">%(venue)s</div>
            </div>
          </div>
        </div>
        <div class="ticket-stub">
          <div class="ticket-detail">
            %(overlap_box)s%(tip_box)s%(nook_status)s%(official_link)s<div class="access-box">
              <strong>시간:</strong> %(time)s · <strong>메모:</strong> %(note)s<br>
              <strong>연동 숙박:</strong> %(stay_txt)s
            </div>
            %(alt_btn)s%(transit_box)s
          </div>
          <div class="stub-actions">
            %(actions)s
          </div>
        </div>
      </article>""" % {
        "eid": eid,
        "cat": cat,
        "auto_cls": " auto" if is_auto else "",
        "auto_flag": "1" if is_auto else "0",
        "auto_pill": auto_pill,
        "kw_pill": kw_pill,
        "official_link": official_link,
        "region": esc(ev["region"]),
        "nook_flag": "1" if ev.get("nook") else "0",
        "search": esc(ev.get("search") or ""),
        "dd_class": dd_class,
        "dd_label": esc(dd_label),
        "cat_label": cat_label,
        "region_label": esc(ev.get("regionLabel") or ev["region"]),
        "nook_pill": nook_pill,
        "overlap_pill": overlap_pill,
        "artist": highlight_idol_keyword(ev["artist"]) if kw_kw else esc(ev["artist"]),
        "tour": esc(ev.get("tour") or ""),
        "date_label": esc(ev.get("dateLabel") or ev["start"]),
        "venue": esc(ev["venue"]),
        "overlap_box": overlap_box,
        "tip_box": tip_box,
        "nook_status": nook_status,
        "time": esc(ev.get("time") or ""),
        "note": esc(ev.get("ticketNote") or ""),
        "stay_txt": esc(stay_txt),
        "alt_btn": alt_btn,
        "transit_box": transit_box,
        "actions": render_actions(ev, av, today),
    }


def render_page(template: str, events: list, availability: list, today: datetime.date, updated: str) -> str:
    av_by_id = {a["id"]: a for a in availability}
    chunks = []
    for idx, ev in enumerate(events, 1):
        chunks.append(render_card(ev, av_by_id[ev["id"]], today))
        strip_kind = AFF_STRIP_AFTER.get(idx)
        if strip_kind and idx < len(events):
            chunks.append(render_aff_strip(strip_kind))
    cards = "\n".join(chunks)

    starts = [datetime.date.fromisoformat(e["start"]) for e in events]
    ends = [datetime.date.fromisoformat(e["end"]) for e in events]
    span = "%s–%s" % (min(starts).strftime("%Y.%m"), max(ends).strftime("%Y.%m"))
    osaka = sum(1 for e in events if e["region"] == "osaka")
    kobe = sum(1 for e in events if e["region"] == "kobe")
    chika = sum(1 for e in events if e["cat"] in ("chika", "oshi"))
    auto_count = sum(1 for e in events if e.get("auto"))

    tokens = {
        "<!--IDOL_CARDS-->": cards,
        "__IDOL_SPAN__": span,
        "__IDOL_TOTAL__": str(len(events)),
        "__IDOL_AUTO__": str(auto_count),
        "__IDOL_OSAKA__": str(osaka),
        "__IDOL_OSAKA_LABEL__": "오사카 (고베 %d)" % kobe,
        "__IDOL_OSAKA_LABEL_JA__": "大阪（神戸 %d）" % kobe,
        "__IDOL_CHIKA__": str(chika),
        "__IDOL_DATE__": today.isoformat(),
        "__IDOL_UPDATED__": updated,
    }
    out = template
    for token, value in tokens.items():
        if token not in out:
            raise SourceError("template placeholder missing: %s" % token)
        out = out.replace(token, value)
    return out


def public_safety_violations(text: str) -> list:
    hits = []
    for m in _ROOM_NO.finditer(text):
        hits.append("room-number")
        break
    if _ICS_TRACE.search(text):
        hits.append("ical-trace")
    return hits


# --------------------------------------------------------------------------- main

def choose_source(env_value: str) -> str:
    value = (env_value or "auto").strip().lower()
    if value not in ("auto", "ics", "csv"):
        raise SourceError("unknown IDOL_SOURCE %r" % value)
    if value == "auto":
        return "ics" if (os.environ.get("GOOGLE_SA_JSON") or "").strip() else "csv"
    return value


def write_if_changed(path: str, content: str) -> bool:
    try:
        with open(path, encoding="utf-8") as handle:
            if handle.read() == content:
                return False
    except FileNotFoundError:
        pass
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(content)
    os.replace(tmp, path)
    return True


def _gate_age_minutes(now: datetime.datetime):
    """직전 생성 시각(data/idol_availability.json 의 generatedAt) 이후 몇 분인지."""
    try:
        doc = load_json(OUT_JSON)
        prev = datetime.datetime.fromisoformat(doc.get("generatedAt") or "")
        if prev.tzinfo is None:
            prev = prev.replace(tzinfo=JST)
        return (now - prev).total_seconds() / 60.0
    except Exception:
        return None


def inputs_hash() -> str:
    """수동 일정·템플릿·방 설정이 바뀌었는지 가르는 짧은 지문(게이트 무시용)."""
    digest = hashlib.sha256()
    for path in (EVENTS_PATH, TEMPLATE_PATH, CONFIG_PATH):
        try:
            with open(path, "rb") as handle:
                digest.update(handle.read())
        except OSError:
            pass
    return digest.hexdigest()[:16]


def _gate_input_hash():
    try:
        return load_json(OUT_JSON).get("inputHash")
    except Exception:
        return None


def main(argv=None) -> int:
    try:
        now = datetime.datetime.now(JST)
        today = now.date()
        updated = now.strftime("%Y-%m-%d %H:%M JST")
        dry = os.environ.get("DRY_RUN", "") == "1"
        cur_hash = inputs_hash()

        try:
            gate = int(os.environ.get("IDOL_GATE_MINUTES", "25"))
        except ValueError:
            gate = 25
        if gate > 0 and not dry and os.environ.get("IDOL_FORCE", "") != "1":
            age = _gate_age_minutes(now)
            if age is not None and 0 <= age < gate:
                if _gate_input_hash() == cur_hash:
                    print("IDOL_STAY deferred gate age=%.1f min (< %d)" % (age, gate))
                    return 0
                print("IDOL_STAY gate bypass: inputs changed")

        cfg = load_json(CONFIG_PATH)
        rooms = load_rooms(cfg)
        events_doc = load_json(EVENTS_PATH)
        curated = events_doc.get("events") or []
        if not curated:
            raise SourceError("data/idol_events.json has no events")
        template = open(TEMPLATE_PATH, encoding="utf-8").read()

        # 라이브하우스 공식 스케줄 자동 수집(기본 켜짐). 실패해도 수동 일정으로 계속 간다.
        auto_events = []
        auto_report = {"status": "off"}
        if os.environ.get("IDOL_LIVEHOUSE", "1").strip() != "0":
            auto_events, auto_report = collect_livehouse_auto(curated, today, now)
            print("IDOL_LIVEHOUSE status=%s pages_ok=%d pages_failed=%d entries=%d kept=%d dropped_past=%d dropped_curated=%d dropped_same=%d" % (
                auto_report.get("status"), auto_report.get("pages_ok", 0), auto_report.get("pages_failed", 0),
                auto_report.get("entries", 0), auto_report.get("kept", 0), auto_report.get("dropped_past", 0),
                auto_report.get("dropped_curated", 0), auto_report.get("dropped_same", 0)))
            if auto_report.get("status") != "ok":
                if auto_report.get("errors"):
                    print("IDOL_LIVEHOUSE errors=" + "; ".join(auto_report["errors"][:4]))
                auto_events = load_auto_events()
                print("IDOL_LIVEHOUSE fallback previous=%d" % len(auto_events))
        events = merge_events(curated, auto_events)

        source = choose_source(os.environ.get("IDOL_SOURCE", "auto"))

        stays = [resolve_stay(ev, today)[:2] for ev in events]
        lo = min(ci for ci, _ in stays)
        hi = max(co for _, co in stays) - datetime.timedelta(days=1)

        if source == "ics":
            avail = load_blocked_ics(rooms, lo, hi)
            window = {"from": lo.isoformat(), "to": hi.isoformat()}
        else:
            codes = load_sheet_codes(cfg)
            avail = {"codes": codes}
            days = sorted({d for table in codes.values() for d in table})
            window = {"from": days[0] if days else None, "to": days[-1] if days else None}

        availability = build_availability(events, rooms, source, avail, today)
        summary = summarize(events, availability)
        summary["auto"] = len(auto_events)
        doc = {
            "schema": 1,
            "generatedAt": now.isoformat(timespec="seconds"),
            "today": today.isoformat(),
            "inputHash": cur_hash,
            "source": source,
            "sourceWindow": window,
            "summary": summary,
            "rooms": [public_room(r) for r in rooms],
            "events": availability,
        }
        json_text = json.dumps(doc, ensure_ascii=False, indent=1) + "\n"
        html_text = render_page(template, events, availability, today, updated)

        auto_doc_text = None
        if auto_report.get("status") == "ok":
            last = max([datetime.date.fromisoformat(e["end"]) for e in curated] + [today])
            mm = month_list(today, last)
            auto_doc = {
                "schema": 1,
                "generatedAt": now.isoformat(timespec="seconds"),
                "source": "amemura livehouse official calendars (clubdrop.jp, beyond-osaka.jp)",
                "venues": [{"key": v["key"], "name": v["name"],
                            "calendar": ".../schedule/calendar/{year}/{month:02d}/"} for v in LIVEHOUSES],
                "window": {"from": "%04d-%02d" % mm[0], "to": "%04d-%02d" % mm[-1]},
                "report": {k: auto_report.get(k) for k in ("months", "pages_ok", "pages_failed", "entries",
                                                           "kept", "dropped_past", "dropped_curated",
                                                           "dropped_same", "errors")},
                "events": auto_events,
            }
            auto_doc_text = json.dumps(auto_doc, ensure_ascii=False, indent=1) + "\n"

        checks = [("data/idol_availability.json", json_text), ("idol-stay.html", html_text)]
        if auto_doc_text is not None:
            checks.append(("data/idol_events_auto.json", auto_doc_text))
        for name, text in checks:
            bad = public_safety_violations(text)
            if bad:
                raise SourceError("public safety guard tripped in %s: %s" % (name, ",".join(bad)))

        print("IDOL_STAY source=%s window=%s~%s events=%d(auto %d) open=%d full=%d unknown=%d ended=%d na=%d" % (
            source, window.get("from"), window.get("to"), summary["events"], summary["auto"], summary["open"],
            summary["full"], summary["unknown"], summary["ended"], summary["na"]))
        for a in availability:
            if a["status"] == "open":
                print("  OPEN %s %s~%s %d실 %s" % (
                    a["id"], a["stay"]["checkin"], a["stay"]["checkout"], a["freeCount"],
                    ", ".join(r["short"] for r in a["freeRooms"])))
        if source == "ics" and avail.get("empties"):
            print("  empty calendars (confirmed twice): %d" % len(avail["empties"]))

        if dry:
            print("DRY_RUN: files not written")
            return 0

        try:
            wrote = []
            if auto_doc_text is not None:
                wrote.append(write_if_changed(AUTO_EVENTS_PATH, auto_doc_text))
            wrote.append(write_if_changed(OUT_JSON, json_text))
            wrote.append(write_if_changed(OUT_HTML, html_text))
        except OSError as exc:
            print("FAIL write: %s" % type(exc).__name__)
            return 3
        print("IDOL_STAY_FILES auto=%s json=%s html=%s" % tuple("changed" if w else "same" for w in wrote))
        return 0
    except SourceError as exc:
        print("FAIL " + scrub(exc))
        return 2
    except Exception as exc:  # noqa: BLE001 - workflow log must stay one clean line
        print("FAIL unexpected " + scrub("%s: %s" % (type(exc).__name__, exc)))
        return 2


if __name__ == "__main__":
    sys.exit(main())
