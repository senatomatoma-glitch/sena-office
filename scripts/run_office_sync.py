import base64
import copy
import calendar
import hashlib
import json
import os
import re
import ssl
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from form_regions import REGION_META, classify as classify_form_region
from office_airbnb_core import NOOK_ROOMS, _pct, _month_key_shift, _room_no, _month_room_split, _nook_calendar, _num, _ops_who, audit_reservation_ledger, ledger_header_matches, ledger_room, ledger_status, audit_payment_totals
from office_queue_proof import queue_proof, panel_proof, digest as queue_digest
from office_source_audit import (IncompleteBatch, read_core_batch, core_row_counts,
                                 archive_projection, briefing_projection,
                                 normalize_queue_rows, normalize_deadline)
from office_source_health import summarize_source_health, retain_business_snapshots
from office_bundle import bundle_html, extract_published_envelope, is_split_ready, render_ciphertext
from office_homecare_core import (_parse_num, _hc_key, _hc_shift_key, _hc_num, _hc_label,
                                  HOMECARE_LEFT_TAB, HOMECARE_BILL_TAB,
                                  HOMECARE_MONTH_TAB, HOMECARE_USERS_TAB)
import office_homecare_core
from office_cleaning_finance import PAY_COST_TABS, PAY_EXCLUDE
import office_cleaning_finance
import office_real_estate_core
from office_real_estate_core import (
    MANAGED_TAB, MANAGED_MIN, RE_REGION_TO_META, RE_STAGES,
    RE_CONV_WON, RE_CONV_LOST, RE_CONV_REGIONS, RE_CONV_ETC,
    RE_CONV_MONTHS, RE_CONV_YEARS, RE_CONV_SKIP,
    RE_REV_MONTHS, RE_REV_QUARTERS, RE_REV_YEARS,
    _fy_key, _re_stage_code, _re_staff_name, _re_region_key, _re_outcome,
    _re_conv_block, _re_staff_conversion, _re_fy,
    _re_quarter_no, _re_rev_periods
)

JST = timezone(timedelta(hours=9))
SHEET_ID = "1SeFUu817K96pCsE09HBarA3hZvBmfAj7-ctClxrGkrE"
CLEAN_SHEET_ID = "1Il9HtzngOYvzyrxZjNh_YpQbgZnfFFV9-GUnAzJP-Ic"
# 給料計算(클리닝·Clearning) new — 교통비·리더 수당·급료가 행별로 쌓이는 급여 시트.
PAY_SHEET_ID = "1_lCmZflxMYDSYAREvxZa9Sh4adSGW8ytYtavV-6Wy-E"
MINT_SHEET_ID = "15lJkLS9j1SSLfpUUNmgSrEA0iWLIjUMDLnlAXzCV9Ys"
REAL_ESTATE_SHEET_ID = "1X1kNWvJAXbkC2oIJ5U_QiYjGVSVK0JszsGwiLxg8ymM"
# 介護グループ　管理シート — 🏥 방문개호사업부(訪問介護) 탭의 원천. 링크 공유(writer)라 서비스 계정으로 읽는다.
HOMECARE_SHEET_ID = "1kGX_ZK9QYhZk90ThHKWKoGnAeHiegWCBf6FU_PnTp7k"
# 2026-12-09 시트 개편: 訪問売上 탭이 없어지고 집계 3탭(統計照合·請求データ·月別集計)으로 나뉘었다.
FORM_TAB = "설문지 응답 시트3"
CLEAN_TABS = [
    # end 를 두지 않고 날짜 열(B) 끝까지 훑는다 — 시트에 적힌 모든 날짜를 불러오기 위해.
    {"tab": "shiwa", "start": 98},
    {"tab": "safe", "start": 2},
    {"tab": "OOKINI", "start": 2},
]
KOR_DOW = ["월", "화", "수", "목", "금", "토", "일"]
# 담당(D열)이 비어 있는 호실을 달력 방 수에 넣을 때 쓰는 이름. 급여·휴무 계산에는 넣지 않는다.
UNASSIGNED = "미배정"
REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX_HTML = os.path.join(REPO_DIR, "index.html")
ENC_JS_FILE = os.path.join(REPO_DIR, "assets", "office-enc.js")
HASH_FILE = os.path.join(REPO_DIR, ".office_sync_hash")
STATE_FILE = os.path.join(REPO_DIR, ".office_sync_state.json")
# 사업부별 매출 변동 알림의 이전 기준값(정본: 사무실 탭 💰 사업부별 매출 카드).
REVENUE_STATE_FILE = os.path.join(REPO_DIR, "data", "revenue_state.json")
REVENUE_BUSINESSES = ("부동산", "숙박", "청소", "개호")
OFFICE_URL = "https://senatomatoma-glitch.github.io/sena-office/"


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def get_google_token(sa_info: dict) -> str:
    now = int(time.time())
    header = b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claim = b64url(json.dumps({
        "iss": sa_info["client_email"],
        "scope": "https://www.googleapis.com/auth/spreadsheets.readonly",
        "aud": "https://oauth2.googleapis.com/token",
        "exp": now + 3600,
        "iat": now,
    }).encode())
    signing_input = f"{header}.{claim}".encode("ascii")
    priv_key = serialization.load_pem_private_key(sa_info["private_key"].encode("utf-8"), password=None)
    sig = priv_key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    jwt_token = f"{header}.{claim}.{b64url(sig)}"

    body = urllib.parse.urlencode({
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": jwt_token,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))["access_token"]


def _shared_read_retry_delay(exc: Exception):
    """Retry only a transient shared read once; honor short Retry-After values."""
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code not in (429, 500, 502, 503, 504):
            return None
        retry_after = (exc.headers or {}).get("Retry-After", "").strip()
        if retry_after:
            if not retry_after.isascii() or not retry_after.isdigit():
                return None
            delay = int(retry_after)
            return delay if delay <= 5 else None
        return 1
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    return 1 if isinstance(reason, (TimeoutError, ConnectionError, ssl.SSLError)) else None


SHEETS_METRICS = {"requests": 0, "retries": 0, "failures": 0}


def _sheets_get(url: str, token: str, timeout: int = 25) -> dict:
    """Sheets 읽기 한 번. 429·5xx·일시 끊김만 짧은 백오프로 한 번 더 시도한다.

    쿼터(429)가 분당 한도라 잠깐 뒤 풀리는 경우가 많아, 실패를 그대로 올리는 대신
    한 번만 기다렸다 다시 읽는다. 재시도는 2회까지이고, 그 밖의 오류(권한·없는 범위)는
    바로 올려 보내 호출부가 지금처럼 탭별 오류를 표시하게 한다.
    """
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    for attempt in range(2):
        SHEETS_METRICS["requests"] += 1
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            delay = _shared_read_retry_delay(exc) if attempt == 0 else None
            if delay is None:
                SHEETS_METRICS["failures"] += 1
                raise
            SHEETS_METRICS["retries"] += 1
            print("SHEETS_RETRY", type(exc).__name__, getattr(exc, "code", ""))
            time.sleep(delay)
    raise RuntimeError("Sheets read retry loop ended unexpectedly")


def fetch_range(token: str, a1_range: str, sheet_id: str = SHEET_ID, render: str = "") -> list:
    url = (
        f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}/values/"
        + urllib.parse.quote(a1_range, safe="!:")
    )
    if render:
        # 매출처럼 금액을 그대로 합산할 때는 UNFORMATTED_VALUE로 읽는다.
        # 기본(FORMATTED_VALUE)은 셀 서식대로 "¥1,838"처럼 반올림된 문자열을 주므로
        # ¥1,837.5 같은 실제 단가가 0.5씩 부풀려진다.
        url += "?valueRenderOption=" + urllib.parse.quote(render, safe="")
    values = _sheets_get(url, token).get("values", [])
    return checked_rows(values)


def fetch_ranges(token: str, a1_ranges: list, sheet_id: str = SHEET_ID, render: str = "") -> list:
    """같은 파일·표시 형식의 필수 범위를 한 요청으로 읽고 요청 순서대로 돌려준다."""
    if not a1_ranges:
        return []
    params = [("ranges", rng) for rng in a1_ranges]
    if render:
        params.append(("valueRenderOption", render))
    url = (
        f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}/values:batchGet?"
        + urllib.parse.urlencode(params)
    )
    try:
        batch = _sheets_get(url, token)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise IncompleteBatch("Invalid Sheets batch encoding") from None
    value_ranges = batch.get("valueRanges") if isinstance(batch, dict) else None
    if (not isinstance(value_ranges, list) or len(value_ranges) != len(a1_ranges)
            or any(not isinstance(item, dict) or not isinstance(item.get("values", []), list)
                   for item in value_ranges)):
        raise IncompleteBatch("Incomplete Sheets batch response")
    return [checked_rows(item.get("values", [])) for item in value_ranges]


def checked_rows(rows):
    """Open-ended bounded-column reads cannot silently truncate at a fixed row.
    Reject unreasonable responses explicitly rather than publish partial data.
    """
    if not isinstance(rows, list) or len(rows) > 50000:
        raise RuntimeError("SHEETS_RANGE_TOO_LARGE_OR_INVALID")
    return rows


def fetch_ranges_grouped(token: str, a1_ranges: list, sheet_id: str = SHEET_ID, render: str = "") -> list:
    """여러 범위를 batchGet 한 번으로 읽고, 실패하면 범위별로 나눠 오류를 붙인다.

    돌려주는 값은 요청 순서를 지키는 [(rows, error), ...] 다.
    - 성공: [(rows, None), ...]
    - 한 탭이 사라지거나 권한이 없어 batch 전체가 400을 내도, 범위별로 다시 읽어
      어느 탭이 실패했는지 지금과 같은 문구로 남긴다(나머지 탭 값은 그대로 살린다).
    - 429·권한·서버·통신 오류는 범위별 호출로 증폭시키지 않는다.
    """
    if not a1_ranges:
        return []
    try:
        return [(rows, None) for rows in fetch_ranges(token, a1_ranges, sheet_id=sheet_id, render=render)]
    except Exception as batch_error:
        # A single invalid range (HTTP 400) is isolatable. Exhausted
        # quota, permission, server or transport errors affect the whole
        # request and must not trigger one more retry per range.
        # HTTPError inherits from URLError, so HTTP 400 must be classified
        # separately before checking transport errors.
        if isinstance(batch_error, urllib.error.HTTPError):
            shared_failure = batch_error.code != 400
        else:
            shared_failure = isinstance(batch_error, (urllib.error.URLError, TimeoutError,
                                                      ConnectionError, ssl.SSLError))
        if shared_failure:
            print("SHEETS_BATCH_UNAVAILABLE", type(batch_error).__name__,
                  getattr(batch_error, "code", ""))
            return [([], batch_error) for _ in a1_ranges]
        print("SHEETS_BATCH_FALLBACK", type(batch_error).__name__, getattr(batch_error, "code", ""))
        results = []
        for rng in a1_ranges:
            try:
                results.append((fetch_range(token, rng, sheet_id=sheet_id, render=render), None))
            except Exception as exc:
                results.append(([], exc))
        return results


def cell_date(value) -> str:
    """UNFORMATTED_VALUE 응답의 날짜를 'YYYY-MM-DD'로 맞춘다(시트 시리얼값·문자열 둘 다)."""
    if isinstance(value, (int, float)):
        try:
            return (datetime(1899, 12, 30) + timedelta(days=int(value))).strftime("%Y-%m-%d")
        except (ValueError, OverflowError):
            return ""
    return norm_date(value) or ""


def norm_date(value) -> str:
    """'2026. 11. 28' 같은 표기를 'YYYY-MM-DD'로 맞춘다."""
    m = re.match(r"^(\d{4})\D{1,2}(\d{1,2})\D{1,2}(\d{1,2})", str(value or "").strip())
    if not m:
        return None
    try:
        return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).strftime("%Y-%m-%d")
    except ValueError:
        return None


def norm_stamp(value) -> str:
    """'2026. 11. 29 08:00'·'11/29/2026 8:00' 류를 'YYYY-MM-DD HH:MM'으로 맞춘다(표기 메모는 보존)."""
    s = str(value or "").strip()
    if not s:
        return ""
    m = re.match(r"^(\d{4})\D{1,2}(\d{1,2})\D{1,2}(\d{1,2})(?:[ T]+(\d{1,2}):(\d{2}))?", s)
    if m:
        try:
            base = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).strftime("%Y-%m-%d")
        except ValueError:
            return s
        t = f"{int(m.group(4)):02d}:{m.group(5)}" if m.group(4) else ""
        rest = s[m.end():].strip()
        out = base + (f" {t}" if t else "")
        return out + (f" {rest}" if rest else "")
    m2 = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})(?:[ T]+(\d{1,2}):(\d{2}))?", s)
    if m2:
        try:
            base = datetime(int(m2.group(3)), int(m2.group(1)), int(m2.group(2))).strftime("%Y-%m-%d")
        except ValueError:
            return s
        return base + (f" {int(m2.group(4)):02d}:{m2.group(5)}" if m2.group(4) else "")
    return s


def clean_name(value) -> str:
    s = re.sub(r"\([^)]*\)|（[^）]*）", "", str(value or ""))
    return re.sub(r"\s+", " ", s).strip()


def clean_room(value) -> str:
    """호실명은 괄호 표기(1201(Two room) 등)를 살린다."""
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _mint_grid(token: str) -> list:
    """MINT('Schedule for MINT Clearning') 일정표 앞부분을 읽는다. 읽기 전용.

    1행: 날짜, 4행~: 스태프 이름(A열)과 날짜별 상태(All assigned / OK / Holiday).
    2행 숫자는 방 수가 아니라 그날 'OK' 인원 수(COUNTIF)라 방 수로 쓰지 않는다.
    날짜 열은 시트 끝(EQ열, 2027-01-06)까지 본다.
    """
    try:
        return fetch_range(token, "MINT!A1:EZ40", MINT_SHEET_ID)
    except Exception as e:
        print("MINT_ERR", e)
        return []


def _mint_schedule(rows: list) -> dict:
    """MINT 일정표 rows → {"dates": {날짜}, "roster": {날짜: [상태]}}."""
    out = {"dates": {}, "roster": {}}
    if len(rows) < 2:
        return out
    header = rows[0]
    col_of = {}
    for idx, cell in enumerate(header):
        d = norm_date(cell)
        if d:
            col_of[idx] = d
            out["dates"][d] = True
    for r in rows[3:]:
        if not (r and str(r[0]).strip()):
            continue
        name = clean_name(r[0])
        for idx, d in col_of.items():
            status = str(r[idx]).strip() if len(r) > idx else ""
            if status:
                out["roster"].setdefault(d, []).append({"name": name, "status": status})
    return out


def build_roster(token: str, dates: list) -> dict:
    """MINT 탭: 날짜별 스태프 배정 상태(All assigned / Holiday). 읽기 전용."""
    sched = _mint_schedule(_mint_grid(token))
    return {d: sched["roster"].get(d, []) for d in dates}


def build_cleaning(token: str, today: str, days_count: int = 7) -> dict:
    """시트에 적힌 모든 날짜의 청소 배정(호실·담당)을 제한 없이 읽는다. 시트는 읽기만 한다.

    - shiwa·safe·OOKINI: 날짜 열(B)을 시트 끝까지 훑어 호실·담당 상세가 있는 날짜를 모두 모은다.
      담당(D열)이 비어 있어도 호실이 있으면 '미배정'으로 방 수에 넣는다(급여·휴무 매칭에서는 제외).
    - MINT('Schedule for MINT Clearning'): 날짜별 스태프 상태(휴무·OK 등)를 읽는다.
      호실·담당 상세가 아직 없는 날짜는 MINT 일정표의 OK 인원(mint_ok)만 담는다.
    화면의 '오늘부터 7일 표'와 달력은 이 days 를 각자 걸러 쓴다(달력=방 수 > 0인 모든 날짜).
    기간·개수는 range 에 남겨 화면에서 안내 문구로 쓴다.
    days[].rooms 는 시트 행 순서 그대로의 방 줄({"room", "name", "leader"})이고,
    청소사업 탭의 '카톡 복사' 버튼이 이 순서로 한 줄에 한 방을 만든다(N열 Daily leader 표시 포함).
    """
    base_dt = datetime.strptime(today, "%Y-%m-%d")
    detail = {}   # date -> [staff entry]
    src = {}      # date -> {tab: 방 수}
    leader_rows = {}  # (date, 담당자) -> 데일리 리더 수당 합
    dates = set()
    seen = set()
    unassigned = {}     # (date, 호실) -> 그 행이 있던 탭 (담당 미정 호실)
    assigned_pairs = set()  # (date, 호실) — 담당이 잡힌 호실
    assigned_owner = {}     # (date, 호실) -> 담당자 (한 방은 한 사람만)
    leader_names = {}       # date -> {데일리 리더 이름} (N열 'Daily leader' 또는 P열 수당)
    leader_rooms = {}       # (date, 리더) -> 리더 표시가 붙은 호실
    # 시트에 적힌 그대로의 방 줄(호실·담당·리더)을 행 순서대로 모은다.
    # 화면의 '카톡 복사'가 이 순서를 그대로 쓴다(shiwa 정산 블록 먼저, 그다음 safe·OOKINI).
    room_rows = {}      # date -> [{"room", "name", "leader"}]
    # 날짜 열(B)은 탭 세 개를 batchGet 한 번으로 읽는다(429·속도). 상세 블록은 날짜 범위를 알아야
    # 읽을 수 있어 두 번째 묶음 요청으로 보낸다 — 개별 조회 6회가 2회가 된다.
    date_results = fetch_ranges_grouped(
        token, [f"{cfg['tab']}!B{cfg['start']}:B" for cfg in CLEAN_TABS], CLEAN_SHEET_ID)
    failed_tabs = set()
    blocks = []
    for cfg, (date_rows, date_err) in zip(CLEAN_TABS, date_results):
        tab = cfg["tab"]
        start = cfg["start"]
        if date_err is not None:
            failed_tabs.add(tab)
            print("CLEAN_DATES_ERR", tab, type(date_err).__name__)
            continue
        hits = [start + i for i, r in enumerate(date_rows) if r and norm_date(r[0])]
        if not hits:
            continue
        lo, hi = min(hits), max(hits)
        blocks.append((tab, f"{tab}!A{lo}:Q{hi}"))
    block_results = fetch_ranges_grouped(token, [rng for _, rng in blocks], CLEAN_SHEET_ID)
    for (tab, _block_range), (block, block_err) in zip(blocks, block_results):
        if block_err is not None:
            failed_tabs.add(tab)
            print("CLEAN_BLOCK_ERR", tab, type(block_err).__name__)
            continue
        for r in block:
            if len(r) < 2:
                continue
            nd = norm_date(r[1])
            if not nd:
                continue
            dates.add(nd)
            if len(r) < 4:
                continue
            room = clean_room(r[2])
            staff = clean_name(r[3])
            if not staff:
                # 담당(D열)이 아직 비어 있는 호실도 달력 방 수에는 넣는다('미배정').
                # 급여·리더 수당·휴무/OK 매칭에는 넣지 않으려고 여기서는 목록만 모아 둔다.
                if room:
                    unassigned.setdefault((nd, room), tab)
                    room_rows.setdefault(nd, []).append({"room": room, "name": "", "leader": False})
                continue
            # shiwa: F열 = 청소 단가(safe·OOKINI 중복 행은 0), P열 = 데일리 리더 수당.
            # N열('Daily leader')이 리더 표시의 정본이고, P열 수당은 그 금액이다.
            price = _parse_num(r[5]) if (tab == "shiwa" and len(r) > 5) else 0.0
            leader_allow = _parse_num(r[15]) if (tab == "shiwa" and len(r) > 15) else 0.0
            n_cell = str(r[13]).strip() if len(r) > 13 else ""
            if leader_allow > 0:
                # 리더 수당은 호실이 빈 '리더 전용 행'도 있어 방별 표와 섞지 않고 따로 모은다.
                lkey = (nd, staff)
                leader_rows[lkey] = leader_rows.get(lkey, 0.0) + leader_allow
            if "daily leader" in n_cell.lower() or leader_allow > 0:
                leader_names.setdefault(nd, set()).add(staff)
                if room:
                    leader_rooms.setdefault((nd, staff), room)
            if not room:
                continue
            key = (nd, room, staff)
            if key in seen:
                continue
            owner = assigned_owner.get((nd, room))
            if owner and owner != staff:
                # 같은 방이 다른 탭(safe·OOKINI)에서 다른 담당으로 한 번 더 적힌 날이 있다.
                # 방 목록은 한 방 = 한 줄이라, 먼저 읽는 shiwa(정산 정본) 쪽 담당을 남긴다.
                continue
            seen.add(key)
            assigned_owner[(nd, room)] = staff
            assigned_pairs.add((nd, room))
            room_rows.setdefault(nd, []).append({"room": room, "name": staff, "leader": False})
            src.setdefault(nd, {})
            src[nd][tab] = src[nd].get(tab, 0) + 1
            day_staff = detail.setdefault(nd, [])
            entry = next((s for s in day_staff if s["name"] == staff), None)
            if entry is None:
                entry = {"name": staff, "count": 0, "rooms": [], "units": 0, "charged": 0, "status": "", "warn": False}
                day_staff.append(entry)
            entry["rooms"].append(room)
            entry["count"] = len(entry["rooms"])
            # 급료용 실적은 shiwa 방만. F=0 행(별도 청구·중복)은 빼고, Two room은 2실로 센다.
            if tab == "shiwa" and price > 0:
                entry["units"] += 2 if ("two room" in room.lower() or price >= 3500) else 1
                # EVELYN 주급 계산용: F>0 행을 한 방씩(호실 수 그대로, Two room도 1방) 센다.
                entry["charged"] = entry.get("charged", 0) + 1

    # 담당이 비어 있던 호실은 '미배정' 한 줄로 묶어 방 수에 더한다.
    # 같은 날 같은 호실이 다른 탭에서 담당과 함께 잡혔으면 두 번 세지 않는다.
    # units·charged·리더 수당은 0으로 두어 급여 계산에 끼지 않게 한다.
    for (nd, room), tab in sorted(unassigned.items()):
        if (nd, room) in assigned_pairs:
            continue
        src.setdefault(nd, {})
        src[nd][tab] = src[nd].get(tab, 0) + 1
        day_staff = detail.setdefault(nd, [])
        entry = next((s for s in day_staff if s["name"] == UNASSIGNED), None)
        if entry is None:
            entry = {"name": UNASSIGNED, "count": 0, "rooms": [], "units": 0, "charged": 0, "status": "", "warn": False}
            day_staff.append(entry)
        entry["rooms"].append(room)
        entry["count"] = len(entry["rooms"])

    # 방 줄 정리: 담당이 잡힌 호실의 빈 줄(다른 탭의 미배정 행)은 빼고, 같은 호실은 한 번만 남긴다.
    # (같은 방이 두 탭에 서로 다른 담당으로 적힌 경우는 위에서 먼저 읽은 shiwa 쪽만 담았다.)
    for nd, rows in list(room_rows.items()):
        out, seen_rooms = [], set()
        for row in rows:
            room = row["room"]
            if room in seen_rooms:
                continue
            if not row["name"] and (nd, room) in assigned_pairs:
                continue    # 다른 탭에서 담당이 잡힌 호실
            seen_rooms.add(room)
            out.append(row)
        # 데일리 리더 표시: 시트에서 리더 표시가 붙은 바로 그 방 줄에 단다.
        # 그날 호실 없이 리더 수당만 받는 사람은 이름만 있는 줄을 따로 남긴다(누가 리더인지 보이게).
        for name in sorted(leader_names.get(nd, ())):
            want = leader_rooms.get((nd, name))
            target = next((row for row in out if row["name"] == name and want and row["room"] == want), None)
            if target is None:
                target = next((row for row in out if row["name"] == name), None)
            if target is not None:
                target["leader"] = True
            else:
                out.append({"room": "", "name": name, "leader": True})
        room_rows[nd] = out

    sched = _mint_schedule(_mint_grid(token))
    dates.update(sched["dates"])

    days = []
    for d in sorted(dates):
        dt = datetime.strptime(d, "%Y-%m-%d")
        offset = (dt - base_dt).days
        # '미배정'은 담당이 아니므로 늘 맨 뒤에 둔다(맨 앞 담당 = 리더 표시가 미배정을 가리키지 않게).
        staff = sorted(detail.get(d, []), key=lambda x: (x["name"] == UNASSIGNED, -x["count"], x["name"]))
        total = sum(s["count"] for s in staff)
        entries = sched["roster"].get(d) or []
        status_of = {e["name"]: e["status"] for e in entries}
        for s in staff:
            s["status"] = status_of.get(s["name"], "")
            s["warn"] = "holiday" in (s["status"] or "").lower()
        day = {
            "date": d,
            "label": "오늘" if offset == 0 else ("내일" if offset == 1 else ("모레" if offset == 2 else "")),
            "past": offset < 0,
            "dow": KOR_DOW[dt.weekday()],
            "total": total,
            "staff": staff,
            "rooms": room_rows.get(d, []),
            "off": [e["name"] for e in entries if "holiday" in (e["status"] or "").lower()],
            "sources": [{"tab": t, "rooms": n} for t, n in (src.get(d) or {}).items()],
        }
        if total == 0:
            # 호실·담당 상세가 아직 없는 날짜 — MINT 일정표에 담당 확정(OK)만 있는 경우를 남긴다.
            ok_n = len([e for e in entries if (e["status"] or "").strip().lower() == "ok"])
            if ok_n:
                day["mint_ok"] = ok_n
        days.append(day)

    window_end = (base_dt + timedelta(days=max(days_count - 1, 0))).strftime("%Y-%m-%d")
    return {
        "generated": datetime.now(JST).strftime("%Y-%m-%d %H:%M JST"),
        "today": today,
        "source_complete": not failed_tabs,
        "failed_tabs": sorted(failed_tabs),
        "range": {
            "first": days[0]["date"] if days else "",
            "last": days[-1]["date"] if days else "",
            "days": len(days),
            "window_start": today,
            "window_end": window_end,
        },
        "days": days,
        "leader": [
            {"n": name, "d": nd, "a": int(round(amount))}
            for (nd, name), amount in sorted(leader_rows.items())
            if amount > 0
        ],
    }


def build_cleaning_pay(token: str) -> dict:
    """Keep the Office API stable while delegating payroll calculations."""
    return office_cleaning_finance.build_cleaning_pay(
        token, fetch_ranges_grouped=fetch_ranges_grouped, norm_date=norm_date,
        norm_stamp=norm_stamp, cell_date=cell_date, clean_name=clean_name,
        clean_room=clean_room, pay_sheet_id=PAY_SHEET_ID)


def build_cleaning_revenue(token: str) -> dict:
    """Keep the Office API stable while delegating customer billing."""
    return office_cleaning_finance.build_cleaning_revenue(
        token, fetch_ranges_grouped=fetch_ranges_grouped, cell_date=cell_date,
        clean_name=clean_name, clean_room=clean_room, clean_sheet_id=CLEAN_SHEET_ID)


def build_homecare_board(token: str) -> dict:
    """Read homecare totals with the same fetchers and current JST clock."""
    return office_homecare_core.build_homecare_board(
        token, fetch_range=fetch_range, fetch_ranges_grouped=fetch_ranges_grouped,
        norm_date=norm_date, cell_date=cell_date, sheet_id=HOMECARE_SHEET_ID,
        now=datetime.now(JST))


def _sheet_case_date(value, month_key: str = "") -> str:
    """'모시코미 넣은 날짜'(O열)를 'YYYY-MM-DD'로 맞춘다. 못 읽으면 ''.

    시트 표기는 '2026. 10. 21' 같은 서식 문자열이 기본이지만, 서식이 풀린
    구글 시리얼값이나 '10/21' 같은 짧은 표기가 들어와도 읽는다.
    """
    nd = norm_date(value)
    if nd:
        return nd
    s = str(value or "").strip()
    m = re.fullmatch(r"(\d{5})(?:\.\d+)?", s)  # 구글 시트 날짜 시리얼값
    if m:
        try:
            return (datetime(1899, 12, 30) + timedelta(days=int(m.group(1)))).strftime("%Y-%m-%d")
        except (ValueError, OverflowError):
            return ""
    m = re.match(r"^(\d{1,2})\s*[/.\-]\s*(\d{1,2})$", s)  # '10/21' (연도는 해당 월에서)
    if m and re.match(r"^\d{2}/\d{2}$", month_key or ""):
        try:
            return datetime(2000 + int(month_key[:2]), int(m.group(1)), int(m.group(2))).strftime("%Y-%m-%d")
        except ValueError:
            return ""
    return ""


def _period_sum(daily: dict, start, end) -> tuple:
    """날짜 구간(양끝 포함)의 안건수·매출확정 건수 합계."""
    total = rev = 0
    day = start
    while day <= end:
        c = daily.get(day.strftime("%Y-%m-%d"))
        if c:
            total += c["total"]
            rev += c["rev"]
        day += timedelta(days=1)
    return total, rev


def _delta(cur: int, prev: int) -> tuple:
    pct = round((cur - prev) * 100.0 / prev, 1) if prev else None
    return cur - prev, pct


def build_form_comparisons(daily: dict, today_d) -> dict:
    """설문 접수 건수의 전월·전주·전일 대비와 최근 14일 추이. 기준일은 JST 오늘."""
    def md(d):
        return f"{d.month}/{d.day}"

    def ps(start, end) -> int:
        total = 0
        day = start
        while day <= end:
            total += daily.get(day.strftime("%Y-%m-%d"), 0)
            day += timedelta(days=1)
        return total

    # ── 전일 대비 ──
    yest = today_d - timedelta(days=1)
    dod_cur, dod_prev = ps(today_d, today_d), ps(yest, yest)
    dod_delta, dod_pct = _delta(dod_cur, dod_prev)

    # ── 전주 대비 (월~오늘 vs 지난주 같은 요일까지, 참고로 지난주 전체도) ──
    week_start = today_d - timedelta(days=today_d.weekday())
    prev_week_start = week_start - timedelta(days=7)
    prev_same_end = today_d - timedelta(days=7)
    prev_week_end = week_start - timedelta(days=1)
    wow_cur = ps(week_start, today_d)
    wow_prev = ps(prev_week_start, prev_same_end)
    wow_prev_full = ps(prev_week_start, prev_week_end)
    wow_delta, wow_pct = _delta(wow_cur, wow_prev)

    # ── 전월 대비 (이번 달 1일~오늘 vs 전월 같은 기간, 전월 전체도 함께) ──
    first_of_month = today_d.replace(day=1)
    prev_month_end = first_of_month - timedelta(days=1)
    prev_month_start = prev_month_end.replace(day=1)
    same_days = min(today_d.day, prev_month_end.day)
    prev_same_end_m = prev_month_start + timedelta(days=same_days - 1)
    mon_cur = ps(first_of_month, today_d)
    mon_prev = ps(prev_month_start, prev_same_end_m)
    mon_prev_full = ps(prev_month_start, prev_month_end)
    mon_delta, mon_pct = _delta(mon_cur, mon_prev)

    # ── 전년 대비 — 회계연도 기준(12/1~익년 11/30), 세나님 지시 2026-12-07 ──
    # 12월이면 올해 12/1, 1~11월이면 작년 12/1이 이번 회계연도 시작일. FY 표기는 끝나는 해(FY26 = 25/12~26/11).
    fy_start = (today_d.replace(month=12, day=1) if today_d.month == 12
                else today_d.replace(year=today_d.year - 1, month=12, day=1))
    prev_fy_start = fy_start.replace(year=fy_start.year - 1)
    prev_fy_end = fy_start - timedelta(days=1)          # 직전 회계연도 마지막 날(11/30)
    prev_same_end = prev_fy_start + (today_d - fy_start)  # 같은 기간만큼 떨어진 날
    yoy_cur = ps(fy_start, today_d)
    yoy_prev = ps(prev_fy_start, prev_same_end)
    yoy_prev_full = ps(prev_fy_start, prev_fy_end)
    yoy_delta, yoy_pct = _delta(yoy_cur, yoy_prev)
    fy_label = f"FY{fy_start.year + 1}"
    prev_fy_label = f"FY{prev_fy_start.year + 1}"

    daily_out = []
    for i in range(13, -1, -1):
        dd = today_d - timedelta(days=i)
        daily_out.append({
            "date": dd.strftime("%Y-%m-%d"),
            "md": md(dd),
            "dow": KOR_DOW[dd.weekday()],
            "total": daily.get(dd.strftime("%Y-%m-%d"), 0),
            "today": i == 0,
        })

    return {
        "as_of": today_d.strftime("%Y-%m-%d"),
        "dow": KOR_DOW[today_d.weekday()],
        "today": daily.get(today_d.strftime("%Y-%m-%d"), 0),
        "total": sum(daily.values()),
        "first": min(daily) if daily else "",
        "dod": {
            "cur": dod_cur, "prev": dod_prev,
            "label_cur": f"{md(today_d)}({KOR_DOW[today_d.weekday()]})",
            "label_prev": f"{md(yest)}({KOR_DOW[yest.weekday()]})",
            "delta": dod_delta, "pct": dod_pct,
        },
        "wow": {
            "cur": wow_cur, "prev": wow_prev, "prev_full": wow_prev_full,
            "label_cur": f"{md(week_start)}~{md(today_d)}",
            "label_prev": f"{md(prev_week_start)}~{md(prev_same_end)}",
            "label_prev_full": f"{md(prev_week_start)}~{md(prev_week_end)}",
            "delta": wow_delta, "pct": wow_pct,
        },
        "mom": {
            "cur": mon_cur, "prev": mon_prev, "prev_full": mon_prev_full,
            "cur_month": f"{today_d.month}월", "prev_month": f"{prev_month_end.month}월",
            "label_cur": f"{md(first_of_month)}~{md(today_d)}",
            "label_prev": f"{md(prev_month_start)}~{md(prev_same_end_m)}",
            "label_prev_full": f"{md(prev_month_start)}~{md(prev_month_end)}",
            "delta": mon_delta, "pct": mon_pct,
        },
        "yoy": {
            "cur": yoy_cur, "prev": yoy_prev, "prev_full": yoy_prev_full,
            "fy": fy_label, "prev_fy": prev_fy_label,
            "label_cur": f"{md(fy_start)}~{md(today_d)}",
            "label_prev": f"{md(prev_fy_start)}~{md(prev_same_end)}",
            "label_prev_full": f"{prev_fy_label} 12~11월",
            "delta": yoy_delta, "pct": yoy_pct,
        },
        "daily": daily_out,
    }


def parse_form_stamp(value) -> str:
    """'2026. 12. 1 오전 11:58:12' 같은 설문 제출 일시를 'YYYY-MM-DD'로 맞춘다."""
    s = str(value or "").strip()
    if not s:
        return ""
    nd = norm_date(s)
    if nd:
        return nd
    m = re.fullmatch(r"(\d{5})(?:\.\d+)?", s)  # 서식이 풀린 시트 날짜 시리얼값
    if m:
        try:
            return (datetime(1899, 12, 30) + timedelta(days=int(m.group(1)))).strftime("%Y-%m-%d")
        except (ValueError, OverflowError):
            return ""
    return ""


def _form_buckets(today_d, kind: str, periods: list) -> list:
    """기간 탭별 막대 하나하나의 (key, 짧은 라벨, 툴팁용 전체 라벨) 목록."""
    out = []
    if kind == "day":
        for i in range(periods[0] - 1, -1, -1):
            d = today_d - timedelta(days=i)
            out.append({
                "key": d.strftime("%Y-%m-%d"),
                "label": f"{d.month}/{d.day}",
                "full": f"{d.month}/{d.day}({KOR_DOW[d.weekday()]})",
            })
        return out
    if kind == "week":
        this_monday = today_d - timedelta(days=today_d.weekday())
        for i in range(periods[0] - 1, -1, -1):
            mon = this_monday - timedelta(days=7 * i)
            sun = mon + timedelta(days=6)
            out.append({
                "key": mon.strftime("%Y-%m-%d"),
                "label": f"{mon.month}/{mon.day}",
                "full": f"{mon.month}/{mon.day}~{sun.month}/{sun.day} 주",
            })
        return out
    if kind == "month":
        y, m = today_d.year, today_d.month
        keys = []
        for _ in range(periods[0]):
            keys.append((y, m))
            m -= 1
            if m == 0:
                y, m = y - 1, 12
        for (yy, mm) in reversed(keys):
            out.append({
                "key": f"{yy}-{mm:02d}",
                "label": f"{mm}",
                "full": f"{yy}년 {mm}월",
            })
        return out
    # year: 시트에 있는 연도 전체
    for yy in periods:
        out.append({"key": str(yy), "label": str(yy), "full": f"{yy}년"})
    return out


def build_form_periods(recs: list, today_d) -> dict:
    """설문 1건 = (제출일, 지역키). 전체·지역별 × 일/주/월/연 집계를 만든다.

    일별 14일 · 주별 12주(월~일) · 월별 12개월 · 분기별 회계연도 분기 · 연도별 시트 전체.
    """
    daily = {}
    region_daily = {}
    region_total = {}
    for d, reg in recs:
        daily[d] = daily.get(d, 0) + 1
        region_daily.setdefault(reg, {})
        region_daily[reg][d] = region_daily[reg].get(d, 0) + 1
        region_total[reg] = region_total.get(reg, 0) + 1

    years = sorted({int(d[:4]) for d in daily})
    specs = [
        ("day", "일별", 14),
        ("week", "주별", 12),
        ("month", "월별", 12),
    ]
    out = {}
    for kind, label, n in specs:
        buckets = _form_buckets(today_d, kind, [n])
        series = {"all": []}
        for key, _, _ in REGION_META:
            series[key] = []
        for b in buckets:
            if kind == "day":
                keys = [b["key"]]
            elif kind == "week":
                mon = datetime.strptime(b["key"], "%Y-%m-%d").date()
                keys = [(mon + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)]
            else:
                keys = [k for k in daily if k[:7] == b["key"]]
            series["all"].append(sum(daily.get(k, 0) for k in keys))
            for key, _, _ in REGION_META:
                rd = region_daily.get(key, {})
                series[key].append(sum(rd.get(k, 0) for k in keys))
        b0, bn = buckets[0], buckets[-1]
        # 주별은 이번 주 월요일이 라벨이라 끝이 지난주처럼 보인다 → 오늘까지로 적는다.
        span = f"{b0['label']}~{bn['label']}"
        if kind == "week":
            span = f"{b0['label']}~{today_d.month}/{today_d.day}"
        if kind == "month":  # 축은 숫자만 쓰므로 머리말에는 연도를 붙인다
            span = f"{b0['key'][2:4]}/{b0['key'][5:7]}~{bn['key'][2:4]}/{bn['key'][5:7]}"
        out[kind] = {
            "label": label,
            "span": span,
            "buckets": buckets,
            "series": series,
            "sum": sum(series["all"]),
        }

    buckets = _form_buckets(today_d, "year", years)
    series = {"all": []}
    for key, _, _ in REGION_META:
        series[key] = []
    for b in buckets:
        series["all"].append(sum(v for k, v in daily.items() if k[:4] == b["key"]))
        for key, _, _ in REGION_META:
            rd = region_daily.get(key, {})
            series[key].append(sum(v for k, v in rd.items() if k[:4] == b["key"]))
    out["year"] = {
        "label": "연도별",
        "span": f"{buckets[0]['label']}~{buckets[-1]['label']}" if buckets else "",
        "buckets": buckets,
        "series": series,
        "sum": sum(series["all"]),
    }
    # 일별 탭의 막대는 기존 14일 스트립과 같은 날짜를 쓰므로, 스트립 날짜도 여기서 맞춘다.
    return out, daily, region_total


# ───────── 설문 추이 월별·분기별·연도별 = FY24관리용시트(24.11~) 기준 ─────────
# 세나님 지시(2026-12-07): 일별·주별은 '설문지 응답 시트3' 그대로 두고,
# 월별·연도별은 FY24관리용시트의 입력일(B열, 'YY/MM')·지역(K열)로 집계한다.
# 2026-12-14에 분기별도 같은 시트·같은 줄 기준으로 추가(라벨 FY25Q1, 회계연도 분기).
# 관리 건(セナ·金城·宮下)이나 진행도(L열)가 비어 있는 줄도 '입력일에 잡힌 1건'이라
# 빼지 않고 전부 센다. 단, 입력일 말고 담당자·지역·진행도 등 나머지 칸이 전부 빈 줄은
# 시트에 남은 빈 줄이라 세지 않는다(2026-12-14 세나님 지시 "날짜만 있는 빈 줄은 집계에서 빼줘").
# 2024년(24/xx)은 연도별에서 뺀다.
# 회계연도는 12/1~익년 11/30 — 24/12~25/11 = FY25(2025), 25/12~26/11 = FY26 (세나님 지시 2026-12-07).
def build_managed_periods(rows: list, today_d) -> dict:
    """Keep existing public entrypoint and source period bucket definitions."""
    return office_real_estate_core.build_managed_periods(
        rows, today_d, _form_buckets=_form_buckets)


def build_form_inquiries(token: str, managed_rows: list = None) -> dict:
    """'설문지 응답 시트3'의 제출 일시(B열)·희망 지역(L열)을 읽어
    전월·전주·전일 대비 + 14일 추이 + 전체/5대 지역 × 일·주·월·분기·연 집계를 만든다.

    안건 시트(모시코미)와 무관하게 '설문이 들어온 수'만 본다.
    월별·분기별·연도별은 FY24관리용시트(24.11~) 입력일·지역으로 갈아 끼운다(세나님 지시 2026-12-07,
    분기별은 2026-12-14 같은 기준으로 추가).
    managed_rows 는 main 이 이미 읽어 둔 FY24관리용시트 A1:AO4000 값(같은 시트를 두 번 읽지 않으려고).
    """
    rows = []
    last_err = None
    for rng in (f"'{FORM_TAB}'!B1:L", f"{FORM_TAB}!B1:L"):
        try:
            rows = fetch_range(token, rng, sheet_id=REAL_ESTATE_SHEET_ID)
            break
        except Exception as e:  # 탭 이름 따옴표 표기는 서버가 어느 쪽을 받는지 달라 대비
            last_err = e
            rows = []
    if not rows:
        if last_err:
            raise last_err
        return {}

    recs = []
    multi = 0
    for row in rows:
        if not row:
            continue
        d = parse_form_stamp(row[0])
        if not d:
            continue
        # B1:L 로 읽으므로 B=0 … L=10 (끝 칸이 비면 구글은 뒤를 잘라 준다)
        area = row[10] if len(row) > 10 else ""
        reg, n_regions = classify_form_region(area)
        if n_regions > 1:
            multi += 1
        recs.append((d, reg))
    if not recs:
        return {}

    daily = {}
    for d, _ in recs:
        daily[d] = daily.get(d, 0) + 1
    today_d = datetime.now(JST).date()
    out = build_form_comparisons(daily, today_d)
    periods, _, region_total = build_form_periods(recs, today_d)

    if managed_rows is None:
        try:
            managed_rows = fetch_range(token, f"{MANAGED_TAB}!A1:L", sheet_id=REAL_ESTATE_SHEET_ID)
        except Exception as e:
            print("FORM_MANAGED_ERR", type(e).__name__, str(e)[:160])
            managed_rows = []
    managed = build_managed_periods(managed_rows or [], today_d)
    if managed:
        for kind in ("month", "quarter", "year"):
            periods[kind] = managed[kind]
    out["managed"] = {
        "tab": MANAGED_TAB,
        "ok": bool(managed),
        "month_sum": (managed.get("month") or {}).get("sum", 0),
        "quarter_sum": (managed.get("quarter") or {}).get("sum", 0),
        "year_sum": (managed.get("year") or {}).get("sum", 0),
        "excluded_blank": managed.get("excluded_blank", 0),
    }

    total = len(recs)
    out["multi"] = multi
    out["periods"] = periods
    out["regions"] = [
        {
            "key": key,
            "name": name,
            "color": color,
            "total": region_total.get(key, 0),
            "share": round(region_total.get(key, 0) * 100.0 / total, 1) if total else 0,
        }
        for key, name, color in REGION_META
    ]
    return out


# 진행도(L열) 앞머리 코드 → 화면에 쓸 짧은 이름. 시트 표기를 그대로 옮긴 것만 쓴다.
def build_real_estate(token: str, rows: list = None) -> dict:
    """Read once, then calculate pure property-management KPIs."""
    if rows is None:
        rows = fetch_range(token, f"{MANAGED_TAB}!A1:AO", sheet_id=REAL_ESTATE_SHEET_ID)
    return office_real_estate_core.build_real_estate_rows(rows, datetime.now(JST).date())


AIRBNB_TAB = "에어비앤비 매출"


def fetch_airbnb_snapshot(token: str) -> tuple:
    """Share one snapshot, with one bounded retry for transient source failures."""
    for attempt in range(2):
        try:
            return fetch_range(token, f"'{AIRBNB_TAB}'!A1:I"), None
        except Exception as exc:
            delay = _shared_read_retry_delay(exc) if attempt == 0 else None
            if delay is None:
                return [], exc
            print("AIRBNB_SOURCE_RETRY transient=1")
            time.sleep(delay)


def _airbnb_source_rows(token: str, a1_range: str, limit: int,
                        source_rows: list = None, source_error: Exception = None) -> list:
    if source_error is not None:
        raise source_error
    if source_rows is not None:
        return source_rows[:limit] if limit is not None else source_rows
    return fetch_range(token, a1_range)


def build_airbnb_monthly(token: str, source_rows: list = None,
                         source_error: Exception = None) -> list:
    """`에어비앤비 매출` 탭의 월별 요약을 읽어 대시보드용 3~4줄로 만든다.

    반환 형식: [{"month": "12월", "detail": "확정매출 ¥... / 예상매출 ¥... / 예약률 81.9% / 공실률 18.1%"}]
    탭이 없거나 비어 있으면 빈 리스트(기존 `의견 정리` 폴백 유지).
    """
    try:
        rows = _airbnb_source_rows(token, f"'{AIRBNB_TAB}'!A1:I40", 40, source_rows, source_error)
    except Exception as e:
        print("AIRBNB_TAB_ERR", str(e)[:150])
        return []
    table = []
    for r in rows:
        if len(r) < 7 or not re.match(r"^\d{4}-\d{2}$", str(r[0]).strip()):
            continue
        table.append({
            "key": str(r[0]).strip(),
            "confirmed": _num(r[1]),
            "expected": _num(r[2]),
            "total": _num(r[3]),
            "nights": str(r[4] or "").strip(),
            "occ": str(r[5] or "").strip(),
            "vac": str(r[6] or "").strip(),
        })
    if not table:
        return []
    now = datetime.now(JST)
    want = []
    y, m = now.year, now.month
    for delta in (-1, 0, 1, 2):
        mm = m + delta
        yy = y + (mm - 1) // 12
        mm = (mm - 1) % 12 + 1
        want.append(f"{yy}-{mm:02d}")
    by_key = {t["key"]: t for t in table}
    out = []
    for k in want:
        t = by_key.get(k)
        if not t:
            continue
        month_label = f"{int(k[5:7])}월"
        detail = (f"확정매출 ¥{t['confirmed']:,} / 예상매출 ¥{t['expected']:,} / "
                  f"예약률 {t['occ']} / 공실률 {t['vac']} / 숙박 {t['nights']}박")
        out.append({"month": month_label, "detail": detail})
    return out


HOSTING_GOAL = 1000000
# 📈 월별 총매출 그래프: 전월(-1) + 당월(0) + 향후 5개월 = 향후 6개월(당월 포함) 7개 막대.
AIRBNB_CHART_LAST_DELTA = 5
AIRBNB_CHART_ROLES = {3: "3개월 후", 4: "4개월 후", 5: "5개월 후"}


def _nook_reservations(token: str, source_rows: list = None,
                       source_error: Exception = None, audit_out: dict = None,
                       official: dict = None, today=None) -> list:
    """`에어비앤비 매출` 예약 원장에서 5호실 유효 예약만 뽑는다.

    예약코드 하나가 지급 행 여러 개로 쪼개질 수 있어 (코드·호실·체크인·체크아웃)로 묶고
    취소 행(상태에 '취소')은 버린다.
    """
    rows = _airbnb_source_rows(token, f"{AIRBNB_TAB}!A1:I", None, source_rows, source_error)
    if audit_out is not None:
        audit_out.update(audit_reservation_ledger(rows, norm_date))
        audit_out["payment_audit"] = audit_payment_totals(rows, norm_date, official=official,
                                                          today=today)
    h_idx = None
    for i, r in enumerate(rows):
        if r and str(r[0]).strip() == "예약코드":
            h_idx = i
            break
    if h_idx is None:
        raise RuntimeError("원장 헤더(예약코드) 없음")
    if not ledger_header_matches(rows[h_idx]) or (audit_out is not None and not audit_out.get("ok")):
        raise RuntimeError("원장 헤더 또는 정밀 조회 범위 확인 불가")
    by_key = {}
    for r in rows[h_idx + 1:]:
        if not r or len(r) < 4:
            continue
        code = str(r[0]).strip()
        if not code.startswith("HM"):
            continue
        room = ledger_room(r[1])
        ci, co = norm_date(r[2]), norm_date(r[3])
        if not (room and ci and co) or co <= ci:
            continue
        status = str(r[8]).strip() if len(r) > 8 else ""
        canceled = ledger_status(status) == "cancelled"
        key = (code, room, ci, co)
        cur = by_key.get(key)
        if cur is None or (cur["canceled"] and not canceled):
            by_key[key] = {
                "room": room,
                "ci": datetime.strptime(ci, "%Y-%m-%d").date(),
                "co": datetime.strptime(co, "%Y-%m-%d").date(),
                "paid": datetime.strptime(norm_date(r[7]), "%Y-%m-%d").date() if len(r) > 7 and norm_date(r[7]) else None,
                "amount": _num(r[6]) if len(r) > 6 else 0,
                "canceled": canceled,
            }
    return [v for v in by_key.values() if not v["canceled"]]


def read_official_airbnb_earnings(token, now):
    """Keep verified Airbnb payouts separate from the reservation ledger."""
    try:
        rows = fetch_range(token, "'숙박 공식 수입'!A2:G25", render="UNFORMATTED_VALUE")
    except Exception:
        print("AIRBNB_OFFICIAL_READ_FAILED")
        return {}
    verified = {}
    for r in rows:
        if len(r) != 7:
            continue
        key, checked_at, received, pending, total, source, scope = r
        if (not isinstance(key, str) or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", key)
                or source not in ("Airbnb 공식 웹", "Airbnb 앱")
                or scope != "SHIAWASE | JPY | 호스팅 수입만"):
            continue
        if any(type(x) is not int for x in (received, pending, total)) or received + pending != total:
            continue
        try:
            checked = datetime.strptime(checked_at, "%Y-%m-%d %H:%M JST").replace(tzinfo=JST)
        except (TypeError, ValueError):
            continue
        if checked > now or checked_at < verified.get(key, {}).get("revenue_checked_at", ""):
            continue
        verified[key] = {"confirmed": received, "expected": pending, "total": total,
                         "has_rev": True, "revenue_source": source, "revenue_checked_at": checked_at}
    return verified


def lodging_revenue_state(month):
    """그 달 매출 옆에 무엇을 알려야 하는지 한 곳에서 정한다(2026-12-14 확정).

    - `official`: `숙박 공식 수입` 공식 줄로 확인된 달 → 배지 없음.
    - `waiting` : 당월인데 공식 줄이 아직 없음 → '확인 전'(숫자 없이 '확인 대기').
    - `settled` : 전달. 마감·정산이 끝나 더 기다릴 공식 확인이 없다 → 배지 없음.
    - `forecast`: 익월·다다음달. 예약 예상치라 공식 확인 대상이 아니다 → 배지 없음.

    기존에는 공식 줄이 없는 모든 달에 '확인 전'을 달아, 이미 끝난 전달과 아직 오지도
    않은 달까지 미확인처럼 보였다. 출처(`revenue_source`)는 그대로 두고 배지만 달라진다.
    """
    if month.get("revenue_official"):
        return "official"
    role = month.get("role")
    if role == "당월":
        return "waiting"
    if role == "전달":
        return "settled"
    return "forecast"


def _lodging_revenue_source(month):
    """출처 라벨도 배지와 같은 뜻으로 쓴다(마감된 달·예상치를 '확인 전'이라 부르지 않는다)."""
    source = month.get("revenue_source") or ""
    state = month.get("revenue_state")
    # '공식 확인 전'이 붙은 라벨만 바로잡는다(다른 '확인 대기' 라벨은 그대로 둔다).
    if state not in ("settled", "forecast") or "공식 확인 전" not in source:
        return source
    base = source.split(" · 공식 확인 전")[0]
    if state == "forecast":
        return base + " · 예약 예상치"
    return base + (" · 수령 예정 포함" if month.get("expected") else " · 마감")


def apply_official_airbnb_earnings(board, amounts, now):
    """Make the official `숙박 공식 수입` line the revenue, and say where each number came from.

    공식 줄이 있는 달은 그 값(수령 완료/수령 예정/공식 총액)이 매출이 된다. 그때 시트 월 요약
    값은 지우지 않고 `summary_revenue` 에 남겨, 화면이 두 출처를 나란히 보여줄 수 있게 한다.
    공식 줄이 없는 당월은 숫자를 지어내지 않고 '확인 대기'로 둔다(2026-12-13 정책 유지).
    그 밖의 달은 `build_airbnb_board` 가 붙인 정산(지급일) 기준 표시를 그대로 쓴다.
    """
    months = board.get("months", [])
    # 📈 그래프용 확장 월(+3..+5)도 같은 규칙을 받는다. -1..+2 는 months 와 같은 객체라 중복 적용하지 않는다.
    shared = {id(m) for m in months}
    targets = list(months) + [m for m in (board.get("chart_months") or []) if id(m) not in shared]
    for month in targets:
        amount = amounts.get(month["key"])
        if amount:
            base = month.get("summary_revenue")
            if base is None and month.get("source") == "시트 월 요약":
                base = {"confirmed": month.get("confirmed"),
                        "expected": month.get("expected"),
                        "total": month.get("total")}
                month["summary_revenue"] = base
            sheet_total = base.get("total") if base else None
            if type(sheet_total) is int:
                month["official_summary_difference"] = amount["total"] - sheet_total
            month.update(amount)
            month["source"] = "Airbnb 공식 수입 탭"
            month["revenue_basis"] = "official"
            month["revenue_official"] = True
        elif month["role"] == "당월":
            month.update(confirmed=None, expected=None, total=None, has_rev=False,
                         revenue_source="Airbnb 공식 수입 확인 대기", revenue_checked_at="",
                         revenue_basis="official_pending", revenue_official=False)
        else:
            month.setdefault("revenue_basis", "settlement")
            month["revenue_official"] = False
    # 화면이 매출 배지를 한 뜻으로 그릴 수 있게 달마다 상태를 붙인다.
    for month in targets:
        month["revenue_state"] = lodging_revenue_state(month)
        month["revenue_source"] = _lodging_revenue_source(month)
    # Keep the independent next-month projection on the same final revenue source.
    nxt = next((m for m in board.get("months", []) if m.get("role") == "익월"), None)
    if nxt is not None:
        board["next_month"] = {k: v for k, v in nxt.items() if k != "rooms"}
    return board


def _ledger_paid_month(payment_months, key: str):
    """Use the independent, dated payment audit, not active occupancy rows."""
    month = payment_months.get(key) or {}
    if (not month.get("ledger_complete") or not month.get("ledger_payment_row_count")
            or month.get("future_cancelled_payment_rows")):
        return None
    value = month.get("ledger_paid_total")
    return value if type(value) is int else None


def _airbnb_future_chart_month(key, delta, summary, payment_months, reservations):
    """📈 월별 총매출 그래프의 +3개월 이후 막대 한 달.

    `build_airbnb_board` 의 4개월(전달~다다음달)과 같은 출처·같은 규칙을 쓴다:
    시트 월 요약이 있으면 그 값(지급일 기준 정산), 없으면 원장 지급일 합계,
    어느 쪽도 없으면 0원(집계 전)으로 둔다. 숫자를 지어내지 않는다.
    """
    s = summary.get(key)
    pm = payment_months.get(key) or {}
    split = _month_room_split(reservations, key) if reservations is not None else None
    role = AIRBNB_CHART_ROLES.get(delta, f"{delta}개월 후")
    if s:
        month = {
            "key": key, "label": f"{int(key[5:7])}월", "year": int(key[:4]), "role": role,
            "confirmed": s["confirmed"], "expected": s["expected"], "total": s["total"],
            "nights": s["nights"], "available": s["available"],
            "occ": s["occ"], "vac": s["vac"], "bookings": s["bookings"],
            "has_rev": True, "source": "시트 월 요약",
            "revenue_source": "에어비앤비 정산(지급일 기준) · 공식 확인 전",
            "revenue_basis": "settlement", "revenue_official": False,
        }
        # Never present an invalid or duplicated settlement row as revenue.
        if pm and not pm.get("summary_valid"):
            month.update(confirmed=None, expected=None, total=None, has_rev=False,
                         source="시트 월 요약 미확인", revenue_source="정산 월 요약 확인 대기",
                         revenue_basis="settlement_pending")
    else:
        base = split or {"nights": 0, "available": 0, "bookings": 0, "rooms": []}
        available = base["available"] or (calendar.monthrange(int(key[:4]), int(key[5:7]))[1] * len(NOOK_ROOMS))
        paid_total = _ledger_paid_month(payment_months, key)
        month = {
            "key": key, "label": f"{int(key[5:7])}월", "year": int(key[:4]), "role": role,
            "confirmed": None, "expected": None,
            "total": paid_total if paid_total is not None else 0,
            "nights": base["nights"], "available": available,
            "occ": round(base["nights"] * 100 / available, 1) if available else -1.0,
            "vac": round((available - base["nights"]) * 100 / available, 1) if available else -1.0,
            "bookings": base["bookings"], "has_rev": paid_total is not None,
            "source": "원장 계산(매출 집계 전)",
            "revenue_source": ("원장(지급일 기준) · 공식 확인 전" if paid_total is not None
                               else "원장 미래 취소 지급 확인 대기" if pm.get("future_cancelled_payment_rows")
                               else "원장 계산(매출 집계 전)"),
            "revenue_basis": "ledger", "revenue_official": False,
        }
    if split:
        month["nights"], month["available"] = split["nights"], split["available"]
        month["occ"] = round(split["nights"] * 100 / split["available"], 1)
        month["vac"] = round((split["available"] - split["nights"]) * 100 / split["available"], 1)
    else:
        month["nights"], month["occ"], month["vac"] = None, -1, -1
    month["ledger_nights"] = split["nights"] if split else None
    month["revenue_state"] = lodging_revenue_state(month)
    return month


def build_airbnb_board(token: str, source_rows: list = None,
                       source_error: Exception = None, official: dict = None) -> dict:
    """숙소업 실적 미니 보드용: 전달·당월·익월의 공실률과 매출(확정+예정).

    원천은 `AI 실행창구` 의 `에어비앤비 매출` 탭이다. 월 요약 행(월·확정매출·예상매출·
    합계·숙박/판매가능·예약률·공실률·예약건수)을 그대로 쓰고, 같은 탭 예약 원장으로
    숙박 박수를 다시 세어 `ledger_nights` 에 남겨 화면에서 교차 확인할 수 있게 한다.

    매출은 한 숫자에 두 출처를 섞지 않는다:
      - `숙박 공식 수입` 공식 줄이 있는 달 → `apply_official_airbnb_earnings` 가 그 값으로
        바꾸고 `revenue_basis="official"`.
      - 공식 줄이 없는 달 → 시트 월 요약(에어비앤비 정산 CSV, 지급일 기준) 값 그대로,
        `revenue_source="에어비앤비 정산(지급일 기준) · 공식 확인 전"`.
      - 요약 행도 없는 달 → 원장 지급일 합계, `revenue_source="원장(지급일 기준) · 공식 확인 전"`.
    """
    now = datetime.now(JST)
    out = {
        "ok": False,
        "generated": now.strftime("%Y-%m-%d %H:%M JST"),
        "as_of": "",
        "goal": HOSTING_GOAL,
        "rooms": list(NOOK_ROOMS),
        "source": "에어비앤비 매출 시트",
        "months": [],
        "error": "",
    }
    try:
        rows = _airbnb_source_rows(token, f"'{AIRBNB_TAB}'!A1:I60", 60, source_rows, source_error)
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {str(e)[:90]}"
        return out
    for r in rows[:4]:
        for c in r:
            m = re.search(r"갱신\s*(\d{4}-\d{2}-\d{2}[ T]+\d{1,2}:\d{2})", str(c))
            if m:
                out["as_of"] = re.sub(r"\s+", " ", m.group(1))
                break
        if out["as_of"]:
            break

    summary = {}
    for r in rows:
        if len(r) < 7 or not re.match(r"^\d{4}-\d{2}$", str(r[0]).strip()):
            continue
        key = str(r[0]).strip()
        nights_raw = str(r[4] or "").strip()
        nm = re.match(r"^(\d+)\s*/\s*(\d+)$", nights_raw)
        summary[key] = {
            "confirmed": _num(r[1]),
            "expected": _num(r[2]),
            "total": _num(r[3]),
            "nights": int(nm.group(1)) if nm else 0,
            "available": int(nm.group(2)) if nm else 0,
            "occ": _pct(r[5]),
            "vac": _pct(r[6]),
            "bookings": _num(r[7]) if len(r) > 7 and str(r[7]).strip() else 0,
        }

    ledger_audit = {}
    try:
        reservations = _nook_reservations(token, source_rows, source_error, ledger_audit,
                                          official=official, today=now.date())
    except Exception as e:
        print("AIRBNB_LEDGER_ERR", type(e).__name__, str(e)[:150])
        reservations = None

    payment_months = {m.get("month"): m for m in (ledger_audit.get("payment_audit") or {}).get("months", [])}
    roles = {-1: "전달", 0: "당월", 1: "익월", 2: "다다음달"}
    for delta in (-1, 0, 1, 2):
        key = _month_key_shift(now, delta)
        s = summary.get(key)
        pm = payment_months.get(key) or {}
        split = _month_room_split(reservations, key) if reservations is not None else None
        if s:
            month = {
                "key": key,
                "label": f"{int(key[5:7])}월",
                "year": int(key[:4]),
                "role": roles[delta],
                "confirmed": s["confirmed"],
                "expected": s["expected"],
                "total": s["total"],
                "nights": s["nights"],
                "available": s["available"],
                "occ": s["occ"],
                "vac": s["vac"],
                "bookings": s["bookings"],
                "has_rev": True,
                "source": "시트 월 요약",
                "revenue_source": "에어비앤비 정산(지급일 기준) · 공식 확인 전",
                "revenue_basis": "settlement",
                "revenue_official": False,
            }
            # Never present an invalid or duplicated settlement row as revenue.
            if pm and not pm.get("summary_valid"):
                month.update(confirmed=None, expected=None, total=None, has_rev=False,
                             source="시트 월 요약 미확인", revenue_source="정산 월 요약 확인 대기",
                             revenue_basis="settlement_pending")
        else:
            base = split or {"nights": 0, "available": 0, "bookings": 0, "rooms": []}
            available = base["available"] or (calendar.monthrange(int(key[:4]), int(key[5:7]))[1] * len(NOOK_ROOMS))
            paid_total = _ledger_paid_month(payment_months, key)
            month = {
                "key": key,
                "label": f"{int(key[5:7])}월",
                "year": int(key[:4]),
                "role": roles[delta],
                "confirmed": None,
                "expected": None,
                "total": paid_total if paid_total is not None else 0,
                "nights": base["nights"],
                "available": available,
                "occ": round(base["nights"] * 100 / available, 1) if available else -1.0,
                "vac": round((available - base["nights"]) * 100 / available, 1) if available else -1.0,
                "bookings": base["bookings"],
                "has_rev": paid_total is not None,
                "source": "원장 계산(매출 집계 전)",
                "revenue_source": ("원장(지급일 기준) · 공식 확인 전" if paid_total is not None
                                   else "원장 미래 취소 지급 확인 대기" if pm.get("future_cancelled_payment_rows")
                                   else "원장 계산(매출 집계 전)"),
                "revenue_basis": "ledger",
                "revenue_official": False,
            }
        month["rooms"] = split["rooms"] if split else []
        month["ledger_nights"] = split["nights"] if split else None
        month["occupancy_source"] = "원장 객실·날짜 기준" if split else "원장 미확인"
        month["occupancy_overlaps"] = split["overlaps"] if split else []
        month["summary_nights"] = s["nights"] if s else None
        if split:
            month["nights"], month["available"] = split["nights"], split["available"]
            month["occ"] = round(split["nights"] * 100 / split["available"], 1)
            month["vac"] = round((split["available"] - split["nights"]) * 100 / split["available"], 1)
        else:
            month["nights"], month["occ"], month["vac"] = None, -1, -1
        out["months"].append(month)

    # 매출 배지 뜻을 달마다 정해 둔다(공식 줄을 반영한 뒤 apply 쪽에서 다시 계산한다).
    for month in out["months"]:
        month["revenue_state"] = lodging_revenue_state(month)

    # 익월(다음 달) 예상 호실별 카드용: 화면이 role 로 찾지 않아도 되도록 따로 내려준다.
    nxt = next((m for m in out["months"] if m.get("role") == "익월"), None)
    out["next_month"] = {k: v for k, v in nxt.items() if k != "rooms"} if nxt else {}
    out["next_month_rooms"] = (nxt.get("rooms") or []) if nxt else []

    # 3개월 롤링(당월 M · 익월 M+1 · 다다음달 M+2) 예상 섹션용.
    # 길이 2 = [M+1, M+2]. 예약이 아직 없는 달도 0원/0박(available 은 그 달 일수×5실)로 내려간다.
    out["future_months"] = [m for m in out["months"] if m.get("role") in ("익월", "다다음달")]

    # 📈 월별 총매출 그래프용 7개월: 전월(-1) + 당월(0) + 향후 5개월 = 향후 6개월(당월 포함).
    # -1..+2 는 위 months 의 월 객체를 그대로 참조하고(공식 수입 반영이 함께 간다),
    # +3..+5 는 같은 규칙(시트 월 요약 → 원장 → 0원)으로 새로 만든다.
    by_key = {m["key"]: m for m in out["months"]}
    chart_months = []
    for delta in range(-1, AIRBNB_CHART_LAST_DELTA + 1):
        key = _month_key_shift(now, delta)
        month = by_key.get(key)
        if month is None:
            month = _airbnb_future_chart_month(key, delta, summary, payment_months, reservations)
        chart_months.append(month)
    out["chart_months"] = chart_months

    out["ok"] = bool(summary) or reservations is not None
    out["quality"] = {"summary": bool(summary), "ledger": reservations is not None}
    out["ledger_reconciliation"] = ledger_audit or {"ok": False, "reason": "ledger_unavailable"}
    # 화면이 매출 옆에 원장 지급 합계를 따로 보여줄 수 있게 달마다 붙인다(합치지 않음).
    for month in out["months"]:
        pm = payment_months.get(month["key"])
        if pm:
            month["ledger_paid_total"] = pm.get("ledger_paid_total")
            month["ledger_payment_result"] = pm.get("result")
            month["ledger_payment_review"] = pm.get("review_required", False)
    if ledger_audit.get("ok"):
        audit_months = {m["month"]: m for m in ledger_audit["months"]}
        projections = []
        for month in out["months"]:
            independent = audit_months.get(month["key"])
            if independent is not None and month.get("ledger_nights") != independent["physical_nights"]:
                projections.append(month["key"])
                month.update(nights=None, occ=-1, vac=-1, occupancy_source="원장 독립 대조 불일치")
        ledger_audit["projection_mismatch_months"] = projections
        if projections:
            ledger_audit["complete"] = False
    if not out["ok"] and not out["error"]:
        out["error"] = "월 요약·원장 모두 비어 있음"
    # 숙박사업 탭의 예약·청소 달력(FullCalendar)용: 원장 예약을 날짜 범위째 내려준다.
    # 이미 읽은 reservations 를 그대로 쓰므로 추가 시트 읽기는 없다. 실패해도 달력만 비고 나머지는 그대로.
    try:
        out["calendar"] = _nook_calendar(reservations, now)
    except Exception as e:
        out["calendar"] = {"ok": False, "stays": [], "error": f"{type(e).__name__}: {str(e)[:90]}"}
    return out


AIRBNB_INSIGHTS_TAB = "에어비앤비 인사이트"


def build_airbnb_insights(token: str) -> dict:
    """숙박사업 탭의 '인사이트' 카드용: 호실별 조회수·조회수 변동·예약전환율.

    원천은 `AI 실행창구` 의 `에어비앤비 인사이트` 탭이다. 그 탭은 비정기(브라우저로
    에어비앤비 실적 화면을 읽는 회차)에만 갱신되므로, 값이 없으면 화면은 '확인 불가'로 둔다.
    """
    out = {
        "ok": False,
        "generated": datetime.now(JST).strftime("%Y-%m-%d %H:%M JST"),
        "captured_at": "",
        "period": {},
        "overall": {},
        "rooms": [],
        "history": [],
        "compare": [],
        "room_compare": [],
        "source": "에어비앤비 인사이트 시트",
        "error": "",
    }
    try:
        rows = fetch_range(token, f"'{AIRBNB_INSIGHTS_TAB}'!A1:P120", render="UNFORMATTED_VALUE")
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {str(e)[:90]}"
        return out
    if not rows:
        out["error"] = "탭이 비어 있음"
        return out

    for r in rows[:4]:
        line = " ".join(str(c) for c in r if str(c).strip())
        m = re.search(r"수집\s*(\d{4}-\d{2}-\d{2})[ T]+(\d{1,2}:\d{2})", line)
        if m:
            out["captured_at"] = f"{m.group(1)} {m.group(2)}"
        m2 = re.search(r"기간\s*(\d{1,2}월\s*\d{1,2}일(?:\s*~\s*\d{1,2}월\s*\d{1,2}일)?)\s*·", line)
        if m2:
            out["period"]["label"] = m2.group(1).strip()
        m3 = re.search(r"최종 업데이트\s*([0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,2}월\s*[0-9]{1,2}일)", line)
        if m3:
            v = m3.group(1).strip()
            mo = re.match(r"([0-9]{4})-([0-9]{2})-([0-9]{2})", v)
            out["period"]["updated"] = f"{int(mo.group(2))}월 {int(mo.group(3))}일" if mo else v
        if not out["captured_at"]:
            m4 = re.search(r"기간\s*([0-9]{1,2}월[^·]*)", line)
            if m4:
                out["period"].setdefault("label", m4.group(1).strip())

    hdr = -1
    for i, r in enumerate(rows):
        if r and str(r[0]).strip() == "구분":
            hdr = i
            break
    if hdr < 0:
        out["error"] = "헤더(구분) 행 없음"
        return out

    def cell(r, i):
        return r[i] if len(r) > i else ""

    for r in rows[hdr + 1:]:
        kind = str(cell(r, 0)).strip()
        if not kind:
            break
        rec = {
            "kind": kind,
            "room": str(cell(r, 1)).strip(),
            "views": _pct_num(cell(r, 2)),
            "views_delta": _pct_num(cell(r, 3)),
            "conv_pct": _pct_num(cell(r, 4)),
            "conv_delta_pp": _pct_num(cell(r, 5)),
            "first_page_pct": _pct_num(cell(r, 6)),
            "search_view_pct": _pct_num(cell(r, 7)),
            "view_book_pct": _pct_num(cell(r, 8)),
            "vs_prev": str(cell(r, 9)).strip(),
            "note": str(cell(r, 10)).strip(),
        }
        if kind == "전체":
            out["overall"] = rec
        else:
            rec["room"] = rec["room"] or kind.replace("호", "")
            out["rooms"].append(rec)

    hist_hdr = -1
    for i, r in enumerate(rows):
        if r and "스냅샷 이력" in str(cell(r, 0)):
            hist_hdr = i
            break
    if hist_hdr >= 0:
        for r in rows[hist_hdr + 2:]:
            when = str(cell(r, 0)).strip()
            if not when:
                continue
            if "기간 비교" in when:
                break
            out["history"].append({
                "when": when,
                "period": str(cell(r, 1)).strip(),
                "updated": str(cell(r, 2)).strip(),
                "views_avg": _pct_num(cell(r, 3)),
                "conv_pct": _pct_num(cell(r, 4)),
            })

    # 기간 비교(전일·전주·전월·전분기): 시트에 적힌 값만 읽는다. 없는 줄은 만들지 않는다.
    out["compare"] = []
    cmp_hdr = -1
    for i, r in enumerate(rows):
        if r and str(cell(r, 0)).startswith("기간 비교"):
            cmp_hdr = i
            break
    if cmp_hdr >= 0:
        for r in rows[cmp_hdr + 2:]:
            name = str(cell(r, 0)).strip()
            if name.startswith("호실별"):
                break
            if name not in ("전일", "전주", "전월", "전분기"):
                continue
            out["compare"].append({
                "name": name,
                "period": str(cell(r, 1)).strip(),
                "days": _pct_num(cell(r, 2)),
                "views_per_day": _pct_num(cell(r, 3)),
                "conv_pct": _pct_num(cell(r, 4)),
                "first_page_pct": _pct_num(cell(r, 5)),
                "prev_period": str(cell(r, 6)).strip(),
                "prev_days": _pct_num(cell(r, 7)),
                "prev_views_per_day": _pct_num(cell(r, 8)),
                "prev_conv_pct": _pct_num(cell(r, 9)),
                "prev_first_page_pct": _pct_num(cell(r, 10)),
                "views_delta_pct": _pct_num(cell(r, 11)),
                "conv_delta_pp": _pct_num(cell(r, 12)),
                "fp_delta_pp": _pct_num(cell(r, 13)),
                "note": str(cell(r, 14)).strip(),
            })

    # 호실별 기간 비교: 호실 하나당 4행(전일/전주/전월/전분기). 없는 블록은 만들지 않는다.
    out["room_compare"] = []
    room_hdr = -1
    for i, r in enumerate(rows):
        if r and str(cell(r, 0)).startswith("호실별 기간 비교"):
            room_hdr = i
            break
    if room_hdr >= 0:
        blocks = {}
        for r in rows[room_hdr + 2:]:
            room = str(cell(r, 0)).strip()
            name = str(cell(r, 1)).strip()
            if not room:
                break
            if name not in ("전일", "전주", "전월", "전분기"):
                continue
            blocks.setdefault(room.replace("호", ""), []).append({
                "name": name,
                "period": str(cell(r, 2)).strip(),
                "days": _pct_num(cell(r, 3)),
                "views_per_day": _pct_num(cell(r, 4)),
                "conv_pct": _pct_num(cell(r, 5)),
                "first_page_pct": _pct_num(cell(r, 6)),
                "prev_period": str(cell(r, 7)).strip(),
                "prev_days": _pct_num(cell(r, 8)),
                "prev_views_per_day": _pct_num(cell(r, 9)),
                "prev_conv_pct": _pct_num(cell(r, 10)),
                "prev_first_page_pct": _pct_num(cell(r, 11)),
                "views_delta_pct": _pct_num(cell(r, 12)),
                "conv_delta_pp": _pct_num(cell(r, 13)),
                "fp_delta_pp": _pct_num(cell(r, 14)),
                "note": str(cell(r, 15)).strip(),
            })
        for room, rws in blocks.items():
            out["room_compare"].append({"room": room, "rows": rws})

    out["ok"] = bool(out["overall"].get("views") is not None or out["rooms"])
    if not out["ok"] and not out["error"]:
        out["error"] = "전체·호실 행 모두 비어 있음"
    return out


def _pct_num(v):
    """시트 셀(숫자·문자 혼용) → float. 빈 칸은 None."""
    s = str(v if v is not None else "").strip()
    if not s or s in ("—", "-"):
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", s.replace(",", ""))
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def _clean_day_leader(day: dict, staff: list, total: int) -> dict:
    """청소 카드의 '리더'는 시트 N열 `Daily leader` 표시를 정본으로 쓴다.

    예전에는 방이 가장 많은 담당(staff[0])을 리더로 보여 줘서, 시트의 데일리 리더와
    카톡 복사 리스트의 `(Daily Leader)` 가 서로 다른 사람을 가리키는 날이 있었다.
    리더 표시가 없는 날만 staff[0] 으로 대신한다.
    """
    for row in (day.get("rooms") or []):
        if not row.get("leader"):
            continue
        name = row.get("name")
        if not name:
            continue
        for s in staff:
            if s.get("name") == name:
                return s
        return {"name": name, "count": 0}
    return staff[0] if staff and total else {"name": "", "count": 0}


def build_today_ops(token: str, cleaning: dict, today: str,
                    source_rows: list = None, source_error: Exception = None) -> dict:
    """오늘 현장 미니 보드: 오늘 체크인/체크아웃·오늘 밤 빈방·오늘 청소 배정.

    원천은 `AI 실행창구` 의 `에어비앤비 매출` 탭 원장(예약코드·호실·체크인·체크아웃·상태)
    과 같은 실행에서 이미 읽은 청소 배정(cleaning)이다. 읽지 못한 값은 0으로 채우지 않고
    ok=False 로 두어 화면이 '확인 필요'로 표시하게 한다.
    """
    out = {
        "date": today,
        "generated": datetime.now(JST).strftime("%Y-%m-%d %H:%M JST"),
        "rooms": NOOK_ROOMS,
        "source": "에어비앤비 매출 원장 · 청소 배정",
        "airbnb": {
            "ok": False, "checkin": 0, "checkout": 0,
            "checkin_rows": [], "checkout_rows": [], "occupied": [], "vacant": list(NOOK_ROOMS),
            "canceled": 0, "error": "",
            "tomorrow": {
                "ok": False, "date": "", "checkin_count": 0, "checkout_count": 0,
                "checkin_rooms": [], "checkout_rooms": [], "checkin_rows": [], "checkout_rows": [],
                "vacant": list(NOOK_ROOMS),
            },
        },
        "cleaning": {"ok": False, "total": 0, "leader": "", "leader_count": 0, "assigned": False, "staff": [], "off_count": 0},
        "tomorrow": {"ok": False, "date": "", "total": 0, "leader": "", "leader_count": 0, "assigned": False, "staff": [], "off": [], "off_count": 0},
    }
    try:
        out["tomorrow"]["date"] = (datetime.strptime(today, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
    except Exception:
        pass

    days = (cleaning or {}).get("days") or []
    # days 에는 이번 달 지난 날짜도 함께 들어오므로 인덱스가 아니라 날짜로 찾는다.
    day0 = next((x for x in days if x.get("date") == today), {})
    day1 = next((x for x in days if x.get("date") == out["tomorrow"]["date"]), {})
    if day1 and day1.get("date") == out["tomorrow"]["date"]:
        staff1 = [{"name": s.get("name", ""), "count": int(s.get("count") or 0)} for s in (day1.get("staff") or [])]
        total1 = int(day1.get("total") or 0)
        leader1 = _clean_day_leader(day1, staff1, total1)
        out["tomorrow"].update({
            "ok": True,
            "total": total1,
            "leader": leader1.get("name", ""),
            "leader_count": leader1.get("count", 0),
            "assigned": total1 > 0,
            "staff": staff1,
            "off": list(day1.get("off") or []),
            "off_count": len(day1.get("off") or []),
        })
    if day0 and day0.get("date") == today:
        staff = [{"name": s.get("name", ""), "count": s.get("count", 0)} for s in (day0.get("staff") or [])]
        total = int(day0.get("total") or 0)
        leader = _clean_day_leader(day0, staff, total)
        out["cleaning"] = {
            "ok": True,
            "total": total,
            "leader": leader.get("name", ""),
            "leader_count": leader.get("count", 0),
            "assigned": total > 0,
            "staff": staff,
            "off_count": len(day0.get("off") or []),
        }
    elif (cleaning or {}).get("error"):
        out["cleaning"]["error"] = str(cleaning.get("error"))[:120]

    try:
        rows = _airbnb_source_rows(token, f"{AIRBNB_TAB}!A1:I", None, source_rows, source_error)
    except Exception as e:
        out["airbnb"]["error"] = f"{type(e).__name__}: {str(e)[:90]}"
        out["airbnb"]["vacant"] = []  # Unknown is not five confirmed empty rooms.
        out["airbnb"]["tomorrow"]["vacant"] = []
        return out

    h_idx = None
    for i, r in enumerate(rows):
        if r and str(r[0]).strip() == "예약코드":
            h_idx = i
            break
    if h_idx is None:
        out["airbnb"]["error"] = "원장 헤더(예약코드) 없음"
        out["airbnb"]["vacant"] = []
        out["airbnb"]["tomorrow"]["vacant"] = []
        return out

    if not ledger_header_matches(rows[h_idx]):
        out["airbnb"]["error"] = "원장 헤더 열 매핑 변경"
        out["airbnb"]["vacant"] = []
        out["airbnb"]["tomorrow"]["vacant"] = []
        return out

    # 예약코드 하나가 지급 행 여러 개로 쪼개질 수 있어 코드+체크인+체크아웃으로 묶고,
    # 취소가 아닌 행을 우선한다.
    by_key = {}
    for r in rows[h_idx + 1:]:
        if not r or len(r) < 4:
            continue
        code = str(r[0]).strip()
        if not code.startswith("HM"):
            continue
        room = ledger_room(r[1])
        ci, co = norm_date(r[2]), norm_date(r[3])
        if not (room and ci and co) or co < ci:
            continue
        status = str(r[8]).strip() if len(r) > 8 else ""
        key = (code, ci, co, room)
        cur = by_key.get(key)
        canceled = ledger_status(status) == "cancelled"
        if cur is None or (cur["canceled"] and not canceled):
            by_key[key] = {
                "code": code, "room": room, "checkin": ci, "checkout": co,
                "who": _ops_who(r[5] if len(r) > 5 else ""), "status": status, "canceled": canceled,
            }

    valid = [v for v in by_key.values() if not v["canceled"]]
    canceled = [v for v in by_key.values() if v["canceled"]]
    checkins = sorted([v for v in valid if v["checkin"] == today], key=lambda x: x["room"])
    checkouts = sorted([v for v in valid if v["checkout"] == today], key=lambda x: x["room"])
    occupied = sorted([v for v in valid if v["checkin"] <= today < v["checkout"]], key=lambda x: x["room"])
    occupied_rooms = {v["room"] for v in occupied}
    # 내일도 같은 원장에서 같은 방식으로 센다(호실 번호까지). 날짜가 없으면 ok=False 로 둔다.
    tmr_date = out["tomorrow"].get("date") or ""
    tmr_in = sorted([v for v in valid if tmr_date and v["checkin"] == tmr_date], key=lambda x: x["room"])
    tmr_out = sorted([v for v in valid if tmr_date and v["checkout"] == tmr_date], key=lambda x: x["room"])
    tmr_occupied = {v["room"] for v in valid if tmr_date and v["checkin"] <= tmr_date < v["checkout"]}
    out["airbnb"] = {
        "ok": True,
        "checkin": len(checkins),
        "checkout": len(checkouts),
        "checkin_rows": [{"room": v["room"], "code": v["code"], "checkout": v["checkout"], "who": v["who"]} for v in checkins],
        "checkout_rows": [{"room": v["room"], "code": v["code"], "checkin": v["checkin"], "who": v["who"]} for v in checkouts],
        "occupied": [{"room": v["room"], "code": v["code"], "checkout": v["checkout"], "who": v["who"]} for v in occupied],
        "vacant": [r for r in NOOK_ROOMS if r not in occupied_rooms],
        "canceled": len([v for v in canceled if v["checkin"] == today or v["checkout"] == today]),
        "error": "",
        "tomorrow": {
            "ok": bool(tmr_date),
            "date": tmr_date,
            "checkin_count": len(tmr_in),
            "checkout_count": len(tmr_out),
            "checkin_rooms": [v["room"] for v in tmr_in],
            "checkout_rooms": [v["room"] for v in tmr_out],
            "checkin_rows": [{"room": v["room"], "code": v["code"], "checkout": v["checkout"], "who": v["who"]} for v in tmr_in],
            "checkout_rows": [{"room": v["room"], "code": v["code"], "checkin": v["checkin"], "who": v["who"]} for v in tmr_out],
            "vacant": [r for r in NOOK_ROOMS if r not in tmr_occupied],
        },
    }
    return out


DEADLINE_FULL_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[\sT]+(\d{1,2}):(\d{2})$")
DEADLINE_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})$")


def deadline_is_overdue(raw, now_str: str) -> bool:
    """마감 셀이 실제 날짜·시각일 때만 기한 초과로 센다.

    빈 칸, `상시`, `미정` 같은 글자, 날짜만 있는 셀을 문자열 비교로 넘기면
    전부 기한 초과로 잡힌다(2026-12-05 정리). 규칙 6 개정으로 `상시` 티켓은
    마감을 비우므로, 마감이 없거나 날짜가 아니면 기한 초과가 아니다.
    """
    v = str(normalize_deadline(raw) or "").strip()
    if not v:
        return False
    m = DEADLINE_FULL_RE.match(v)
    if m:
        norm = f"{m.group(1)} {int(m.group(2)):02d}:{m.group(3)}"
        return norm < now_str
    m2 = DEADLINE_DATE_RE.match(v)
    if m2:
        return m2.group(1) < now_str[:10]
    return False


def _archive_text(row, column) -> str:
    if column is None or column >= len(row):
        return ""
    return str(row[column] or "").strip()


def _archive_header(value) -> str:
    return re.sub(r"[\s·ㆍ]", "", str(value or "")).lower()


def _archive_ticket(value) -> str:
    value = str(value or "").strip()
    return value if re.fullmatch(r"T-\d+", value, re.I) else ""


def _archive_stamp(value) -> bool:
    value = str(value or "").strip()
    return bool(re.fullmatch(
        r"\d{4}[-./]\s*\d{1,2}[-./]\s*\d{1,2}\.?(?:[ T]+\d{1,2}:\d{2}(?::\d{2})?)?(?:\s*JST)?",
        value,
    ) and norm_date(value))


def _done_identity(record) -> str:
    return str(record.get("ticket") or record.get("title") or "").strip()


def _done_record_fingerprint(record) -> str:
    fields = ("ticket", "area", "owner", "title", "done_time", "archived_at")
    raw = json.dumps({k: record.get(k, "") for k in fields}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def build_completed_archive(rows: list, *, counts: dict = None) -> tuple:
    """Read the archive header, including older queue-shaped rows mixed into it.

    The current archive omits the queue's deadline column (N/P/Q), but older
    rows retain it (O/Q/R). Some ticketless queue-shaped rows have the archive
    date in Q rather than R. Use corroborating deadline, title and evidence-link
    cells to recognize that hybrid; arbitrary title/memo text is not an ID.
    Notification aliases remain internal and are removed before encryption.
    """
    if not rows or not any(any(str(c or "").strip() for c in r) for r in rows):
        return [], {}
    names = {
        "title": {"제목요청요약", "제목", "title"},
        "status": {"상태", "status"},
        "ticket": {"티켓번호", "ticket"},
        "archived_at": {"보관일", "보관시각", "보관일시", "archived_at"},
        "done_time": {"최종완료시각", "done_time"},
        "area": {"영역", "area"},
        "owner": {"실행담당", "owner"},
    }
    columns = None
    header_row = None
    for idx, row in enumerate(rows[:20]):
        found = {field: next((i for i, cell in enumerate(row)
                              if _archive_header(cell) in aliases), None)
                 for field, aliases in names.items()}
        if all(found[k] is not None for k in ("title", "ticket", "archived_at", "status")):
            columns, header_row = found, idx
            break
    if columns is None:
        raise ValueError("Completed archive header must identify title, status, ticket and archive date")

    records, aliases = [], {}
    legacy_rows = non_ticket_cells = mixed_rows = missing_archive_dates = invalid_archive_dates = date_titles = 0
    known_layout = tuple(columns[k] for k in ("title", "ticket", "archived_at")) in (
        (13, 15, 16), (14, 16, 17),
    )
    for row in rows[header_row + 1:]:
        selected = columns.copy()
        mixed = False
        if known_layout:
            compact_id, legacy_id = _archive_ticket(_archive_text(row, 15)), _archive_ticket(_archive_text(row, 16))
            n, o, p, q, r = (_archive_text(row, i) for i in (13, 14, 15, 16, 17))
            if compact_id and not legacy_id:
                selected.update(title=13, ticket=15, archived_at=16)
            elif legacy_id and not compact_id:
                selected.update(title=14, ticket=16, archived_at=17)
            elif (_archive_stamp(n) and re.search(r"[ T]\d{1,2}:\d{2}", n)
                  and o and not _archive_stamp(o) and not _archive_ticket(o)
                  and not re.search(r"https?://", o, re.I)
                  and re.search(r"https?://", p, re.I)
                  and _archive_stamp(q) and not r):
                # Deadline N, title O, evidence P, archive date Q, no ID.
                selected.update(title=14, ticket=None, archived_at=16)
                mixed = True
            elif _archive_stamp(q) and not legacy_id:
                # An archive date in Q also identifies current ticketless rows.
                selected.update(title=13, ticket=15, archived_at=16)
            elif o and (
                (not n or _archive_stamp(n)) and (_archive_stamp(r) or (not q and not r))
                or n in {"상시", "미정"} and not q and _archive_stamp(r)
            ):
                # Legacy ticketless rows can have an empty archive date too.
                # A dated R also supports known non-date deadline placeholders;
                # arbitrary N titles plus an extra R cell still use the header.
                selected.update(title=14, ticket=16, archived_at=17)

        title = _archive_text(row, selected["title"])
        if not title or (_archive_header(title) in names["title"]
                         and _archive_header(_archive_text(row, selected["ticket"])) in names["ticket"]):
            continue
        status = _archive_header(_archive_text(row, selected["status"]))
        if status == "결정필요" and counts is not None:
            counts["decision_needed"] = counts.get("decision_needed", 0) + 1
        # Location in the archive is not evidence of completion.
        if status != "완료":
            continue
        raw_ticket = _archive_text(row, selected["ticket"])
        ticket = _archive_ticket(raw_ticket)
        archived_at = _archive_text(row, selected["archived_at"])
        record = {
            "ticket": ticket,
            "area": _archive_text(row, selected.get("area")),
            "owner": _archive_text(row, selected.get("owner")),
            "title": title,
            "done_time": _archive_text(row, selected.get("done_time")) or archived_at,
            "archived_at": archived_at,
        }
        records.append(record)
        legacy_rows += int(known_layout and selected["title"] == 14)
        non_ticket_cells += int(bool(raw_ticket and not ticket))
        mixed_rows += int(mixed)
        missing_archive_dates += int(not archived_at)
        invalid_archive_dates += int(bool(archived_at) and not _archive_stamp(archived_at))
        date_titles += int(_archive_stamp(title))

        # v2 chose the compact layout for these hybrid rows. Migrate only
        # when the prior published record and notification state both match.
        if mixed:
            prior_v2 = dict(record, title=n, archived_at=q,
                            done_time=_archive_text(row, selected.get("done_time")) or q)
            aliases.setdefault(_done_identity(record), []).append({
                "record": _done_record_fingerprint(prior_v2),
                "key": hashlib.sha256(_done_identity(prior_v2).encode("utf-8")).hexdigest(),
                "mixed_archive": True,
            })

        # Reconstruct exactly what the previous parser would have published.
        # Hashes, rather than source memos, are used for the one-time migration.
        if len(row) >= 15 and str(row[14]).strip():
            old = {
                "ticket": row[16] if len(row) > 16 else "",
                "area": row[1] if len(row) > 1 else "",
                "owner": row[4] if len(row) > 4 else "",
                "title": row[14],
                "done_time": (row[11] if len(row) > 11 and str(row[11]).strip()
                              else (row[17] if len(row) > 17 else "")),
                "archived_at": row[17] if len(row) > 17 else "",
            }
            old_key = _done_identity(old)
            if old_key:
                aliases.setdefault(_done_identity(record), []).append({
                    "record": _done_record_fingerprint(old),
                    "key": hashlib.sha256(old_key.encode("utf-8")).hexdigest(),
                })
    print(f"ARCHIVE_PARSE records={len(records)} legacy={legacy_rows} non_ticket_cells={non_ticket_cells}"
          f" mixed={mixed_rows} missing_archive_dates={missing_archive_dates}"
          f" invalid_archive_dates={invalid_archive_dates} date_titles={date_titles}")
    return records, aliases


def _lounge_stamp_key(value):
    """Match a lounge timestamp across '2027-01-01 9:05' and '2027-01-01 09:05 JST'."""
    m = re.match(r"\s*(\d{4})-(\d{1,2})-(\d{1,2})[ T]+(\d{1,2}):(\d{2})", str(value or ""))
    if not m:
        return ""
    return "%04d-%02d-%02d %02d:%02d" % tuple(int(g) for g in m.groups())


def _lounge_reply_row(raw, entries, self_row):
    """Resolve a '답글대상' cell (R381 / 381 / 시각|이름) to a parent sheet row."""
    ref = str(raw or "").strip()
    if not ref:
        return 0
    m = re.fullmatch(r"[Rr]?\s*(\d{1,6})", ref)
    if m:
        row = int(m.group(1))
        if row != self_row and any(e.get("row") == row for e in entries):
            return row
        return 0
    if "|" in ref:
        stamp, _, who = ref.partition("|")
        key = (_lounge_stamp_key(stamp), who.strip())
        for e in entries:
            if e.get("row") != self_row and (_lounge_stamp_key(e.get("time")), str(e.get("name") or "").strip()) == key:
                return e.get("row") or 0
    return 0


def _lounge_entries(l_rows):
    """Sheet rows (row 2+) with text → lounge entries, with reaction (E) and replyTo (F)."""
    entries, refs = [], []
    for row_no, r in enumerate((l_rows or [])[1:], start=2):
        if len(r) < 4 or not str(r[3]).strip():
            continue
        entries.append({
            "row": row_no,
            "time": r[0] if len(r) > 0 else "",
            "name": r[1] if len(r) > 1 else "",
            "tag": r[2] if len(r) > 2 else "잡담",
            "text": r[3] if len(r) > 3 else "",
            "reaction": " ".join(str(r[4] if len(r) > 4 and r[4] is not None else "").split()),
            "replyTo": "",
        })
        refs.append(r[5] if len(r) > 5 else "")
    for entry, raw_ref in zip(entries, refs):
        target = _lounge_reply_row(raw_ref, entries, entry["row"])
        entry["replyTo"] = ("R%d" % target) if target else ""
    return entries


# ───────── 🎤 오시스테 탭 — oshiste.com 공개 요약 JSON 읽기 전용 (0 크레딧) ─────────
OSHISTE_PUBLIC_BASE = "https://oshiste.com/data/"
OSHISTE_SOURCES = {
    "events": "idol_availability.json",
    "profile": "targets/missing_profiles.json",
    "sns": "idol_sns_totals.json",
    "member_sns": "idol_member_sns.json",
    "followers": "idol_member_followers.json",
    "teams": "idol_teams.json",
    # 팀 프로필(memberProfiles) — 지역별 총 멤버(분모) 실측. idol_member_followers.json counts.totalMembers 와 같은 원천.
    "team_profiles": "idol_team_profiles.json",
    # 지역별 프로필 커버리지 — 팀 활동 거점(base)이 빈 팀은 공연 지역으로 실측 보완한다.
    "portal_events": "idol_portal_events.json",
    "auto_events": "idol_events_auto.json",
    # 지역별 공연 수 — availability 이벤트 id 에 공연 지역(region)을 붙인다.
    "planner_events": "idol_planner_events.json",
    # 6칸 SNS 상태 스냅샷(실측 완료·비공개·정지·계정 없음·미확인·대상 아님) — 팀/멤버 × 지역 × 플랫폼.
    "sns_status": "targets/sns_status_summary.json",
    # 이벤트 포스터 수집률 — 공개 포스터 사이드카(ok 이벤트)와 수집 캐시 state(상태별 건수).
    "event_posters": "idol_event_posters.json",
    "poster_state": "idol_event_posters_state.json",
}

# 🖼️ 이벤트 포스터 수집률 — 지원 도메인은 oshiste scripts/collect_event_posters.py 의
# SOURCE_BY_HOST + BLOCKED_HOSTS 와 같은 목록이다(추정·축약 없이 그대로 둔다).
OS_POSTER_SOURCE_HOSTS = (
    "ticketdive.com", "t-dv.com", "livepocket.jp", "tiget.net",
    "ticketlink.co.kr", "world.nol.com", "ticket.melon.com", "eplus.jp",
)
OS_POSTER_BLOCKED_HOSTS = ("w.pia.jp", "t.pia.jp")
OS_POSTER_SUPPORTED_HOSTS = OS_POSTER_SOURCE_HOSTS + OS_POSTER_BLOCKED_HOSTS
# 상태 순서 — 화면 범례·막대 순서와 같다. 대기는 state 에 아직 항목이 없는(수집 전) 공연.
OS_POSTER_STATUS_ORDER = ("ok", "no_poster", "pending", "failed", "blocked")
OS_POSTER_STATUS_LABELS = {
    "ok": "완료", "no_poster": "포스터 없음", "pending": "대기",
    "failed": "일시 실패", "blocked": "차단",
}
OS_POSTER_WINDOW_DAYS = 7

# 지역·구분(티어) 커버리지 — 오시스테 ranking/멤버 팔로워와 같은 지역 분류 규칙(추측 금지)
OS_REGION_ORDER = ("tokyo", "osaka", "nagoya", "fukuoka", "other", "unknown")
OS_REGION_LABELS = {
    "tokyo": "도쿄", "osaka": "오사카", "nagoya": "나고야",
    "fukuoka": "후쿠오카", "other": "기타", "unknown": "미분류",
}
OS_TIER_ORDER = ("major", "underground", "other")
OS_TIER_LABELS = {"major": "메이저", "underground": "지하아이돌", "other": "그 외"}
# 공연 지역 슬러그 → 오시스테 공연 필터와 같은 표시 이름(ranking 팀 지역 버킷과는 별개)
OS_EVENT_REGION_ORDER = ("tokyo", "osaka", "kobe", "other", "korea", "unknown")
OS_EVENT_REGION_LABELS = {
    "tokyo": "도쿄·요코하마", "osaka": "오사카", "kobe": "고베",
    "other": "나고야·후쿠오카", "korea": "서울·부산", "unknown": "지역 미상",
}
_OS_TEAM_NORM_RE = re.compile(r"[^0-9a-z\u3041-\u30ff\u4e00-\u9fff\uac00-\ud7a3]+")
_OS_NAGOYA_KEYS = ("愛知", "名古屋", "아이치", "나고야")
_OS_FUKUOKA_KEYS = ("福岡", "博多", "후쿠오카", "하카타")
# 공연 이벤트 region 슬러그 → 지역 버킷. 고베·기타·한국은 ranking 의 '기타' 버킷으로 모은다.
_OS_EVENT_REGION = {"tokyo": "tokyo", "osaka": "osaka", "kobe": "other", "other": "other", "korea": "other"}


def _oshiste_fetch_json(path: str, timeout: int = 25):
    """oshiste.com 공개 JSON 하나를 읽는다. 저장소는 건드리지 않는다(read-only)."""
    url = OSHISTE_PUBLIC_BASE + path
    req = urllib.request.Request(
        url, headers={"User-Agent": "MintOfficeSync/1.0 (read-only summary)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        status = getattr(resp, "status", 200)
        if status != 200:
            raise RuntimeError("http_%s" % status)
        raw = resp.read(16 * 1024 * 1024)
    return json.loads(raw.decode("utf-8"))


def _os_int(value):
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _os_num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _os_str(value):
    return value.strip() if isinstance(value, str) else ""


def _os_team_key(name) -> str:
    """공연 출연진 ↔ 팀 이름 비교용 — 오시스테 norm_team_key 와 같은 규칙(NFKC 소문자, 문자·숫자만)."""
    s = unicodedata.normalize("NFKC", str(name or "")).lower()
    return _OS_TEAM_NORM_RE.sub("", s)


def _os_region_from_base(team: dict) -> str:
    """팀 프로필의 활동 거점(base/baseKo) 표기만으로 지역 분류 — 오시스테 region_of 와 같은 규칙."""
    raw = _os_str(team.get("base")) or _os_str(team.get("baseKo"))
    if not raw:
        return ""
    s = unicodedata.normalize("NFKC", raw)
    if "大阪" in s or "오사카" in s:
        return "osaka"
    if "東京" in s or "도쿄" in s:
        return "tokyo"
    if any(k in s for k in _OS_NAGOYA_KEYS):
        return "nagoya"
    if any(k in s for k in _OS_FUKUOKA_KEYS):
        return "fukuoka"
    return "other"


def _os_event_regions(docs) -> tuple:
    """공연 문서들 → ({정규화 팀명: {지역: 횟수}}, 모든 공연 문서를 읽었는지)."""
    out, all_ok = {}, True
    for doc in docs:
        events = doc.get("events") if isinstance(doc, dict) else None
        if not isinstance(events, list):
            all_ok = False
            continue
        for ev in events:
            if not isinstance(ev, dict):
                continue
            reg = _OS_EVENT_REGION.get(_os_str(ev.get("region")))
            if not reg:
                continue
            names = []
            lineup = ev.get("lineup")
            if isinstance(lineup, list):
                names.extend(x for x in lineup if isinstance(x, str))
            # portal·auto 이벤트의 artist 는 팀명이 아니라 공연 제목이라 출연진(lineup)만 쓴다.
            for nm in names:
                key = _os_team_key(nm)
                if not key:
                    continue
                counts = out.setdefault(key, {})
                counts[reg] = counts.get(reg, 0) + 1
    return out, all_ok


OS_TOP_REGION_LABELS = {
    "all": "전체", "tokyo": "도쿄·요코하마", "osaka": "오사카", "kobe": "고베",
    "other": "나고야·후쿠오카", "korea": "서울·부산",
}
OS_TOP_N = 10


def _os_build_top_teams(teams_doc, avail_doc, event_docs):
    """지하아이돌(category=underground) 팀별 출연 이벤트 수 — 전체·지역별 TOP 10.

    · 공연 = idol_availability.json 이벤트 id 와 일치하는 idol_portal_events.json · idol_events_auto.json.
    · 공연 문서 하나라도 못 읽으면 빠진 이벤트로 순위가 기울므로 집계하지 않는다(ok=False).
    · 출연진은 lineup 필드만 센다(같은 이벤트에 같은 팀이 두 번 적혀도 1회).
    """
    teams = teams_doc.get("teams") if isinstance(teams_doc, dict) else None
    avail = avail_doc.get("events") if isinstance(avail_doc, dict) else None
    if not isinstance(teams, list) or not isinstance(avail, list) or not avail:
        return None
    for doc in event_docs:
        if not (isinstance(doc, dict) and isinstance(doc.get("events"), list)):
            return None
    und = {}
    for t in teams:
        if (isinstance(t, dict) and _os_str(t.get("target_type")) == "idol"
                and _os_str(t.get("category")).lower() == "underground"):
            name = _os_str(t.get("name"))
            key = _os_team_key(name)
            if name and key:
                und[key] = name
    if not und:
        return None
    avail_ids = {_os_str(ev.get("id")) for ev in avail if isinstance(ev, dict) and _os_str(ev.get("id"))}
    all_counts = {}
    region_counts = {k: {} for k in OS_EVENT_REGION_ORDER if k != "unknown"}
    seen_events, used_events = set(), 0
    for doc in event_docs:
        for ev in doc.get("events"):
            if not isinstance(ev, dict):
                continue
            eid = _os_str(ev.get("id"))
            lineup = ev.get("lineup")
            if not eid or eid not in avail_ids or eid in seen_events or not isinstance(lineup, list):
                continue
            seen_events.add(eid)
            used_events += 1
            keys = {_os_team_key(x) for x in lineup if isinstance(x, str)}
            keys = [k for k in keys if k in und]
            if not keys:
                continue
            reg = _os_str(ev.get("region"))
            for k in keys:
                all_counts[k] = all_counts.get(k, 0) + 1
                if reg in region_counts:
                    region_counts[reg][k] = region_counts[reg].get(k, 0) + 1
    if not all_counts:
        return None

    def top(counter):
        items = sorted(counter.items(), key=lambda kv: (-kv[1], und[kv[0]]))
        return [{"name": und[k], "count": n} for k, n in items[:OS_TOP_N]]

    regions = [{"key": "all", "label": OS_TOP_REGION_LABELS["all"], "teams": top(all_counts)}]
    for k in OS_EVENT_REGION_ORDER:
        if k != "unknown" and region_counts.get(k):
            regions.append({"key": k, "label": OS_TOP_REGION_LABELS[k], "teams": top(region_counts[k])})
    return {"ok": True, "events": used_events, "teams": len(all_counts), "regions": regions}


def _os_build_event_regions(avail_doc, region_docs):
    """idol_availability.json 공연 이벤트 id → 공연 지역별 건수 집계.

    · availability 이벤트에는 지역이 없으므로 id 로 idol_planner_events.json(주) ·
      idol_portal_events.json · idol_events_auto.json 의 region 을 찾아 붙인다.
    · 못 찾은 이벤트는 지어내지 않고 '지역 미상'(unknown)으로 따로 센다.
    """
    events = avail_doc.get("events") if isinstance(avail_doc, dict) else None
    if not isinstance(events, list) or not events:
        return None
    by_id = {}
    for doc in region_docs:
        evs = doc.get("events") if isinstance(doc, dict) else None
        if not isinstance(evs, list):
            continue
        for ev in evs:
            if not isinstance(ev, dict):
                continue
            eid = _os_str(ev.get("id"))
            reg = _os_str(ev.get("region"))
            if eid and reg and eid not in by_id:
                by_id[eid] = reg
    counts = {k: 0 for k in OS_EVENT_REGION_ORDER}
    for ev in events:
        if not isinstance(ev, dict):
            continue
        reg = by_id.get(_os_str(ev.get("id")), "")
        bucket = reg if reg in OS_EVENT_REGION_LABELS and reg != "unknown" else "unknown"
        counts[bucket] += 1
    total = sum(counts.values())
    if not total or counts["unknown"] == total:
        return {"ok": False, "total": total, "rows": [],
                "unknown": counts["unknown"], "mapped": 0}
    rows = [{"key": k, "label": OS_EVENT_REGION_LABELS[k], "count": counts[k],
             "pct": round(counts[k] / total * 100, 1)}
            for k in OS_EVENT_REGION_ORDER if counts[k]]
    rows.sort(key=lambda r: (1 if r["key"] == "unknown" else 0, -r["count"],
                             OS_EVENT_REGION_ORDER.index(r["key"])))
    return {"ok": True, "total": total, "rows": rows,
            "unknown": counts["unknown"], "mapped": total - counts["unknown"]}


def _os_cov_row(key, label, covered, empty):
    total = covered + empty
    return {
        "key": key, "label": label, "covered": covered, "total": total,
        "empty": empty,
        "pct": round(covered / total * 100, 2) if total else None,
    }


OS_SNS_PLATFORMS = ("x", "youtube", "instagram", "tiktok")
OS_MEMBER_SNS_PLATFORMS = ("x", "instagram", "tiktok")


def _os_team_region_index(teams_doc, event_docs):
    """idol 팀 지역 분류 색인 — 지역별 프로필 커버리지·지역별 SNS 집계가 함께 쓰는 단 하나의 규칙.

    · 지역: 팀의 활동 거점(base/baseKo) → 없으면 공연 출연 이벤트의 region 최빈값(primary) → 그래도 없으면 unknown.
    · regions 는 idol_teams 순서와 같은 지역 목록, by_key/by_name 은 다른 원천의 같은 팀을 찾는 색인,
      counts 는 지역별 idol 팀 수다.
    """
    teams = teams_doc.get("teams") if isinstance(teams_doc, dict) else None
    if not isinstance(teams, list):
        return None
    idol_teams = [t for t in teams
                  if isinstance(t, dict) and _os_str(t.get("target_type")) == "idol" and _os_str(t.get("name"))]
    if not idol_teams:
        return None
    ev_regions, event_map_ok = _os_event_regions(event_docs)
    regions = []
    sources = {"direct": 0, "event": 0, "unknown": 0}
    counts = {k: 0 for k in OS_REGION_ORDER}
    by_key, by_name = {}, {}
    for team in idol_teams:
        name = _os_str(team.get("name"))
        key = _os_team_key(name)
        region = _os_region_from_base(team)
        if region:
            sources["direct"] += 1
        else:
            counts_ev = ev_regions.get(key)
            if counts_ev:
                region = max(counts_ev.items(), key=lambda kv: (kv[1], -OS_REGION_ORDER.index(kv[0])))[0]
                sources["event"] += 1
            else:
                region = "unknown"
                sources["unknown"] += 1
        regions.append(region)
        counts[region] += 1
        if key and key not in by_key:
            by_key[key] = region
        if name not in by_name:
            by_name[name] = region
    return {"teams": idol_teams, "regions": regions, "counts": counts, "sources": sources,
            "event_map": event_map_ok, "by_key": by_key, "by_name": by_name}


def _os_region_lookup(index, name="", team_key=""):
    """지역 색인에서 팀 지역을 찾는다. 없으면 '' — 호출부가 근거 있는 필드로만 보완한다."""
    if not index:
        return ""
    for key in (_os_team_key(name) if name else "", _os_team_key(team_key) if team_key else "", team_key or ""):
        if key and key in index["by_key"]:
            return index["by_key"][key]
    if name and name in index["by_name"]:
        return index["by_name"][name]
    return ""


def _os_row_region(index, row, name=None):
    """색인에 없는 팀 행의 지역 — 활동 거점(base) → 그 행의 지역 필드(있으면) → unknown."""
    nm = _os_str(row.get("name")) if name is None else _os_str(name)
    found = _os_region_lookup(index, nm, _os_str(row.get("teamKey")))
    if found:
        return found
    base = _os_region_from_base(row)
    if base:
        return base
    own = _os_str(row.get("region"))
    if own in OS_REGION_ORDER:
        return own
    return "unknown"


def _os_build_sns_by_region(index, sns_doc):
    """📣 4대 SNS 실측 합계의 지역별 집계 — 지역별 프로필 커버리지와 같은 지역 분류를 쓴다.

    · denom = 그 지역 idol 팀 수(커버리지 카드의 지역별 total 과 같은 숫자).
    · teams = SNS 값이 하나라도 실측된 팀 수, team_counts = 플랫폼별 보유 팀 수, totals = 실측 합계.
    · 실측 행이 하나도 없는 지역은 totals 를 0 이 아니라 None 으로 둔다.
    """
    rows = sns_doc.get("teams") if isinstance(sns_doc, dict) else None
    if not index or not isinstance(rows, list) or not rows:
        return {}
    out = {}
    for k in OS_REGION_ORDER:
        out[k] = {"key": k, "label": OS_REGION_LABELS[k], "denom": index["counts"].get(k, 0),
                  "teams": 0, "team_counts": {p: 0 for p in OS_SNS_PLATFORMS},
                  "totals": {p: 0 for p in OS_SNS_PLATFORMS}, "total": 0}
    for row in rows:
        if not isinstance(row, dict):
            continue
        exp = out[_os_row_region(index, row)]
        got = False
        for p in OS_SNS_PLATFORMS:
            val = _os_int(row.get(p))
            if val is not None:
                exp["totals"][p] += val
                exp["team_counts"][p] += 1
                got = True
        if got:
            exp["teams"] += 1
    for exp in out.values():
        if exp["teams"]:
            # 그 플랫폼을 실측한 팀이 한 팀도 없으면 합계는 0 이 아니라 None(미수집)이다.
            exp["totals"] = {p: (exp["totals"][p] if exp["team_counts"][p] else None) for p in OS_SNS_PLATFORMS}
            vals = [v for v in exp["totals"].values() if v is not None]
            exp["total"] = sum(vals) if vals else None
        else:
            exp["totals"] = {p: None for p in OS_SNS_PLATFORMS}
            exp["total"] = None
    return out


def _os_build_member_sns_by_region(index, profiles_doc, followers_doc, member_sns_doc):
    """👤 멤버 3대 SNS 보유 현황의 지역별 집계.

    · total_members = 그 지역 팀 프로필(idol_team_profiles.json memberProfiles)의 총 멤버 수(분모).
      전 지역 합 = idol_member_followers.json counts.totalMembers 와 같은 숫자다.
    · counts/followers/uncollected = idol_member_sns.json 멤버별 실측값을 팀 지역으로 나눠 센 값.
      팔로워가 하나도 없는 플랫폼은 0 이 아니라 None, 실측 멤버가 없는 지역은 counts 도 None.
    """
    rows = member_sns_doc.get("members") if isinstance(member_sns_doc, dict) else None
    prof_teams = profiles_doc.get("teams") if isinstance(profiles_doc, dict) else None
    fl_members = followers_doc.get("members") if isinstance(followers_doc, dict) else None
    if (not index or not isinstance(rows, list) or not rows
            or not isinstance(prof_teams, list) or not prof_teams
            or not isinstance(fl_members, list) or not fl_members):
        return {}
    out = {}
    for k in OS_REGION_ORDER:
        out[k] = {"key": k, "label": OS_REGION_LABELS[k], "total_members": 0, "members": 0,
                  "counts": {p: 0 for p in OS_MEMBER_SNS_PLATFORMS},
                  "followers": {p: 0 for p in OS_MEMBER_SNS_PLATFORMS},
                  "uncollected": {p: 0 for p in ("instagram", "tiktok")}}
    for team in prof_teams:
        if not isinstance(team, dict):
            continue
        mp = team.get("memberProfiles")
        n = len(mp) if isinstance(mp, list) else 0
        if n:
            out[_os_row_region(index, team)]["total_members"] += n
    handle_region = {}
    for m in fl_members:
        if not isinstance(m, dict):
            continue
        handle = _os_str(m.get("handle")).lower()
        if not handle:
            continue
        r = _os_region_lookup(index, _os_str(m.get("team")), _os_str(m.get("teamKey")))
        if not r:
            own = _os_str(m.get("region"))
            r = own if own in OS_REGION_ORDER else (_os_region_from_base(m) or "unknown")
        handle_region[handle] = r
    seen = {p: {k: 0 for k in OS_REGION_ORDER} for p in OS_MEMBER_SNS_PLATFORMS}
    for row in rows:
        if not isinstance(row, dict):
            continue
        exp = out[handle_region.get(_os_str(row.get("handle")).lower(), "unknown")]
        exp["members"] += 1
        for p in OS_MEMBER_SNS_PLATFORMS:
            val = _os_int(row.get(p))
            if val is not None:
                exp["counts"][p] += 1
                exp["followers"][p] += val
                seen[p][exp["key"]] += 1
            elif p in exp["uncollected"]:
                exp["uncollected"][p] += 1
    for exp in out.values():
        if not exp["members"]:
            exp["counts"] = {p: None for p in OS_MEMBER_SNS_PLATFORMS}
            exp["followers"] = {p: None for p in OS_MEMBER_SNS_PLATFORMS}
            exp["uncollected"] = {p: None for p in ("instagram", "tiktok")}
            continue
        exp["followers"] = {p: (exp["followers"][p] if seen[p][exp["key"]] else None)
                             for p in OS_MEMBER_SNS_PLATFORMS}
    return out


def _os_build_breakdown(teams_doc, profile_doc, event_docs, region_index=None):
    """idol 팀 목록·빈 프로필 items·공연 지역으로 지역별/구분별 커버리지를 실측 집계한다.

    · 지역: 팀의 활동 거점(base) → 없으면 공연 출연 이벤트의 region 최빈값(primary) → 그래도 없으면 미분류.
    · 구분: idol_teams.json category (major / underground / 그 외=artist·미분류).
    · 커버(covered) = missing_profiles.json items 에 없는 idol 팀 (빈 팀 = items 에 있는 팀).
    """
    teams = teams_doc.get("teams") if isinstance(teams_doc, dict) else None
    items = profile_doc.get("items") if isinstance(profile_doc, dict) else None
    if not isinstance(teams, list) or not isinstance(items, list):
        return None
    empty_names = set()
    for it in items:
        if isinstance(it, dict) and _os_str(it.get("name")):
            empty_names.add(_os_str(it.get("name")))
    idol_teams = [t for t in teams
                  if isinstance(t, dict) and _os_str(t.get("target_type")) == "idol" and _os_str(t.get("name"))]
    if not idol_teams:
        return None
    index = region_index or _os_team_region_index(teams_doc, event_docs)
    if not index or len(index["regions"]) != len(idol_teams):
        return None
    reg_counts = {k: [0, 0] for k in OS_REGION_ORDER}
    tier_counts = {k: [0, 0] for k in OS_TIER_ORDER}
    other_detail = {"artist": 0, "unclassified": 0}
    for team, region in zip(idol_teams, index["regions"]):
        name = _os_str(team.get("name"))
        slot = 1 if name in empty_names else 0  # [covered, empty]
        reg_counts[region][slot] += 1
        cat = _os_str(team.get("category")).lower()
        if cat == "major":
            tier = "major"
        elif cat == "underground":
            tier = "underground"
        else:
            tier = "other"
            if cat == "artist":
                other_detail["artist"] += 1
            else:
                other_detail["unclassified"] += 1
        tier_counts[tier][slot] += 1
    rows = [_os_cov_row(k, OS_REGION_LABELS[k], reg_counts[k][0], reg_counts[k][1])
            for k in OS_REGION_ORDER if sum(reg_counts[k])]
    # 미분류는 맨 아래, 나머지는 커버리지 낮은 순(같으면 팀 수 많은 순)
    rows.sort(key=lambda r: (1 if r["key"] == "unknown" else 0,
                             r["pct"] if r["pct"] is not None else 999.0,
                             -r["total"], OS_REGION_ORDER.index(r["key"])))
    tier_rows = [_os_cov_row(k, OS_TIER_LABELS[k], tier_counts[k][0], tier_counts[k][1])
                 for k in OS_TIER_ORDER if sum(tier_counts[k])]
    return (
        {"ok": True, "rows": rows, "sources": dict(index["sources"]), "event_map": index["event_map"]},
        {"ok": True, "rows": tier_rows, "other_detail": other_detail},
    )


OS_SNS_STATUS_ORDER = ("measured", "private", "suspended", "no_account", "unchecked", "excluded")


def _os_build_sns_status(doc):
    """🎤 6칸 SNS 상태 스냅샷 → 팀/멤버 × 지역 × 플랫폼별 6칸 수(공개 JSON 그대로, 추정 0).

    구조가 어긋나면(6칸 합 ≠ 분모 등) 그 지역/플랫폼을 버리고, 팀·멤버 전체(all)가 없으면 None(확인 불가).
    """
    if not isinstance(doc, dict):
        return None
    order = doc.get("statusOrder")
    if not isinstance(order, list) or set(order) != set(OS_SNS_STATUS_ORDER) or len(order) != len(OS_SNS_STATUS_ORDER):
        return None
    labels = doc.get("statusLabels") if isinstance(doc.get("statusLabels"), dict) else {}
    out = {"ok": False, "as_of": _os_str(doc.get("generatedAt")),
           "statuses": list(OS_SNS_STATUS_ORDER),
           "labels": {k: (_os_str(labels.get(k)) or k) for k in OS_SNS_STATUS_ORDER},
           "team": {}, "member": {}}
    for scope in ("team", "member"):
        block = doc.get(scope)
        if not isinstance(block, dict):
            return None
        for r in ("all",) + OS_REGION_ORDER:
            row = block.get(r)
            if not isinstance(row, dict):
                continue
            denom = _os_int(row.get("denom"))
            plats = row.get("platforms")
            if denom is None or denom <= 0 or not isinstance(plats, dict):
                continue
            cells = {}
            for p in OS_SNS_PLATFORMS if scope == "team" else OS_MEMBER_SNS_PLATFORMS:
                cell = plats.get(p)
                if not isinstance(cell, dict):
                    continue
                vals = {st: _os_int(cell.get(st)) for st in OS_SNS_STATUS_ORDER}
                if any(v is None or v < 0 for v in vals.values()):
                    continue
                if sum(vals.values()) != denom:
                    continue
                cells[p] = vals
            if cells:
                out[scope][r] = {"denom": denom, "platforms": cells}
    if out["team"].get("all") and out["member"].get("all"):
        out["ok"] = True
    return out


def _os_host(url) -> str:
    try:
        host = (urllib.parse.urlparse(str(url or "")).hostname or "").strip().lower()
    except Exception:
        return ""
    return host[4:] if host.startswith("www.") else host


def _os_posters_skeleton() -> dict:
    return {
        "ok": False, "pct": None, "covered": None, "total": None,
        "statuses": {k: None for k in OS_POSTER_STATUS_ORDER},
        "status_order": list(OS_POSTER_STATUS_ORDER),
        "status_labels": dict(OS_POSTER_STATUS_LABELS),
        "ticket_url_total": None,
        "today": {"date": "", "covered": None, "total": None, "pct": None},
        "window": {"from": "", "to": "", "covered": None, "total": None, "pct": None},
        "generated_at": "", "state_updated_at": "",
    }


def _os_build_posters(posters_doc, state_doc, planner_doc, today: str = "") -> dict:
    """🖼️ 이벤트 포스터 수집률 — 지원 티켓 도메인 공연 대비 공개 포스터 확보 건수.

    · 분모 = 오늘 기준 아직 끝나지 않은(종료일 >= 오늘) 공연 중 ticketUrl 호스트가 지원 도메인
      (티켓다이브·t-dv·라이브포켓·티겟·e+·티켓링크·NOL World·Melon Ticket·피아)인 공연.
      이미 끝난 공연과 미지원 도메인은 분모에서 뺀다.
    · 완료 = 공개 사이드카 `idol_event_posters.json` posters 에 실제로 등재된 이벤트.
    · 나머지는 state 항목의 status(no_poster · failed · blocked), 항목이 없으면 pending(대기).
    · 오늘(+0일) = 오늘 진행 중(시작일 <= 오늘 <= 종료일), 오늘~+7일 = 기간이 오늘~오늘+7일에 걸친 공연.
    · 원천이 없거나 지원 도메인 공연이 0건이면 ok=False, 숫자는 None(화면 '확인 불가').
    """
    out = _os_posters_skeleton()
    posts = posters_doc.get("posters") if isinstance(posters_doc, dict) else None
    entries = state_doc.get("entries") if isinstance(state_doc, dict) else None
    events = planner_doc.get("events") if isinstance(planner_doc, dict) else None
    if (not isinstance(posts, dict) or not posts
            or not isinstance(entries, dict) or not entries
            or not isinstance(events, list) or not events):
        # 사이드카·state 중 하나가 비어 있으면 아직 수집 전(데이터 확인 중)으로 두고 0%를 지어내지 않는다.
        return out
    today_s = _os_str(today)[:10]
    if not today_s:
        today_s = _os_str(planner_doc.get("generatedAt"))[:10]
    today_d = None
    if re.match(r"^\d{4}-\d{2}-\d{2}$", today_s):
        try:
            today_d = datetime.strptime(today_s, "%Y-%m-%d").date()
        except ValueError:
            today_d = None
    window_to = (today_d + timedelta(days=OS_POSTER_WINDOW_DAYS)).isoformat() if today_d else ""
    window_end_d = (today_d + timedelta(days=OS_POSTER_WINDOW_DAYS)) if today_d else None

    counts = {k: 0 for k in OS_POSTER_STATUS_ORDER}
    ticket_url_total = 0
    today_total = today_covered = 0
    window_total = window_covered = 0
    for ev in events:
        if not isinstance(ev, dict):
            continue
        url = _os_str(ev.get("ticketUrl"))
        if not url:
            continue
        start = _os_str(ev.get("start"))[:10]
        end = _os_str(ev.get("end"))[:10] or start
        s_d = e_d = None
        try:
            s_d = datetime.strptime(start, "%Y-%m-%d").date() if start else None
        except ValueError:
            s_d = None
        try:
            e_d = datetime.strptime(end, "%Y-%m-%d").date() if end else None
        except ValueError:
            e_d = None
        if today_d and e_d and e_d < today_d:
            continue  # 끝난 공연은 포스터가 필요 없다(티켓 URL 합계에서도 제외)
        ticket_url_total += 1
        if _os_host(url) not in OS_POSTER_SUPPORTED_HOSTS:
            continue
        eid = _os_str(ev.get("id"))
        ent = entries.get(eid) if eid else None
        st = _os_str(ent.get("status")) if isinstance(ent, dict) else ""
        if eid and eid in posts:
            status = "ok"
        elif st in ("no_poster", "failed", "blocked"):
            status = st
        else:
            # state 가 없거나 ok 인데 공개 사이드카에 없으면 아직 화면에 없으므로 대기로 센다.
            status = "pending"
        counts[status] += 1
        if today_d and s_d and e_d:
            if s_d <= today_d <= e_d:
                today_total += 1
                if status == "ok":
                    today_covered += 1
            if window_end_d and s_d <= window_end_d and e_d >= today_d:
                window_total += 1
                if status == "ok":
                    window_covered += 1

    total = sum(counts.values())

    def _pct(c, t):
        return round(c / t * 100, 2) if t else None

    out.update({
        "ok": total > 0,
        "pct": _pct(counts["ok"], total),
        "covered": counts["ok"] if total else None,
        "total": total if total else None,
        "statuses": counts if total else {k: None for k in OS_POSTER_STATUS_ORDER},
        "ticket_url_total": ticket_url_total,
        "today": {"date": today_s, "covered": today_covered if today_d else None,
                  "total": today_total if today_d else None,
                  "pct": _pct(today_covered, today_total) if today_d else None},
        "window": {"from": today_s, "to": window_to,
                   "covered": window_covered if today_d else None,
                   "total": window_total if today_d else None,
                   "pct": _pct(window_covered, window_total) if today_d else None},
        "generated_at": _os_str(posters_doc.get("generatedAt")),
        "state_updated_at": _os_str(state_doc.get("updatedAt")),
    })
    return out


def build_oshiste_board(fetcher=None) -> dict:
    """oshiste.com 공개 요약 JSON → 오시스테 탭 표시값.

    읽기 전용 · 추정/대체 숫자 없음. 원천별로 실패를 분리해 실패한 항목은 None 으로 둔다
    (화면은 None 을 '확인 불가'로 표시한다).
    """
    fetch = fetcher or _oshiste_fetch_json
    docs, errors = {}, {}
    for key, path in OSHISTE_SOURCES.items():
        try:
            docs[key] = fetch(path)
        except Exception as exc:
            errors[key] = type(exc).__name__
            docs[key] = None

    events = {"ok": False, "total": None, "open": None, "full": None, "na": None,
              "as_of": "", "today": "", "window_from": "", "window_to": ""}
    doc = docs.get("events")
    if isinstance(doc, dict) and isinstance(doc.get("summary"), dict):
        summary = doc["summary"]
        total = _os_int(summary.get("events"))
        if total is not None:
            events.update({
                "ok": True, "total": total,
                "open": _os_int(summary.get("open")),
                "full": _os_int(summary.get("full")),
                "na": _os_int(summary.get("na")),
                "as_of": _os_str(doc.get("generatedAt")),
                "today": _os_str(doc.get("today")),
            })
            win = doc.get("sourceWindow") if isinstance(doc.get("sourceWindow"), dict) else {}
            events["window_from"] = _os_str(win.get("from"))
            events["window_to"] = _os_str(win.get("to"))

    profile = {"ok": False, "pct": None, "covered": None, "total": None,
               "empty": None, "actionable": None, "hold_kids": None, "updated_at": ""}
    doc = docs.get("profile")
    if isinstance(doc, dict):
        pct = _os_num(doc.get("coveragePct"))
        total = _os_int(doc.get("totalIdolTeams"))
        covered = _os_int(doc.get("coveredIdolTeams"))
        if pct is not None and total is not None and covered is not None:
            profile.update({
                "ok": True, "pct": round(float(pct), 2), "covered": covered, "total": total,
                "empty": _os_int(doc.get("totalEmpty")),
                "actionable": _os_int(doc.get("actionableCount")),
                "hold_kids": _os_int(doc.get("holdKidsCount")),
                "updated_at": _os_str(doc.get("updatedAt")),
            })

    sns_keys = ("x", "youtube", "instagram", "tiktok")
    sns = {"ok": False, "totals": {k: None for k in sns_keys}, "total": None,
           "teams": None, "team_counts": {k: None for k in sns_keys}, "as_of": "", "by_region": {}}
    doc = docs.get("sns")
    if isinstance(doc, dict) and isinstance(doc.get("teams"), list) and doc["teams"]:
        sums = {k: 0 for k in sns_keys}
        seen = False
        for row in doc["teams"]:
            if not isinstance(row, dict):
                continue
            got = False
            for key in sns_keys:
                val = _os_int(row.get(key))
                if val is not None:
                    sums[key] += val
                    got = True
            seen = seen or got
        if seen:
            counts = doc.get("counts") if isinstance(doc.get("counts"), dict) else {}
            sns.update({
                "ok": True, "totals": sums, "total": sum(sums.values()),
                "teams": _os_int(counts.get("teams")),
                "team_counts": {k: _os_int(counts.get(k)) for k in sns_keys},
                "as_of": _os_str(doc.get("generatedAt")),
            })

    member_sns = {"ok": False, "members": None,
                  "counts": {"x": None, "instagram": None, "tiktok": None},
                  "followers": {"x": None, "instagram": None, "tiktok": None},
                  "uncollected": {"instagram": None, "tiktok": None}, "as_of": "", "by_region": {}}
    doc = docs.get("member_sns")
    if isinstance(doc, dict) and isinstance(doc.get("counts"), dict):
        counts = doc["counts"]
        counts_got = {k: _os_int(counts.get(k)) for k in ("x", "instagram", "tiktok")}
        if any(v is not None for v in counts_got.values()):
            # 팔로워 합계는 멤버별 실측값(수집하지 못한 플랫폼은 null)을 숫자만 더한다 — null 을 0으로 바꾸지 않는다.
            sums, seen = {}, {}
            rows = doc.get("members") if isinstance(doc.get("members"), list) else []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                for k in ("x", "instagram", "tiktok"):
                    val = _os_int(row.get(k))
                    if val is not None:
                        sums[k] = sums.get(k, 0) + val
                        seen[k] = seen.get(k, 0) + 1
            uncol = counts.get("uncollected") if isinstance(counts.get("uncollected"), dict) else {}
            member_sns.update({
                "ok": True, "members": _os_int(counts.get("members")),
                "counts": counts_got,
                "followers": {k: sums.get(k) if seen.get(k) else None for k in ("x", "instagram", "tiktok")},
                "uncollected": {k: _os_int(uncol.get(k)) for k in ("instagram", "tiktok")},
                "as_of": _os_str(doc.get("generatedAt")),
            })

    followers = {"ok": False, "members": None, "total_members": None, "teams": None,
                 "checked_at": "", "as_of": ""}
    doc = docs.get("followers")
    if isinstance(doc, dict) and isinstance(doc.get("counts"), dict):
        counts = doc["counts"]
        members = _os_int(counts.get("members"))
        total_members = _os_int(counts.get("totalMembers"))
        if members is not None and total_members is not None:
            followers.update({
                "ok": True, "members": members, "total_members": total_members,
                "teams": _os_int(counts.get("teams")),
                "checked_at": _os_str(doc.get("checkedAtLabel")) or _os_str(doc.get("checkedAt")),
                "as_of": _os_str(doc.get("generatedAt")),
            })

    teams = {"ok": False, "registered": None, "idol": None, "as_of": ""}
    doc = docs.get("teams")
    if isinstance(doc, dict) and isinstance(doc.get("counts"), dict):
        counts = doc["counts"]
        registered = _os_int(counts.get("teams"))
        if registered is not None:
            tt = counts.get("target_type") if isinstance(counts.get("target_type"), dict) else {}
            teams.update({"ok": True, "registered": registered,
                          "idol": _os_int(tt.get("idol")),
                          "as_of": _os_str(doc.get("generatedAt"))})

    # 지역 분류 색인은 한 번만 만들어 지역별 커버리지·지역별 SNS 집계가 같은 값을 쓰게 한다.
    event_docs = [docs.get("portal_events"), docs.get("auto_events")]
    region_index = _os_team_region_index(docs.get("teams"), event_docs)
    if sns.get("ok") and region_index:
        sns["by_region"] = _os_build_sns_by_region(region_index, docs.get("sns"))
    if member_sns.get("ok") and region_index:
        member_sns["by_region"] = _os_build_member_sns_by_region(
            region_index, docs.get("team_profiles"), docs.get("followers"), docs.get("member_sns"))

    regions = {"ok": False, "rows": [], "sources": {"direct": None, "event": None, "unknown": None},
               "event_map": False}
    tiers = {"ok": False, "rows": [], "other_detail": {"artist": None, "unclassified": None}}
    if teams.get("ok") and profile.get("ok"):
        built = _os_build_breakdown(docs.get("teams"), docs.get("profile"),
                                    event_docs, region_index=region_index)
        if built:
            regions, tiers = built

    sns_status = _os_build_sns_status(docs.get("sns_status")) or {
        "ok": False, "as_of": "", "statuses": list(OS_SNS_STATUS_ORDER),
        "labels": {}, "team": {}, "member": {}}
    ok_count = len(OSHISTE_SOURCES) - len(errors)
    event_regions = {"ok": False, "total": None, "rows": [], "unknown": None, "mapped": None}
    if events.get("ok"):
        built_ev = _os_build_event_regions(docs.get("events"),
                                           [docs.get("planner_events"), docs.get("portal_events"), docs.get("auto_events")])
        if built_ev:
            event_regions = built_ev
    top_teams = {"ok": False, "events": None, "teams": None, "regions": []}
    if events.get("ok") and teams.get("ok"):
        built_top = _os_build_top_teams(docs.get("teams"), docs.get("events"),
                                        [docs.get("portal_events"), docs.get("auto_events")])
        if built_top:
            top_teams = built_top
    events_doc = docs.get("events") if isinstance(docs.get("events"), dict) else {}
    posters = _os_build_posters(docs.get("event_posters"), docs.get("poster_state"),
                                docs.get("planner_events"),
                                _os_str(events_doc.get("today")))
    return {
        "ok": ok_count == len(OSHISTE_SOURCES),
        "partial": 0 < ok_count < len(OSHISTE_SOURCES),
        "errors": errors,
        "events": events,
        "event_regions": event_regions,
        "profile": profile,
        "sns": sns,
        "member_sns": member_sns,
        "sns_status": sns_status,
        "followers": followers,
        "teams": teams,
        "regions": regions,
        "tiers": tiers,
        "top_teams": top_teams,
        "posters": posters,
    }


def build_payload(q_rows: list, o_rows: list, d_rows: list, l_rows: list = None, cleaning: dict = None, real_estate: dict = None, airbnb_rows: list = None, today_ops: dict = None, airbnb_board: dict = None, cleaning_pay: dict = None, cleaning_revenue: dict = None, homecare_board: dict = None, airbnb_insights: dict = None, *, archive_records=None, oshiste_board: dict = None) -> dict:
    h_idx = 0
    for idx, r in enumerate(q_rows):
        if any("상태" in str(c) for c in r) and any("티켓" in str(c) for c in r):
            h_idx = idx
            break

    tickets = []
    for r in q_rows[h_idx + 1:]:
        if len(r) < 6 or not str(r[14] if len(r) > 14 else "").strip():
            continue
        tickets.append({
            "time": r[0] if len(r) > 0 else "",
            "area": r[1] if len(r) > 1 else "",
            "type": r[2] if len(r) > 2 else "",
            "director": r[3] if len(r) > 3 else "",
            "owner": r[4] if len(r) > 4 else "",
            "status": r[5] if len(r) > 5 else "",
            "started": r[6] if len(r) > 6 else "",
            "finished": r[7] if len(r) > 7 else "",
            "verifier": r[8] if len(r) > 8 else "",
            "ver_started": r[9] if len(r) > 9 else "",
            "final_owner": r[10] if len(r) > 10 else "",
            "final_time": r[11] if len(r) > 11 else "",
            "priority": r[12] if len(r) > 12 else "",
            "deadline": r[13] if len(r) > 13 else "",
            "title": r[14] if len(r) > 14 else "",
            "memo": r[15] if len(r) > 15 else "",
            "ticket": r[16] if len(r) > 16 else "",
        })

    opinions = []
    for r in o_rows[1:]:
        if len(r) < 2 or not str(r[1]).strip():
            continue
        opinions.append({
            "date": norm_stamp(r[0]) if len(r) > 0 else "",
            "topic": r[1] if len(r) > 1 else "",
            "author": r[2] if len(r) > 2 else "",
            "mihyang": r[3] if len(r) > 3 else "",
            "miyu": r[4] if len(r) > 4 else "",
            "aimi": r[5] if len(r) > 5 else "",
            "conclusion": r[6] if len(r) > 6 else "",
        })

    archive_counts = {}
    done_recent, done_notification_aliases = build_completed_archive(d_rows, counts=archive_counts)
    if archive_records is not None:
        archive_records.extend(done_recent)
    # Also include tickets currently in queue with status == '완료'
    for t in tickets:
        if _archive_header(t.get("status") or "") == "완료":
            done_recent.append({
                "ticket": t.get("ticket", ""),
                "area": t.get("area", ""),
                "owner": t.get("owner", ""),
                "title": t.get("title", ""),
                "done_time": t.get("final_time") or t.get("finished") or "",
                "archived_at": "",
            })

    # 멤버별 완료 보관 누적 — done_recent 는 최근 15건만 잘라 담으므로 전체 목록에서 센다.
    done_by_owner = {}
    for d in done_recent:
        owner = str(d.get("owner") or "").strip()
        if owner:
            done_by_owner[owner] = done_by_owner.get(owner, 0) + 1

    ceo_briefings = []
    for o in opinions:
        topic = (o.get("topic") or "").strip()
        author = (o.get("author") or "").strip()
        blob = " ".join(str(o.get(k) or "") for k in ("topic", "author", "conclusion"))
        is_briefing_row = (
            "[CEO 브리핑]" in blob
            or "[브리핑]" in blob
            or "CEO 브리핑" in topic
            or (author == "아카네" and re.match(r"^\[[^\]]*브리핑[^\]]*\]", topic))
        )
        if is_briefing_row:
            concl = str(o.get("conclusion") or "").strip()
            body = concl if len(concl) >= 20 else max(
                (str(o.get(k) or "") for k in ("conclusion", "mihyang", "miyu", "aimi")),
                key=len,
            )
            ceo_briefings.append({
                "date": norm_stamp(o.get("date")),
                "title": topic,
                "author": author or "아카네",
                "body": body,
            })
    # 회차 순서는 날짜(시각)·제목으로 정렬하고, 같은 회차가 두 번 올라오면 하나만 남긴다.
    ceo_briefings.sort(key=lambda b: (b.get("date") or "", b.get("title") or ""))
    seen_brief = set()
    uniq_brief = []
    for b in ceo_briefings:
        k = (b.get("date") or "", b.get("title") or "")
        if k in seen_brief:
            continue
        seen_brief.add(k)
        uniq_brief.append(b)
    ceo_briefings = uniq_brief

    lounge = _lounge_entries(l_rows)

    airbnb_monthly = airbnb_rows or []
    if not airbnb_monthly:
        for o in reversed(opinions):
            txt = "\n".join([o.get("topic") or "", o.get("conclusion") or "", o.get("mihyang") or "", o.get("miyu") or "", o.get("aimi") or ""])
            if "[에어비앤비 월별 실적]" in txt or "월별 실적" in txt:
                rows = []
                for line in txt.splitlines():
                    m = re.match(r"^\s*(\d+월)\s*[:：]\s*(.+)$", line.strip())
                    if m:
                        rows.append({"month": m.group(1), "detail": m.group(2).strip()})
                if rows:
                    airbnb_monthly = rows[:3]
                    break

    # Compute mood & stress per member from queue workload + lounge posts
    now_str = datetime.now(JST).strftime("%Y-%m-%d %H:%M")
    today_prefix = datetime.now(JST).strftime("%Y-%m-%d")
    mood_stress = {}
    for m_name in ["미카", "미유", "아카네", "아이미", "유키"]:
        run_c = sum(1 for t in tickets if t.get("owner") == m_name and t.get("status") == "실행 중")
        ver_c = sum(1 for t in tickets if t.get("verifier") == m_name and t.get("status") == "검증 중")
        over_c = sum(
            1 for t in tickets
            if t.get("owner") == m_name and t.get("status") in ("실행 중", "접수")
            and deadline_is_overdue(t.get("deadline"), now_str)
        )
        lounge_today = [l for l in lounge if l.get("name") == m_name and str(l.get("time", "")).startswith(today_prefix)]
        stress = 12 + run_c * 4 + ver_c * 3 + over_c * 9 - min(len(lounge_today) * 6, 18)
        mood = 82 - over_c * 6 + min(len(lounge_today) * 5, 15)
        if lounge_today:
            last_txt = lounge_today[-1].get("text", "")
            m_s = re.search(r"스트레스\s*[:：]?\s*(\d{1,3})", last_txt)
            m_m = re.search(r"기분\s*[:：]?\s*(\d{1,3})", last_txt)
            if m_s:
                stress = int(m_s.group(1))
            if m_m:
                mood = int(m_m.group(1))
        stress = max(5, min(98, stress))
        mood = max(10, min(100, mood))
        if stress >= 70:
            emoji, fx = "😫", "💢"
        elif stress >= 45:
            emoji, fx = "😅", "💦"
        elif mood >= 80:
            emoji, fx = "🤩", "✨"
        else:
            emoji, fx = "😊", "☕"
        mood_stress[m_name] = {
            "stress": stress, "mood": mood, "emoji": emoji, "fx": fx,
            "run": run_c, "over": over_c, "lounge_cnt": len(lounge_today),
        }

    return {
        "updated": datetime.now(JST).strftime("%Y-%m-%d %H:%M JST"),
        "today": today_prefix,
        "tickets": tickets,
        "opinions": list(reversed(opinions[-12:])),
        "done_recent": list(reversed(done_recent[-15:])),
        "done_total": len(done_recent),
        "done_by_owner": done_by_owner,
        "archive_decision_total": archive_counts.get("decision_needed", 0),
        "_done_notification_aliases": done_notification_aliases,
        "ceo_briefings": list(reversed(ceo_briefings[-14:])),
        "lounge": lounge[-40:],
        "airbnb_monthly": airbnb_monthly,
        "mood_stress": mood_stress,
        "cleaning": cleaning or {"days": []},
        "cleaning_pay": cleaning_pay or {"ok": False, "transport": []},
        "cleaning_revenue": cleaning_revenue or {"ok": False, "days": []},
        "real_estate": real_estate or {},
        "today_ops": today_ops or {},
        "airbnb_board": airbnb_board or {},
        "airbnb_insights": airbnb_insights or {},
        "homecare_board": homecare_board or {},
        "oshiste": oshiste_board or {},
    }


def send_ntfy(topic: str, title: str, message: str, tags: str = "clipboard", priority: str = "default"):
    if not topic:
        return
    url = f"https://ntfy.sh/{urllib.parse.quote(topic)}"
    headers = {
        "Title": title.encode("utf-8"),
        "Click": OFFICE_URL,
        "Tags": tags,
        "Priority": priority,
        "Content-Type": "text/plain; charset=utf-8",
    }
    req = urllib.request.Request(url, data=message.encode("utf-8"), headers=headers, method="POST")
    marker = os.environ.get("SYNC_NOTIFY_ATTEMPT_MARKER", "").strip()
    if marker:
        with open(marker, "w", encoding="utf-8") as handle:
            handle.write("attempted\n")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            print("NTFY_SENT", resp.status)
            return 200 <= resp.status < 300
    except Exception as e:
        print("NTFY_ERR", type(e).__name__)
        return False


def _js_number(value):
    """Number(value) 근사: 없음/빈 값·NaN·Infinity 는 None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


# ───────── 사업부별 매출 변동 아이폰 푸시 (정본 = 사무실 탭 💰 사업부별 매출 카드) ─────────
# 값 계산은 index.html renderBizSummary() · mint-ux.js cleanRevenue() 와 같은 식을 옮긴 것이다.
# 상태 파일(data/revenue_state.json)은 사업부마다 마지막으로 확인된 (기간, 값)을 남긴다.

def _clean_revenue_view(payload, now_jst):
    """정산월(전월 25일~당월 24일) 확정 매출 — mint-ux.js cleanRevenue() 와 같은 식.

    2026-12-30 세나님 지시: 매출·방 수 집계는 shiwa(시아와세)만 — safe(f)·OOKINI(o)는 넣지 않는다.
    """
    rev = payload.get("cleaning_revenue") or {}
    days = rev.get("days") or []
    if rev.get("ok") is False and not days:
        return {"ok": False, "error": "cleaning_revenue unavailable"}
    today_iso = str(payload.get("today") or "")[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", today_iso):
        today_iso = now_jst.strftime("%Y-%m-%d")
    try:
        td = datetime.strptime(today_iso, "%Y-%m-%d").date()
    except ValueError:
        td = now_jst.date()
    if td.day >= 25:
        y, m = (td.year + 1, 1) if td.month == 12 else (td.year, td.month + 1)
    else:
        y, m = td.year, td.month
    start_y, start_m = (y - 1, 12) if m == 1 else (y, m - 1)
    start_iso = f"{start_y:04d}-{start_m:02d}-25"
    last_iso = f"{y:04d}-{m:02d}-24"
    end_iso = f"{y:04d}-{m:02d}-25"

    def rev_of(up_to_iso=None):
        out = {"s": 0.0, "tr": 0.0, "has": False}
        for item in days:
            row = item or {}
            ds = str(row.get("d") or "")
            if not ds or ds < start_iso or ds >= end_iso:
                continue
            if up_to_iso and ds > up_to_iso:
                continue
            s = _js_number(row.get("s")) or 0.0
            out["s"] += s
            if s > 0:
                out["has"] = True
        for item in (payload.get("cleaning_pay") or {}).get("transport") or []:
            row = item or {}
            ds = str(row.get("d") or "")
            if not ds or ds < start_iso or ds >= end_iso:
                continue
            if up_to_iso and ds > up_to_iso:
                continue
            a = _js_number(row.get("a")) or 0.0
            if a > 0:
                out["has"] = True
            out["tr"] += a
        out["total"] = out["s"] + out["tr"]   # shiwa만 — safe·OOKINI 합계 제외
        return out

    conf = rev_of(today_iso)
    exp = rev_of()
    return {
        "ok": True, "has": exp["has"],
        "conf_total": conf["total"], "exp_total": exp["total"],
        "period": f"{start_iso}~{last_iso}",
        "title": f"{y}년 {m}월",
        "label": f"{start_m}/{25} ~ {m}/{24}",
    }


def _homecare_deposit_view(payload, now_jst):
    """이번 달 입금 기준 利用月 매출 — index.html hcBizDepositBasis() 와 같은 식."""
    hc = payload.get("homecare_board") or {}
    months = hc.get("months") or []
    ym = now_jst.strftime("%Y-%m")
    srv = hc.get("deposit_basis") or {}
    target = None
    source = "pay_due"
    if srv.get("month") == ym and srv.get("key"):
        target = next((m for m in months if m.get("key") == srv.get("key")), None)
        source = srv.get("source") or "pay_due"
    if target is None:
        target = next((m for m in months
                       if str((m.get("deposit") or {}).get("date") or "")[:7] == ym), None)
    if target is None:
        fb = _hc_shift_key(ym.replace("-", "/"), -3)
        target = next((m for m in months if m.get("key") == fb), None)
        source = "fallback"
    if target is None and months:
        target = months[0]
        source = "latest"
    if target is None:
        return {"ok": False, "error": "homecare months unavailable"}
    dep = target.get("deposit") or {}
    raw_amount = dep.get("amount")
    actual = None if raw_amount is None else _js_number(raw_amount)
    benefit = _js_number(target.get("benefit")) if target.get("benefit") is not None else None
    value = actual if actual is not None else benefit
    is_actual = actual is not None
    count = target.get("count")
    return {
        "ok": True, "value": value, "is_actual": is_actual,
        "period": str(target.get("key") or ""), "source": source,
        "count": count,
        "label": f"{target.get('key','')} 利用月 · {'실입금' if is_actual else '입금예정'}"
                 + (f" · {count}건" if count is not None else ""),
    }


def compute_business_revenues(payload, now_jst):
    """사무실 탭 💰 사업부별 매출 카드가 쓰는 네 사업부 당월 숫자(정본)를 계산한다.

    각 항목: ok(값을 신뢰할 수 있음) · value(원 단위 정수 또는 None) · period(정산/이용/당월 키) · label.
    시트 실패·집계 전은 ok=False 로 드러나며 0으로 바꾸지 않는다.
    """
    out = {}

    real_estate = payload.get("real_estate") or {}
    cur = real_estate.get("cur_block") or {}
    re_num = _js_number(cur.get("revenue")) if cur else None
    re_ok = bool(cur) and re_num is not None and re_num > 0
    mm = str(cur.get("month") or "")
    try:
        mon = int(mm[3:]) if len(mm) >= 5 and 1 <= int(mm[3:]) <= 12 else now_jst.month
    except ValueError:
        mon = now_jst.month
    out["부동산"] = {
        "ok": re_ok,
        "value": int(round(re_num)) if re_ok else None,
        "period": mm if re_ok else "",
        "label": f"{mon}월 · {int(_js_number(cur.get('rev_cases')) or 0)}건" if re_ok else "",
        "error": "" if re_ok else "부동산 이번 달 매출 미집계",
    }

    board = payload.get("airbnb_board") or {}
    ab_cur = next((m for m in (board.get("months") or []) if m.get("role") == "당월"), None)
    ab_num = _js_number((ab_cur or {}).get("total")) if ab_cur else None
    ab_ok = bool(ab_cur and ab_cur.get("has_rev") and ab_num is not None)
    out["숙박"] = {
        "ok": ab_ok,
        "value": int(round(ab_num)) if ab_ok else None,
        "period": str(ab_cur.get("key") or "") if ab_ok else "",
        "label": f"{(ab_cur or {}).get('key','')} · 공식 수입" if ab_ok else "",
        "error": "" if ab_ok else "숙박 당월 매출 미확인",
    }

    clean = _clean_revenue_view(payload, now_jst)
    cl_ok = bool(clean.get("ok") and clean.get("has"))
    out["청소"] = {
        "ok": cl_ok,
        "value": int(round(clean["conf_total"])) if cl_ok else None,
        "period": clean.get("period", "") if cl_ok else "",
        "label": f"{clean.get('title','')} ({clean.get('label','')}) · 확정" if cl_ok else "",
        "error": "" if cl_ok else (clean.get("error") or "청소 정산월 매출 미확인"),
    }

    care = payload.get("homecare_board") or {}
    hc = _homecare_deposit_view(payload, now_jst)
    hc_num = _js_number(hc.get("value")) if hc.get("ok") else None
    hc_ok = bool(care.get("ok") and hc.get("ok") and hc_num is not None)
    out["개호"] = {
        "ok": hc_ok,
        "value": int(round(hc_num)) if hc_ok else None,
        "period": str(hc.get("period") or "") if hc_ok else "",
        "label": (hc.get("label") or "") if hc_ok else "",
        "error": "" if hc_ok else (hc.get("error") or "개호 매출 확인 불가"),
    }
    return out


def check_revenue_changes(payload, now_jst):
    """사업부별 매출이 이전 기록과 다를 때만 ntfy 1건으로 알림.

    - 최초 기록 · 정산/이용 기간 변경 · 시트 실패(ok=False) → 기준값만 갱신, 푸시 없음
    - 같은 기간의 값이 바뀐 경우만 푸시(여러 사업부가 바뀌면 1건으로 묶음)
    - 푸시 실패 시 바뀐 사업부의 기준값을 이전 값으로 두어 다음 회차에 재시도
    반환값: 상태 파일을 실제로 바꿔 썼으면 True.
    """
    current = compute_business_revenues(payload, now_jst)
    previous = {}
    if os.path.exists(REVENUE_STATE_FILE):
        try:
            with open(REVENUE_STATE_FILE, encoding="utf-8") as handle:
                loaded = json.load(handle)
            if isinstance(loaded, dict):
                previous = loaded
        except Exception:
            previous = {}
    prev_biz = previous.get("businesses") if isinstance(previous.get("businesses"), dict) else {}

    next_biz = {}
    changes = []
    for name in REVENUE_BUSINESSES:
        item = current[name]
        prev_item = prev_biz.get(name) if isinstance(prev_biz.get(name), dict) else {}
        entry = copy.deepcopy(prev_item)
        if item["ok"] and item["value"] is not None:
            entry.pop("error", None)
            entry.update({"ok": True, "value": int(item["value"]),
                          "period": str(item.get("period") or ""),
                          "label": str(item.get("label") or "")})
            prev_num = _js_number(prev_item.get("value"))
            if (prev_item.get("ok") is True and prev_num is not None
                    and str(prev_item.get("period") or "") == str(item.get("period") or "")
                    and int(round(prev_num)) != int(item["value"])):
                changes.append({"name": name,
                                "delta": int(item["value"]) - int(round(prev_num)),
                                "value": int(item["value"]),
                                "prev": int(round(prev_num))})
        else:
            # 확인 불가·실패: 마지막 정상 기준값은 유지하고 실패 상태만 남긴다.
            entry.update({"ok": False, "error": str(item.get("error") or "확인 불가")})
            if "value" not in entry:
                entry["value"] = None
            if "period" not in entry:
                entry["period"] = ""
        next_biz[name] = entry

    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if changes:
        any_up = any(ch["delta"] > 0 for ch in changes)
        any_down = any(ch["delta"] < 0 for ch in changes)
        if any_up and not any_down:
            title, tags = "📈 사업부 매출 변동", "chart_with_upwards_trend"
        elif any_down and not any_up:
            title, tags = "📉 사업부 매출 변동", "chart_with_downwards_trend"
        else:
            title, tags = "📊 사업부 매출 변동", "bar_chart"
        lines = []
        for ch in changes:
            delta = ch["delta"]
            arrow = f"▲ +¥{delta:,}" if delta > 0 else f"▼ -¥{abs(delta):,}"
            lines.append(f"{ch['name']} {arrow} → ¥{ch['value']:,}")
        delivered = bool(send_ntfy(topic, title, "\n".join(lines), tags=tags)) if topic else False
        if delivered:
            print("REVENUE_ALERT sent changed=" + ",".join(ch["name"] for ch in changes))
        else:
            # 전달 전에는 바뀐 사업부의 기준값을 그대로 둬서 다음 회차에 다시 알린다.
            for ch in changes:
                old_item = prev_biz.get(ch["name"])
                next_biz[ch["name"]] = (copy.deepcopy(old_item) if isinstance(old_item, dict)
                                        else {"ok": False, "value": None, "period": ""})
            print("REVENUE_ALERT pending changed=" + ",".join(ch["name"] for ch in changes))

    if previous.get("version") == 1 and previous.get("businesses") == next_biz:
        return False
    state = {
        "version": 1,
        "updated": now_jst.isoformat(timespec="seconds"),
        "businesses": next_biz,
    }
    try:
        os.makedirs(os.path.dirname(REVENUE_STATE_FILE), exist_ok=True)
        temp_path = REVENUE_STATE_FILE + ".tmp"
        with open(temp_path, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(temp_path, REVENUE_STATE_FILE)
        return True
    except Exception as error:
        print("REVENUE_STATE_ERR", type(error).__name__)
        return False


def _migrated_done_identities(aliases: dict, prev: dict, pin: str) -> set:
    """Match corrected IDs to exact records in the previous encrypted snapshot.

    The old state can collapse several completions into one date. Treating that
    date as an alias for every current row would hide genuinely new work, so
    migration requires both the old state key and the full published record.
    """
    if not aliases or not prev:
        return set()
    # Keep v1 migration separate from the new hybrid-layout correction.
    # Ambiguous old fingerprints must not suppress genuinely new work.
    aliases = {key: [a for a in candidates
                     if (prev.get("archive_layout_version") != 3 if a.get("mixed_archive")
                         else prev.get("done_identity_version") != 2)]
               for key, candidates in aliases.items()}
    aliases = {key: candidates for key, candidates in aliases.items() if candidates}
    if not aliases:
        return set()
    try:
        if not pin:
            raise ValueError("Previous snapshot key unavailable")
        enc = extract_published_envelope(ENC_JS_FILE, INDEX_HTML)
        kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32,
                        salt=base64.b64decode(enc["s"], validate=True), iterations=100000)
        raw = AESGCM(kdf.derive(pin.encode("utf-8"))).decrypt(
            base64.b64decode(enc["i"], validate=True),
            base64.b64decode(enc["c"], validate=True), None,
        )
        previous_payload = json.loads(raw.decode("utf-8"))
        published = {_done_record_fingerprint(d) for d in previous_payload.get("done_recent", [])}
        seen = {hashlib.sha256(str(k).encode("utf-8")).hexdigest() for k in prev.get("done", [])}
        fingerprint_keys = {}
        for key, candidates in aliases.items():
            for candidate in candidates:
                fingerprint_keys.setdefault(candidate["record"], set()).add(key)
        migrated = {key for key, candidates in aliases.items()
                    if any(a["record"] in published and a["key"] in seen
                           and len(fingerprint_keys[a["record"]]) == 1 for a in candidates)}
        print(f"DONE_IDENTITY_MIGRATION matched={len(migrated)}")
        return migrated
    except Exception as e:
        # Preserve normal notification semantics if exact proof is unavailable.
        # Never print PINs, decrypted data, source memos or exception contents.
        print("DONE_IDENTITY_MIGRATION unavailable", type(e).__name__)
        return set()


def check_and_notify(payload: dict, done_notification_aliases: dict = None, previous_pin: str = ""):
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    cur_done = set()
    for d in payload.get("done_recent") or []:
        k = (d.get("ticket") or d.get("title") or "").strip()
        if k:
            cur_done.add(k)
    cur_dec = set()
    for t in payload.get("tickets") or []:
        if t.get("status") == "결정 필요":
            k = (t.get("ticket") or t.get("title") or "").strip()
            if k:
                cur_dec.add(k)

    prev = {}
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                prev = json.load(f)
        except Exception:
            prev = {}

    def notification_key(value):
        return hashlib.sha256(str(value).encode("utf-8")).hexdigest()

    seen_done = set(prev.get("done_seen_sha256") or [])
    seen_done.update(notification_key(k) for k in prev.get("done", []))
    delivered = True
    migrated_done = set()
    if prev:
        prev_done = set(prev.get("done", []))
        prev_dec = set(prev.get("dec", []))
        migrated_done = _migrated_done_identities(done_notification_aliases or {}, prev, previous_pin)
        def identity(row):
            return (row.get("ticket") or row.get("title") or "").strip()

        new_done = list({identity(d): d for d in (payload.get("done_recent") or [])
                         if identity(d) in (cur_done - prev_done - migrated_done)
                         and notification_key(identity(d)) not in seen_done}.values())
        new_dec = list({identity(t): t for t in (payload.get("tickets") or [])
                        if t.get("status") == "결정 필요"
                        and identity(t) in (cur_dec - prev_dec)}.values())

        lines = []
        if new_done:
            lines.append(f"✅ 새 완료 {len(new_done)}건:")
            for d in new_done[:4]:
                title_short = re.sub(r"^\[[^\]]+\]\s*", "", d.get("title", "")).strip()[:40]
                lines.append(f"• {d.get('ticket','')} ({d.get('owner','')}) {title_short}")
        if new_dec:
            lines.append(f"👑 새 대표승인 {len(new_dec)}건:")
            for t in new_dec[:3]:
                title_short = re.sub(r"^\[[^\]]+\]\s*", "", t.get("title", "")).strip()[:40]
                lines.append(f"• {t.get('ticket','')} {title_short}")

        if lines and topic:
            title_hdr = "세나 비서실 새 알림"
            if new_dec and not new_done:
                title_hdr = f"👑 대표승인 {len(new_dec)}건 도착!"
            elif new_done and not new_dec:
                title_hdr = f"✅ 접수 큐 완료 {len(new_done)}건!"
            delivered = bool(send_ntfy(topic, title_hdr, "\n".join(lines),
                                       tags="crown" if new_dec else "white_check_mark"))

    next_state = dict(prev)
    # Seen completed IDs persist beyond the 15-row display window. Keep only
    # digests in the additional history; delivery failure must not acknowledge.
    if delivered:
        seen_done.update(notification_key(k) for k in cur_done)
    else:
        seen_done.update(notification_key(k) for k in migrated_done)
    next_state.update(done=sorted(cur_done) if delivered else prev.get("done", []),
                      dec=sorted(cur_dec) if delivered else prev.get("dec", []),
                      done_seen_sha256=sorted(seen_done), notification_pending=not delivered,
                      done_identity_version=2, archive_layout_version=3,
                      re3h=(prev.get("re3h") or []))
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(next_state, f, ensure_ascii=False)


def encrypt_payload(payload: dict, pin: str) -> dict:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    salt = os.urandom(16)
    iv = os.urandom(12)
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=100000)
    key = kdf.derive(pin.encode("utf-8"))
    ct = AESGCM(key).encrypt(iv, raw, None)
    return {
        "s": base64.b64encode(salt).decode("ascii"),
        "i": base64.b64encode(iv).decode("ascii"),
        "c": base64.b64encode(ct).decode("ascii"),
    }



# ───────── 담당자별 매출 3시간 스냅샷 (Pickle 크레딧 0 · 대시보드 표시용) ─────────
RE3H_KEY = "re3h"
RE3H_GAP_MIN = 55          # 한 시간에 한 번만 스냅샷(크론 지연 여유)
RE3H_BASE_MIN = 150        # 증감 기준 = 2시간 30분 이상 지난 스냅샷 중 가장 최근


def _read_state_file():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def _write_snapshot_state(state) -> bool:
    """의미 있는 스냅샷 변경만 저장한다. JSON 서식 차이로 다시 쓰지 않는다."""
    if state is None or state == _read_state_file():
        return False
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
        return True
    except Exception as e:
        print("RE3H_STATE_ERR", e)
        return False


def record_re_snapshot(real_estate, now_jst, persist=True):
    """당월 담당자별 매출을 .office_sync_state.json 에 남기고, 약 3시간 전 대비 증감을
    real_estate['delta3h'] 에 담는다. 시트를 따로 읽지 않으므로 추가 쿼터가 없다."""
    if not real_estate:
        return
    cur_month = real_estate.get("cur_month") or ""
    cur_staff = real_estate.get("cur_staff") or []
    if not cur_month or not cur_staff:
        return
    state = _read_state_file()
    snaps = [x for x in (state.get(RE3H_KEY) or []) if x.get("month") == cur_month]
    staff_now = {s["name"]: s["revenue"] for s in cur_staff}
    total_now = sum(staff_now.values())
    now_dt = now_jst
    pending_state = None
    last = snaps[-1] if snaps else None
    gap = None
    if last:
        try:
            last_dt = datetime.strptime(last["ts"], "%Y-%m-%dT%H:%M").replace(tzinfo=JST)
            gap = (now_dt - last_dt).total_seconds() / 60.0
        except Exception:
            gap = None
    if last is None or gap is None or gap >= RE3H_GAP_MIN:
        snaps.append({"ts": now_dt.strftime("%Y-%m-%dT%H:%M"), "month": cur_month,
                      "total": round(total_now), "staff": staff_now})
        snaps = snaps[-400:]
        state[RE3H_KEY] = snaps
        pending_state = state
        if persist:
            _write_snapshot_state(pending_state)

    # 기준 스냅샷: 2시간 30분 이상 지난 것 중 가장 최근. 없으면 가장 오래된 것.
    base = None
    for snap in reversed(snaps):
        try:
            snap_dt = datetime.strptime(snap["ts"], "%Y-%m-%dT%H:%M").replace(tzinfo=JST)
        except Exception:
            continue
        if (now_dt - snap_dt).total_seconds() / 60.0 >= RE3H_BASE_MIN:
            base = snap
            break
    if base is None and snaps:
        base = snaps[0]
    if not base:
        return pending_state
    base_staff = base.get("staff") or {}
    delta = []
    for s in cur_staff:
        name = s["name"]
        d = int(round(s["revenue"] - base_staff.get(name, 0)))
        if d != 0:
            delta.append({"name": name, "d": d})
    real_estate["delta3h"] = {
        "base_ts": base.get("ts", ""),
        "base_label": (base.get("ts", "") or "")[11:16],
        "total": int(round(total_now - (base.get("total") or 0))),
        "staff": delta,
    }
    return pending_state



def expected_core_projection(q_rows, o_rows, d_rows, l_rows, *, archive_records=None):
    """Compare the actual source rows with their intended dashboard projection.

    Check the full archive before slicing, then the dashboard totals, ordering
    and visible subsets. Never use the publishing parser as the reference.
    No source text, IDs, names, or low-entropy row hashes are logged.
    """
    def fail(section):
        raise RuntimeError("OFFICE_PROJECTION_MISMATCH " + section)

    def at(row, index):
        return row[index] if index < len(row) else ""

    def normalized(value):
        return re.sub(r"\s+", "", str(value or ""))

    queue_header = next((i for i, row in enumerate(q_rows)
                         if any("상태" == normalized(c) for c in row)
                         and any("티켓" in normalized(c) for c in row)), None)
    if queue_header is None:
        fail("queue_header")
    header = q_rows[queue_header]
    for index, labels in ((4, {"실행담당"}), (5, {"상태"}),
                          (7, {"실행완료", "완료시각"}),
                          (11, {"최종완료시각"}), (14, {"제목·요청요약", "제목요청요약", "제목"}),
                          (16, {"티켓번호", "티켓"})):
        if normalized(at(header, index)) not in labels:
            fail("queue_header_mapping")
    fields = ("time", "area", "type", "director", "owner", "status", "started",
              "finished", "verifier", "ver_started", "final_owner", "final_time",
              "priority", "deadline", "title", "memo", "ticket")
    tickets = [dict(zip(fields, [at(row, i) for i in range(17)]))
               for row in q_rows[queue_header + 1:]
               if len(row) >= 6 and str(at(row, 14)).strip()]
    if any(len(r) > 16 and _archive_ticket(r[16]) and not str(r[14]).strip()
           for r in q_rows[queue_header + 1:]):
        fail("queue_missing_title")
    if not o_rows or normalized(at(o_rows[0], 1)) not in {"안건", "주제"}:
        fail("opinions_header")
    op_fields = ("date", "topic", "author", "mihyang", "miyu", "aimi", "conclusion")
    opinions = []
    for row in o_rows[1:]:
        if len(row) < 2 or not str(at(row, 1)).strip():
            continue
        op = dict(zip(op_fields, [at(row, i) for i in range(7)]))
        op["date"] = norm_stamp(op["date"])
        opinions.append(op)
    if not l_rows or normalized(at(l_rows[0], 3)) not in {"내용", "메시지"}:
        fail("lounge_header")
    # Lounge E열(리액션)·F열(답글대상) too: rebuilt here without the publishing helper.
    lounge, lounge_refs = [], []
    for offset, row in enumerate(l_rows[1:]):
        if len(row) < 4 or not str(at(row, 3)).strip():
            continue
        lounge.append({
            "row": offset + 2,
            "time": at(row, 0), "name": at(row, 1), "tag": at(row, 2), "text": at(row, 3),
            "reaction": " ".join(str(at(row, 4)).split()), "replyTo": "",
        })
        lounge_refs.append(at(row, 5))

    def lounge_stamp(value):
        m = re.match(r"\s*(\d{4})-(\d{1,2})-(\d{1,2})[ T]+(\d{1,2}):(\d{2})", str(value or ""))
        return "%04d-%02d-%02d %02d:%02d" % tuple(int(g) for g in m.groups()) if m else ""

    def lounge_parent(raw, self_row):
        ref = str(raw or "").strip()
        if re.fullmatch(r"[Rr]?\s*\d{1,6}", ref):
            n = int(re.sub(r"\D", "", ref))
            return n if n != self_row and any(x["row"] == n for x in lounge) else 0
        if "|" in ref:
            stamp, _, who = ref.partition("|")
            key = (lounge_stamp(stamp), who.strip())
            for x in lounge:
                if x["row"] != self_row and (lounge_stamp(x["time"]), str(x["name"]).strip()) == key:
                    return x["row"]
        return 0

    for entry, raw_ref in zip(lounge, lounge_refs):
        parent = lounge_parent(raw_ref, entry["row"])
        entry["replyTo"] = ("R%d" % parent) if parent else ""
    done, decisions = archive_projection(d_rows)
    if archive_records is not None and done != archive_records:
        fail("archive_records")
    done.extend({"ticket": t["ticket"], "area": t["area"], "owner": t["owner"],
                 "title": t["title"], "done_time": t["final_time"] or t["finished"] or "",
                 "archived_at": ""} for t in tickets if _archive_header(t["status"]) == "완료")
    done_by_owner = {}
    for d in done:
        owner = str(d.get("owner") or "").strip()
        if owner:
            done_by_owner[owner] = done_by_owner.get(owner, 0) + 1
    expected = {
        "tickets": tickets, "opinions": list(reversed(opinions[-12:])),
        "ceo_briefings": briefing_projection(opinions, norm_stamp), "lounge": lounge[-40:],
        "done_total": len(done), "done_recent": list(reversed(done[-15:])),
        "done_by_owner": done_by_owner, "archive_decision_total": decisions,
    }
    return expected, (len(tickets), len(opinions), len(done), len(lounge))


def validate_core_projection(q_rows, o_rows, d_rows, l_rows, payload, *, archive_records=None):
    expected, counts = expected_core_projection(
        q_rows, o_rows, d_rows, l_rows, archive_records=archive_records)
    sections = {"tickets": "queue_rows", "opinions": "opinion_rows",
                "ceo_briefings": "briefings", "lounge": "lounge_rows"}
    for key, value in expected.items():
        if payload.get(key) != value:
            raise RuntimeError("OFFICE_PROJECTION_MISMATCH " + sections.get(key, "archive_projection"))
    proof = queue_proof(q_rows)
    if proof["tickets"] != queue_digest([list(t.values()) for t in expected["tickets"]]):
        raise RuntimeError("OFFICE_PROJECTION_MISMATCH queue_fields")
    proof.update(panel_proof((q_rows, o_rows, d_rows, l_rows), expected))
    print("OFFICE_PROJECTION verified queue=%d opinions=%d archive_total=%d lounge=%d" % counts)
    return proof


def office_core_hash(payload):
    """Hash every substantive displayed field, not just a hand-maintained subset."""
    stable = {k: v for k, v in payload.items()
              if k not in ("updated", "_done_notification_aliases")}
    for name in ("cleaning", "cleaning_pay", "today_ops", "airbnb_board",
                 "airbnb_insights", "homecare_board"):
        if isinstance(stable.get(name), dict):
            stable[name] = {k: v for k, v in stable[name].items() if k != "generated"}
    return hashlib.sha256(json.dumps(stable, ensure_ascii=False, sort_keys=True)
                          .encode("utf-8")).hexdigest()


def decrypt_office_payload(envelope, pin):
    """Read the same authenticated envelope the browser receives."""
    salt = base64.b64decode(envelope["s"], validate=True)
    iv = base64.b64decode(envelope["i"], validate=True)
    cipher = base64.b64decode(envelope["c"], validate=True)
    key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt,
                    iterations=100000).derive(pin.encode("utf-8"))
    return json.loads(AESGCM(key).decrypt(iv, cipher, None).decode("utf-8"))


def published_payload_matches(pin, core_hash):
    """Reject corrupt, outdated or mismatched encrypted assets even on NO_CHANGES."""
    try:
        if not is_split_ready(ENC_JS_FILE, INDEX_HTML):
            return False
        with open(INDEX_HTML, encoding="utf-8") as handle:
            if "assets/office-enc.js?v=" + core_hash[:20] not in handle.read():
                return False
        previous = decrypt_office_payload(
            extract_published_envelope(ENC_JS_FILE, INDEX_HTML), pin)
        return office_core_hash(previous) == core_hash
    except Exception as error:
        print("OFFICE_READBACK_MISMATCH", type(error).__name__)
        return False


def report_office_check(status: str, payload: dict, core_hash: str):
    """확인 시각은 실행 기록에 남기고, 동일한 업무 산출물을 다시 쓰지 않는다."""
    checked_at = datetime.now(JST).isoformat(timespec="seconds")
    result = {
        "status": status,
        "checked_at": checked_at,
        "source_projection": "verified",
        "encrypted_readback": "verified",
        "deployed_browser": "not_checked_in_sync",
        "payload_sha256": core_hash,
        "tickets": len(payload.get("tickets") or []),
        "completed_total": payload.get("done_total", 0),
        "source_status": {k: v.get("status") for k, v in (payload.get("source_health") or {}).items()},
    }
    print("OFFICE_CHECK", json.dumps(result, ensure_ascii=False, sort_keys=True))
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        try:
            with open(summary_path, "a", encoding="utf-8") as f:
                f.write(
                    "## Office sync\n\n"
                    f"- Result: `{status}`\n"
                    "- 원본 4개 탭의 표시 데이터와 암호화 파일 재확인 완료. 배포 화면은 별도 검사합니다.\n"
                    f"- Checked at: {checked_at}\n"
                    f"- Tickets: {result['tickets']}; completed: {result['completed_total']}\n"
                    f"- Payload SHA-256: `{core_hash}`\n\n"
                )
        except OSError as exc:
            print("OFFICE_CHECK_SUMMARY_ERR", type(exc).__name__)


QUEUE_NOTE_TEXT = {
    "deadline_serial": "N열 마감이 시트 날짜 시리얼 숫자였음 — YYYY-MM-DD HH:MM으로 정규화",
    "deadline_hour": "N열 마감의 한 자리 시 — 0패딩 정규화",
    "deadline_not_date": "N열에 마감이 아닌 값(제목 등) — 열 밀림 의심",
    "ticket_in_memo": "Q열 티켓 번호가 비었는데 P열이 T-번호로 시작 — 열 밀림 의심",
}


def report_queue_normalization(notes):
    """접수 큐 N열 정규화·열 밀림 감지를 로그·워크플로 경고·요약에 남긴다(동기화는 계속)."""
    for note in notes:
        print("QUEUE_NOTE " + json.dumps(note, ensure_ascii=False, sort_keys=True))
    shifted = [n for n in notes if n["kind"] in ("deadline_not_date", "ticket_in_memo")]
    normalized = [n for n in notes if n["kind"] in ("deadline_serial", "deadline_hour")]
    if not notes:
        print("QUEUE_NORMALIZE ok")
        return
    print("QUEUE_NORMALIZE normalized=%d shifted=%d" % (len(normalized), len(shifted)))
    for note in shifted:
        print("::warning title=접수 큐 데이터 정합::%d행 %s — 시트 원본을 확인해 주세요."
              % (note["row"], QUEUE_NOTE_TEXT.get(note["kind"], note["kind"])))
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        try:
            with open(summary_path, "a", encoding="utf-8") as fp:
                fp.write("\n### 📝 접수 큐 마감·열 정합 점검\n")
                fp.write("| 행 | 종류 | 내용 |\n|---:|---|---|\n")
                for note in notes:
                    fp.write("| %s | %s | %s |\n" % (note["row"], note["kind"],
                             QUEUE_NOTE_TEXT.get(note["kind"], note["kind"])))
        except OSError:
            print("QUEUE_NORMALIZE_SUMMARY_WRITE_UNAVAILABLE")


_TICKET_ID_RE = re.compile(r"T-\d+")


def find_ticket_duplicates(queue_rows, archive_rows, queue_first_row=5):
    """티켓 번호(T-숫자)가 접수 큐 Q열 + 완료 보관 P·Q열 전체에서 두 번 이상 나오는 번호.

    완료 보관은 새 17열 행(P=티켓)과 옛 18열 행(Q=티켓)이 섞여 있어 두 열을 모두 본다.
    반환: {티켓: ["접수 큐 115행 Q", "완료 보관 621행 P", ...]} (중복만)
    """
    places = {}
    for idx, row in enumerate(queue_rows or []):
        if not isinstance(row, list) or len(row) <= 16:
            continue
        value = str(row[16]).strip().upper()
        if _TICKET_ID_RE.fullmatch(value):
            places.setdefault(value, []).append("접수 큐 %d행 Q" % (queue_first_row + idx))
    for idx, row in enumerate(archive_rows or []):
        if not isinstance(row, list):
            continue
        for column, letter in ((15, "P"), (16, "Q")):
            if len(row) <= column:
                continue
            value = str(row[column]).strip().upper()
            if _TICKET_ID_RE.fullmatch(value):
                places.setdefault(value, []).append("완료 보관 %d행 %s" % (idx + 1, letter))
    return {ticket: where for ticket, where in places.items() if len(where) > 1}


def report_ticket_duplicates(duplicates):
    """중복 티켓 번호를 로그와 워크플로 경고로 남긴다(동기화는 계속)."""
    ordered = sorted(duplicates, key=lambda t: int(t.split("-")[1]))
    for ticket in ordered:
        print("TICKET_DUPLICATE %s %s" % (ticket, " / ".join(duplicates[ticket])))
    if not ordered:
        print("TICKET_DUPLICATES ok")
        return
    print("TICKET_DUPLICATES count=%d" % len(ordered))
    brief = "; ".join("%s(%s)" % (t, "·".join(duplicates[t])) for t in ordered)
    print("::warning title=티켓 번호 중복::%s — 접수 큐·완료 보관 원본을 확인해 주세요." % brief)


def main():
    sa_raw = os.environ.get("GOOGLE_SA_JSON", "").strip()
    pin = os.environ.get("OFFICE_PIN", "").strip()
    if not sa_raw or not pin:
        raise RuntimeError("GOOGLE_SA_JSON or OFFICE_PIN environment variable is missing.")

    sa_info = json.loads(sa_raw)
    token = get_google_token(sa_info)
    previous = {}
    try:
        previous = decrypt_office_payload(extract_published_envelope(ENC_JS_FILE, INDEX_HTML), pin)
        with open(HASH_FILE, encoding="utf-8") as handle:
            if office_core_hash(previous) != handle.read().strip():
                previous = {}
    except Exception:
        # No unverified, plaintext or wrong-key snapshot is ever used.
        previous = {}
    q_rows, o_rows, d_rows, l_rows = read_core_batch(token, fetch_ranges, previous)
    q_rows, queue_notes = normalize_queue_rows(q_rows)
    report_queue_normalization(queue_notes)
    report_ticket_duplicates(find_ticket_duplicates(q_rows, d_rows))

    now_jst = datetime.now(JST)
    try:
        cleaning = build_cleaning(token, now_jst.strftime("%Y-%m-%d"), 7)
    except Exception as e:
        print("CLEANING_ERR", e)
        cleaning = {"error": str(e)[:200], "days": []}

    try:
        cleaning_pay = build_cleaning_pay(token)
    except Exception as e:
        print("CLEAN_PAY_ERR", type(e).__name__, str(e)[:200])
        cleaning_pay = {"ok": False, "transport": [], "error": f"{type(e).__name__}: {str(e)[:120]}"}

    try:
        cleaning_revenue = build_cleaning_revenue(token)
    except Exception as e:
        print("CLEAN_REV_ERR", type(e).__name__, str(e)[:200])
        cleaning_revenue = {"ok": False, "days": [], "error": f"{type(e).__name__}: {str(e)[:120]}"}

    # FY24관리용시트는 매출 카드와 설문 추이(월별·연도별)가 같이 쓰므로 한 번만 읽는다.
    try:
        re_rows = fetch_range(token, f"{MANAGED_TAB}!A1:AO", sheet_id=REAL_ESTATE_SHEET_ID)
    except Exception as e:
        print("RE_ROWS_ERR", type(e).__name__, str(e)[:160])
        re_rows = None

    try:
        real_estate = build_real_estate(token, re_rows) if re_rows is not None else {}
    except Exception as e:
        print("REAL_ESTATE_ERR", e)
        real_estate = {}

    pending_snapshot_state = None
    try:
        pending_snapshot_state = record_re_snapshot(real_estate, now_jst, persist=False)
    except Exception as e:
        print("RE3H_ERR", type(e).__name__, str(e)[:160])

    try:
        # No second read of the failed managed sheet in the same run.
        real_estate["form"] = build_form_inquiries(token, re_rows if re_rows is not None else [])
    except Exception as e:
        print("FORM_ERR", e)
        real_estate.setdefault("form", {})
    _fm = real_estate.get("form") or {}
    _fp = _fm.get("periods") or {}
    print("FORM_PERIODS", json.dumps(
        {k: {"span": _fp.get(k, {}).get("span"), "sum": _fp.get(k, {}).get("sum"),
             "all": _fp.get(k, {}).get("series", {}).get("all")}
         for k in ("day", "week", "month", "quarter", "year")}, ensure_ascii=False))

    airbnb_rows, airbnb_error = fetch_airbnb_snapshot(token)
    airbnb_monthly = build_airbnb_monthly(token, airbnb_rows, airbnb_error)
    print("AIRBNB_MONTHLY", len(airbnb_monthly))

    try:
        # 공식 수입 줄을 먼저 읽어 보드·지급 대조에 함께 넘긴다(같은 기준끼리 비교).
        official_earnings = read_official_airbnb_earnings(token, now_jst)
        airbnb_board = build_airbnb_board(token, airbnb_rows, airbnb_error, official_earnings)
        apply_official_airbnb_earnings(airbnb_board, official_earnings, now_jst)
        current_official = official_earnings.get(_month_key_shift(now_jst, 0))
        for item in airbnb_monthly:
            if item["month"] == f"{now_jst.month}월":
                item["detail"] = (f"Airbnb 공식 합계 ¥{current_official['total']:,} · "
                                  f"수령 완료 ¥{current_official['confirmed']:,} · 예정 ¥{current_official['expected']:,}"
                                  if current_official else "Airbnb 공식 수입 확인 대기")
    except Exception as e:
        print("AIRBNB_BOARD_ERR", type(e).__name__, str(e)[:200])
        airbnb_board = {"ok": False, "months": [], "error": f"{type(e).__name__}: {str(e)[:90]}"}
    payment_audit = (airbnb_board.get("ledger_reconciliation") or {}).get("payment_audit") or {}
    print("AIRBNB_PAYMENT_RECONCILIATION", json.dumps(
        {"ok": payment_audit.get("ok"), "complete": payment_audit.get("complete"),
         "difference_months": payment_audit.get("difference_months"),
         "warning_months": payment_audit.get("warning_months"),
         "official_months": payment_audit.get("official_months"),
         "scope_difference_total": payment_audit.get("scope_difference_total"),
         "scope_difference_months": payment_audit.get("scope_difference_months"),
         "review_months": payment_audit.get("review_months"),
         "review_total": payment_audit.get("review_total"),
         "months": [{"month": m.get("month"), "result": m.get("result"),
                     "official_summary_difference": m.get("official_summary_difference"),
                     "review_required": m.get("review_required"),
                     "difference_vs_paid": m.get("difference_vs_paid"),
                     "cancelled_payment_total": m.get("cancelled_payment_total")} for m in payment_audit.get("months", [])]},
        ensure_ascii=False))
    print("AIRBNB_BOARD", json.dumps(
        [{"k": m.get("key"), "vac": m.get("vac"), "total": m.get("total"), "src": m.get("source"),
          "basis": m.get("revenue_basis"), "official": m.get("revenue_official"),
          "ledger": m.get("ledger_nights")} for m in (airbnb_board.get("months") or [])],
        ensure_ascii=False))
    print("AIRBNB_FUTURE", json.dumps(
        [{"k": m.get("key"), "label": m.get("label"), "total": m.get("total"), "nights": m.get("nights"),
          "available": m.get("available"), "has_rev": m.get("has_rev"), "rooms": len(m.get("rooms") or [])}
         for m in (airbnb_board.get("future_months") or [])],
        ensure_ascii=False))
    print("AIRBNB_CHART", json.dumps(
        [{"k": m.get("key"), "label": m.get("label"), "confirmed": m.get("confirmed"),
          "expected": m.get("expected"), "total": m.get("total"), "occ": m.get("occ"),
          "has_rev": m.get("has_rev"), "state": m.get("revenue_state"),
          "basis": m.get("revenue_basis"), "src": m.get("revenue_source")}
         for m in (airbnb_board.get("chart_months") or [])],
        ensure_ascii=False))

    try:
        airbnb_insights = build_airbnb_insights(token)
    except Exception as e:
        print("AIRBNB_INSIGHTS_ERR", type(e).__name__, str(e)[:200])
        airbnb_insights = {"ok": False, "rooms": [], "overall": {}, "error": f"{type(e).__name__}: {str(e)[:90]}"}
    print("AIRBNB_INSIGHTS", json.dumps(
        {"ok": airbnb_insights.get("ok"), "captured": airbnb_insights.get("captured_at"),
         "period": (airbnb_insights.get("period") or {}).get("label"),
         "overall": {k: (airbnb_insights.get("overall") or {}).get(k)
                     for k in ("views", "views_delta", "conv_pct", "conv_delta_pp")},
         "rooms": [{"r": x.get("room"), "v": x.get("views"), "c": x.get("conv_pct")} for x in (airbnb_insights.get("rooms") or [])],
         "err": airbnb_insights.get("error")},
        ensure_ascii=False))

    try:
        today_ops = build_today_ops(token, cleaning, now_jst.strftime("%Y-%m-%d"),
                                    airbnb_rows, airbnb_error)
    except Exception as e:
        print("TODAY_OPS_ERR", type(e).__name__, str(e)[:200])
        today_ops = {}
    print("TODAY_OPS", json.dumps(
        {"in": (today_ops.get("airbnb") or {}).get("checkin"), "out": (today_ops.get("airbnb") or {}).get("checkout"),
         "vacant": (today_ops.get("airbnb") or {}).get("vacant"), "clean": (today_ops.get("cleaning") or {}).get("total"),
         "tmr": (today_ops.get("tomorrow") or {}).get("total"), "tmr_ok": (today_ops.get("tomorrow") or {}).get("ok"),
         "air_tmr_in": ((today_ops.get("airbnb") or {}).get("tomorrow") or {}).get("checkin_count"),
         "air_tmr_out": ((today_ops.get("airbnb") or {}).get("tomorrow") or {}).get("checkout_count"),
         "air_tmr_vac": ((today_ops.get("airbnb") or {}).get("tomorrow") or {}).get("vacant"),
         "err": (today_ops.get("airbnb") or {}).get("error") or (today_ops.get("cleaning") or {}).get("error", "")},
        ensure_ascii=False))

    try:
        homecare_board = build_homecare_board(token)
    except Exception as e:
        print("HOMECARE_ERR", type(e).__name__, str(e)[:200])
        homecare_board = {"ok": False, "months": [], "by_user": [], "error": f"{type(e).__name__}: {str(e)[:90]}"}
    print("HOMECARE_BOARD", json.dumps(
        {"ok": homecare_board.get("ok"), "total": homecare_board.get("total_sales"),
         "count": homecare_board.get("total_count"),
         "months": [{"k": m.get("month"), "sales": m.get("sales"), "n": m.get("count"),
                     "u": m.get("users"), "src": m.get("sales_source"),
                     "dep": (m.get("deposit") or {}).get("status"),
                     "dep_amt": (m.get("deposit") or {}).get("amount"),
                     "rate": (m.get("deposit") or {}).get("rate_pct")} for m in (homecare_board.get("months") or [])],
         "users": len(homecare_board.get("by_user") or []),
         "pipeline": (homecare_board.get("pipeline") or {}).get("total"),
         "status": [(x.get("label"), x.get("count")) for x in ((homecare_board.get("pipeline") or {}).get("statuses") or [])],
         "tabs": {k: ("ok" if v.get("ok") else "fail") for k, v in (homecare_board.get("tabs") or {}).items()},
         "reconcile": (homecare_board.get("reconcile") or {}).get("count"),
         "rep_n": len(((homecare_board.get("monthly_report") or {}).get("months")) or []),
         "err": homecare_board.get("error")},
        ensure_ascii=False))

    try:
        oshiste_board = build_oshiste_board()
    except Exception as e:
        print("OSHISTE_BOARD_ERR", type(e).__name__, str(e)[:160])
        oshiste_board = {"ok": False, "partial": False, "errors": {"board": type(e).__name__}}
    print("OSHISTE_BOARD", json.dumps({
        "ok": oshiste_board.get("ok"),
        "errors": sorted((oshiste_board.get("errors") or {}).keys()),
        "events": (oshiste_board.get("events") or {}).get("total"),
        "coverage": (oshiste_board.get("profile") or {}).get("pct"),
        "sns_total": (oshiste_board.get("sns") or {}).get("total"),
        "member_sns": (oshiste_board.get("member_sns") or {}).get("counts"),
        "sns_by_region": {k: [v.get("denom"), v.get("teams")] for k, v in ((oshiste_board.get("sns") or {}).get("by_region") or {}).items()},
        "sns_status": (oshiste_board.get("sns_status") or {}).get("ok"),
        "member_sns_by_region": {k: [v.get("total_members"), v.get("members")] for k, v in ((oshiste_board.get("member_sns") or {}).get("by_region") or {}).items()},
        "event_regions": {r.get("key"): r.get("count") for r in ((oshiste_board.get("event_regions") or {}).get("rows") or [])},
        "regions": {r.get("key"): r.get("pct") for r in ((oshiste_board.get("regions") or {}).get("rows") or [])},
        "tiers": {r.get("key"): r.get("pct") for r in ((oshiste_board.get("tiers") or {}).get("rows") or [])},
        "top_teams_events": (oshiste_board.get("top_teams") or {}).get("events"),
        "posters": {k: (oshiste_board.get("posters") or {}).get(k)
                    for k in ("ok", "pct", "covered", "total", "statuses")},
    }, ensure_ascii=False, sort_keys=True))

    archive_records = []
    payload = build_payload(q_rows, o_rows, d_rows, l_rows, cleaning, real_estate,
                            airbnb_monthly, today_ops, airbnb_board, cleaning_pay, cleaning_revenue,
                            homecare_board, airbnb_insights, archive_records=archive_records,
                            oshiste_board=oshiste_board)
    payload["source_health"] = summarize_source_health(payload)
    retain_business_snapshots(payload, previous)
    print("SOURCE_HEALTH", json.dumps(payload["source_health"], ensure_ascii=False, sort_keys=True))
    proof = validate_core_projection(q_rows, o_rows, d_rows, l_rows, payload, archive_records=archive_records)
    payload["_core_row_counts"] = core_row_counts((q_rows, o_rows, d_rows, l_rows))
    payload["_queue_source_sha256"] = proof["source"]
    payload["_queue_fields_sha256"] = proof["tickets"]
    payload["_core_source_sha256"] = proof["core_source"]
    payload["_panel_fields_sha256"] = proof["panels"]
    done_notification_aliases = payload.pop("_done_notification_aliases", {})
    core_hash = office_core_hash(payload)

    prev_hash = ""
    if os.path.exists(HASH_FILE):
        with open(HASH_FILE, encoding="utf-8") as f:
            prev_hash = f.read().strip()
    checked_str = now_jst.strftime("%Y-%m-%d %H:%M JST")
    snapshot_changed = _write_snapshot_state(pending_snapshot_state)
    if core_hash == prev_hash and published_payload_matches(pin, core_hash):
        print("OFFICE_READBACK verified")
        if _read_state_file().get("notification_pending"):
            check_and_notify(payload, done_notification_aliases, pin)
            snapshot_changed = True
        # 대시보드 표시가 그대로여도 사업부 매출 기준값 파일은 항상 확인·갱신한다.
        if check_revenue_changes(payload, now_jst):
            snapshot_changed = True
        status = "STATE_UPDATED" if snapshot_changed else "NO_CHANGES"
        print(status)
        report_office_check(status, payload, core_hash)
        return

    # The first run migrates the inline encrypted payload even with no business
    # data changes. Future runs only refresh the short URL plus separate cipher.
    enc = encrypt_payload(payload, pin)
    if office_core_hash(decrypt_office_payload(enc, pin)) != core_hash:
        raise RuntimeError("OFFICE_ENCRYPTED_PROJECTION_MISMATCH")
    with open(INDEX_HTML, encoding="utf-8") as f:
        html = f.read()
    new_html = bundle_html(html, core_hash[:20], checked_str)
    cipher_js = render_ciphertext(enc)
    check_and_notify(payload, done_notification_aliases, pin)
    check_revenue_changes(payload, now_jst)
    os.makedirs(os.path.dirname(ENC_JS_FILE), exist_ok=True)
    with open(ENC_JS_FILE, "w", encoding="utf-8") as f:
        f.write(cipher_js)
    with open(INDEX_HTML, "w", encoding="utf-8") as f:
        f.write(new_html)
    with open(HASH_FILE, "w", encoding="utf-8") as f:
        f.write(core_hash)
    if not published_payload_matches(pin, core_hash):
        raise RuntimeError("OFFICE_PUBLISHED_ASSET_MISMATCH")
    print("OFFICE_READBACK verified")
    print(f"OFFICE_DATA_SPLIT version={core_hash[:20]} asset_bytes={len(cipher_js)}")

    print(f"UPDATED tickets={len(payload['tickets'])} done={len(payload['done_recent'])}")
    report_office_check("UPDATED", payload, core_hash)


def _nook_run_report(rc: int, detail: dict) -> dict:
    """Safe, structured Nook source health; independent of Office sync success.

    Do not include the private .ics URL, service account, or detailed booking
    records in console/step-summary outputs.
    """
    allowed = {"verified", "deferred", "dry_run", "failed", "not_started"}
    state = str(detail.get("status") or "failed")
    if state not in allowed:
        state = "failed"
    mode = str(detail.get("mode") or "unknown")
    if mode not in {"unknown", "unchanged", "delta", "full"}:
        mode = "unknown"
    def count(key):
        value = detail.get(key, 0)
        return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0
    result = {
        "status": state, "rc": rc if isinstance(rc, int) else 3,
        "mode": mode, "verified": detail.get("verified") is True,
        "rows_total": count("rows_total"),
        "changed_rows": count("changed_rows"),
        "write_requests": count("write_requests"),
    }
    print("NOOK_AVAIL_HEALTH " + json.dumps(result, sort_keys=True))
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        label = ("✅ Verified" if result["status"] == "verified" and rc == 0
                 else "⏸ Gate skipped" if result["status"] == "deferred" and rc == 0
                 else "🧪 Dry run" if result["status"] == "dry_run" and rc == 0
                 else "⚠️ Refresh failed")
        try:
            with open(summary_path, "a", encoding="utf-8") as fp:
                fp.write("\n### Nook 예약가능일 동기화\n")
                fp.write("| 결과 | 변경 행 | 전체 행 | 쓰기 요청 | 검증 |\n")
                fp.write("|---|---:|---:|---:|---|\n")
                fp.write(f"| {label} (rc={result['rc']}) | {result['changed_rows']} "
                         f"| {result['rows_total']} | {result['write_requests']} "
                         f"| {'완료' if result['verified'] else '미확인'} |\n")
        except OSError:
            print("NOOK_AVAIL_SUMMARY_WRITE_UNAVAILABLE")
    if result["rc"] != 0:
        print("::warning title=Nook availability refresh::"
              "Nook calendar data was not verified; Office reporting remains independent.")
    return result


def _run_nook_availability():
    """Refresh Nook only when due; report its health separately from Office."""
    try:
        import sync_blog_calendar as nook
    except Exception as exc:
        print("NOOK_AVAIL import_error", type(exc).__name__)
        return _nook_run_report(3, {"status": "failed"})
    try:
        rc = nook.main()
        print("NOOK_AVAIL rc=%s" % rc)
        return _nook_run_report(rc, getattr(nook, "LAST_RESULT", {}))
    except Exception as exc:
        print("NOOK_AVAIL error", type(exc).__name__)
        return _nook_run_report(3, {"status": "failed"})

def _run_weather_sync():
    """오사카 날씨 JSON(data/weather.json)을 이 5분 크론에 얹어 갱신한다.

    과거 별도 워크플로 추가 권한이 없어 Office 작업에 통합했던 경로다.
    SYNC_PUBLISH_MODE에서는 날씨 파일 생성만 하고, 워크플로의 공통 게시 단계가
    Office 결과와 함께 저장소에 반영한다. 실제 수집은 fetch_weather.GATE_MINUTES
    (기본 20분)로 제한하며, 여기서 실패해도 사무실 동기화는 막지 않는다.
    """
    try:
        import fetch_weather
    except Exception as e:
        print("WEATHER import_error", type(e).__name__)
        return
    try:
        rc = fetch_weather.main([])
        print("WEATHER rc=%s" % rc)
    except SystemExit as e:
        print("WEATHER exit", e)
    except Exception as e:
        print("WEATHER error", type(e).__name__, str(e)[:200])


OSHISTE_HOOK_FAILURES = []


def _record_oshiste_hook(name, rc, detail=""):
    """오시스테 훅 실패를 모은다. 대시보드 게시는 계속하되 로그·요약에 분명히 남긴다."""
    try:
        rc_int = int(rc) if isinstance(rc, int) or (isinstance(rc, str) and rc.strip().isdigit()) else (0 if rc in (None, 0) else 3)
    except Exception:
        rc_int = 3
    if rc_int == 0:
        return 0
    entry = {"hook": name, "rc": rc_int, "detail": str(detail)[:200]}
    OSHISTE_HOOK_FAILURES.append(entry)
    print("OSHISTE_HOOK_FAILURE " + json.dumps(entry, ensure_ascii=False, sort_keys=True))
    return rc_int


def _report_oshiste_hook_failures():
    """실패한 오시스테 훅을 워크플로 요약·경고 주석으로 가시화한다(게시 단계는 막지 않음)."""
    if not OSHISTE_HOOK_FAILURES:
        print("OSHISTE_HOOKS all_ok")
        return
    print("OSHISTE_SYNC_FAILED " + json.dumps(OSHISTE_HOOK_FAILURES, ensure_ascii=False, sort_keys=True))
    brief = " / ".join("%s rc=%s" % (f["hook"], f["rc"]) for f in OSHISTE_HOOK_FAILURES)
    print("::warning title=Oshiste sync hook failed::" + brief +
          " — Office 대시보드 동기화·게시는 계속 진행합니다.")
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        try:
            with open(summary_path, "a", encoding="utf-8") as fp:
                fp.write("\n### ⚠️ 오시스테 동기화 훅 실패 (Office 대시보드 동기화는 계속)\n")
                fp.write("| 훅 | rc | 비고 |\n|---|---:|---|\n")
                for f in OSHISTE_HOOK_FAILURES:
                    fp.write("| %s | %s | %s |\n" % (f["hook"], f["rc"], f["detail"].replace("|", "/")))
        except OSError:
            print("OSHISTE_SUMMARY_WRITE_UNAVAILABLE")
    if os.environ.get("OSHISTE_HOOKS_STRICT", "").strip() == "1":
        raise SystemExit(1)


def _run_idol_stay_sync():
    """아이돌 공연 × 숙소 정적 페이지(idol-stay.html) 빈방을 이 5분 크론에 얹어 갱신한다.

    별도 워크플로 파일을 못 만들어 Office 작업에 통합했다(날씨·Nook 달력과 같은 경로).
    파일 생성만 하고, 저장소 반영은 워크플로의 공통 게시 단계(publish_sync office)가 맡는다.
    실제 수집은 sync_idol_stay 의 자체 게이트(IDOL_GATE_MINUTES, 기본 25분)로 제한하며,
    여기서 실패해도 사무실 동기화는 막지 않는다(대신 OSHISTE_SYNC_FAILED 로 가시화).
    """
    try:
        import sync_idol_stay
    except Exception as e:
        print("IDOL_STAY import_error", type(e).__name__)
        return _record_oshiste_hook("idol_stay", 3, "import_error:%s" % type(e).__name__)
    rc = 3
    detail = ""
    try:
        rc = sync_idol_stay.main([])
        print("IDOL_STAY rc=%s" % rc)
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else 3
        detail = "exit"
        print("IDOL_STAY exit", e)
    except Exception as e:
        rc = 3
        detail = "%s: %s" % (type(e).__name__, str(e)[:200])
        print("IDOL_STAY error", type(e).__name__, str(e)[:200])
    return _record_oshiste_hook("idol_stay", rc, detail)


def _run_board_sync():
    """오시스테 掲示板·팀 제보·인증 시트 → data/board.json 등을 이 5분 크론에 얹어 갱신한다.

    별도 워크플로 파일 없이 Office 작업에 통합했다(날씨·Nook 달력·아이돌 숙소와 같은 경로).
    파일 생성만 하고, 저장소 반영은 워크플로의 공통 게시 단계(publish_sync office)가 맡는다.
    자체 게이트(BOARD_GATE_MINUTES, 기본 4분)로 제한하며, 여기서 실패해도 사무실 동기화는 막지 않는다
    (대신 OSHISTE_SYNC_FAILED 로 가시화).
    """
    try:
        import sync_board
    except Exception as e:
        print("BOARD import_error", type(e).__name__)
        return _record_oshiste_hook("board", 3, "import_error:%s" % type(e).__name__)
    rc = 3
    detail = ""
    try:
        rc = sync_board.main([])
        print("BOARD rc=%s" % rc)
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else 3
        detail = "exit"
        print("BOARD exit", e)
    except Exception as e:
        rc = 3
        detail = "%s: %s" % (type(e).__name__, str(e)[:200])
        print("BOARD error", type(e).__name__, str(e)[:200])
    return _record_oshiste_hook("board", rc, detail)


def _run_shop_sync():
    """오시스테 굿즈·체키 주문 / 공동구매 시트 → data/shop.json · data/groupbuys.json 을 이 5분 크론에 얹어 갱신한다.

    별도 워크플로 파일 없이 Office 작업에 통합했다(날씨·Nook 달력·아이돌 숙소·게시판과 같은 경로).
    파일 생성만 하고, 저장소 반영은 워크플로의 공통 게시 단계(publish_sync office)가 맡는다.
    자체 게이트(SHOP_GATE_MINUTES, 기본 25분)로 제한하며, 여기서 실패해도 사무실 동기화는 막지 않는다
    (대신 OSHISTE_SYNC_FAILED 로 가시화).
    """
    try:
        import sync_shop
    except Exception as e:
        print("SHOP import_error", type(e).__name__)
        return _record_oshiste_hook("shop", 3, "import_error:%s" % type(e).__name__)
    rc = 3
    detail = ""
    try:
        rc = sync_shop.main([])
        print("SHOP rc=%s" % rc)
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else 3
        detail = "exit"
        print("SHOP exit", e)
    except Exception as e:
        rc = 3
        detail = "%s: %s" % (type(e).__name__, str(e)[:200])
        print("SHOP error", type(e).__name__, str(e)[:200])
    return _record_oshiste_hook("shop", rc, detail)


if __name__ == "__main__":
    started = time.monotonic()
    try:
        main()
    finally:
        _run_weather_sync()
        _run_nook_availability()
        # 게시판(시트)이 먼저 data/idol_events_user.json 을 쓴 뒤 idol-stay 가 그걸 읽도록 순서를 지킨다.
        _run_board_sync()
        _run_idol_stay_sync()
        _run_shop_sync()
        _report_oshiste_hook_failures()
        print("OFFICE_METRICS", json.dumps({
            **SHEETS_METRICS, "elapsed_seconds": round(time.monotonic() - started, 2),
        }, sort_keys=True))

