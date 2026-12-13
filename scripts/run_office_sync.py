import base64
import calendar
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from form_regions import REGION_META, classify as classify_form_region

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
HOMECARE_LEFT_TAB = "統計照合"     # 월별 売上 블록(정본) — 利用月·事業区分·이용자별 금액
HOMECARE_BILL_TAB = "請求データ"   # 청구 1행 = 이용자×서비스 (利用月·入金予定日·総費用額·給付費請求額·利用者負担額)
HOMECARE_MONTH_TAB = "月別集計"    # 월별 件数·금액 + 入金額(2개월 뒤)·返戻金
HOMECARE_USERS_TAB = "訪問介護利用者"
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
HASH_FILE = os.path.join(REPO_DIR, ".office_sync_hash")
STATE_FILE = os.path.join(REPO_DIR, ".office_sync_state.json")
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
    return 1 if isinstance(reason, (TimeoutError, ConnectionError)) else None


def _sheets_get(url: str, token: str, timeout: int = 25) -> dict:
    """Sheets 읽기 한 번. 429·5xx·일시 끊김만 짧은 백오프로 한 번 더 시도한다.

    쿼터(429)가 분당 한도라 잠깐 뒤 풀리는 경우가 많아, 실패를 그대로 올리는 대신
    한 번만 기다렸다 다시 읽는다. 재시도는 2회까지이고, 그 밖의 오류(권한·없는 범위)는
    바로 올려 보내 호출부가 지금처럼 탭별 오류를 표시하게 한다.
    """
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            delay = _shared_read_retry_delay(exc) if attempt == 0 else None
            if delay is None:
                raise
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
    return _sheets_get(url, token).get("values", [])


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
    value_ranges = _sheets_get(url, token).get("valueRanges")
    if not isinstance(value_ranges, list) or len(value_ranges) != len(a1_ranges):
        raise RuntimeError("Incomplete Sheets batch response")
    return [item.get("values", []) for item in value_ranges]


def fetch_ranges_grouped(token: str, a1_ranges: list, sheet_id: str = SHEET_ID, render: str = "") -> list:
    """여러 범위를 batchGet 한 번으로 읽고, 실패하면 범위별로 나눠 오류를 붙인다.

    돌려주는 값은 요청 순서를 지키는 [(rows, error), ...] 다.
    - 성공: [(rows, None), ...]
    - 한 탭이 사라지거나 권한이 없어 batch 전체가 400을 내도, 범위별로 다시 읽어
      어느 탭이 실패했는지 지금과 같은 문구로 남긴다(나머지 탭 값은 그대로 살린다).
    - 429(쿼터)는 개별 재조회를 더 걸지 않는다. 한도만 더 태우고, 화면은 '확인 불가'로 둔다.
    """
    if not a1_ranges:
        return []
    try:
        return [(rows, None) for rows in fetch_ranges(token, a1_ranges, sheet_id=sheet_id, render=render)]
    except Exception as batch_error:
        if isinstance(batch_error, urllib.error.HTTPError) and batch_error.code == 429:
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
    blocks = []
    for cfg, (date_rows, date_err) in zip(CLEAN_TABS, date_results):
        tab = cfg["tab"]
        start = cfg["start"]
        if date_err is not None:
            print("CLEAN_DATES_ERR", tab, date_err)
            continue
        hits = [start + i for i, r in enumerate(date_rows) if r and norm_date(r[0])]
        if not hits:
            continue
        lo, hi = min(hits), max(hits)
        blocks.append((tab, f"{tab}!A{lo}:Q{hi}"))
    block_results = fetch_ranges_grouped(token, [rng for _, rng in blocks], CLEAN_SHEET_ID)
    for (tab, _block_range), (block, block_err) in zip(blocks, block_results):
        if block_err is not None:
            print("CLEAN_BLOCK_ERR", tab, block_err)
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
    """급여 시트(`給料計算(클리닝) new`)를 읽어 shiwa 교통비와 safe·OOKINI 지급 비용을 모은다.

    - shiwa 교통비: 급여 시트 `Shiwa` 상세 행의 H열(비용1)·K열(비용2) 두 구간의 합(행마다 From/To 짝).
    - safe·OOKINI 비용: 급여 시트 `safe`·`OOKINI` 탭 행마다 실제 나간 돈.
      급여(M) + 교통비(G+J) + 세탁비(K) + 그 외 비용(O) = 최종지급액(Q).
      (A3:R 범위 — B 날짜 · D 담당자 · G/J 교통 · K 세탁 · M 급여 · O 그 외 · Q 최종지급액)
    - 정산 기간(전월 25일~당월 24일) 구분은 화면이 날짜로 하므로 여기서는 날짜 단위로만 넘긴다.
    - 시트를 읽지 못하면 ok=False 로 두어 화면이 '교통비 확인 필요'로 표시하게 한다.
    """
    out = {
        "ok": False,
        "source": "給料計算 > Shiwa H+K · safe·OOKINI 급여+교통+세탁",
        "transport": [],
        "costs": [],
        "cost_ok": {},
        "cost_error": "",
        "last_date": "",
        "error": "",
    }
    # 급여 시트 3탭(Shiwa·safe·OOKINI)을 batchGet 한 번으로 읽는다.
    pay_results = fetch_ranges_grouped(
        token, ["Shiwa!A27:K1800"] + [rng for _, rng in PAY_COST_TABS], PAY_SHEET_ID)
    rows, pay_err = pay_results[0] if pay_results else ([], None)
    if pay_err is not None:
        out["error"] = f"{type(pay_err).__name__}: {str(pay_err)[:120]}"
        print("PAY_ERR", out["error"])
        rows = []
    agg = {}
    last = ""
    for r in rows:
        if len(r) < 5:
            continue
        nd = norm_date(r[1])
        if not nd:
            st = norm_stamp(r[1])
            if re.match(r"^\d{4}-\d{2}-\d{2}$", st):
                nd = st
        name = clean_name(r[3])
        if not nd or not name:
            continue
        h = _parse_num(r[7]) if len(r) > 7 else 0.0
        k = _parse_num(r[10]) if len(r) > 10 else 0.0
        amount = h + k
        if amount <= 0:
            continue
        key = (nd, name)
        agg[key] = agg.get(key, 0.0) + amount
        if nd > last:
            last = nd
    out["transport"] = [
        {"n": name, "d": nd, "a": int(round(amount))}
        for (nd, name), amount in sorted(agg.items())
    ]
    out["last_date"] = last
    out["ok"] = bool(rows)

    # safe·OOKINI: 급여 시트의 같은 이름 탭. 행마다 급여·교통·세탁·그 외를 나눠 담는다.
    cost_agg = {}   # (client, date) -> 합계 묶음
    for (client, rng), (rows, cost_err) in zip(PAY_COST_TABS, pay_results[1:]):
        if cost_err is not None:
            out["cost_ok"][client] = False
            out["cost_error"] = (out["cost_error"] + " " if out["cost_error"] else "") + f"{client} {type(cost_err).__name__}"
            print("PAY_COST_ERR", client, cost_err)
            continue
        out["cost_ok"][client] = True
        n_rows = 0
        for raw in rows:
            r = list(raw) + [""] * (18 - len(raw))
            nd = cell_date(r[1])
            if not nd:
                continue
            if not (clean_room(r[2]) or clean_name(r[3])):
                continue
            sal = _parse_num(r[12])   # M 급여
            tr = _parse_num(r[6]) + _parse_num(r[9])   # G·J 교통비
            la = _parse_num(r[10])    # K 세탁비
            ot = _parse_num(r[14])    # O 그 외 비용
            tot = sal + tr + la + ot
            q = _parse_num(r[16])     # Q 최종지급액(확인용)
            if tot <= 0 and q <= 0:
                continue
            key = (client, nd)
            e = cost_agg.get(key)
            if e is None:
                e = {"c": client, "d": nd, "sal": 0.0, "tr": 0.0, "la": 0.0, "ot": 0.0, "tot": 0.0, "n": 0}
                cost_agg[key] = e
            e["sal"] += sal
            e["tr"] += tr
            e["la"] += la
            e["ot"] += ot
            e["tot"] += tot
            e["n"] += 1
            n_rows += 1
        print("PAY_COST", client, n_rows, "rows", "(ok)" if out["cost_ok"].get(client) else "(err)")
    out["costs"] = [
        {"c": e["c"], "d": e["d"], "sal": round(e["sal"], 1), "tr": round(e["tr"], 1),
         "la": round(e["la"], 1), "ot": round(e["ot"], 1), "tot": round(e["tot"], 1), "n": e["n"]}
        for _, e in sorted(cost_agg.items(), key=lambda kv: (kv[0][1], kv[0][0]))
    ]
    print("CLEAN_PAY", len(out["transport"]), "transport rows · last", last,
          "· costs", len(out["costs"]))
    return out


# safe·OOKINI 지급 비용 탭(A3:R — B 날짜 · D 담당자 · G/J 교통 · K 세탁 · M 급여 · O 그 외 · Q 최종지급액)
PAY_COST_TABS = [("safe", "safe!A3:R400"), ("OOKINI", "OOKINI!A3:R400")]


PAY_EXCLUDE = {"EVELYN", "mari"}


def build_cleaning_revenue(token: str) -> dict:
    """정산월 매출(고객 청구)을 날짜별로 모은다. 시트는 읽기만 한다.

    - shiwa: 최종청구금액 Z(=청구비용 M=F+L + 금액 V + daily leader allowance P)를 그대로 쓴다.
      방 청구(sr)와 리더 수당(sl=Z-M-V)을 나눠 담고, EVELYN·mari 가 청소한 행 몫(ex)도 따로 센다.
      급료 카드가 두 사람을 빼고 계산하므로, 같은 기준으로 차액을 내려면 필요하다.
    - safe: 청구비용 O(=단가+교통비1·2+세탁비+그외), OOKINI: 최종 청구 금액 T(=단가+교통비1·2+그외).
      두 탭은 교통비가 이미 청구액에 들어 있으므로 여기서 따로 더하지 않는다(이중 합산 금지).
    - shiwa 실비 교통비는 급여 시트에서 날짜·담당자별로 오므로(build_cleaning_pay) 여기 담지 않는다.
    - 날짜가 지난 정산월 구분은 화면이 한다(정산월 = 전월 25일 ~ 당월 24일).
    """
    out = {
        "ok": True,
        "source": "클리닝 관리 시트 · shiwa Z / safe O / OOKINI T",
        "days": [],
        "first": "",
        "last": "",
        "error": "",
    }
    by = {}

    def day(ds: str) -> dict:
        e = by.get(ds)
        if e is None:
            e = {
                "d": ds,
                "sr": 0.0, "sl": 0.0, "sv": 0.0, "s": 0.0, "ex": 0.0, "sn": 0,
                "f": 0.0, "fe": 0.0, "fl": 0.0, "fn": 0,
                "o": 0.0, "oe": 0.0, "ol": 0.0, "on": 0,
            }
            by[ds] = e
        return e

    errs = []
    # 세 탭을 batchGet 한 번으로 읽는다(같은 파일·같은 표시형식).
    rev = fetch_ranges_grouped(
        token, ["shiwa!B99:Z2112", "safe!A3:W400", "OOKINI!A3:W400"],
        CLEAN_SHEET_ID, render="UNFORMATTED_VALUE")
    shiwa_rows, shiwa_err = rev[0]
    safe_rows, safe_err = rev[1]
    ookini_rows, ookini_err = rev[2]

    if shiwa_err is not None:
        errs.append(f"shiwa {type(shiwa_err).__name__}")
        print("REV_SHIWA_ERR", shiwa_err)
    # B열부터 읽으므로 인덱스는 B=0, C=1 … Z=24 다.
    for raw in shiwa_rows:
        r = list(raw) + [""] * (25 - len(raw))
        ds = cell_date(r[0])
        if not ds:
            continue
        e = day(ds)
        m = _parse_num(r[11])   # M 청구비용(=F 단가 + L 추가금)
        v = _parse_num(r[20])   # V 금액
        z = _parse_num(r[24])   # Z 최종청구금액
        e["sr"] += m
        e["sv"] += v
        e["s"] += z
        if z > 0:
            e["sl"] += max(0.0, z - m - v)
        # 청구 방 수(sn)는 담당이 적힌 행만 센다. 달력은 미배정 호실도 방 수에 넣지만,
        # 매출은 실제 청구가 잡힌 줄로 세야 하므로 여기서는 미배정을 빼 둔다.
        if clean_room(r[1]) and clean_name(r[2]):
            e["sn"] += 1
        if clean_name(r[2]) in PAY_EXCLUDE:
            e["ex"] += z

    if safe_err is not None:
        errs.append(f"safe {type(safe_err).__name__}")
        print("REV_SAFE_ERR", safe_err)
    for raw in safe_rows:
        r = list(raw) + [""] * (23 - len(raw))
        ds = cell_date(r[1])
        if not ds:
            continue
        e = day(ds)
        e["f"] += _parse_num(r[14])
        e["fe"] += _parse_num(r[7]) + _parse_num(r[10])
        e["fl"] += _parse_num(r[11])
        e["fn"] += 1

    if ookini_err is not None:
        errs.append(f"OOKINI {type(ookini_err).__name__}")
        print("REV_OOKINI_ERR", ookini_err)
    for raw in ookini_rows:
        r = list(raw) + [""] * (23 - len(raw))
        ds = cell_date(r[1])
        if not ds:
            continue
        e = day(ds)
        e["o"] += _parse_num(r[19]) or _parse_num(r[14])
        e["oe"] += _parse_num(r[7]) + _parse_num(r[10])
        e["ol"] += _parse_num(r[11])
        e["on"] += 1

    if not by:
        out["ok"] = False
        out["error"] = ", ".join(errs) or "no rows"
        return out

    days = []
    for ds in sorted(by):
        e = by[ds]
        for k in ("sr", "sl", "sv", "s", "ex", "f", "fe", "fl", "o", "oe", "ol"):
            e[k] = round(e[k], 1)
        days.append(e)
    out["days"] = days
    out["first"] = days[0]["d"]
    out["last"] = days[-1]["d"]
    if errs:
        out["ok"] = False
        out["error"] = ", ".join(errs)
    print("CLEAN_REV", len(days), "days ·", out["first"], "~", out["last"])
    return out


def _hc_key(value) -> str:
    """'2026/11'·'2026-11'·'2026. 11.' 류를 'YYYY/MM'으로 맞춘다. 못 읽으면 ''."""
    m = re.match(r"^(\d{4})\D{1,2}(\d{1,2})", str(value or "").strip())
    if not m:
        return ""
    y, mo = int(m.group(1)), int(m.group(2))
    return f"{y}/{mo:02d}" if 1 <= mo <= 12 else ""


def _hc_shift_key(key: str, delta: int) -> str:
    """'2026/11' 을 delta 달 만큼 옮긴다(2026/11 + 2 → 2027/01)."""
    m = re.match(r"^(\d{4})/(\d{2})$", key or "")
    if not m:
        return ""
    t = int(m.group(1)) * 12 + (int(m.group(2)) - 1) + delta
    return f"{t // 12}/{t % 12 + 1:02d}"


def _hc_num(value):
    """빈 칸은 None(0 아님), 숫자·'1,043,116' 은 정수."""
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return int(round(_parse_num(value)))


def _hc_label(key: str) -> str:
    return f"{key} 利用月" if key else "利用月 확인 불가"


def build_homecare_board(token: str) -> dict:
    """🏥 방문개호사업부 탭 — `介護グループ　管理シート` 의 집계 세 탭 + 이용자 탭을 읽는다.

    - 統計照合: 'YYYY/MM 売上' 머리 ~ '利用者合計' 행의 월별 블록. 월 売上과 事業区分(障害者総合支援·
      地域生活支援事業), 이용자별 금액, 시트에 적힌 경고 문구를 그대로 보존한다. ← 월 매출 정본
    - 請求データ: 청구 1행 = 이용자×서비스. 利用月·入金予定日·総費用額·給付費請求額·利用者負担額.
      월별 건수·이용자 수·서비스/사업구분 구성·이용자별 내역을 여기서 만든다.
    - 月別集計: 월별 件数·総費用額·給付費請求額·利用者負担額·移動支援請求額 + 入金額·返戻金.
      입금은 **그 행의 利用月 매출에 대한 입금이 아니라 두 달 전 利用月의 정산**이다
      (검증: 入金額 + 返戻金 == 利用月-2개월의 給付費請求額). 그래서 매출에 더하지 않고
      利用月+2개월 행에서만 읽어 '입금(2개월 후)'로 따로 둔다.
    - 訪問介護利用者: 진행 상태·지역·소개자 파이프라인(기존과 동일).
    읽지 못한 탭·값은 0이 아니라 None/오류로 남긴다(화면이 '확인 불가'로 드러나게).
    """
    now = datetime.now(JST)
    today_iso = now.strftime("%Y-%m-%d")
    out = {
        "ok": False,
        # generated 는 해시에서 빠지지만 as_of 같은 새 시각 키를 보드에 넣으면 5분마다 커밋이 생긴다.
        # 화면 기준 시각은 payload.updated(매 동기화 갱신)를 쓴다.
        "generated": now.strftime("%Y-%m-%d %H:%M JST"),
        "state": "集計中",
        "source": "介護グループ　管理シート · 統計照合 / 請求データ / 月別集計 / 訪問介護利用者",
        "basis": "利用月",
        "tabs": {},
        "total_sales": None,
        "total_count": None,
        "months": [],
        "by_user": [],
        "latest_month": {},
        "deposit_basis": {},
        "analytics": {},
        "pipeline": {},
        "monthly_report": {},
        "reconcile": {"ok": False, "count": 0, "items": []},
        "error": "",
    }
    errs = []

    def read_tab(tab: str, rng: str, render: str = ""):
        try:
            rows = fetch_range(token, f"{tab}!{rng}", sheet_id=HOMECARE_SHEET_ID, render=render)
            out["tabs"][tab] = {"ok": True, "rows": len(rows)}
            return rows
        except Exception as e:
            msg = f"{type(e).__name__}: {str(e)[:90]}"
            out["tabs"][tab] = {"ok": False, "rows": 0, "error": msg}
            errs.append(f"{tab} {msg}")
            return None

    # ── 1) 세 집계 탭 읽기 ──
    # 같은 파일·같은 표시형식이라 batchGet 한 번으로 읽는다. 탭 하나가 사라져도
    # fetch_ranges_grouped 가 탭별로 다시 읽어 어느 탭이 실패했는지 그대로 남긴다.
    agg_specs = [(HOMECARE_LEFT_TAB, "A1:F400"), (HOMECARE_BILL_TAB, "A1:K1000"),
                 (HOMECARE_MONTH_TAB, "A1:L120")]
    agg_rows = {}
    for (tab, _rng), (rows, err) in zip(agg_specs, fetch_ranges_grouped(
            token, [f"{tab}!{rng}" for tab, rng in agg_specs],
            HOMECARE_SHEET_ID, render="UNFORMATTED_VALUE")):
        if err is not None:
            msg = f"{type(err).__name__}: {str(err)[:90]}"
            out["tabs"][tab] = {"ok": False, "rows": 0, "error": msg}
            errs.append(f"{tab} {msg}")
            agg_rows[tab] = None
        else:
            out["tabs"][tab] = {"ok": True, "rows": len(rows)}
            agg_rows[tab] = rows
    toukei_rows = agg_rows[HOMECARE_LEFT_TAB]
    bill_rows = agg_rows[HOMECARE_BILL_TAB]
    month_rows = agg_rows[HOMECARE_MONTH_TAB]

    # ── 1-1) 統計照合 → 월별 블록 ──
    toukei = {}
    for raw in (toukei_rows or []):
        r = list(raw) + [""] * (5 - len(raw))
        a = str(r[0] or "").strip()
        m = re.match(r"^(\d{4})\D{1,2}(\d{1,2})\s*売上", a)
        if m:
            key = _hc_key(a[:7] if re.match(r"^\d{4}/\d{1,2}", a) else f"{m.group(1)}/{m.group(2)}")
            blk = toukei.get(key) or {"key": key, "sales": None, "jigyo": {}, "users": [], "goukei": None, "warnings": []}
            blk["sales"] = _hc_num(r[1])
            for cell in (r[2], r[3]):
                s = str(cell or "").strip()
                mm = re.match(r"^(障害者総合支援|地域生活支援事業)\s*([\d,]+)?", s)
                if mm:
                    # 금액이 비어 있으면 None(0 아님) — 그 달 그 사업구분 매출이 확인 불가라는 뜻.
                    blk["jigyo"][mm.group(1)] = (_hc_num(mm.group(2)) if mm.group(2) else None)
                elif s:
                    blk["warnings"].append(s)
            toukei[key] = blk
            continue
        if not a or not toukei:
            continue
        cur = list(toukei.values())[-1]
        if a in ("利用者合計", "利用者計", "合計"):
            cur["goukei"] = _hc_num(r[1])
            for cell in (r[2], r[3]):
                s = str(cell or "").strip()
                if s:
                    cur["warnings"].append(s)
            continue
        amount = _hc_num(r[1])
        if amount is None:
            continue
        cur["users"].append({"user": a, "sales": amount})
        for cell in (r[2], r[3]):
            s = str(cell or "").strip()
            if s:
                cur["warnings"].append(f"{a}: {s}")

    # ── 1-2) 請求データ → 청구 행 ──
    bills = []
    for raw in (bill_rows or []):
        r = list(raw) + [""] * (11 - len(raw))
        if str(r[0] or "").strip() == "申請日":
            continue
        key = _hc_key(r[1])
        user = re.sub(r"\s+", " ", str(r[6] or "")).strip()
        if not key or not user:
            continue
        bills.append({
            "apply": norm_date(r[0]) or "",
            "key": key,
            "pay_due": norm_date(r[2]) or "",
            "jigyo": str(r[3] or "").strip(),
            "service": str(r[4] or "").strip(),
            "city": str(r[5] or "").strip(),
            "user": user,
            "total": _hc_num(r[7]),
            "benefit": _hc_num(r[8]),
            "copay": _hc_num(r[9]),
            "note": str(r[10] or "").strip(),
        })

    # ── 1-3) 月別集計 → 월별 정산 행 ──
    monthly = {}
    for raw in (month_rows or []):
        r = list(raw) + [""] * (12 - len(raw))
        if str(r[0] or "").strip() == "申請日":
            continue
        key = _hc_key(r[1])
        if not key:
            continue
        monthly[key] = {
            "key": key,
            "apply": norm_date(r[0]) or "",
            "pay_due": norm_date(r[2]) or "",
            "count": _hc_num(r[3]),
            "total": _hc_num(r[4]),
            "benefit": _hc_num(r[5]),
            "copay": _hc_num(r[6]),
            "mobile": _hc_num(r[7]),
            "pay_month": cell_date(r[8]),
            "amount": _hc_num(r[9]),
            "returned": _hc_num(r[10]),
            "returned_cum": _hc_num(r[11]),
        }

    if not toukei and not bills and not monthly:
        out["pipeline"] = {"ok": False, "total": 0, "statuses": [], "regions": [], "referrers": [],
                           "error": "집계 세 탭을 모두 읽지 못함"}
        out["error"] = " · ".join(errs) or "統計照合·請求データ·月別集計 모두 비어 있음"
        return out

    # ── 2) 월별 정리 ──
    bill_by_month = {}
    for b in bills:
        bill_by_month.setdefault(b["key"], []).append(b)

    all_keys = sorted(set(toukei) | set(bill_by_month) | set(monthly), reverse=True)
    reconcile_items = []

    def add_diff(key, what, a_label, a_val, b_label, b_val):
        if a_val is None or b_val is None:
            return
        if int(a_val) == int(b_val):
            return
        reconcile_items.append({
            "month": key, "label": _hc_label(key), "what": what,
            "a_label": a_label, "a": int(a_val), "b_label": b_label, "b": int(b_val),
            "diff": int(a_val) - int(b_val),
        })

    months = []
    for key in all_keys:
        tk = toukei.get(key) or {}
        mk = monthly.get(key) or {}
        bl = bill_by_month.get(key) or []
        sum_total = sum(b["total"] or 0 for b in bl) if bl else None
        sum_benefit = sum(b["benefit"] or 0 for b in bl) if bl else None
        sum_copay = sum(b["copay"] or 0 for b in bl) if bl else None

        sales = tk.get("sales")
        sales_source = "統計照合"
        if sales is None:
            sales = mk.get("total")
            sales_source = "月別集計"
        if sales is None:
            sales = sum_total
            sales_source = "請求データ"
        if sales is None:
            sales_source = "확인 불가"

        count = mk.get("count")
        count_source = "月別集計"
        if count is None:
            count = len(bl) if bl else None
            count_source = "請求データ"
        if count is None:
            count_source = "확인 불가"

        total_cost = mk.get("total")
        if total_cost is None:
            total_cost = sum_total
        benefit = mk.get("benefit")
        if benefit is None:
            benefit = sum_benefit
        copay = mk.get("copay")
        if copay is None:
            copay = sum_copay
        mobile = mk.get("mobile")

        # 사업구분·서비스 구성 (請求データ)
        jigyo, services = {}, {}
        for b in bl:
            for bucket, name in ((jigyo, b["jigyo"] or "미기재"), (services, b["service"] or "미기재")):
                e = bucket.setdefault(name, {"name": name, "sales": 0, "benefit": 0, "copay": 0, "count": 0})
                e["sales"] += b["total"] or 0
                e["benefit"] += b["benefit"] or 0
                e["copay"] += b["copay"] or 0
                e["count"] += 1

        # 이용자별 내역 (請求データ)
        users_map = {}
        for b in bl:
            u = users_map.setdefault(b["user"], {
                "user": b["user"], "sales": 0, "benefit": 0, "copay": 0, "mobile": 0, "count": 0,
                "services": [], "_svc_map": {},
            })
            u["sales"] += b["total"] or 0
            u["benefit"] += b["benefit"] or 0
            u["copay"] += b["copay"] or 0
            u["count"] += 1
            if b["service"] == "移動支援":
                u["mobile"] += b["total"] or 0
            if b["service"]:
                u["services"].append(b["service"])
            sv_name = b["service"] or "미기재"
            sv = u["_svc_map"].setdefault(sv_name, {"name": sv_name, "sales": 0, "benefit": 0, "copay": 0})
            sv["sales"] += b["total"] or 0
            sv["benefit"] += b["benefit"] or 0
            sv["copay"] += b["copay"] or 0
        for u in users_map.values():
            u["service_details"] = list(u.pop("_svc_map").values())
        items = sorted(users_map.values(), key=lambda x: (-x["sales"], x["user"]))

        # 입금(2개월 후) — 利用月 key+2 행의 入金額·返戻金이 이 달 정산이다.
        dep_key = _hc_shift_key(key, 2)
        dep_row = monthly.get(dep_key) or {}
        dep_amount = dep_row.get("amount")
        dep_returned = dep_row.get("returned")
        pay_due = mk.get("pay_due") or (bl[0]["pay_due"] if bl and bl[0]["pay_due"] else "")
        deposit = {
            "status": "확인 불가",
            "label": "확인 불가",
            "date": pay_due,
            "record_month": dep_key if dep_row else "",
            "amount": dep_amount,
            "returned": dep_returned,
            "benefit": benefit,
            "rate_pct": None,
            "check_ok": None,
            "note": "",
        }
        if dep_amount is not None or dep_returned is not None:
            amt = int(dep_amount or 0)
            ret = int(dep_returned or 0)
            deposit["status"] = "입금 완료"
            deposit["label"] = "입금 완료"
            if benefit:
                deposit["rate_pct"] = round(amt * 100.0 / benefit, 1)
                deposit["check_ok"] = abs(amt + ret - benefit) <= 1
                if not deposit["check_ok"]:
                    deposit["note"] = f"入金+返戻 ≠ 給付費請求 (차 {amt + ret - benefit:+,})"
                    reconcile_items.append({
                        "month": key, "label": _hc_label(key), "what": "入金+返戻 vs 給付費請求",
                        "a_label": f"{dep_key} 入金 {amt:,} + 返戻 {ret:,}", "a": amt + ret,
                        "b_label": f"{key} 給付費請求", "b": benefit, "diff": amt + ret - benefit,
                    })
            else:
                deposit["note"] = "給付費請求額 확인 불가"
            if amt == 0 and ret == 0:
                deposit["label"] = "입금 0 기록"
        elif pay_due:
            if pay_due >= today_iso:
                deposit["status"] = "입금 전"
                deposit["label"] = f"입금 전({pay_due[:7]} 예정)"
            else:
                deposit["status"] = "확인 불가"
                deposit["label"] = f"입금 기록 없음({pay_due[:7]} 예정일 경과)"
        else:
            deposit["note"] = "入金予定日 없음"

        # 이 달 자체의 照合 (탭끼리 어긋나면 숨기지 않고 남긴다)
        add_diff(key, "매출(売上 vs 総費用額)", "統計照合 売上", tk.get("sales"), "月別集計 総費用額", mk.get("total"))
        add_diff(key, "総費用額(月別集計 vs 請求データ)", "月別集計", mk.get("total"), "請求データ 합", sum_total)
        add_diff(key, "件数(月別集計 vs 請求データ)", "月別集計 件数", mk.get("count"), "請求データ 행수", len(bl) if bl else None)
        add_diff(key, "給付費請求額", "月別集計", mk.get("benefit"), "請求データ 합", sum_benefit)
        add_diff(key, "利用者負担額", "月別集計", mk.get("copay"), "請求データ 합", sum_copay)

        # 확정/중간 판정은 시트 상태로만: 입금(정산)이 기록된 달만 確定, 아직이면 集計中,
        # 예정일이 지났는데 기록이 없으면 확인 불가. 코드가 임의로 '확정'을 만들지 않는다.
        if deposit["status"] == "입금 완료":
            month_state = "確定"
        elif deposit["status"] == "입금 전":
            month_state = "集計中"
        else:
            month_state = "확인 불가"
        months.append({
            "month": key.replace("/", "-"),
            "key": key,
            "label": _hc_label(key),
            "state": month_state,
            "sales": sales,
            "sales_source": sales_source,
            "count": count,
            "count_source": count_source,
            "users": len(items) if bl else None,
            "total_cost": total_cost,
            "benefit": benefit,
            "copay": copay,
            "mobile": mobile,
            "goukei": tk.get("goukei"),
            "jigyo": sorted(jigyo.values(), key=lambda x: -x["sales"]),
            "services": sorted(services.values(), key=lambda x: -x["sales"]),
            "items": items,
            "deposit": deposit,
            "warnings": [w for w in (tk.get("warnings") or []) if w],
        })

    # ── 3) 누계·이용자별·분석 ──
    known = [m for m in months if m["sales"] is not None]
    total_sales = sum(m["sales"] for m in known) if known else None
    total_count = sum(m["count"] for m in months if m["count"] is not None) or None
    out["total_sales"] = total_sales
    out["total_count"] = total_count
    out["months"] = months

    by_user = {}
    for m in months:
        for it in m["items"]:
            u = by_user.setdefault(it["user"], {"user": it["user"], "sales": 0, "benefit": 0, "copay": 0,
                                                "count": 0, "latest": "", "months": set()})
            u["sales"] += it["sales"]
            u["benefit"] += it["benefit"]
            u["copay"] += it["copay"]
            u["count"] += it["count"]
            u["months"].add(m["key"])
            if m["key"] > u["latest"]:
                u["latest"] = m["key"]
    user_total = sum(u["sales"] for u in by_user.values())
    by_user_list = []
    for u in by_user.values():
        by_user_list.append({
            "user": u["user"], "sales": u["sales"], "benefit": u["benefit"], "copay": u["copay"],
            "count": u["count"], "month_count": len(u["months"]),
            "share_pct": round(u["sales"] * 100.0 / user_total, 1) if user_total else None,
            "latest_month": u["latest"],
            "latest_deposit_month": u["latest"],   # 옛 키 유지(이제는 최근 利用月)
            "latest_deposit_label": _hc_label(u["latest"]) if u["latest"] else "",
        })
    by_user_list.sort(key=lambda x: (-x["sales"], x["user"]))
    out["by_user"] = by_user_list

    # 최신 利用月 (매출 기준)
    latest = months[0] if months else {}
    out["latest_month"] = {
        "month": latest.get("key", ""),
        "key": latest.get("key", ""),
        "label": latest.get("label", ""),
        "role": "최신 利用月",
        "sales": latest.get("sales"),
        "count": latest.get("count"),
        "users": latest.get("users"),
        "benefit": latest.get("benefit"),
        "deposit_label": (latest.get("deposit") or {}).get("label", ""),
        "state": latest.get("state", ""),
    }

    dated = [m for m in months if m["key"] and m["sales"] is not None]

    # 이번 달 입금 기준 — 入金予定日이 이번 달인 利用月(예: 2026-12 → 2026/09, 12/14 입금).
    # 入金予定日이 없으면 이번 달-3개월 利用月, 그것도 없으면 최신 利用月로 폴백한다.
    # 표시 금액은 실입금(入金額)이 있으면 그 값, 아직이면 給付費請求額(benefit)이다.
    cur_ym = now.strftime("%Y-%m")
    dep_target = None
    dep_source = "pay_due"
    for m in months:
        if str((m.get("deposit") or {}).get("date") or "")[:7] == cur_ym:
            dep_target = m
            break
    if dep_target is None:
        fb_key = _hc_shift_key(cur_ym.replace("-", "/"), -3)
        dep_target = next((m for m in months if m.get("key") == fb_key), None)
        dep_source = "fallback"
    if dep_target is None and months:
        dep_target = months[0]
        dep_source = "latest"
    dep_row = (dep_target or {}).get("deposit") or {}
    dep_actual = dep_row.get("amount")
    dep_benefit = (dep_target or {}).get("benefit")
    out["deposit_basis"] = {
        "month": cur_ym,
        "key": (dep_target or {}).get("key", ""),
        "label": (dep_target or {}).get("label", ""),
        "due": dep_row.get("date", ""),
        "status": dep_row.get("status", ""),
        "source": dep_source if dep_target else "none",
        "is_actual": dep_actual is not None,
        "actual": dep_actual,
        "benefit": dep_benefit,
        "value": dep_actual if dep_actual is not None else dep_benefit,
        "total_cost": (dep_target or {}).get("total_cost"),
        "returned": dep_row.get("returned"),
        "rate_pct": dep_row.get("rate_pct"),
        "count": (dep_target or {}).get("count"),
        "users": (dep_target or {}).get("users"),
    }

    mom = {"ok": False, "reason": "전월 데이터가 아직 없어요"}
    if len(dated) >= 2 and _hc_shift_key(dated[1]["key"], 1) != dated[0]["key"]:
        mom = {"ok": False, "reason": "전월과 이어진 달이 없어 비교하지 않아요"}
    elif len(dated) >= 2:
        cur_m, prev_m = dated[0], dated[1]
        diff = cur_m["sales"] - prev_m["sales"]
        mom = {
            "ok": True,
            "cur_month": cur_m["key"], "cur_label": cur_m["label"], "cur_sales": cur_m["sales"],
            "prev_month": prev_m["key"], "prev_label": prev_m["label"], "prev_sales": prev_m["sales"],
            "diff": diff,
            "pct": round(diff * 100.0 / prev_m["sales"], 1) if prev_m["sales"] else None,
        }
    top3 = by_user_list[:3]
    top3_sales = sum(u["sales"] for u in top3)
    out["analytics"] = {
        "avg_per_case": int(round(total_sales / total_count)) if (total_sales and total_count) else None,
        "avg_per_user": int(round(user_total / len(by_user_list))) if by_user_list else None,
        "avg_month_sales": int(round(total_sales / len(known))) if known else None,
        "user_count": len(by_user_list),
        "month_count": len(known),
        "top_user": ({"user": by_user_list[0]["user"], "sales": by_user_list[0]["sales"],
                      "share_pct": by_user_list[0]["share_pct"]} if by_user_list else {}),
        "top3": top3,
        "top3_share_pct": round(top3_sales * 100.0 / user_total, 1) if user_total else None,
        "mom": mom,
    }

    # ── 4) 📄 월간 보고용 표 (미유 월 1회 검토) ──
    rep_months = []
    prev_key, prev_sales = "", None
    for m in sorted([x for x in months if x["sales"] is not None], key=lambda x: x["key"]):
        # 전월 비교는 달이 실제로 이어질 때만(중간에 빈 달이 있으면 비교하지 않는다).
        mom_pct = None
        if prev_sales and prev_key and _hc_shift_key(prev_key, 1) == m["key"]:
            mom_pct = round((m["sales"] - prev_sales) * 100.0 / prev_sales, 1)
        rep_months.append({
            "key": m["key"], "label": m["label"], "month": m["month"],
            "sales": m["sales"], "count": m["count"], "users": m["users"],
            "mom_pct": mom_pct, "state": m["state"],
        })
        prev_key, prev_sales = m["key"], m["sales"]
    rep_months.reverse()

    comp_month = months[0] if months else {}
    comp_services = comp_month.get("services") or []
    comp_total = sum(s["sales"] for s in comp_services) or (comp_month.get("sales") or 0)
    deposits = []
    dep_warnings = []
    for m in months:
        d = m.get("deposit") or {}
        if m.get("benefit") is None:
            continue
        rate = d.get("rate_pct")
        warn = bool(rate is not None and rate < 60)
        deposits.append({
            "key": m["key"], "label": m["label"], "benefit": m.get("benefit"),
            "amount": d.get("amount"), "returned": d.get("returned"),
            "rate_pct": rate, "warn": warn, "status": d.get("status"), "date": d.get("date"),
            "state": m["state"],
        })
        if warn:
            dep_warnings.append(f"{m['key']} 회수율 {rate}% ({d.get('amount'):,} / {m.get('benefit'):,})")
    out["monthly_report"] = {
        "state": "集計中",
        "basis": "利用月",
        "months": rep_months,
        "total": total_sales,
        "avg": int(round(total_sales / len(rep_months))) if (total_sales and rep_months) else None,
        "month_n": len(rep_months),
        "composition": {
            "label": comp_month.get("label", ""),
            "key": comp_month.get("key", ""),
            "services": [
                {"name": s["name"], "sales": s["sales"], "count": s["count"],
                 "pct": round(s["sales"] * 100.0 / comp_total, 1) if comp_total else None}
                for s in comp_services
            ],
            "jigyo": [
                {"name": s["name"], "sales": s["sales"], "count": s["count"],
                 "pct": round(s["sales"] * 100.0 / comp_total, 1) if comp_total else None}
                for s in (comp_month.get("jigyo") or [])
            ],
            "top3": [{"user": u["user"], "sales": u["sales"],
                      "pct": round(u["sales"] * 100.0 / comp_total, 1) if comp_total else None}
                     for u in (comp_month.get("items") or [])[:3]],
            "top3_pct": round(sum(i["sales"] for i in (comp_month.get("items") or [])[:3]) * 100.0 / comp_total, 1)
                        if comp_total else None,
            "total": comp_total,
        },
        "deposits": deposits,
        "deposit_warnings": dep_warnings,
        "deposit_note": "입금은 申請 2개월 뒤. 入金額+返戻金 = 같은 利用月의 給付費請求額(회수율 100%).",
    }

    # 글로벌 照合 결과
    out["reconcile"] = {
        "ok": not reconcile_items,
        "count": len(reconcile_items),
        "items": reconcile_items,
        "note": "같은 달인데 탭끼리 숫자가 다르면 0으로 덮지 않고 여기에 남깁니다.",
    }

    # ── 5) 訪問介護利用者 → 진행 상태·지역·소개자 분포 (기존 로직 유지) ──
    pipeline = {"ok": False, "total": 0, "statuses": [], "regions": [], "referrers": [], "error": ""}
    urows = read_tab(HOMECARE_USERS_TAB, "A1:N500")
    if urows is not None:
        STATUS_ORDER = [
            ("fixed", "확정"),
            ("review", "심사중"),
            ("progress", "진행·팔로업"),
            ("cancel", "취소"),
            ("blank", "미기재"),
        ]
        counts = {k: 0 for k, _ in STATUS_ORDER}
        regions, referrers = {}, {}
        seen = 0
        for raw in urows:
            r = list(raw) + [""] * (14 - len(raw))
            name = re.sub(r"\s+", " ", str(r[1] or "")).strip()
            if not name or name in ("名前", "氏名"):
                continue
            seen += 1
            progress = str(r[12] or "").strip()
            reason = str(r[13] or "").strip()
            if "キャンセル" in progress or "キャンセル" in reason:
                key = "cancel"
            elif "決まった" in progress or "決定" in progress or "契約" in progress:
                key = "fixed"
            elif "審査中" in progress or "審査" in progress:
                key = "review"
            elif progress:
                key = "progress"
            else:
                key = "blank"
            counts[key] += 1
            region = re.sub(r"\s+", " ", str(r[8] or "")).strip() or "미기재"
            referrer = re.sub(r"\s+", " ", str(r[10] or "")).strip() or "미기재"
            regions[region] = regions.get(region, 0) + 1
            referrers[referrer] = referrers.get(referrer, 0) + 1

        def dist(d: dict):
            return [
                {"name": k, "count": v, "pct": round(v * 100.0 / seen, 1) if seen else 0.0}
                for k, v in sorted(d.items(), key=lambda kv: (-kv[1], kv[0]))
            ]

        pipeline["total"] = seen
        pipeline["statuses"] = [
            {"key": k, "label": lbl, "count": counts[k],
             "pct": round(counts[k] * 100.0 / seen, 1) if seen else 0.0}
            for k, lbl in STATUS_ORDER
        ]
        pipeline["regions"] = dist(regions)
        pipeline["referrers"] = dist(referrers)
        pipeline["ok"] = seen > 0
        if not pipeline["ok"]:
            pipeline["error"] = "이용자 행 없음"
    out["pipeline"] = pipeline

    out["ok"] = bool(months) or bool(pipeline.get("total"))
    if not out["ok"]:
        out["error"] = " · ".join(errs) or "統計照合·請求データ·月別集計 모두 비어 있음"
    elif errs:
        out["error"] = "일부 탭 읽기 실패 — " + " · ".join(errs)
    if not months:
        out["ok"] = False
        out["error"] = out["error"] or "월별 집계 행 없음"
    return out


def _parse_num(val) -> float:
    if isinstance(val, (int, float)):
        return float(val)
    s = re.sub(r"[^\d.-]", "", str(val or ""))
    try:
        return float(s) if s else 0.0
    except ValueError:
        return 0.0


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

    일별 14일 · 주별 12주(월~일) · 월별 12개월 · 연도별 시트 전체.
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


# ───────── 설문 추이 월별·연도별 = FY24관리용시트(24.11~) 기준 ─────────
# 세나님 지시(2026-12-07): 일별·주별은 '설문지 응답 시트3' 그대로 두고,
# 월별·연도별은 FY24관리용시트의 입력일(B열, 'YY/MM')·지역(K열)로 집계한다.
# 관리 건(セナ·金城·宮下)이나 진행도(L열)가 비어 있는 줄도 '입력일에 잡힌 1건'이라
# 빼지 않고 전부 센다. 2024년(24/xx)은 연도별에서 뺀다.
# 회계연도는 12/1~익년 11/30 — 24/12~25/11 = FY25(2025), 25/12~26/11 = FY26 (세나님 지시 2026-12-07).
MANAGED_TAB = "FY24관리용시트(24.11~)"
MANAGED_MIN = (24, 12)   # 24/12부터. 24/11 이전(24년)은 뺀다.
# _re_region_key 는 한글 라벨을 돌려주고, 화면 시리즈 키는 form_regions.REGION_META 의 영문 키다.
RE_REGION_TO_META = {"오사카": "osaka", "도쿄": "tokyo", "후쿠오카": "fukuoka",
                     "홋카이도": "hokkaido", "나고야": "nagoya", "기타": "etc"}


def _fy_key(yy: str, mm: str) -> int:
    """'26/12' → 2027, '26/11' → 2026 — 회계연도(12/1~익년 11/30) 끝나는 해."""
    y = 2000 + int(yy)
    return y + 1 if mm == "12" else y


def build_managed_periods(rows: list, today_d) -> dict:
    """FY24관리용시트 B열(입력일)·K열(지역)로 월별(최근 12개월)·회계연도별을 만든다."""
    months, years = {}, {}
    region_months, region_years = {}, {}
    # 지역 열은 머리글로 찾는다 — 2026-12-11 현재 실제 위치는 7번째(지역\n地域)이고,
    # 예전 고정값 10번째는 메모 열이라 모든 건이 '기타'로 빠졌다.
    hdr = rows[11] if len(rows) > 11 else []
    rcol = 7
    for i, h in enumerate(hdr):
        if str(h).replace("\n", "").replace(" ", "").startswith("지역"):
            rcol = i
            break
    for row in rows:
        b = str(row[1] if len(row) > 1 else "").strip()
        if not re.match(r"^\d{2}/\d{2}$", b):
            continue
        yy, mm = b[:2], b[3:5]
        if not yy.isdigit() or (int(yy), int(mm)) < MANAGED_MIN:  # 24/11 이전은 제외
            continue
        mk, yk = f"20{yy}-{mm}", f"FY{_fy_key(yy, mm)}"
        reg = RE_REGION_TO_META.get(_re_region_key(row[rcol] if len(row) > rcol else ""), "etc")
        months[mk] = months.get(mk, 0) + 1
        years[yk] = years.get(yk, 0) + 1
        rm = region_months.setdefault(reg, {})
        rm[mk] = rm.get(mk, 0) + 1
        ry = region_years.setdefault(reg, {})
        ry[yk] = ry.get(yk, 0) + 1
    if not months:
        return {}

    out = {}
    buckets = _form_buckets(today_d, "month", [12])  # 기존 월별 창(예: 26/01~26/12) 그대로
    series = {"all": []}
    for key, _, _ in REGION_META:
        series[key] = []
    for b in buckets:
        series["all"].append(months.get(b["key"], 0))
        for key, _, _ in REGION_META:
            series[key].append(region_months.get(key, {}).get(b["key"], 0))
    b0, bn = buckets[0], buckets[-1]
    out["month"] = {
        "label": "월별",
        "span": f"{b0['key'][2:4]}/{b0['key'][5:7]}~{bn['key'][2:4]}/{bn['key'][5:7]}",
        "buckets": buckets,
        "series": series,
        "sum": sum(series["all"]),
        "src": "fy24",
    }

    # 연도별 = 회계연도: FY25(2024.12~2025.11) 처럼 라벨을 짧게, 툴팁에 기간을 적는다.
    ybuckets = [{
        "key": y,
        "label": y,
        "full": f"{y}({int(y[2:]) - 1}.12~{y[2:]}.11)",
    } for y in sorted(years, key=lambda s: int(s[2:]))]
    yseries = {"all": []}
    for key, _, _ in REGION_META:
        yseries[key] = []
    for b in ybuckets:
        yseries["all"].append(years.get(b["key"], 0))
        for key, _, _ in REGION_META:
            yseries[key].append(region_years.get(key, {}).get(b["key"], 0))
    out["year"] = {
        "label": "연도별",
        "span": f"{ybuckets[0]['label']}~{ybuckets[-1]['label']}" if ybuckets else "",
        "buckets": ybuckets,
        "series": yseries,
        "sum": sum(yseries["all"]),
        "src": "fy24",
    }
    return out


def build_form_inquiries(token: str, managed_rows: list = None) -> dict:
    """'설문지 응답 시트3'의 제출 일시(B열)·희망 지역(L열)을 읽어
    전월·전주·전일 대비 + 14일 추이 + 전체/5대 지역 × 일·주·월·연 집계를 만든다.

    안건 시트(모시코미)와 무관하게 '설문이 들어온 수'만 본다.
    월별·연도별만 FY24관리용시트(24.11~) 입력일·지역으로 갈아 끼운다(세나님 지시 2026-12-07).
    managed_rows 는 main 이 이미 읽어 둔 FY24관리용시트 A1:AO4000 값(같은 시트를 두 번 읽지 않으려고).
    """
    rows = []
    last_err = None
    for rng in (f"'{FORM_TAB}'!B1:L6000", f"{FORM_TAB}!B1:L6000"):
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
            managed_rows = fetch_range(token, f"{MANAGED_TAB}!A1:L4000", sheet_id=REAL_ESTATE_SHEET_ID)
        except Exception as e:
            print("FORM_MANAGED_ERR", type(e).__name__, str(e)[:160])
            managed_rows = []
    managed = build_managed_periods(managed_rows or [], today_d)
    if managed:
        for kind in ("month", "year"):
            periods[kind] = managed[kind]
    out["managed"] = {
        "tab": MANAGED_TAB,
        "ok": bool(managed),
        "month_sum": (managed.get("month") or {}).get("sum", 0),
        "year_sum": (managed.get("year") or {}).get("sum", 0),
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
RE_STAGES = [
    ("10-1", "① 신청중"),
    ("10-2", "② 서류 작성중"),
    ("10-3", "③ 重説 대기"),
    ("13", "④ 입주 대기"),
    ("14", "⑤ 중개료 입금·AD 미입금"),
    ("15", "⑥ 입주완료·AD 대기"),
    ("16", "⑦ 중개료·AD 입금완료"),
    ("17", "⑧ AD서류 미입수"),
    ("18", "⑨ 완료"),
]


def _re_stage_code(status: str) -> str:
    """'10-1. 모시코미중（①申し込む中）' → '10-1'."""
    m = re.match(r"^\s*(\d{2}(?:-\d)?)\s*\.", str(status or ""))
    return m.group(1) if m else ""


# ───────── 담당자별 성약률 (🏢 부동산사업 탭 맨 아래 '🎯 멤버별 성약률') ─────────
# 진행도(L열) 앞머리 코드로 성약/실패/진행중을 가른다.
RE_CONV_WON = {"13", "14", "15", "16", "17", "18"}    # 입주 대기 ~ 완료 = 성약
RE_CONV_LOST = {"19", "20", "21"}                       # 실패·이탈
# 지역(K열)은 5대 지역으로 묶고 나머지(교토·카나가와·효고·공란 등)는 기타로.
RE_CONV_REGIONS = [("오사카", "오사카"), ("도쿄", "도쿄"), ("후쿠오카", "후쿠오카"),
                   ("홋카이도", "홋카이도"), ("아이치", "나고야")]
RE_CONV_ETC = "기타"
RE_CONV_MONTHS = 12
RE_CONV_YEARS = 3
# 세나 대표가 직접 넣은 건과 金城·宮下 등 관리 건은 영업 멤버 성약률에서 뺀다(사용자 지시 2026-12-05).
RE_CONV_SKIP = ("セナ", "세나", "金城", "宮下")


def _re_staff_name(raw: str) -> str:
    """'07イム' → '07 イム' — 공백만 정리해 같은 담당자를 한 이름으로 모은다."""
    t = re.sub(r"\s+", " ", str(raw or "")).strip()
    m = re.match(r"^(\d{2})\s*(.+)$", t)
    return f"{m.group(1)} {m.group(2).strip()}" if m else t


def _re_region_key(raw: str) -> str:
    s = str(raw or "").strip()
    for needle, label in RE_CONV_REGIONS:
        if s.startswith(needle):
            return label
    return RE_CONV_ETC


def _re_outcome(raw: str) -> str:
    """진행도 문자열 → 'won' | 'lost' | 'open' (공란은 '')."""
    m = re.match(r"^\s*(\d{2}(?:-\d)?)\s*\.", str(raw or ""))
    if not m:
        return ""
    code = m.group(1)
    if code in RE_CONV_WON:
        return "won"
    if code in RE_CONV_LOST:
        return "lost"
    return "open"


def _re_conv_block(c: dict) -> dict:
    total = c.get("total", 0)
    won = c.get("won", 0)
    lost = c.get("lost", 0)
    return {
        "total": total,
        "won": won,
        "lost": lost,
        "open": total - won - lost,
        "rate": round(won * 100.0 / total, 1) if total else 0,
    }


def _re_staff_conversion(rows: list, today) -> dict:
    """FY24관리용시트 데이터로 담당자별 성약률(전체·연도·월·지역)을 만든다.

    입력일(B열) 기준으로 센다 — 모시코미 들어간 달(D열)은 실패·이탈 건이 비어 있어 빠진다.
    진행도(L열)가 공란인 행은 '아직 단계가 안 적힌 줄'이라 집계에서 뺀다.
    연도별은 회계연도(12/1~익년 11/30) 기준 — 24/12~25/11 = FY2025, 25/12~26/11 = FY2026
    (설문 추이 연도별과 같은 기준, 세나님 지시 2026-12-08).
    24/11 이전(95건)은 누적·월별·지역별·연도별 **모든 집계**에서 뺀다 — 상단 누적과
    연도별 합이 같은 1,896건이 되도록 통일(세나님 지시 2026-12-08 01:13).
    """
    # 진행도 열도 시트가 바뀌면 밀린다 — 머리글로 찾고, 없을 때만 기존 위치(8, 구 11)를 쓴다.
    hdr = rows[11] if len(rows) > 11 else []
    def _cov(prefix, default):
        for i, h in enumerate(hdr):
            if str(h).replace("\n", "").replace(" ", "").startswith(prefix):
                return i
        return default

    # 지역(K열)도 시트가 바뀌면 밀린다 — 2026-12-11 현재 실제 위치는 7번째(지역\n地域)인데
    # 코드가 10번째(なんでも뭐든지 메모)를 읽어 모든 건이 '기타'로 빠지고 지역별 차트가 비었다.
    region_col = _cov("지역", 10)

    cur = today.replace(day=1)
    tmon = cur.year * 12 + (cur.month - 1)
    months = []
    for i in range(RE_CONV_MONTHS - 1, -1, -1):
        t = tmon - i
        months.append(f"{(t // 12) % 100:02d}/{t % 12 + 1:02d}")

    years_seen = set()
    agg = {}   # name -> {"all": Counter, "y": {...}, "m": {...}, "r": {...}}
    for row in rows:
        b = str(row[1] if len(row) > 1 else "").strip()
        if not re.match(r"^\d{2}/\d{2}$", b):
            continue
        out = _re_outcome(row[_cov("진행도進捗状況", 8)] if len(row) > _cov("진행도進捗状況", 8) else "")
        if not out:
            continue
        name = _re_staff_name(row[4] if len(row) > 4 else "")
        if not name or any(s in name for s in RE_CONV_SKIP):
            continue
        # 24/11 이전(95건)은 누적·월별·지역별·연도별 어디에도 넣지 않는다(대상 = 24/12 이후).
        yy, mm = b[:2], b[3:5]
        if (int(yy), int(mm)) < MANAGED_MIN:
            continue
        fy = f"FY{_fy_key(yy, mm)}"
        region = _re_region_key(row[region_col] if len(row) > region_col else "")
        years_seen.add(fy)
        a = agg.setdefault(name, {"all": {}, "y": {}, "m": {}, "r": {}})
        bags = [(a["all"], ""), (a["m"], b), (a["r"], region), (a["y"], fy)]
        for bag, key in bags:
            c = bag.setdefault(key, {"total": 0, "won": 0, "lost": 0, "open": 0})
            c["total"] += 1
            c[out] += 1

    years = sorted(years_seen)[-RE_CONV_YEARS:]
    members = []
    for name, a in sorted(agg.items(), key=lambda kv: -kv[1]["all"].get("", {}).get("total", 0)):
        base = _re_conv_block(a["all"].get("", {}))
        if not base["total"]:
            continue
        closed = base["won"] + base["lost"]
        base["closed_rate"] = round(base["won"] * 100.0 / closed, 1) if closed else 0
        base["name"] = name
        # 라벨은 설문 추이 연도별과 같은 FY2025, 툴팁에는 그 기간(FY2025(2024.12~2025.11))을 적는다.
        base["years"] = [
            dict(_re_conv_block(a["y"].get(y, {})), label=y,
                 full=f"{y}({int(y[2:]) - 1}.12~{y[2:]}.11)")
            for y in years
        ]
        base["months"] = [dict(_re_conv_block(a["m"].get(m, {})), label=m) for m in months]
        base["regions"] = [
            dict(_re_conv_block(a["r"].get(label, {})), label=label)
            for _, label in RE_CONV_REGIONS + [("", RE_CONV_ETC)]
        ]
        members.append(base)

    return {
        "as_of": today.strftime("%Y-%m-%d"),
        "years": years,
        "members": members,
    }


RE_REV_MONTHS = 12      # 월별 탭: 오늘 기준 최근 12개월
RE_REV_QUARTERS = 12    # 분기별 탭: 최근 12분기(=3회계연도)
RE_REV_YEARS = 5        # 연도별 탭: 최근 5회계연도


def _re_fy(y: int, m: int) -> int:
    """(2026, 12) → 2027 — 회계연도(12/1~익년 11/30) 끝나는 해."""
    return y + 1 if m == 12 else y


def _re_quarter_no(m: int) -> int:
    """회계연도 분기: Q1(12~2월)·Q2(3~5월)·Q3(6~8월)·Q4(9~11월)."""
    return ((m - 12) % 12) // 3 + 1


def _re_rev_periods(by_month: dict, today_d) -> dict:
    """`FY24관리용시트`의 매출(D열 모시코미 들어간 달)을 월별·분기별·연도별로 묶는다.

    - 월별: 오늘 기준 최근 12개월(예: 26/01~26/12)
    - 분기별: 회계연도 분기 — Q1(12~2월)·Q2(3~5월)·Q3(6~8월)·Q4(9~11월), 예: FY25Q1~FY27Q1
    - 연도별: 회계연도(12/1~익년 11/30), 예: FY2025(24/12~25/11)
    24/11 이전 행은 설문 추이·성약률과 같은 기준으로 뺀다(대상 = 24/12 이후).
    매출이 안 잡힌 달도 0 막대로 남겨 '그 달 실적이 없었다'가 보이게 한다.
    """
    def mkey(t: int) -> str:
        return f"{(t // 12) % 100:02d}/{t % 12 + 1:02d}"

    cur_t = today_d.year * 12 + (today_d.month - 1)
    cur_key = mkey(cur_t)
    floor_t = (2000 + MANAGED_MIN[0]) * 12 + (MANAGED_MIN[1] - 1)          # 24/12
    first_t = max(floor_t, cur_t - (RE_REV_MONTHS - 1))

    def cell(key):
        b = by_month.get(key) or {}
        rev = float(b.get("revenue", 0.0) or 0.0)
        cases = int(b.get("rev_cases", 0) or 0)
        return rev, cases, (round(rev / cases) if cases else 0)

    # ── 월별: 오늘 기준 최근 12개월 ──
    month_b = []
    for t in range(first_t, cur_t + 1):
        k = mkey(t)
        rev, cases, avg = cell(k)
        y, m = 2000 + int(k[:2]), int(k[3:5])
        cur = k == cur_key
        month_b.append({
            "id": k, "label": k,
            "full": f"{y}년 {m}월 ({k})" + (" · 진행" if cur else ""),
            "revenue": round(rev), "cases": cases, "avg_unit": avg,
            "current": cur,
        })

    # ── 분기별: 24/12가 속한 분기(FY2025 Q1)부터 이번 분기까지 ──
    qagg = {}
    for t in range(floor_t, cur_t + 1):
        k = mkey(t)
        y, m = 2000 + int(k[:2]), int(k[3:5])
        qk = (_re_fy(y, m), _re_quarter_no(m))
        rev, cases, _ = cell(k)
        a = qagg.setdefault(qk, {"revenue": 0.0, "cases": 0})
        a["revenue"] += rev
        a["cases"] += cases
    qkeys = sorted(qagg)[-RE_REV_QUARTERS:]
    cur_q = (_re_fy(today_d.year, today_d.month), _re_quarter_no(today_d.month))
    quarter_b = []
    for fy, q in qkeys:
        a = qagg[(fy, q)]
        rev, cases = a["revenue"], a["cases"]
        # Q1만 해를 넘긴다(12~2월). 나머지는 회계연도 안에서 석 달씩: Q2 3~5월·Q3 6~8월·Q4 9~11월.
        span = (f"{str(fy - 1)[2:]}/12~{str(fy)[2:]}/02" if q == 1
                else f"{str(fy)[2:]}/{3 * (q - 1):02d}~{str(fy)[2:]}/{3 * q - 1:02d}")
        cur = (fy, q) == cur_q
        quarter_b.append({
            "id": f"FY{fy}Q{q}", "label": f"FY{str(fy)[2:]}Q{q}",
            "full": f"FY{fy} Q{q} ({span.split('~')[0]}~진행)" if cur else f"FY{fy} Q{q} ({span})",
            "revenue": round(rev), "cases": cases,
            "avg_unit": round(rev / cases) if cases else 0,
            "current": cur,
        })

    # ── 연도별: 회계연도(12/1~익년 11/30) ──
    yagg = {}
    for t in range(floor_t, cur_t + 1):
        k = mkey(t)
        y, m = 2000 + int(k[:2]), int(k[3:5])
        fy = _re_fy(y, m)
        rev, cases, _ = cell(k)
        a = yagg.setdefault(fy, {"revenue": 0.0, "cases": 0})
        a["revenue"] += rev
        a["cases"] += cases
    ykeys = sorted(yagg)[-RE_REV_YEARS:]
    cur_fy = _re_fy(today_d.year, today_d.month)
    year_b = []
    for fy in ykeys:
        a = yagg[fy]
        rev, cases = a["revenue"], a["cases"]
        cur = fy == cur_fy
        year_b.append({
            "id": f"FY{fy}", "label": f"FY{fy}",
            "full": (f"FY{fy} ({str(fy - 1)[2:]}/12~진행)" if cur
                     else f"FY{fy} ({str(fy - 1)[2:]}/12~{str(fy)[2:]}/11)"),
            "revenue": round(rev), "cases": cases,
            "avg_unit": round(rev / cases) if cases else 0,
            "current": cur,
        })

    def block(key, title, buckets, span, note):
        rev = sum(b["revenue"] or 0 for b in buckets)
        cases = sum(b["cases"] or 0 for b in buckets)
        return {
            "key": key, "title": title, "span": span, "buckets": buckets,
            "sum_revenue": rev, "sum_cases": cases,
            "avg_unit": round(rev / cases) if cases else 0, "note": note,
        }

    return {
        "month": block("month", "월별", month_b,
                       f"{month_b[0]['label']}~{month_b[-1]['label']}" if month_b else "",
                       f"최근 {RE_REV_MONTHS}개월"),
        "quarter": block("quarter", "분기별", quarter_b,
                         (f"FY{str(qkeys[0][0])[2:]} Q1~FY{str(qkeys[-1][0])[2:]} Q{qkeys[-1][1]}"
                          if qkeys else ""),
                         "회계연도 Q1(12~2월)·Q2(3~5월)·Q3(6~8월)·Q4(9~11월)"),
        "year": block("year", "연도별", year_b,
                      f"FY{ykeys[0]}~FY{ykeys[-1]}" if ykeys else "",
                      "회계연도(12/1~익년 11/30)"),
        "base": "24/12 이후(24/11 이전 제외)",
    }


def build_real_estate(token: str, rows: list = None) -> dict:
    """'FY24관리용시트(24.11~)'의 매출·진행 정보를 뽑는다(미수금·월별 매출·담당자별 매출).

    rows 를 넘기면 main 이 읽어 둔 값을 그대로 쓴다(설문 추이와 같은 시트를 두 번 읽지 않게).
    """
    tab = MANAGED_TAB
    if rows is None:
        rows = fetch_range(token, f"{tab}!A1:AO4000", sheet_id=REAL_ESTATE_SHEET_ID)
    if not rows or len(rows) < 13:
        return {}

    # 미수금은 열 위치가 밀려도 찾을 수 있게 머리글("未収入金")로 열을 찾는다.
    uncollected = 0.0
    if len(rows) > 1:
        for i, h in enumerate(rows[0]):
            if "未収" in str(h):
                uncollected = _parse_num(rows[1][i]) if i < len(rows[1]) else 0.0
                break

    # 열 위치는 시트가 바뀌면 밀린다(2026-12-10 매출 열이 두 칸 밀려 12월이 0건으로 보였다).
    # 머리글로 열을 찾고, 못 찾을 때만 기존 고정 위치를 쓴다.
    hdr = rows[11] if len(rows) > 11 else []
    def col_of(prefix, default):
        for i, h in enumerate(hdr):
            if str(h).replace("\n", "").replace(" ", "").startswith(prefix):
                return i
        return default
    C_MONTH = col_of("모시코미들어간달", 3)
    C_STAGE = col_of("진행도進捗状況", 11)
    C_STAFF = col_of("담당자", 4)
    C_REV1 = col_of("매출売上(1)", 28)
    C_REV2 = col_of("매출売上(2)", 37)

    by_month = {}
    all_cases = {}  # 매출이 비어 있어도 이번 달 신청 건수는 세기 위해 따로 센다
    stages = {}  # month -> {code: count}
    for row in rows[12:]:
        m = str(row[C_MONTH] if len(row) > C_MONTH else "").strip()
        if not re.match(r"^\d{2}/\d{2}$", m):
            continue
        all_cases[m] = all_cases.get(m, 0) + 1
        code = _re_stage_code(row[C_STAGE] if len(row) > C_STAGE else "")
        if code:
            c = stages.setdefault(m, {})
            c[code] = c.get(code, 0) + 1
        staff = str(row[C_STAFF] if len(row) > C_STAFF else "").strip() or "미지정"
        rev1 = _parse_num(row[C_REV1] if len(row) > C_REV1 else 0)
        rev2 = _parse_num(row[C_REV2] if len(row) > C_REV2 else 0)
        rev = rev1 if rev1 > 0 else rev2
        if rev <= 0:  # 매출이 잡히지 않은 행은 매출 지표에서 뺀다
            continue
        b = by_month.setdefault(m, {"month": m, "rev_cases": 0, "revenue": 0.0, "staff": {}})
        b["rev_cases"] += 1
        b["revenue"] += rev
        s = b["staff"].setdefault(staff, {"name": staff, "cases": 0, "revenue": 0.0})
        s["cases"] += 1
        s["revenue"] += rev

    months_sorted = sorted(by_month.keys(), reverse=True)
    recent_months = []
    for m in months_sorted[:3]:
        b = by_month[m]
        avg = (b["revenue"] / b["rev_cases"]) if b["rev_cases"] else 0.0
        recent_months.append({
            "month": m,
            "rev_cases": b["rev_cases"],
            "revenue": round(b["revenue"]),
            "avg_unit": round(avg),
        })

    def staff_list_of(month_key):
        b = by_month.get(month_key)
        if not b:
            return []
        tot = b["revenue"] or 1.0
        out = []
        for s in sorted(b["staff"].values(), key=lambda x: -x["revenue"]):
            out.append({
                "name": s["name"],
                "cases": s["cases"],
                "revenue": round(s["revenue"]),
                "share": round(s["revenue"] * 100 / tot),
            })
        return out

    today_d = datetime.now(JST).date()
    cur_key = today_d.strftime("%y/%m")
    prev_key = (today_d.replace(day=1) - timedelta(days=1)).strftime("%y/%m")
    prev2_key = (today_d.replace(day=1) - timedelta(days=1)).replace(day=1)
    prev2_key = (prev2_key - timedelta(days=1)).strftime("%y/%m")
    # 담당자별 매출은 '완료된 지난달'을 기본으로, 이번 달 진행분은 따로 붙인다.
    full_key = prev_key if by_month.get(prev_key) else next(
        (m for m in months_sorted if m != cur_key), (months_sorted[0] if months_sorted else "")
    )
    cur_info = by_month.get(cur_key) or {}
    prev_info = by_month.get(prev_key) or {}

    def stage_list_of(month_key):
        counts = stages.get(month_key) or {}
        return [
            {"code": code, "label": label, "count": counts[code]}
            for code, label in RE_STAGES if counts.get(code)
        ]

    def month_block(month_key, info):
        cases = info.get("rev_cases", 0) or 0
        rev = info.get("revenue", 0.0) or 0.0
        return {
            "month": month_key,
            "rev_cases": cases,
            "revenue": round(rev),
            "avg_unit": round(rev / cases) if cases else 0,
            "all_cases": all_cases.get(month_key, 0),
        }

    # 담당자별 매출 비교: 당월 + 과거 2개월(총 3개월)을 달마다 같은 모양으로 담는다.
    staff_months = [
        {
            "month": m,
            "staff": staff_list_of(m),
            "rev_cases": (by_month.get(m) or {}).get("rev_cases", 0) or 0,
            "revenue": round((by_month.get(m) or {}).get("revenue", 0.0) or 0.0),
            "current": m == cur_key,
        }
        for m in (prev2_key, prev_key, cur_key)
    ]

    return {
        "uncollected": round(uncollected),
        "months": recent_months,
        "staff_month": full_key,
        "staff": staff_list_of(full_key),
        "staff_months": staff_months,
        "rev_periods": _re_rev_periods(by_month, today_d),
        "staff_conversion": _re_staff_conversion(rows, today_d),
        "cur_month": cur_key if (cur_info or all_cases.get(cur_key)) else "",
        "cur_staff": staff_list_of(cur_key),
        "cur_revenue": round(cur_info.get("revenue", 0)),
        "cur_rev_cases": cur_info.get("rev_cases", 0),
        "cur_block": month_block(cur_key, cur_info),
        "cur_stages": stage_list_of(cur_key),
        "prev_month": prev_key,
        "prev_block": month_block(prev_key, prev_info),
        "prev_stages": stage_list_of(prev_key),
        "as_of": today_d.strftime("%Y-%m-%d"),
    }


AIRBNB_TAB = "에어비앤비 매출"
NOOK_ROOMS = ["702", "705", "802", "803", "805"]


def fetch_airbnb_snapshot(token: str) -> tuple:
    """Share one snapshot, with one bounded retry for transient source failures."""
    for attempt in range(2):
        try:
            return fetch_range(token, f"'{AIRBNB_TAB}'!A1:I600"), None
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
        return source_rows[:limit]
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


def _pct(value) -> float:
    """'12.90%' → 12.9, '0.00%' → 0.0. 읽을 수 없으면 -1."""
    m = re.search(r"(-?\d+(?:\.\d+)?)\s*%", str(value or ""))
    if not m:
        return -1.0
    try:
        return round(float(m.group(1)), 1)
    except ValueError:
        return -1.0


def _month_key_shift(now: datetime, delta: int) -> str:
    mm = now.month + delta
    yy = now.year + (mm - 1) // 12
    mm = (mm - 1) % 12 + 1
    return f"{yy}-{mm:02d}"


def _room_no(value) -> str:
    """호실 칸에서 5호실 중 하나를 뽑는다.

    '805(2)'처럼 같은 방의 두 번째 리스팅이 붙어 있어도 805로 합산한다.
    (판매가능일수는 805호 물리적 방 1개 기준이라 available은 그대로 둔다.)
    """
    for m in re.finditer(r"(\d{3})", str(value or "")):
        if m.group(1) in NOOK_ROOMS:
            return m.group(1)
    return ""


def _nook_reservations(token: str, source_rows: list = None,
                       source_error: Exception = None) -> list:
    """`에어비앤비 매출` 예약 원장에서 5호실 유효 예약만 뽑는다.

    예약코드 하나가 지급 행 여러 개로 쪼개질 수 있어 (코드·호실·체크인·체크아웃)로 묶고
    취소 행(상태에 '취소')은 버린다.
    """
    rows = _airbnb_source_rows(token, f"{AIRBNB_TAB}!A1:I600", 600, source_rows, source_error)
    h_idx = None
    for i, r in enumerate(rows):
        if r and str(r[0]).strip() == "예약코드":
            h_idx = i
            break
    if h_idx is None:
        raise RuntimeError("원장 헤더(예약코드) 없음")
    by_key = {}
    for r in rows[h_idx + 1:]:
        if not r or len(r) < 4:
            continue
        code = str(r[0]).strip()
        if not code.startswith("HM"):
            continue
        room = _room_no(r[1])
        ci, co = norm_date(r[2]), norm_date(r[3])
        if not (room and ci and co) or co <= ci:
            continue
        status = str(r[8]).strip() if len(r) > 8 else ""
        canceled = "취소" in status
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


def _month_room_split(reservations: list, key: str) -> dict:
    """한 달의 호실별 숙박 박수와 정산월 매출."""
    y, m = int(key[:4]), int(key[5:7])
    days = calendar.monthrange(y, m)[1]
    first = datetime(y, m, 1).date()
    last = datetime(y, m, days).date()
    rooms = {r: {"room": r, "nights": 0, "available": days, "vac": 100.0, "revenue": 0} for r in NOOK_ROOMS}
    booked = {r: set() for r in NOOK_ROOMS}  # 같은 방에 겹친 예약은 하루로 한 번만 센다
    overlaps = {r: set() for r in NOOK_ROOMS}
    bookings = 0
    for x in reservations:
        if x["ci"].year == y and x["ci"].month == m:
            bookings += 1
        s, e = max(x["ci"], first), min(x["co"], last + timedelta(days=1))
        if e > s:
            for i in range((e - s).days):
                night = s + timedelta(days=i)
                if night in booked[x["room"]]:
                    overlaps[x["room"]].add(night)
                booked[x["room"]].add(night)
        if x["paid"] and x["paid"].year == y and x["paid"].month == m:
            rooms[x["room"]]["revenue"] += x["amount"]
    nights_total = 0
    for r in rooms.values():
        r["nights"] = len(booked[r["room"]])
        nights_total += r["nights"]
        r["vac"] = round(max(0.0, (r["available"] - r["nights"]) * 100 / r["available"]), 1)
    return {
        "nights": nights_total,
        "available": days * len(NOOK_ROOMS),
        "bookings": bookings,
        "rooms": [rooms[r] for r in NOOK_ROOMS],
        "overlaps": [{"room": r, "date": d.isoformat()} for r in NOOK_ROOMS for d in sorted(overlaps[r])],
    }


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


def apply_official_airbnb_earnings(board, amounts, now):
    """Show the current month's official earnings or explicitly mark them unavailable."""
    for month in board.get("months", []):
        amount = amounts.get(month["key"])
        if amount:
            month.update(amount)
        elif month["role"] == "당월":
            month.update(confirmed=None, expected=None, total=None, has_rev=False,
                         revenue_source="Airbnb 공식 수입 확인 대기", revenue_checked_at="")
    return board


def build_airbnb_board(token: str, source_rows: list = None,
                       source_error: Exception = None) -> dict:
    """숙소업 실적 미니 보드용: 전달·당월·익월의 공실률과 매출(확정+예정).

    원천은 `AI 실행창구` 의 `에어비앤비 매출` 탭이다. 월 요약 행(월·확정매출·예상매출·
    합계·숙박/판매가능·예약률·공실률·예약건수)을 그대로 쓰고, 같은 탭 예약 원장으로
    숙박 박수를 다시 세어 `ledger_nights` 에 남겨 화면에서 교차 확인할 수 있게 한다.
    요약 행이 없는 달은 원장에서 계산하고 매출은 '집계 전'(has_rev=False)으로 둔다.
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

    try:
        reservations = _nook_reservations(token, source_rows, source_error)
    except Exception as e:
        print("AIRBNB_LEDGER_ERR", type(e).__name__, str(e)[:150])
        reservations = None

    roles = {-1: "전달", 0: "당월", 1: "익월", 2: "다다음달"}
    for delta in (-1, 0, 1, 2):
        key = _month_key_shift(now, delta)
        s = summary.get(key)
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
            }
        else:
            base = split or {"nights": 0, "available": 0, "bookings": 0, "rooms": []}
            available = base["available"] or (calendar.monthrange(int(key[:4]), int(key[5:7]))[1] * len(NOOK_ROOMS))
            month = {
                "key": key,
                "label": f"{int(key[5:7])}월",
                "year": int(key[:4]),
                "role": roles[delta],
                "confirmed": 0,
                "expected": 0,
                "total": 0,
                "nights": base["nights"],
                "available": available,
                "occ": round(base["nights"] * 100 / available, 1) if available else -1.0,
                "vac": round((available - base["nights"]) * 100 / available, 1) if available else -1.0,
                "bookings": base["bookings"],
                "has_rev": False,
                "source": "원장 계산(매출 집계 전)",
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

    # 익월(다음 달) 예상 호실별 카드용: 화면이 role 로 찾지 않아도 되도록 따로 내려준다.
    nxt = next((m for m in out["months"] if m.get("role") == "익월"), None)
    out["next_month"] = {k: v for k, v in nxt.items() if k != "rooms"} if nxt else {}
    out["next_month_rooms"] = (nxt.get("rooms") or []) if nxt else []

    # 3개월 롤링(당월 M · 익월 M+1 · 다다음달 M+2) 예상 섹션용.
    # 길이 2 = [M+1, M+2]. 예약이 아직 없는 달도 0원/0박(available 은 그 달 일수×5실)로 내려간다.
    out["future_months"] = [m for m in out["months"] if m.get("role") in ("익월", "다다음달")]

    out["ok"] = bool(out["months"])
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


def _nook_calendar(reservations, now, days_back: int = 25, days_ahead: int = 95) -> dict:
    """예약 원장 → 달력용 최소 데이터(호실·체크인·체크아웃·정산액).

    오늘 기준 앞 25일 ~ 뒤 95일(다다음달 끝까지)만 담아 payload 를 가볍게 둔다. end 는 체크아웃 날(제외 경계).
    """
    today = now.date()
    lo = today - timedelta(days=days_back)
    hi = today + timedelta(days=days_ahead)
    if reservations is None:
        return {"ok": False, "from": lo.isoformat(), "to": hi.isoformat(), "stays": [], "error": "예약 원장 읽기 실패"}
    stays = []
    for x in sorted(reservations, key=lambda z: (z["ci"], z["room"])):
        if x["co"] <= lo or x["ci"] >= hi:
            continue
        stays.append({
            "room": x["room"],
            "in": x["ci"].strftime("%Y-%m-%d"),
            "out": x["co"].strftime("%Y-%m-%d"),
            "amount": int(x.get("amount") or 0),
        })
    return {"ok": True, "from": lo.isoformat(), "to": hi.isoformat(), "stays": stays[:400]}


def _num(v) -> int:
    s = re.sub(r"[^0-9-]", "", str(v or ""))
    try:
        return int(s or 0)
    except ValueError:
        return 0


def _ops_who(text: str) -> str:
    """원장의 '게스트' 칸을 짧게. 메일 원천 행은 게스트 대신 리스팅명이 들어와 그대로 보인다."""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s[:26] + "…" if len(s) > 26 else s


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
        rows = _airbnb_source_rows(token, f"{AIRBNB_TAB}!A1:I600", 600, source_rows, source_error)
    except Exception as e:
        out["airbnb"]["error"] = f"{type(e).__name__}: {str(e)[:90]}"
        return out

    h_idx = None
    for i, r in enumerate(rows):
        if r and str(r[0]).strip() == "예약코드":
            h_idx = i
            break
    if h_idx is None:
        out["airbnb"]["error"] = "원장 헤더(예약코드) 없음"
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
        room = _room_no(r[1])
        ci, co = norm_date(r[2]), norm_date(r[3])
        if not (room and ci and co):
            continue
        status = str(r[8]).strip() if len(r) > 8 else ""
        key = (code, ci, co, room)
        cur = by_key.get(key)
        canceled = "취소" in status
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
    v = str(raw or "").strip()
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


def build_payload(q_rows: list, o_rows: list, d_rows: list, l_rows: list = None, cleaning: dict = None, real_estate: dict = None, airbnb_rows: list = None, today_ops: dict = None, airbnb_board: dict = None, cleaning_pay: dict = None, cleaning_revenue: dict = None, homecare_board: dict = None, airbnb_insights: dict = None) -> dict:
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

    lounge = []
    for r in (l_rows or [])[1:]:
        if len(r) < 4 or not str(r[3]).strip():
            continue
        lounge.append({
            "time": r[0] if len(r) > 0 else "",
            "name": r[1] if len(r) > 1 else "",
            "tag": r[2] if len(r) > 2 else "잡담",
            "text": r[3] if len(r) > 3 else "",
        })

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
    for m_name in ["미카", "미유", "아카네", "아이미"]:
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
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            print("NTFY_SENT", resp.status)
    except Exception as e:
        print("NTFY_ERR", e)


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
        with open(INDEX_HTML, encoding="utf-8") as f:
            match = re.search(r"const ENC = (\{.*?\});", f.read(), flags=re.S)
        if not match:
            raise ValueError("Previous snapshot not found")
        enc = json.loads(match.group(1))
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

    if prev:
        prev_done = set(prev.get("done", []))
        prev_dec = set(prev.get("dec", []))
        migrated_done = _migrated_done_identities(done_notification_aliases or {}, prev, previous_pin)
        new_done = [d for d in (payload.get("done_recent") or []) if (d.get("ticket") or d.get("title") or "").strip() in (cur_done - prev_done - migrated_done)]
        new_dec = [t for t in (payload.get("tickets") or []) if t.get("status") == "결정 필요" and (t.get("ticket") or t.get("title") or "").strip() in (cur_dec - prev_dec)]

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
            send_ntfy(topic, title_hdr, "\n".join(lines), tags="crown" if new_dec else "white_check_mark")

    next_state = dict(prev)
    next_state.update(done=sorted(cur_done), dec=sorted(cur_dec), done_identity_version=2,
                      archive_layout_version=3, re3h=(prev.get("re3h") or []))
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


def report_office_check(status: str, payload: dict, core_hash: str):
    """확인 시각은 실행 기록에 남기고, 동일한 업무 산출물을 다시 쓰지 않는다."""
    checked_at = datetime.now(JST).isoformat(timespec="seconds")
    result = {
        "status": status,
        "checked_at": checked_at,
        "payload_sha256": core_hash,
        "tickets": len(payload.get("tickets") or []),
        "completed_total": payload.get("done_total", 0),
    }
    print("OFFICE_CHECK", json.dumps(result, ensure_ascii=False, sort_keys=True))
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        try:
            with open(summary_path, "a", encoding="utf-8") as f:
                f.write(
                    "## Office sync\n\n"
                    f"- Result: `{status}`\n"
                    f"- Checked at: {checked_at}\n"
                    f"- Tickets: {result['tickets']}; completed: {result['completed_total']}\n"
                    f"- Payload SHA-256: `{core_hash}`\n\n"
                )
        except OSError as exc:
            print("OFFICE_CHECK_SUMMARY_ERR", type(exc).__name__)


def main():
    sa_raw = os.environ.get("GOOGLE_SA_JSON", "").strip()
    pin = os.environ.get("OFFICE_PIN", "").strip()
    if not sa_raw or not pin:
        raise RuntimeError("GOOGLE_SA_JSON or OFFICE_PIN environment variable is missing.")

    sa_info = json.loads(sa_raw)
    token = get_google_token(sa_info)
    q_rows, o_rows, d_rows = fetch_ranges(token, [
        "접수 큐!A5:Q500", "의견 정리!A1:G500", "완료 보관!A1:R1000",
    ])
    try:
        l_rows = fetch_range(token, "💬 라운지!A1:D500")
    except Exception:
        l_rows = []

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
        re_rows = fetch_range(token, f"{MANAGED_TAB}!A1:AO4000", sheet_id=REAL_ESTATE_SHEET_ID)
    except Exception as e:
        print("RE_ROWS_ERR", type(e).__name__, str(e)[:160])
        re_rows = None

    try:
        real_estate = build_real_estate(token, re_rows)
    except Exception as e:
        print("REAL_ESTATE_ERR", e)
        real_estate = {}

    pending_snapshot_state = None
    try:
        pending_snapshot_state = record_re_snapshot(real_estate, now_jst, persist=False)
    except Exception as e:
        print("RE3H_ERR", type(e).__name__, str(e)[:160])

    try:
        real_estate["form"] = build_form_inquiries(token, re_rows)
    except Exception as e:
        print("FORM_ERR", e)
        real_estate.setdefault("form", {})
    _fm = real_estate.get("form") or {}
    _fp = _fm.get("periods") or {}
    print("FORM_PERIODS", json.dumps(
        {k: {"span": _fp.get(k, {}).get("span"), "sum": _fp.get(k, {}).get("sum"),
             "all": _fp.get(k, {}).get("series", {}).get("all")}
         for k in ("day", "week", "month", "year")}, ensure_ascii=False))

    airbnb_rows, airbnb_error = fetch_airbnb_snapshot(token)
    airbnb_monthly = build_airbnb_monthly(token, airbnb_rows, airbnb_error)
    print("AIRBNB_MONTHLY", len(airbnb_monthly))

    try:
        airbnb_board = build_airbnb_board(token, airbnb_rows, airbnb_error)
        official_earnings = read_official_airbnb_earnings(token, now_jst)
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
    print("AIRBNB_BOARD", json.dumps(
        [{"k": m.get("key"), "vac": m.get("vac"), "total": m.get("total"), "src": m.get("source"),
          "ledger": m.get("ledger_nights")} for m in (airbnb_board.get("months") or [])],
        ensure_ascii=False))
    print("AIRBNB_FUTURE", json.dumps(
        [{"k": m.get("key"), "label": m.get("label"), "total": m.get("total"), "nights": m.get("nights"),
          "available": m.get("available"), "has_rev": m.get("has_rev"), "rooms": len(m.get("rooms") or [])}
         for m in (airbnb_board.get("future_months") or [])],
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

    payload = build_payload(q_rows, o_rows, d_rows, l_rows, cleaning, real_estate, airbnb_monthly, today_ops, airbnb_board, cleaning_pay, cleaning_revenue, homecare_board, airbnb_insights)
    done_notification_aliases = payload.pop("_done_notification_aliases", {})
    clean_for_hash = {k: v for k, v in (payload["cleaning"] or {}).items() if k != "generated"}
    core_hash = hashlib.sha256(
        json.dumps(
            {"tickets": payload["tickets"], "opinions": payload["opinions"], "done_recent": payload["done_recent"], "done_total": payload["done_total"], "ceo_briefings": payload["ceo_briefings"], "lounge": payload["lounge"], "cleaning": clean_for_hash, "cleaning_pay": {k: v for k, v in (payload.get("cleaning_pay") or {}).items() if k != "generated"}, "cleaning_revenue": payload.get("cleaning_revenue") or {}, "real_estate": payload["real_estate"], "airbnb_monthly": payload.get("airbnb_monthly") or [], "today_ops": {k: v for k, v in (payload.get("today_ops") or {}).items() if k != "generated"}, "airbnb_board": {k: v for k, v in (payload.get("airbnb_board") or {}).items() if k != "generated"}, "airbnb_insights": {k: v for k, v in (payload.get("airbnb_insights") or {}).items() if k != "generated"}, "homecare_board": {k: v for k, v in (payload.get("homecare_board") or {}).items() if k != "generated"}},
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()

    prev_hash = ""
    if os.path.exists(HASH_FILE):
        with open(HASH_FILE, encoding="utf-8") as f:
            prev_hash = f.read().strip()
    checked_str = now_jst.strftime("%Y-%m-%d %H:%M JST")
    snapshot_changed = _write_snapshot_state(pending_snapshot_state)
    if core_hash == prev_hash:
        status = "STATE_UPDATED" if snapshot_changed else "NO_CHANGES"
        print(status)
        report_office_check(status, payload, core_hash)
        return

    check_and_notify(payload, done_notification_aliases, pin)
    enc = encrypt_payload(payload, pin)
    with open(INDEX_HTML, encoding="utf-8") as f:
        html = f.read()
    new_html, n = re.subn(
        r"const ENC = \{.*?\};",
        f"const ENC = {json.dumps(enc)};",
        html,
        count=1,
        flags=re.S,
    )
    if n != 1:
        raise RuntimeError("Failed to locate ENC block in index.html")
    new_html, _ = re.subn(
        r'const LAST_CHECKED = "[^"]*";',
        f'const LAST_CHECKED = "{checked_str}";',
        new_html,
        count=1,
    )

    with open(INDEX_HTML, "w", encoding="utf-8") as f:
        f.write(new_html)
    with open(HASH_FILE, "w", encoding="utf-8") as f:
        f.write(core_hash)
    print(f"UPDATED tickets={len(payload['tickets'])} done={len(payload['done_recent'])}")
    report_office_check("UPDATED", payload, core_hash)


def _run_nook_availability():
    """블로그 숙소 소개 글의 예약가능일 시트를 에어비앤비 호스트 캘린더 기준으로 다시 쓴다.
    별도 워크플로 없이 이 5분 크론에 얹어 돌리고, sync_blog_calendar 쪽 GATE_MINUTES(기본 25분)로
    실제 쓰기는 30분 간격이 되게 한다. 여기서 실패해도 사무실 대시보드 동기화는 막지 않는다.
    """
    try:
        import sync_blog_calendar as nook
    except Exception as e:  # 모듈이 없거나 import 실패
        print("NOOK_AVAIL import_error", type(e).__name__)
        return
    try:
        rc = nook.main()
        print("NOOK_AVAIL rc=%s" % rc)
    except Exception as e:
        print("NOOK_AVAIL error", type(e).__name__)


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


if __name__ == "__main__":
    try:
        main()
    finally:
        _run_weather_sync()
        _run_nook_availability()

