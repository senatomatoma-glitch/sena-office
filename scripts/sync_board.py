#!/usr/bin/env python3
"""오시스테(推しステ) 게시판·팀 제보·인증 — Google Sheet → data/board.json 등.

시트 `오시스테 掲示板` (BOARD_SHEET_ID) 의 응답 탭들을 읽어:

  data/board.json             게시판 글(정가양도/정가교환/무료양도/同行募集/구함) +
                              팀·공연 제보(反映済) + 인증 배지(確認済) + 대기 인증 코드
  data/idol_events_user.json  反映済 제보 공연 (같은 팀·같은 날짜는 병합)
  data/teams_user.json        反映済 제보로 만든 팀 마스터 + 인증 배지

를 만든다. 읽기 전용 서비스 계정(GOOGLE_SA_JSON)만 사용한다.

지켜야 할 경계 (게시판 규칙):
  - 定価 이하 양도만 허용. 譲渡価格 > 定価 이면 등록 단계(폼 안내·시트 수식)와
    이 스크립트(재검증)에서 모두 거부한다. (チケット不正転売禁止法)
  - 전화번호·메일주소·URL·본명으로 보이는 연락처가 적힌 글은 거부한다.
    연락은 공개 SNS 핸들만.
  - 게시 후 expire_days(기본 14일) 뒤 자동 만료.
  - 通報가 report_hide_threshold(기본 3건) 이상이면 자동 비표시.
  - 取引完了 응답이 들어오면 成立(closed).
  - 確認済 인증 계정(@핸들)의 글은 목록 상단 정렬 우대 (유료 노출 아님).
  - 제보(submissions)·인증(verifications)은 사람이 status를 바꾼 행만 반영한다.
    자동 반영·자동 승인 없음.
  - 인증 코드는 시트 수식(@code 열)과 같은 규칙으로 행 번호에서 결정론적으로 만든다:
        OSHISTE- + base36( (row*2654435761 + 971) mod 36^5 ) 5자리

환경변수
  GOOGLE_SA_JSON      서비스 계정 키 JSON (GitHub Secrets). 없으면 건너뛴다.
  BOARD_SHEET_ID      스프레드시트 ID (기본: 오시스테 掲示板)
  BOARD_GATE_MINUTES  갱신 게이트(분, 기본 4). 0이면 항상 실행.
  BOARD_FORCE=1       게이트 무시
  DRY_RUN=1           파일을 쓰지 않고 결과만 출력
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import date, datetime, time as dtime, timedelta, timezone

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JST = timezone(timedelta(hours=9))

SHEET_ID_DEFAULT = "1U5qCv1zxTz3hy5SpIDOfWQAs1CYBNYDLv0Ay11V9ZqM"
BOARD_JSON = os.path.join(BASE, "data", "board.json")
USER_EVENTS_JSON = os.path.join(BASE, "data", "idol_events_user.json")
TEAMS_JSON = os.path.join(BASE, "data", "teams_user.json")
BOARD_HTML = os.path.join(BASE, "board.html")
SELF_PATH = os.path.abspath(__file__)
APPLY_PATH = os.path.join(BASE, "scripts", "apply_submissions.py")

SA_SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
DEFAULT_EXPIRE_DAYS = 14
DEFAULT_REPORT_HIDE = 3
DEFAULT_BOARD_URL = "https://senatomatoma-glitch.github.io/sena-office/board.html"
DEFAULT_SITE_URL = "https://senatomatoma-glitch.github.io/sena-office/idol-stay.html"

# 種類 (종류) 라디오 선택지 → (코드, 한국어 라벨, 일본어 라벨, 매칭 키워드).
# JA 폼(`posts`)과 KO 폼(`ko_posts`)의 선택지 문구를 함께 인식한다.
KIND_MAP = (
    ("face_transfer", "정가양도", "定価譲渡", ("定価譲渡", "정가양도", "정가 양도")),
    ("face_exchange", "정가교환", "定価交換", ("定価交換", "정가교환", "정가 교환")),
    ("free", "무료양도", "無料譲渡", ("無料譲渡", "무료양도", "무료 양도")),
    ("buddy", "같이 가기", "同行募集", ("同行募集", "같이 가기", "같이가기")),
    ("wanted", "구함", "求む", ("求む", "구함")),
)

# 게시글 관리 열 status 허용값(정확 일치). 그 밖의 값·오타는 안전하게 숨김 처리한다.
# JA(일본어)와 KO(한국어) 운영 표기를 모두 허용한다.
ADMIN_STATUS_CLOSED = frozenset({"成立", "取引完了", "完了", "성립", "거래완료", "거래 완료", "완료"})
ADMIN_STATUS_ACTIVE = frozenset({"募集中", "募集", "모집중", "모집 중", "모집"})

REGION_LABELS = {
    "osaka": ("오사카", "大阪"),
    "kobe": ("고베", "神戸"),
    "tokyo": ("도쿄", "東京"),
    "yokohama": ("요코하마", "横浜"),
    "nagoya": ("나고야", "名古屋"),
    "fukuoka": ("후쿠오카", "福岡"),
    "other": ("기타", "その他"),
}

_REGION_KEYWORDS = (
    ("kobe", ("神戸", "兵庫", "三宮", "GLION", "ワールド記念", "ポートライナー", "神戸文化ホール", "고베", "효고")),
    ("yokohama", ("横浜", "神奈川", "パシフィコ", "ぴあアリーナ", "BAY HALL", "KT Zepp", "関内", "アリーナ横浜",
                  "요코하마", "가나가와")),
    ("nagoya", ("名古屋", "愛知", "栄", "今池", "バンテリン", "センチュリー", "Zepp Nagoya", "ell FITSALL", "大須", "나고야")),
    ("fukuoka", ("福岡", "博多", "天神", "小倉", "北九州", "PayPayドーム", "マリンメッセ", "Zepp Fukuoka", "union", "후쿠오카")),
    ("tokyo", ("東京", "渋谷", "新宿", "池袋", "秋葉原", "六本木", "有明", "代々木", "武道館", "豊洲", "品川",
               "Zepp DiverCity", "Zepp Shinjuku", "Zepp Haneda", "中野", "大塚", "赤坂", "錦糸町", "台場",
               "TOKYO DOME", "東京ドーム", "日本武道館", "幕張", "Kアリーナ", "도쿄")),
    ("osaka", ("大阪", "難波", "なんば", "心斎橋", "アメ村", "アメリカ村", "梅田", "京セラ", "大阪城",
               "Zeela", "DROP", "BEYOND", "FANJ", "BIGCAT", "JANUS", "SOMA", "CLAPPER", "MUSE", "VARON",
               "Zepp Namba", "グランキューブ", "フェスティバルホール", "Hatch", "ESAKA", "TRAD", "vijon",
               "BANGBOO", "服部緑地", "桃谷", "堺筋本町", "日本橋", "難波", "万博", "吹田",
               "오사카", "난바", "신사이바시")),
)

# PII 검사에 쓰는 구분자 집합 (NFKC 정규화 뒤 아스키 하이픈·전각 하이픈·장음표시·점·슬래시·괄호·공백).
# 전각/공백/기호를 섞어 쓴 우회(예: ０９０ー１２３４ー５６７８, (090)1234-5678, 090/1234/5678)를 모두 잡는다.
_PHONE_SEP = r"[\s\-‐‑‒–—―−ー－.．・·/／()（）\[\]【】]"
EMAIL_RE = re.compile(
    r"[A-Za-z0-9._%+\-]+\s*@\s*[A-Za-z0-9\-]+(?:\s*\.\s*[A-Za-z0-9\-]+)*\s*\.\s*[A-Za-z]{2,}"
)
# 일본 전화번호(휴대 070/080/090 포함 10~11자리, 0 또는 +81 시작, 구분자 임의)만 매칭한다.
PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?81" + _PHONE_SEP + r"*|0)(?:\d" + _PHONE_SEP + r"*){9,10}(?!\d)"
)
URL_RE = re.compile(r"https?://|www\.", re.I)
HANDLE_RE = re.compile(r"^[A-Za-z0-9_.]{1,30}$")
HANDLE_URL_HOSTS = ("x.com", "twitter.com", "mobile.twitter.com", "instagram.com", "www.instagram.com")


class BoardError(RuntimeError):
    """게시판 시트 구조·데이터 오류. 조용히 넘기지 않는다."""


def _clean(value) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def _norm_text(value) -> str:
    """비교·중복 판정용 정규화: NFKC → 소문자 → 공백·기호 제거."""
    s = unicodedata.normalize("NFKC", str(value or "")).lower()
    return re.sub(r"[\s\-_・·.,/、。「」『』()（）\[\]【】!?！？&＆]", "", s)


# ------------------------------------------------------------------ sheet access

def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def get_sa_token(sa_info: dict, scope: str = SA_SCOPE) -> str:
    """서비스 계정 JWT → access token (읽기 전용 scope)."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    now = int(time.time())
    header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claim = _b64url(json.dumps({
        "iss": sa_info["client_email"], "scope": scope,
        "aud": "https://oauth2.googleapis.com/token",
        "exp": now + 3600, "iat": now,
    }).encode())
    signing_input = f"{header}.{claim}".encode("ascii")
    key = serialization.load_pem_private_key(sa_info["private_key"].encode("utf-8"), password=None)
    sig = key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    body = urllib.parse.urlencode({
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": f"{header}.{claim}.{_b64url(sig)}",
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token", data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))["access_token"]


def _sheets_api(url: str, token: str):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_workbook(token: str, sheet_id: str) -> dict:
    """Meta(탭 제목·timeZone) + 전 탭 값(A1:Z1000)을 한 번에 읽는다.

    반환: {"timezone": "Asia/Tokyo", "tabs": [{"title": ..., "values": [[...]]}]}
    """
    meta = _sheets_api(
        "https://sheets.googleapis.com/v4/spreadsheets/%s?fields=properties(timeZone),sheets.properties(title,index)"
        % urllib.parse.quote(sheet_id), token)
    props = meta.get("properties") or {}
    tz = props.get("timeZone") or "Etc/GMT"
    titles = [s["properties"]["title"] for s in meta.get("sheets", [])]
    ranges = ["'%s'!A1:Z1000" % t.replace("'", "''") for t in titles]
    params = [("ranges", r) for r in ranges]
    params.append(("majorDimension", "ROWS"))
    batch = _sheets_api(
        "https://sheets.googleapis.com/v4/spreadsheets/%s/values:batchGet?%s"
        % (urllib.parse.quote(sheet_id), urllib.parse.urlencode(params)), token)
    value_ranges = batch.get("valueRanges") or []
    tabs = []
    for i, title in enumerate(titles):
        values = value_ranges[i].get("values", []) if i < len(value_ranges) else []
        tabs.append({"title": title, "values": values})
    return {"timezone": tz, "tabs": tabs}


def _row_text(row, idx):
    if idx is None or idx >= len(row):
        return ""
    return _clean(row[idx])


def detect_tables(workbook: dict) -> dict:
    """탭 제목이 아니라 헤더 서명으로 응답 탭을 찾는다.

    구글 폼을 시트에 연결하면 새 탭 이름이 자동으로 붙으므로(예: '설문지 응답 시트2')
    운영자가 탭 이름을 바꾸지 않아도 동작해야 한다. 우선순위: 정확한 이름 → 헤더 서명.
    """
    tabs = workbook.get("tabs") or []
    out = {}

    def header(tab):
        return [str(c) for c in (tab["values"][0] if tab.get("values") else [])]

    def any_header(tab, needles):
        h = " ".join(header(tab))
        return all(n in h for n in needles)

    def pick(exact_name, needles):
        for tab in tabs:
            if tab["title"] == exact_name and tab.get("values"):
                return tab
        for tab in tabs:
            if tab.get("values") and any_header(tab, needles):
                return tab
        return None

    out["posts"] = pick("posts", ("譲渡価格", "公演名"))
    out["submissions"] = pick("submissions", ("出典URL", "チーム名"))
    out["verifications"] = pick("verifications", ("認証の種類", "申請ハンドル"))
    out["reports"] = pick("reports", ("対象の投稿ID",))
    out["config"] = pick("config", ("key", "value"))
    # 한국어 폼이 연결된 ko_* 탭. 없으면 None(기존 동작과 동일).
    # 헤더 서명은 JA 탭과 겹치지 않는 한국어 전용 헤더로만 찾는다(탭 제목이 바뀌어도 안전).
    out["ko_posts"] = pick("ko_posts", ("양도가(엔)", "좌석·티켓 종류"))
    out["ko_submissions"] = pick("ko_submissions", ("출처 URL", "팀명(일본어"))
    out["ko_verifications"] = pick("ko_verifications", ("인증하려는 팀명", "신청 핸들"))
    out["ko_reports"] = pick("ko_reports", ("대상 게시글 ID", "사유"))
    return out


def parse_config(tab) -> dict:
    cfg = {}
    if not tab:
        return cfg
    for row in tab["values"][1:]:
        if not row or not _clean(row[0]):
            continue
        cfg[_clean(row[0])] = _clean(row[1]) if len(row) > 1 else ""
    return cfg


def config_int(cfg: dict, key: str, default: int) -> int:
    try:
        return int(str(cfg.get(key, "")).strip())
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- value parsing

def parse_date_value(raw):
    """'2027. 1. 15' · '2027/01/15' · '2027-01-15' · 시트 시리얼값 → date."""
    s = _clean(raw)
    if not s:
        return None
    if re.fullmatch(r"\d{5}(?:\.\d+)?", s):
        try:
            return (datetime(1899, 12, 30) + timedelta(days=int(float(s)))).date()
        except (ValueError, OverflowError):
            return None
    m = re.match(r"^(\d{4})\D+(\d{1,2})\D+(\d{1,2})", s)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def parse_datetime_value(raw, sheet_tz: str = "Asia/Tokyo"):
    """폼 타임스탬프(한국어 오전/오후 포함) → JST aware datetime."""
    s = _clean(raw)
    if not s:
        return None
    if re.fullmatch(r"\d{5}(?:\.\d+)?", s):
        try:
            d = datetime(1899, 12, 30) + timedelta(days=float(s))
            return d.replace(tzinfo=JST)
        except (ValueError, OverflowError):
            return None
    m = re.match(r"^(\d{4})\D+(\d{1,2})\D+(\d{1,2})\D*\s*(.*)$", s)
    if not m:
        return None
    try:
        d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None
    rest = m.group(4) or ""
    ampm = None
    if "오전" in rest or "午前" in rest:
        ampm = "am"
    elif "오후" in rest or "午後" in rest:
        ampm = "pm"
    tm = re.search(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", rest)
    hour, minute, second = 0, 0, 0
    if tm:
        hour, minute = int(tm.group(1)), int(tm.group(2))
        second = int(tm.group(3) or 0)
        if ampm == "am" and hour == 12:
            hour = 0
        elif ampm == "pm" and hour < 12:
            hour += 12
    hour = min(max(hour, 0), 23)
    dt = datetime(d.year, d.month, d.day, hour, minute, second)
    # 시트 timeZone 이 JST 면 그대로, 아니면(예: Etc/GMT) 그 시간대의 벽시계로 해석 후 JST 변환.
    try:
        from zoneinfo import ZoneInfo
        dt = dt.replace(tzinfo=ZoneInfo(sheet_tz or "Asia/Tokyo")).astimezone(JST)
    except Exception:
        dt = dt.replace(tzinfo=JST)
    return dt


def parse_int_value(raw):
    s = _clean(raw)
    if not s:
        return None
    s = s.replace(",", "").replace("¥", "").replace("￥", "").replace("円", "").replace("＋", "+")
    m = re.search(r"-?\d+", s)
    if not m:
        return None
    try:
        return int(m.group(0))
    except ValueError:
        return None


def parse_kind(raw):
    s = _clean(raw)
    for code, ko, ja, needles in KIND_MAP:
        for needle in needles:
            if needle in s:
                return {"code": code, "ko": ko, "ja": ja}
    return None


def classify_region(text) -> str:
    s = _clean(text)
    low = s.lower()
    for key, words in _REGION_KEYWORDS:
        for w in words:
            if w.lower() in low:
                return key
    return "other"


def region_labels(key: str):
    ko, ja = REGION_LABELS.get(key, REGION_LABELS["other"])
    return ko, ja


# ------------------------------------------------------------------ handles/PII

def normalize_handle(raw):
    """'@foo' / 'foo' / X·Instagram URL → (handle_lower, platform_or_None) 또는 None."""
    s = _clean(raw)
    if not s:
        return None
    if re.search(r"https?://|www\.", s, re.I):
        try:
            url = s if re.match(r"https?://", s, re.I) else "https://" + s
            parsed = urllib.parse.urlparse(url)
            host = (parsed.hostname or "").lower()
            if host not in HANDLE_URL_HOSTS:
                return None
            path = parsed.path.strip("/")
            if not path:
                return None
            name = path.split("/")[0].lstrip("@")
            if not HANDLE_RE.match(name):
                return None
            return name.lower(), ("instagram" if "instagram" in host else "x")
        except Exception:
            return None
    name = s.lstrip("@").strip()
    if not HANDLE_RE.match(name):
        return None
    return name.lower(), None


def handle_links(handle_lower: str) -> dict:
    return {
        "x": "https://x.com/%s" % urllib.parse.quote(handle_lower, safe=""),
        "instagram": "https://www.instagram.com/%s/" % urllib.parse.quote(handle_lower, safe=""),
    }


def _nfkc(value) -> str:
    """PII 검사용 텍스트: 공백 정리 뒤 NFKC(전각→반각, 호환문자→기본문자)."""
    return unicodedata.normalize("NFKC", _clean(value))


def contact_violation(field: str, value: str):
    """전화번호·메일주소만 검사(NFKC 정규화 후). 위반이면 사유 문자열, 없으면 None."""
    s = _nfkc(value)
    if not s:
        return None
    if EMAIL_RE.search(s):
        return "%s:email" % field
    if PHONE_RE.search(s):
        return "%s:phone" % field
    return None


def pii_violation(field: str, value: str, allow_url: bool = False):
    """전화번호·메일주소·URL 검사. 위반이면 사유 문자열, 없으면 None."""
    bad = contact_violation(field, value)
    if bad:
        return bad
    s = _nfkc(value)
    if not s:
        return None
    if not allow_url and URL_RE.search(s):
        return "%s:url" % field
    return None


# -------------------------------------------------------------- verification

def verify_code_for_row(row_number: int) -> str:
    """시트 수식과 같은 1회용 인증 코드 (예: OSHISTE-7F3K2)."""
    n = (int(row_number) * 2654435761 + 971) % (36 ** 5)
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    out = []
    for _ in range(5):
        out.append(chars[n % 36])
        n //= 36
    return "OSHISTE-" + "".join(reversed(out))


POST_COLS = {
    "timestamp": ("타임스탬프", "timestamp"),
    "kind": ("種類",),
    "concert": ("公演名",),
    "event_date": ("公演日",),
    "venue": ("会場",),
    "qty": ("枚数",),
    "face": ("定価",),
    "price": ("譲渡価格",),
    "seat": ("席",),
    "handle": ("ハンドル",),
    "note": ("メモ",),
    "agree": ("同意",),
    "status": ("status",),
    "admin_note": ("admin_note",),
}

REPORT_COLS = {
    "timestamp": ("타임스탬프", "timestamp"),
    "post_id": ("対象",),
    "action": ("種類",),
    "reason": ("理由",),
    "reporter": ("通報者",),
}

SUB_COLS = {
    "timestamp": ("타임스탬프", "timestamp"),
    "team_ja": ("チーム名（日本語", "チーム名(日本語"),
    "team_ko": ("チーム名（韓国語", "チーム名(韓国語"),
    "official_x": ("公式X",),
    "official_site": ("公式サイト",),
    "region": ("活動拠点",),
    "event_name": ("公演名",),
    "event_dt": ("公演日時",),
    "venue": ("会場",),
    "ticket_info": ("チケット情報",),
    "ticket_url": ("チケット販売URL",),
    "source_url": ("出典URL",),
    "submitter": ("제보자",),
    "team_key": ("team_key",),
    "status": ("status",),
    "reviewed_at": ("reviewed_at",),
    "admin_note": ("admin_note",),
}

VERIFY_COLS = {
    "timestamp": ("타임스탬프", "timestamp"),
    "team": ("認証したいチーム名",),
    "badge_kind": ("認証の種類",),
    "handle": ("申請ハンドル",),
    "site": ("公式サイト",),
    "contact": ("連絡用",),
    "agree": ("同意",),
    "team_key": ("team_key",),
    "code": ("code",),
    "status": ("status",),
    "requested_at": ("requested_at",),
    "verified_at": ("verified_at",),
    "method": ("method",),
    "url": ("url",),
    "admin_note": ("admin_note",),
}


# 관리 열: 정확히 같은 헤더 이름만 허용한다(부분일치 금지).
# 예: admin 'url' 열이 없을 때 폼 질문 '公式サイト / 公式XのURL' 에 잘못 붙지 않게 한다.
ADMIN_EXACT_KEYS = frozenset({
    "status", "admin_note", "team_key", "code", "requested_at", "verified_at",
    "method", "url", "reviewed_at",
})

# 한국어 폼 응답 탭(ko_*)의 헤더. JA 탭과 같은 field 키로 매핑해 같은 검증 로직을 쓴다.
POST_COLS_KO = {
    "timestamp": ("타임스탬프", "timestamp"),
    "kind": ("종류",),
    "concert": ("공연명",),
    "event_date": ("공연일",),
    "venue": ("회장",),
    "qty": ("매수",),
    "face": ("정가",),
    "price": ("양도가",),
    "seat": ("좌석",),
    "handle": ("연락 핸들", "핸들"),
    "note": ("메모",),
    "agree": ("동의",),
    "status": ("status",),
    "admin_note": ("admin_note",),
}

REPORT_COLS_KO = {
    "timestamp": ("타임스탬프", "timestamp"),
    "post_id": ("대상 게시글 ID", "대상"),
    "action": ("종류",),
    "reason": ("사유",),
    "reporter": ("신고자",),
}

SUB_COLS_KO = {
    "timestamp": ("타임스탬프", "timestamp"),
    "team_ja": ("팀명(일본어", "팀명（일본어"),
    "team_ko": ("팀명(한국어", "팀명（한국어"),
    "official_x": ("공식 X",),
    "official_site": ("공식 사이트",),
    "region": ("활동 거점",),
    "event_name": ("공연명",),
    "event_dt": ("공연 일시",),
    "venue": ("회장",),
    "ticket_info": ("티켓 정보",),
    "ticket_url": ("티켓 판매 URL",),
    "source_url": ("출처 URL",),
    "submitter": ("제보자",),
    "team_key": ("team_key",),
    "status": ("status",),
    "reviewed_at": ("reviewed_at",),
    "admin_note": ("admin_note",),
}

VERIFY_COLS_KO = {
    "timestamp": ("타임스탬프", "timestamp"),
    "team": ("인증하려는 팀명",),
    "badge_kind": ("인증 종류",),
    "handle": ("신청 핸들",),
    "site": ("공식 사이트",),
    "contact": ("연락용",),
    "agree": ("동의",),
    "team_key": ("team_key",),
    "code": ("code",),
    "status": ("status",),
    "requested_at": ("requested_at",),
    "verified_at": ("verified_at",),
    "method": ("method",),
    "url": ("url",),
    "admin_note": ("admin_note",),
}

# 한국어 운영 표기 상태값(정확 일치).
VERIFY_APPROVED = frozenset({"確認済", "承認", "승인"})
SUBMISSION_APPLIED_EXACT = frozenset({"반영", "반영됨", "게시", "승인"})
SUBMISSION_HIDDEN_EXACT = frozenset({"비표시", "숨김", "거부", "제외"})


def find_columns(header, spec: dict, exact_only=None) -> dict:
    """헤더에서 열을 찾는다. {key: index}.

    관리 열(admin)은 응답 질문 제목과 헷갈리지 않게 **정확히 같은 이름**을 먼저 찾고,
    없을 때만 부분 문자열로 찾는다. `exact_only`(기본: ADMIN_EXACT_KEYS)에 든 키는
    정확 일치만 인정하며, 열이 없으면 매핑하지 않는다(안전한 미승인·빈 값 처리).
    """
    cols = {}
    heads = [str(h).strip() for h in (header or [])]
    if exact_only is None:
        exact_only = ADMIN_EXACT_KEYS
    for key, keywords in spec.items():
        found = None
        for kw in keywords:
            for i, h in enumerate(heads):
                if h.lower() == kw.lower():
                    found = i
                    break
            if found is not None:
                break
        if found is None and key not in exact_only:
            for kw in keywords:
                for i, h in enumerate(heads):
                    if kw.lower() in h.lower():
                        found = i
                        break
                if found is not None:
                    break
        if found is not None:
            cols[key] = found
    return cols


def _cell(row, cols, key):
    idx = cols.get(key)
    if idx is None or idx >= len(row):
        return ""
    return _clean(row[idx])


# --------------------------------------------------------------------- reports

def build_report_index(tab, ko_tab=None) -> dict:
    """reports(JA) + ko_reports(KO) 탭 → {post_id: {"report": n, "done": n, "unverified": n}}.

    - 通報/신고는 (post_id, 신고자 핸들) 조합이 유일할 때만 1건으로 센다(같은 신고자 도배 무효).
    - 신고자 핸들이 비었거나 형식이 틀리면 unverified 로만 세고 자동 숨김 트리거(report)에 넣지 않는다.
    - 取引完了/成立/거래 완료은 done 으로 세기만 한다. 자동 종료는 하지 않는다(운영자 status=成立 만 종료).
    """
    out = {}
    seen_reporters = {}
    for cur_tab, spec in ((tab, REPORT_COLS), (ko_tab, REPORT_COLS_KO)):
        if not cur_tab or not cur_tab.get("values"):
            continue
        cols = find_columns(cur_tab["values"][0], spec)
        if "post_id" not in cols:
            continue
        for row in cur_tab["values"][1:]:
            if not any(_clean(c) for c in row):
                continue
            raw_id = _cell(row, cols, "post_id")
            m = re.search(r"post-[0-9a-f]{6,12}", raw_id, re.I)
            if not m:
                continue
            pid = m.group(0).lower()
            action = _cell(row, cols, "action")
            reason = _cell(row, cols, "reason")
            rec = out.setdefault(pid, {"report": 0, "done": 0, "unverified": 0})
            if any(w in action for w in ("取引完了", "成立", "거래", "완료")):
                rec["done"] += 1
            elif any(w in action for w in ("通報", "신고")) or "通報" in reason or "신고" in reason:
                raw_reporter = _cell(row, cols, "reporter")
                parsed = normalize_handle(raw_reporter) if raw_reporter else None
                if not parsed:
                    rec["unverified"] += 1
                    continue
                reporter = parsed[0]
                seen = seen_reporters.setdefault(pid, set())
                if reporter in seen:
                    continue  # 같은 신고자의 중복 제출은 1건으로
                seen.add(reporter)
                rec["report"] += 1
    return out


# --------------------------------------------------------------- verifications

def build_verifications(tab, today: date, ko_tab=None):
    """verifications(JA) + ko_verifications(KO) 탭 → (badges_by_handle, badges_by_teamkey, pending, verified_rows).

    status: 빈칸/申請中 = pending, 確認済/承認/승인 = verified, 解除/非表示/비표시 = inactive.
    """
    badges_by_handle, badges_by_teamkey, pending, verified = {}, {}, [], []
    for cur_tab, spec in ((tab, VERIFY_COLS), (ko_tab, VERIFY_COLS_KO)):
        if not cur_tab or not cur_tab.get("values"):
            continue
        cols = find_columns(cur_tab["values"][0], spec)
        has_status = "status" in cols
        if not has_status:
            print("BOARD_VERIFY status column missing; no verification can be approved")
        for idx, row in enumerate(cur_tab["values"][1:], start=2):
            if not any(_clean(c) for c in row):
                continue
            team = _cell(row, cols, "team")
            raw_handle = _cell(row, cols, "handle")
            parsed = normalize_handle(raw_handle)
            handle = ("@" + parsed[0]) if parsed else _clean(raw_handle)
            badge_kind_raw = _cell(row, cols, "badge_kind")
            if "本人" in badge_kind_raw or "본인" in badge_kind_raw:
                badge = "本人"
            elif "公式" in badge_kind_raw or "공식" in badge_kind_raw:
                badge = "公式"
            else:
                badge = ""
            if not team or not parsed or not badge:
                print("BOARD_VERIFY skipped row=%d bad_fields=1" % idx)
                continue
            handle_lower = parsed[0]
            status_raw = _cell(row, cols, "status")  # status 열이 없으면 "" → 전부 대기(미승인)
            code_raw = _cell(row, cols, "code")
            code = code_raw if re.fullmatch(r"OSHISTE-[0-9A-Z]{5}", code_raw) else verify_code_for_row(idx)
            requested_dt = parse_datetime_value(_cell(row, cols, "timestamp"))
            requested_at = _cell(row, cols, "requested_at") or (requested_dt.strftime("%Y-%m-%d") if requested_dt else "")
            team_key = _cell(row, cols, "team_key") or team_key_of(team)
            base = {
                "handle": handle, "handleLower": handle_lower, "team": team, "teamKey": team_key,
                "badge": badge, "code": code, "requestedAt": requested_at,
                "site": _cell(row, cols, "site"),
            }
            if ("解除" in status_raw or "非表示" in status_raw or "却下" in status_raw
                    or any(w in status_raw for w in ("비표시", "해제", "거부", "숨김"))):
                continue
            if status_raw in VERIFY_APPROVED:  # 정확 일치만(공백 trim) — '確認中'·'確認' 부분일치 불인정
                verified_at = _cell(row, cols, "verified_at")
                method = _cell(row, cols, "method")
                url = _cell(row, cols, "url")
                rec = dict(base, verifiedAt=verified_at, method=method, url=url)
                badges_by_handle[handle_lower] = rec
                if team_key:
                    badges_by_teamkey[team_key] = rec
                verified.append({k: rec[k] for k in ("handle", "handleLower", "team", "teamKey", "badge")} |
                                {"verifiedAt": verified_at, "method": method, "url": url})
            else:
                # 빈칸 / 申請中 → 코드 조회용 대기 목록
                pending.append({k: base[k] for k in ("handle", "team", "badge", "code", "requestedAt")})
    pending.sort(key=lambda x: x.get("requestedAt") or "", reverse=True)
    return badges_by_handle, badges_by_teamkey, pending, verified


def team_key_of(name: str) -> str:
    norm = _norm_text(name)
    if not norm:
        return "team-" + hashlib.sha1(str(name).encode("utf-8")).hexdigest()[:8]
    return norm[:40]


# ----------------------------------------------------------------------- posts

def post_id_for(timestamp_raw: str, handle_lower: str, concert: str) -> str:
    """시트 행 번호와 무관하게 안정적인 게시글 ID."""
    raw = "%s|%s|%s" % (_clean(timestamp_raw), handle_lower, _clean(concert))
    return "post-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]


def evaluate_post_row(row, cols, *, cfg, today, reports, badges_by_handle, sheet_tz,
                      expire_days, report_hide_threshold):
    """게시글 한 행을 검증·정규화한다.

    반환: (post_dict | None, outcome)
      outcome ∈ {"ok","closed","rejected:<reason>","hidden:<why>"}
    """
    if not any(_clean(c) for c in row):
        return None, "empty"

    agree = _cell(row, cols, "agree")
    if not agree:
        return None, "rejected:no_agree"

    kind = parse_kind(_cell(row, cols, "kind"))
    if not kind:
        return None, "rejected:kind"

    concert = _cell(row, cols, "concert")[:120]
    venue = _cell(row, cols, "venue")[:100]
    seat = _cell(row, cols, "seat")[:80]
    note = _cell(row, cols, "note")[:200]
    if not concert or not venue:
        return None, "rejected:missing_fields"

    qty = parse_int_value(_cell(row, cols, "qty"))
    face = parse_int_value(_cell(row, cols, "face"))
    price = parse_int_value(_cell(row, cols, "price"))
    if qty is None or qty < 1 or face is None or price is None:
        return None, "rejected:number"
    if face < 0 or price < 0:
        return None, "rejected:number"

    # 정가 초과 양도 거부 — 가장 중요한 경계 (チケット不正転売禁止法)
    if price > face:
        return None, "rejected:over_face_price"
    if kind["code"] == "free" and price > 0:
        return None, "rejected:free_with_price"

    # 개인정보 검사: 무료 텍스트 필드에는 URL·메일·전화번호 금지
    for field, value in (("concert", concert), ("venue", venue), ("seat", seat), ("note", note)):
        bad = pii_violation(field, value)
        if bad:
            return None, "rejected:" + bad

    # 연락 핸들: 공개 SNS 핸들(@id) 또는 X/Instagram URL만 허용
    raw_handle = _cell(row, cols, "handle")
    parsed_handle = normalize_handle(raw_handle)
    if not parsed_handle:
        return None, "rejected:handle"
    handle_lower, platform = parsed_handle
    if pii_violation("handle", raw_handle, allow_url=True):
        return None, "rejected:handle"

    event_date = parse_date_value(_cell(row, cols, "event_date"))
    if not event_date:
        return None, "rejected:event_date"

    ts_raw = _cell(row, cols, "timestamp")
    created_dt = parse_datetime_value(ts_raw, sheet_tz)
    if created_dt is None:
        created_dt = datetime(today.year, today.month, today.day, tzinfo=JST)
    expires_on = (created_dt + timedelta(days=expire_days)).date()

    pid = post_id_for(ts_raw, handle_lower, concert)
    rep = reports.get(pid) or {}

    # 관리 열 status — 허용 값을 명시한다(부분일치 금지: '募集終了' 같은 오타를 모집중으로 오인하지 않게).
    admin_status = _cell(row, cols, "status")
    closed = False
    if admin_status:
        if admin_status in ADMIN_STATUS_CLOSED:
            closed = True
        elif admin_status in ADMIN_STATUS_ACTIVE:
            pass
        else:
            return None, "hidden:status:" + admin_status[:20]
    # 取引完了 신고는 무인증 폼에서 들어오므로 즉시 종료하지 않는다.
    # 운영자 확인 대기 플래그(pendingDoneCount)만 남기고, 종료는 운영자가 status=成立 로 바꿀 때만.
    pending_done = rep.get("done", 0)
    if rep.get("report", 0) >= report_hide_threshold:
        return None, "hidden:reports"

    if today > expires_on:
        return None, "hidden:expired"
    if event_date < today:
        return None, "hidden:past_event"

    badge = badges_by_handle.get(handle_lower)
    region = classify_region(venue)
    ko, ja = region_labels(region)
    post = {
        "id": pid,
        "createdAt": created_dt.strftime("%Y-%m-%d %H:%M"),
        "createdDate": created_dt.strftime("%Y-%m-%d"),
        "expiresAt": expires_on.isoformat(),
        "daysLeft": max(0, (expires_on - today).days),
        "kind": kind["code"],
        "kindKo": kind["ko"],
        "kindJa": kind["ja"],
        "concert": concert,
        "eventDate": event_date.isoformat(),
        "venue": venue,
        "region": region,
        "regionKo": ko,
        "regionJa": ja,
        "qty": qty,
        "face": face,
        "price": price,
        "seat": seat,
        "handle": "@" + handle_lower,
        "handlePlatform": platform or "x",
        "links": handle_links(handle_lower),
        "note": note,
        "status": "closed" if closed else "active",
        "reportCount": rep.get("report", 0),
        "pendingDoneCount": pending_done,
        "badge": badge["badge"] if badge else None,
        "badgeTeam": badge.get("team") if badge else None,
        "verifiedAt": badge.get("verifiedAt") if badge else None,
        "verifyMethod": badge.get("method") if badge else None,
        "verifyUrl": badge.get("url") if badge else None,
    }
    return post, ("closed" if closed else "ok")


def build_posts(tab, *, cfg, today, reports, badges_by_handle, sheet_tz="Asia/Tokyo", ko_tab=None):
    """posts(JA) + ko_posts(KO) 탭 전체 → (posts, stats)."""
    expire_days = config_int(cfg, "expire_days", DEFAULT_EXPIRE_DAYS)
    report_hide = config_int(cfg, "report_hide_threshold", DEFAULT_REPORT_HIDE)
    stats = {"rows": 0, "ok": 0, "closed": 0, "rejected": 0, "hidden": 0, "reasons": {}}
    posts = []
    required = ("timestamp", "kind", "concert", "event_date", "venue", "qty",
                "face", "price", "handle", "agree")
    for cur_tab, spec, label in ((tab, POST_COLS, "posts"), (ko_tab, POST_COLS_KO, "ko_posts")):
        if not cur_tab or not cur_tab.get("values"):
            continue
        cols = find_columns(cur_tab["values"][0], spec)
        missing = [k for k in required if k not in cols]
        if missing:
            raise BoardError("%s 헤더에서 열을 찾지 못했습니다: %s" % (label, ",".join(missing)))
        for row in cur_tab["values"][1:]:
            if not any(_clean(c) for c in row):
                continue
            stats["rows"] += 1
            post, outcome = evaluate_post_row(
                row, cols, cfg=cfg, today=today, reports=reports,
                badges_by_handle=badges_by_handle, sheet_tz=sheet_tz,
                expire_days=expire_days, report_hide_threshold=report_hide)
            if post is None:
                if outcome.startswith("rejected"):
                    stats["rejected"] += 1
                    stats["reasons"][outcome] = stats["reasons"].get(outcome, 0) + 1
                    print("BOARD_REJECTED %s" % outcome)
                elif outcome.startswith("hidden"):
                    stats["hidden"] += 1
                    stats["reasons"][outcome] = stats["reasons"].get(outcome, 0) + 1
                continue
            stats[outcome] = stats.get(outcome, 0) + 1
            posts.append(post)

    # 정렬: 募集中 먼저 → 인증 배지 글 상단 우대 → 공연일 빠른 순 → 최신 글 먼저(안정 정렬 2패스).
    posts.sort(key=lambda p: p.get("createdAt") or "", reverse=True)
    posts.sort(key=lambda p: (0 if p["status"] == "active" else 1,
                              0 if p.get("badge") else 1,
                              p["eventDate"]))
    return posts, stats


# ----------------------------------------------------------------- submissions

def parse_event_datetime(raw):
    """제보의 '公演日時' 자유 텍스트에서 (date, 'HH:MM' or '') 추출."""
    s = _clean(raw)
    if not s:
        return None, ""
    d = parse_date_value(s)
    if not d:
        # '2027年1月15日 19:00' 등은 parse_date_value 의 \D+ 가 처리
        m = re.search(r"(\d{4})\D+(\d{1,2})\D+(\d{1,2})", s)
        if not m:
            return None, ""
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None, ""
    tm = re.search(r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)", s)
    hhmm = ""
    if tm and 0 <= int(tm.group(1)) <= 23 and 0 <= int(tm.group(2)) <= 59:
        hhmm = "%02d:%s" % (int(tm.group(1)), tm.group(2))
    return d, hhmm


def _is_http_url(value: str) -> bool:
    s = _clean(value)
    if not re.match(r"^https?://", s, re.I):
        return False
    host = urllib.parse.urlparse(s).hostname or ""
    return bool(re.search(r"\.[A-Za-z]{2,}$", host))


def build_user_documents(sub_tab, *, today, badges_by_handle, badges_by_teamkey, ko_sub_tab=None):
    """submissions + ko_submissions(反映済/반영만) → (events_doc, teams_doc, stats).

    - 反映済 상태인 행만 반영한다. 新着·빈칸·非表示는 절대 자동 반영하지 않는다.
    - 같은 team_key + 같은 날짜의 제보는 한 공연으로 병합(빈 필드만 채움).
    - 팀 마스터에는 反映済 제보의 공식 X·사이트·YouTube 등을 모으고,
      verifications 確認済 배지를 team_key(또는 공식X 핸들)로 매칭해 붙인다.
    """
    now = datetime.now(JST)
    stats = {"rows": 0, "applied": 0, "pending": 0, "hidden": 0, "skipped": 0,
             "events": 0, "teams": 0, "merged_events": 0}
    teams = {}
    events = []

    def blank_team(key, name_ja):
        return {
            "key": key, "nameJa": name_ja, "nameKo": "", "officialX": "", "officialXUrl": "",
            "officialSite": "", "youtube": "", "region": "", "regionKo": "", "regionJa": "",
            "badge": None, "verifiedAt": None, "verifyMethod": None, "verifyUrl": None,
            "sourceUrl": "", "sources": [], "updatedAt": today.isoformat(),
        }

    def merge_team(rec, row, cols):
        for field, colkey in (("nameKo", "team_ko"), ("officialX", "official_x"),
                              ("officialSite", "official_site"), ("region", "region")):
            v = _cell(row, cols, colkey)
            if v and not rec.get(field):
                rec[field] = v[:200]
        # 公式サイト / YouTube 칸에 YouTube URL 이 있으면 youtube 에도 남긴다
        site = rec.get("officialSite") or ""
        if site and ("youtube.com" in site or "youtu.be" in site) and not rec.get("youtube"):
            rec["youtube"] = site
        if rec.get("officialX"):
            parsed = normalize_handle(rec["officialX"])
            if parsed:
                rec["officialXUrl"] = ("https://www.instagram.com/%s/" % parsed[0]
                                       if parsed[1] == "instagram" else "https://x.com/%s" % parsed[0])
                if parsed[0] not in rec["sources"]:
                    rec["sources"].append(parsed[0])
        # 활동 거점 셀의 라벨(大阪·東京 등)로 판정
        region = classify_region(rec.get("region") or "")
        if region == "other":
            region = classify_region(rec.get("nameJa") or "")
        rec["region"] = region
        rec["regionKo"], rec["regionJa"] = region_labels(region)

    for cur_tab, spec in ((sub_tab, SUB_COLS), (ko_sub_tab, SUB_COLS_KO)):
        if not cur_tab or not cur_tab.get("values"):
            continue
        cols = find_columns(cur_tab["values"][0], spec)
        for idx, row in enumerate(cur_tab["values"][1:], start=2):
            if not any(_clean(c) for c in row):
                continue
            stats["rows"] += 1
            status = _cell(row, cols, "status")
            if "非表示" in status or status in SUBMISSION_HIDDEN_EXACT:
                stats["hidden"] += 1
                continue
            if "反映済" not in status and status not in SUBMISSION_APPLIED_EXACT:
                stats["pending"] += 1
                continue
            stats["applied"] += 1
            team_ja = _cell(row, cols, "team_ja")[:120]
            team_ko = _cell(row, cols, "team_ko")[:120]
            if not team_ja:
                stats["skipped"] += 1
                print("BOARD_SUBMISSION skipped row=%d no_team_name" % idx)
                continue
            source_url = _cell(row, cols, "source_url")
            if not _is_http_url(source_url):
                stats["skipped"] += 1
                print("BOARD_SUBMISSION skipped row=%d bad_source_url" % idx)
                continue
            key = _cell(row, cols, "team_key") or team_key_of(team_ja)
            rec = teams.get(key)
            if rec is None:
                rec = blank_team(key, team_ja)
                teams[key] = rec
            if team_ko and not rec.get("nameKo"):
                rec["nameKo"] = team_ko
            merge_team(rec, row, cols)
            if source_url not in rec["sources"]:
                rec["sources"].append(source_url)
            if not rec.get("sourceUrl"):
                rec["sourceUrl"] = source_url

            # 배지 매칭: 공식X 핸들 또는 team_key
            badge = None
            if rec.get("officialX"):
                parsed = normalize_handle(rec["officialX"])
                if parsed:
                    badge = badges_by_handle.get(parsed[0])
            if badge is None:
                badge = badges_by_teamkey.get(key)
            if badge:
                rec["badge"] = badge["badge"]
                rec["verifiedAt"] = badge.get("verifiedAt")
                rec["verifyMethod"] = badge.get("method")
                rec["verifyUrl"] = badge.get("url")

            # 공연 일정
            ev_name = _cell(row, cols, "event_name")[:160]
            ev_date, ev_time = parse_event_datetime(_cell(row, cols, "event_dt"))
            venue = _cell(row, cols, "venue")[:100]
            ticket_url = _cell(row, cols, "ticket_url")
            submitter_raw = _cell(row, cols, "submitter")
            sub_parsed = normalize_handle(submitter_raw) if submitter_raw else None
            submitter = ("@" + sub_parsed[0]) if sub_parsed else ""
            sub_badge = badges_by_handle.get(sub_parsed[0]) if sub_parsed else None
            if ev_name and ev_date:
                new_ev = {
                    "id": "user-" + hashlib.sha1(
                        ("%s|%s|%s" % (key, ev_date.isoformat(), _norm_text(ev_name))).encode("utf-8")
                    ).hexdigest()[:8],
                    "date": ev_date.isoformat(),
                    "time": ev_time,
                    "name": ev_name,
                    "venue": venue,
                    "region": classify_region(venue or rec.get("region") or ""),
                    "teamKey": key,
                    "team": {"nameJa": team_ja, "nameKo": team_ko or rec.get("nameKo", "")},
                    "ticketInfo": _cell(row, cols, "ticket_info")[:200],
                    "ticketUrl": ticket_url if _is_http_url(ticket_url) else "",
                    "sourceUrl": source_url,
                    "sourceUrls": [source_url],
                    "submitterHandle": submitter,
                    "badge": (sub_badge["badge"] if sub_badge else None) or rec.get("badge"),
                    "badgeTeam": rec.get("badge"),
                    "createdAt": today.isoformat(),
                }
                # 중복 병합: 같은 팀 + 같은 날짜 + 비슷한 공연명
                merged = False
                for old in events:
                    if old["teamKey"] == key and old["date"] == new_ev["date"]:
                        a, b = _norm_text(old["name"]), _norm_text(new_ev["name"])
                        if a == b or (a and b and (a in b or b in a)):
                            for f in ("time", "venue", "ticketInfo", "ticketUrl"):
                                if not old.get(f) and new_ev.get(f):
                                    old[f] = new_ev[f]
                            if source_url not in old["sourceUrls"]:
                                old["sourceUrls"].append(source_url)
                            if not old.get("submitterHandle") and new_ev.get("submitterHandle"):
                                old["submitterHandle"] = new_ev["submitterHandle"]
                            if not old.get("badge") and new_ev.get("badge"):
                                old["badge"] = new_ev["badge"]
                            if not old.get("badgeTeam") and new_ev.get("badgeTeam"):
                                old["badgeTeam"] = new_ev["badgeTeam"]
                            stats["merged_events"] += 1
                            merged = True
                            break
                if not merged:
                    events.append(new_ev)

    # 인증만 있고 제보는 없는 팀도 마스터에 넣는다(공식 링크 + 배지)
    for key, badge in badges_by_teamkey.items():
        if key in teams:
            continue
        rec = blank_team(key, badge.get("team") or key)
        handle_lower = badge.get("handleLower") or ""
        rec["officialX"] = badge.get("handle") or ""
        if handle_lower:
            rec["officialXUrl"] = "https://x.com/%s" % handle_lower
        rec["site_url_hint"] = badge.get("url") or ""
        rec["badge"] = badge["badge"]
        rec["verifiedAt"] = badge.get("verifiedAt")
        rec["verifyMethod"] = badge.get("method")
        rec["verifyUrl"] = badge.get("url")
        rec["region"] = classify_region(rec.get("nameJa") or "")
        rec["regionKo"], rec["regionJa"] = region_labels(rec["region"])
        teams[key] = rec

    team_list = sorted(teams.values(), key=lambda t: (
        0 if t.get("badge") else 1, 0 if any(e["teamKey"] == t["key"] for e in events) else 1,
        t.get("nameJa") or t["key"]))
    for t in team_list:
        if "site_url_hint" in t:
            # 내부 힌트는 공개 JSON에 내보내지 않는다
            t.pop("site_url_hint", None)
    events.sort(key=lambda e: (e["date"], e["name"]))
    stats["events"] = len(events)
    stats["teams"] = len(team_list)

    generated = now.isoformat(timespec="seconds")
    events_doc = {
        "schema": 1,
        "generatedAt": generated,
        "source": "fan submissions (status=反映済 only) — 사람이 확인한 제보만 반영",
        "count": len(events),
        "events": events,
    }
    teams_doc = {
        "schema": 1,
        "generatedAt": generated,
        "source": "fan submissions (status=反映済) + verifications (status=確認済)",
        "count": len(team_list),
        "teams": team_list,
    }
    return events_doc, teams_doc, stats


# ------------------------------------------------------------------ board.json

def build_board_document(*, posts, stats, teams_doc, events_doc, pending_verifications, verified_rows,
                         cfg, now: datetime, input_hash: str):
    forms = {
        "post": cfg.get("board_form_url", ""),
        "submission": cfg.get("submission_form_url", ""),
        "verify": cfg.get("verify_form_url", ""),
        "report": cfg.get("report_form_url", ""),
        "reportEntryPostId": cfg.get("report_entry_post_id", ""),
        # 한국어(KO) 폼 URL — config 탭의 *_ko 키. 없으면 빈 문자열(사이트는 기본값으로 대체).
        "postKo": cfg.get("board_form_url_ko", ""),
        "submissionKo": cfg.get("submission_form_url_ko", ""),
        "verifyKo": cfg.get("verify_form_url_ko", ""),
        "reportKo": cfg.get("report_form_url_ko", ""),
        "reportEntryPostIdKo": cfg.get("report_entry_post_id_ko", ""),
    }
    active = [p for p in posts if p["status"] == "active"]
    closed = [p for p in posts if p["status"] == "closed"]
    doc = {
        "schema": 1,
        "generatedAt": now.isoformat(timespec="seconds"),
        "today": now.date().isoformat(),
        "inputHash": input_hash,
        "meta": {
            "expireDays": config_int(cfg, "expire_days", DEFAULT_EXPIRE_DAYS),
            "reportHideThreshold": config_int(cfg, "report_hide_threshold", DEFAULT_REPORT_HIDE),
            "counts": {
                "active": len(active), "closed": len(closed),
                "teams": teams_doc.get("count", 0), "events": events_doc.get("count", 0),
                "verified": len(verified_rows), "pendingVerifications": len(pending_verifications),
            },
            "forms": forms,
            "links": {
                "board": cfg.get("board_url") or DEFAULT_BOARD_URL,
                "site": cfg.get("site_url") or DEFAULT_SITE_URL,
            },
            "postStats": {k: v for k, v in stats.items() if k != "reasons"},
        },
        "posts": posts,
        "teams": teams_doc.get("teams", []),
        "events": events_doc.get("events", []),
        "badges": [
            {"handle": r.get("handle"), "team": r.get("team"), "badge": r.get("badge"),
             "verifiedAt": r.get("verifiedAt") or "", "method": r.get("method") or "",
             "url": r.get("url") or ""}
            for r in verified_rows
        ],
        "verifications": pending_verifications,
    }
    return doc


def build_all(workbook: dict, *, today: date) -> dict:
    """워크북(탭 값들) → 문서 묶음. 파일 쓰기 없음 (테스트·DRY_RUN 공용)."""
    now = datetime.now(JST)
    tables = detect_tables(workbook)
    cfg = parse_config(tables.get("config"))
    sheet_tz = workbook.get("timezone") or "Asia/Tokyo"
    reports = build_report_index(tables.get("reports"), tables.get("ko_reports"))
    badges_by_handle, badges_by_teamkey, pending, verified_rows = build_verifications(
        tables.get("verifications"), today, ko_tab=tables.get("ko_verifications"))
    posts, stats = build_posts(
        tables.get("posts"), cfg=cfg, today=today, reports=reports,
        badges_by_handle=badges_by_handle, sheet_tz=sheet_tz, ko_tab=tables.get("ko_posts"))
    events_doc, teams_doc, sub_stats = build_user_documents(
        tables.get("submissions"), today=today,
        badges_by_handle=badges_by_handle, badges_by_teamkey=badges_by_teamkey,
        ko_sub_tab=tables.get("ko_submissions"))
    board_doc = build_board_document(
        posts=posts, stats=stats, teams_doc=teams_doc, events_doc=events_doc,
        pending_verifications=pending, verified_rows=verified_rows,
        cfg=cfg, now=now, input_hash=inputs_hash())
    board_doc["postStats"] = dict(stats)
    board_doc["submissionStats"] = sub_stats
    board_doc["meta"]["postStats"] = {k: v for k, v in stats.items() if k != "reasons"}
    return {
        "board_doc": board_doc,
        "events_doc": events_doc,
        "teams_doc": teams_doc,
        "stats": stats,
        "submission_stats": sub_stats,
        "tables_present": {k: bool(v) for k, v in tables.items()},
    }


# ------------------------------------------------------------------------ main

def inputs_hash() -> str:
    digest = hashlib.sha256()
    for path in (SELF_PATH, APPLY_PATH):
        try:
            with open(path, "rb") as fh:
                digest.update(fh.read())
        except OSError:
            pass
    return digest.hexdigest()[:16]


def write_if_changed(path: str, content: str) -> bool:
    try:
        with open(path, encoding="utf-8") as fh:
            if fh.read() == content:
                return False
    except FileNotFoundError:
        pass
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(content)
    os.replace(tmp, path)
    return True


def _gate_age_minutes(now: datetime):
    try:
        with open(BOARD_JSON, encoding="utf-8") as fh:
            doc = json.load(fh)
        prev = datetime.fromisoformat(doc.get("generatedAt") or "")
        if prev.tzinfo is None:
            prev = prev.replace(tzinfo=JST)
        return (now - prev).total_seconds() / 60.0, doc.get("inputHash")
    except Exception:
        return None, None


def main(argv=None) -> int:
    try:
        now = datetime.now(JST)
        today = now.date()
        dry = os.environ.get("DRY_RUN", "") == "1"
        cur_hash = inputs_hash()
        try:
            gate = int(os.environ.get("BOARD_GATE_MINUTES", "4"))
        except ValueError:
            gate = 4
        if gate > 0 and not dry and os.environ.get("BOARD_FORCE", "") != "1":
            age, prev_hash = _gate_age_minutes(now)
            if age is not None and 0 <= age < gate and prev_hash == cur_hash:
                print("BOARD deferred gate age=%.1f min (< %d)" % (age, gate))
                return 0
            if age is not None and prev_hash != cur_hash:
                print("BOARD gate bypass: inputs changed")

        sa_raw = os.environ.get("GOOGLE_SA_JSON", "").strip()
        if not sa_raw:
            print("BOARD skip: GOOGLE_SA_JSON empty")
            return 0
        try:
            sa_info = json.loads(sa_raw)
        except Exception:
            raise BoardError("GOOGLE_SA_JSON is not valid JSON")
        sheet_id = os.environ.get("BOARD_SHEET_ID", "").strip() or SHEET_ID_DEFAULT
        token = get_sa_token(sa_info)
        workbook = fetch_workbook(token, sheet_id)

        out = build_all(workbook, today=today)
        board_doc = out["board_doc"]
        # generatedAt 이 매번 달라지면 커밋이 매 실행마다 생긴다 — 내용이 같으면 이전 시각을 유지.
        prev_doc = None
        try:
            with open(BOARD_JSON, encoding="utf-8") as fh:
                prev_doc = json.load(fh)
        except Exception:
            pass
        for doc, path in ((board_doc, BOARD_JSON), (out["events_doc"], USER_EVENTS_JSON),
                          (out["teams_doc"], TEAMS_JSON)):
            body = json.loads(json.dumps(doc, ensure_ascii=False))
            body.pop("generatedAt", None)
            prev = None
            try:
                with open(path, encoding="utf-8") as fh:
                    prev = json.load(fh)
            except Exception:
                prev = None
            if prev is not None:
                prev_body = json.loads(json.dumps(prev, ensure_ascii=False))
                prev_body.pop("generatedAt", None)
                if prev_body == body and prev.get("generatedAt"):
                    doc["generatedAt"] = prev["generatedAt"]

        texts = {
            BOARD_JSON: json.dumps(board_doc, ensure_ascii=False, indent=1) + "\n",
            USER_EVENTS_JSON: json.dumps(out["events_doc"], ensure_ascii=False, indent=1) + "\n",
            TEAMS_JSON: json.dumps(out["teams_doc"], ensure_ascii=False, indent=1) + "\n",
        }
        stats = out["stats"]
        sub_stats = out["submission_stats"]
        counts = board_doc["meta"]["counts"]
        print("BOARD tabs=%s posts=%d active=%d closed=%d rejected=%d hidden=%d teams=%d events=%d "
              "badges=%d pending_verify=%d submissions(applied=%d pending=%d skipped=%d merged=%d)" % (
                  ",".join("%s:%s" % (k, "1" if v else "0") for k, v in out["tables_present"].items()),
                  stats["rows"], counts["active"], counts["closed"], stats["rejected"], stats["hidden"],
                  counts["teams"], counts["events"], counts["verified"],
                  counts["pendingVerifications"], sub_stats["applied"], sub_stats["pending"],
                  sub_stats["skipped"], sub_stats["merged_events"]))
        if dry:
            print("DRY_RUN: files not written")
            return 0
        wrote = [write_if_changed(path, text) for path, text in texts.items()]
        print("BOARD_FILES board=%s events=%s teams=%s" % tuple("changed" if w else "same" for w in wrote))
        return 0
    except BoardError as exc:
        print("FAIL " + str(exc)[:300])
        return 2
    except Exception as exc:  # noqa: BLE001
        print("FAIL unexpected %s: %s" % (type(exc).__name__, str(exc)[:240]))
        return 2


if __name__ == "__main__":
    sys.exit(main())
