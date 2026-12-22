#!/usr/bin/env python3
"""오시스테 굿즈·체키 사전주문 / 통판 / 생일·기념일 공동구매 공개 JSON 동기화.

흐름: Google Form → Google Sheet → 사이트 표시(data/shop.json · data/groupbuys.json)

- 원천 시트: `오시스테 グッズ・チェキ 注文管理`
  (탭 orders · orders_tomohan · groupbuys · order_items)
- 팀 공식 계정 인증 배지: `오시스테 掲示板` 시트의 verifications 탭을 **읽기만** 한다
  (그 시트는 게시판 작업이 소유한다. 여기서는 수정하지 않는다).
- 개인정보: 배송지(이름·우편번호·주소·전화)·SNS 핸들·운영 핸들은 비공개다.
  공개 JSON에는 절대 내보내지 않으며, 쓰기 전에 누출 검사를 통과해야 파일을 쓴다.
- 결제: 사이트는 돈을 받지 않는다. 주문 접수와 팀 전달, 모금 현황판만 만든다.

기존 office-sync.yml(5분 크론)에 얹혀 run_office_sync.py 끝의 훅에서 실행된다.
(새 워크플로 파일은 만들지 않는다 — workflows 권한 없음. 날씨·Nook 달력·아이돌 숙소와 같은 경로)
갱신 주기는 SHOP_GATE_MINUTES(기본 25분) 게이트로 제한한다.
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import unicodedata
import urllib.request

from sync_board import contact_violation  # PII(전화·메일) 검사 공용 정규식(NFKC)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JST = datetime.timezone(datetime.timedelta(hours=9))

# 세나님(senatomatoma@gmail.com) 소유. 자동 동기화용 서비스 계정에만 읽기 권한(비공개).
SHOP_SHEET_ID = os.environ.get("SHOP_SHEET_ID", "1wDhCphZB7uSm-RT_Y4h8aTyJOFNDQBJTdIEe2wf-Rxw")
# 오시스테 掲示板 시트(다른 작업 소유). verifications 탭 읽기 전용.
BOARD_SHEET_ID = os.environ.get("SHOP_BOARD_SHEET_ID", "1U5qCv1zxTz3hy5SpIDOfWQAs1CYBNYDLv0Ay11V9ZqM")

OUT_SHOP = os.path.join(BASE, "data", "shop.json")
OUT_GROUPBUYS = os.path.join(BASE, "data", "groupbuys.json")

SHEET_SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"

KINDS = ("체키사전", "굿즈픽업", "통판체키")
ORDER_STATUS = ("受付", "確定", "発送済", "完了", "キャンセル")
GROUPBUY_STATUS_SHOW = "募集中"
GROUPBUY_STATUS_DONE = "完了"


class SourceError(RuntimeError):
    """원천 시트를 읽거나 공개용으로 만들 수 없을 때. 조용히 넘기지 않고 로그를 남긴다."""


# ---------------------------------------------------------------- Google Sheets
def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def get_google_token(sa_info: dict, scope: str = SHEET_SCOPE) -> str:
    """서비스 계정(GOOGLE_SA_JSON)으로 Sheets 읽기 전용 액세스 토큰을 받는다."""
    import time

    now = int(time.time())
    header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claim = _b64url(json.dumps({
        "iss": sa_info["client_email"], "scope": scope,
        "aud": "https://oauth2.googleapis.com/token",
        "exp": now + 3600, "iat": now,
    }).encode())
    signing_input = f"{header}.{claim}".encode("ascii")
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    key = serialization.load_pem_private_key(sa_info["private_key"].encode("utf-8"), password=None)
    sig = key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    jwt_token = f"{header}.{claim}.{_b64url(sig)}"
    body = urllib.parse.urlencode({
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": jwt_token,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token", data=body, method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))["access_token"]


def fetch_values(token: str, sheet_id: str, a1: str, timeout: int = 25) -> list:
    """Sheets API로 한 범위를 읽는다. 429·5xx는 한 번만 짧게 다시 시도한다."""
    url = (
        f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}/values/"
        + urllib.parse.quote(a1, safe="!:")
    )
    last = None
    for attempt in range(2):
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                rows = data.get("values", [])
                if not isinstance(rows, list):
                    raise SourceError(f"Sheets range is not a table: {a1}")
                return rows
        except urllib.error.HTTPError as exc:
            last = exc
            if attempt == 0 and exc.code in (429, 500, 502, 503, 504):
                continue
            raise SourceError(f"Sheets read failed HTTP {exc.code} for {a1}") from None
        except Exception as exc:  # noqa: BLE001 - 네트워크 오류도 실패로 남긴다
            last = exc
            if attempt == 0:
                continue
            raise SourceError(f"Sheets read failed {type(exc).__name__} for {a1}") from None
    raise SourceError(f"Sheets read failed for {a1}: {type(last).__name__}")


def _tabs_from_sheet() -> dict:
    raw = os.environ.get("GOOGLE_SA_JSON", "").strip()
    if not raw:
        raise SourceError("GOOGLE_SA_JSON is missing; cannot read the shop sheet")
    try:
        sa = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SourceError("GOOGLE_SA_JSON is not valid JSON") from exc
    token = get_google_token(sa)
    tabs = {
        "orders": fetch_values(token, SHOP_SHEET_ID, "orders!A1:Z2000"),
        "orders_tomohan": fetch_values(token, SHOP_SHEET_ID, "orders_tomohan!A1:Z2000"),
        "groupbuys": fetch_values(token, SHOP_SHEET_ID, "groupbuys!A1:Z2000"),
        "order_items": fetch_values(token, SHOP_SHEET_ID, "order_items!A1:Z2000"),
    }
    # 한국어(KO) 폼 탭. 아직 없거나 비어 있으면 빈 목록으로 계속 간다(에러 아님).
    for tab_name in ("ko_orders", "ko_orders_tomohan", "ko_groupbuys"):
        try:
            tabs[tab_name] = fetch_values(token, SHOP_SHEET_ID, f"{tab_name}!A1:Z2000")
        except SourceError as exc:
            print(f"SHOP_WARN {tab_name} unavailable: {exc}")
            tabs[tab_name] = []
    # 인증(公式) 탭은 게시판 시트에 있다. 아직 없거나 비어 있으면 배지 없음으로 계속 가되 로그를 남긴다.
    for tab_name in ("verifications", "ko_verifications"):
        try:
            tabs[tab_name] = fetch_values(token, BOARD_SHEET_ID, f"{tab_name}!A1:Z2000")
        except SourceError as exc:
            print(f"SHOP_WARN {tab_name} unavailable: {exc}")
            tabs[tab_name] = []
    return tabs


SHOP_TAB_KEYS = ("orders", "orders_tomohan", "groupbuys", "order_items", "verifications",
                 "ko_orders", "ko_orders_tomohan", "ko_groupbuys", "ko_verifications")


def load_tabs() -> dict:
    """SHOP_SOURCE_JSON(로컬 검증·테스트용)이 있으면 파일에서, 없으면 시트에서 탭 값을 읽는다."""
    offline = os.environ.get("SHOP_SOURCE_JSON", "").strip()
    if offline:
        with open(offline, encoding="utf-8") as handle:
            doc = json.load(handle)
        tabs = doc.get("tabs", doc) if isinstance(doc, dict) else {}
        return {k: (tabs.get(k) or []) for k in SHOP_TAB_KEYS}
    return _tabs_from_sheet()


# ---------------------------------------------------------------- 값 다듬기
def _s(cell) -> str:
    if cell is None:
        return ""
    return str(cell).strip()


def _int(text) -> int:
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return int(text)
    digits = re.sub(r"[^0-9-]", "", _s(text))
    if not digits or digits == "-":
        return 0
    try:
        return int(digits)
    except ValueError:
        return 0


def _cell(row: list, idx) -> str:
    if idx is None or idx < 0 or idx >= len(row):
        return ""
    return _s(row[idx])


def _find_header(headers: list, needles: list):
    """헤더에서 needles 와 정확히 같은 열을 먼저, 없으면 부분일치 첫 열 위치.

    관리 열(status·team_key 등)이 질문 제목의 일부 문자열에 잘못 붙지 않게
    정확 일치를 우선한다.
    """
    lowered = [_s(h).lower() for h in headers]
    for needle in needles:
        needle_l = needle.lower()
        for i, name in enumerate(lowered):
            if name == needle_l:
                return i
    for needle in needles:
        needle_l = needle.lower()
        for i, name in enumerate(lowered):
            if needle_l in name:
                return i
    return None


def _colmap(headers: list, spec: dict) -> dict:
    return {field: _find_header(headers, needles) for field, needles in spec.items()}


ORDER_SPEC = {
    "created": ["타임스탬프", "timestamp"],
    "kind": ["種類", "종류"],
    "team": ["チーム名", "팀명"],
    "eventDate": ["公演日", "공연일"],
    "venue": ["会場", "회장"],
    "item": ["注文アイテム", "주문 아이템"],
    "qty": ["数量", "수량"],
    "amount": ["合計金額", "합계 금액"],
    "method": ["受け取り方法", "수령 방법"],
    # JA 새 헤더 `SNSハンドル（X / Instagram）` · KO `SNS 핸들(X / Instagram)`
    "handle": ["SNSハンドル", "SNS 핸들", "SNS핸들"],
    "name": ["氏名", "받는 분 이름"],
    "postal": ["郵便番号", "우편번호"],
    "address": ["住所", "주소"],
    "phone": ["電話番号", "전화번호"],
    "status": ["status"],
    "tracking": ["追跡", "추적"],
    "note": ["admin_note"],
}

GROUPBUY_SPEC = {
    "created": ["타임스탬프", "timestamp"],
    "team": ["チーム名", "팀명"],
    "officialX": ["公式 X", "공식 X"],
    "anniversary": ["記念日", "기념일"],
    "goal": ["目標金額", "목표 금액"],
    "deadline": ["集金締切", "모금 마감일"],
    "paymentNote": ["入金先", "입금 계좌"],
    "opHandle": ["運営ハンドル", "운영 핸들"],
    "status": ["status"],
    "raised": ["모인금액"],
    "teamKey": ["team_key"],
    "note": ["admin_note"],
}

ITEM_SPEC = {
    "team": ["팀명"],
    "teamKey": ["team_key"],
    "kind": ["종류"],
    "name": ["아이템명", "アイテム名"],
    "price": ["가격"],
    "stock": ["재고"],
    "sale": ["판매"],
    "eventDate": ["공연일"],
    "venue": ["회장"],
    "note": ["비고"],
    "updatedAt": ["updated_at"],
}

VERIFY_SPEC = {
    "teamKey": ["team_key"],
    "team": ["認証したいチーム名", "チーム名", "인증하려는 팀명"],
    "handle": ["申請ハンドル", "신청 핸들"],
    "badgeKind": ["認証の種類", "인증 종류"],
    "badge": ["badge"],
    "status": ["status"],
    "verifiedAt": ["verified_at"],
}


def norm_kind(text: str, default: str = "") -> str:
    """폼의 種類 선택값을 공개 3값(체키사전/굿즈픽업/통판체키)으로 맞춘다."""
    raw = _s(text)
    if "통판" in raw or "通販" in raw:
        return "통판체키"
    if "굿즈" in raw or "グッズ" in raw:
        return "굿즈픽업"
    if "체키" in raw or "チェキ" in raw:
        return "체키사전"
    return default or raw


def norm_order_status(text: str) -> str:
    raw = _s(text)
    if not raw:
        return "受付"
    if any(w in raw for w in ("キャンセル", "취소", "캔슬", "cancel", "Cancel")):
        return "キャンセル"
    if "発送" in raw or "발송" in raw:
        return "発送済"
    if "確定" in raw or "확정" in raw:
        return "確定"
    if "完了" in raw or "완료" in raw:
        return "完了"
    if "受付" in raw or "접수" in raw:
        return "受付"
    return raw[:20]


def norm_groupbuy_status(text: str) -> str:
    raw = _s(text)
    if not raw:
        return "申請"
    for known in ("募集中", "完了", "非表示", "申請"):
        if known in raw:
            return known
    if "모집" in raw or "모금" in raw:
        return "募集中"
    if "완료" in raw or "종료" in raw:
        return "完了"
    if "비공개" in raw or "숨김" in raw:
        return "非表示"
    return raw[:20]


_DATE_RE = re.compile(r"(\d{4})\s*[.\-/年]\s*(\d{1,2})\s*[.\-/月]\s*(\d{1,2})")
_TS_RE = re.compile(
    r"(\d{4})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})\s*"
    r"(?:(\d{1,2}):(\d{2})(?::(\d{2}))?)?"
)
_AMPM_RE = re.compile(r"(오전|오후|AM|PM|午前|午後)\s*(\d{1,2}):(\d{2})(?::(\d{2}))?")


def parse_date(text: str) -> str:
    """'2027. 1. 27' · '2027-01-27' · '2027/01/27' → '2027-01-27' (없으면 '')."""
    m = _DATE_RE.search(_s(text))
    if not m:
        return ""
    y, mo, d = (int(x) for x in m.groups())
    try:
        return datetime.date(y, mo, d).isoformat()
    except ValueError:
        return ""


def parse_timestamp(text: str) -> str:
    """시트 타임스탬프를 ISO(+09:00)로. 예: '2026. 12. 22 오전 11:32:01'."""
    raw = _s(text)
    if not raw:
        return ""
    ampm = _AMPM_RE.search(raw)
    base = _TS_RE.search(raw.replace(ampm.group(0), " ") if ampm else raw)
    if not base:
        return ""
    y, mo, d = (int(x) for x in base.groups()[:3])
    if ampm:
        hour, minute, sec = (int(x) for x in ampm.groups()[1:4])
        mark = ampm.group(1)
        if mark in ("오후", "PM", "午後") and hour < 12:
            hour += 12
        if mark in ("오전", "AM", "午前") and hour == 12:
            hour = 0
    else:
        hour = int(base.group(4) or 0)
        minute = int(base.group(5) or 0)
        sec = int(base.group(6) or 0)
    try:
        return datetime.datetime(y, mo, d, hour, minute, sec, tzinfo=JST).isoformat(timespec="seconds")
    except ValueError:
        return ""


def _compact_date(iso: str) -> str:
    return iso[:10].replace("-", "") if len(iso) >= 10 else "00000000"


# ---------------------------------------------------------------- 주문
def build_orders(tabs: dict, today: datetime.date) -> tuple:
    """orders + orders_tomohan 탭 → 공개용 주문 목록(개인정보 제외)과 비공개 값 목록."""
    public = []
    private = []
    counts = {"受付": 0, "確定": 0, "発送済": 0, "完了": 0, "キャンセル": 0}
    cancelled = 0
    for tab_name, is_tomohan, is_ko in (("orders", False, False), ("orders_tomohan", True, False),
                                        ("ko_orders", False, True), ("ko_orders_tomohan", True, True)):
        rows = tabs.get(tab_name) or []
        if not rows:
            continue
        headers = rows[0]
        cols = _colmap(headers, ORDER_SPEC)
        if cols["team"] is None or cols["qty"] is None:
            raise SourceError(f"{tab_name}: required headers are missing (팀명/수량)")
        for idx, row in enumerate(rows[1:], start=2):
            team = _cell(row, cols["team"])
            if not team:
                continue  # 빈 행
            # 비공개 값(핸들·이름·주소·전화 등)은 공개 JSON에 나가지 않는지 검사할 때 쓴다.
            for field in ("handle", "name", "postal", "address", "phone"):
                value = _cell(row, cols[field])
                if len(value) >= 3:
                    private.append(value)
            created = parse_timestamp(_cell(row, cols["created"]))
            status = norm_order_status(_cell(row, cols["status"]))
            kind = norm_kind(_cell(row, cols["kind"]), default="통판체키" if is_tomohan else "")
            method = _cell(row, cols["method"]) or ("配送" if is_tomohan else "会場受取")
            # JA/KO 같은 날 같은 행 번호라도 주문번호가 겹치지 않게 KO는 접두 K를 붙인다.
            order = {
                "orderId": f"OS-{_compact_date(created)}-{'T' if is_tomohan else ''}{'K' if is_ko else ''}{idx:03d}",
                "kind": kind,
                "team": team,
                "eventDate": parse_date(_cell(row, cols["eventDate"])),
                "venue": _cell(row, cols["venue"])[:60],
                "item": _cell(row, cols["item"])[:120],
                "quantity": _int(_cell(row, cols["qty"])),
                "amount": _int(_cell(row, cols["amount"])),
                "method": "配送" if "配送" in method or "통판" in method or is_tomohan else "会場受取",
                "status": status,
                "createdAt": created,
            }
            # 공개 자유 텍스트에 전화·메일이 적힌 행은 공개하지 않는다.
            pii_bad = None
            for field_name in ("team", "venue", "item"):
                pii_bad = contact_violation(field_name, order[field_name])
                if pii_bad:
                    break
            if pii_bad:
                print("SHOP_REJECTED %s row=%d %s" % (tab_name, idx, pii_bad))
                continue
            counts[status if status in counts else "受付"] = counts.get(status if status in counts else "受付", 0) + 1
            if status == "キャンセル":
                cancelled += 1
                continue
            public.append(order)
    public.sort(key=lambda o: (o["createdAt"], o["orderId"]), reverse=True)
    return public, private, {"byStatus": counts, "cancelled": cancelled}


# ---------------------------------------------------------------- 굿즈 목록
SALE_ON = {"ON", "○", "O", "TRUE", "1", "Y", "판매", "판매중", "판매中"}


def build_items(tabs: dict) -> list:
    rows = tabs.get("order_items") or []
    if len(rows) < 2:
        return []
    cols = _colmap(rows[0], ITEM_SPEC)
    if cols["team"] is None or cols["name"] is None:
        raise SourceError("order_items: required headers are missing (팀명/アイテム名)")
    items = []
    for row in rows[1:]:
        team = _cell(row, cols["team"])
        name = _cell(row, cols["name"])
        if not team or not name:
            continue
        if _s(_cell(row, cols["sale"])).upper() not in SALE_ON:
            continue  # 판매 OFF(또는 빈칸)는 사이트에 내보내지 않는다
        stock_raw = _cell(row, cols["stock"])
        stock = _int(stock_raw) if stock_raw != "" else None
        item = {
            "team": team,
            "teamKey": _cell(row, cols["teamKey"]),
            "kind": _cell(row, cols["kind"])[:20],
            "name": name[:120],
            "price": _int(_cell(row, cols["price"])),
            "stock": stock,
            "inStock": None if stock is None else stock > 0,
            "eventDate": parse_date(_cell(row, cols["eventDate"])),
            "venue": _cell(row, cols["venue"])[:60],
        }
        pii_bad = None
        for field_name in ("team", "name", "venue"):
            pii_bad = contact_violation(field_name, item[field_name])
            if pii_bad:
                break
        if pii_bad:
            print("SHOP_REJECTED order_items %s" % pii_bad)
            continue
        items.append(item)
    return items


# ---------------------------------------------------------------- 공식 인증(公式)
def _verify_badge(row: list, cols: dict) -> str:
    """公式/本人 배지. 운영자가 적은 badge 열이 있으면 우선하고, 없으면 폼의 '認証の種類'에서 읽는다.

    게시판 시트의 인증 신청 폼 선택지: '公式 / 팀 공식 계정・사무소' · '本人 / 멤버 본인 계정'.
    한국어 폼(ko_verifications)은 '공식(팀 공식 계정·사무소)' · '본인(멤버 본인 계정)'.
    """
    badge = _cell(row, cols["badge"])
    if badge:
        if "公式" in badge or "공식" in badge:
            return "公式"
        if "本人" in badge or "본인" in badge:
            return "本人"
    kind = _cell(row, cols["badgeKind"])
    if "公式" in kind or "공식" in kind:
        return "公式"
    if "本人" in kind or "본인" in kind:
        return "本人"
    return ""


def _norm_handle(text) -> str:
    """핸들 정규화: NFKC → trim → 앞 '@' 제거 → 소문자."""
    return unicodedata.normalize("NFKC", _s(text)).strip().lstrip("@").strip().lower()


def verified_keys(tabs: dict) -> dict:
    """게시판 시트 verifications(JA) · ko_verifications(KO) 탭에서 'status=確認済·承認·승인(정확 일치) + 公式'인 팀의 키를 모은다."""
    keys = {"teamKey": set(), "handle": set(), "verifiedAt": {}}
    for tab_name in ("verifications", "ko_verifications"):
        rows = tabs.get(tab_name) or []
        if len(rows) < 2:
            continue
        cols = _colmap(rows[0], VERIFY_SPEC)
        if cols["status"] is None:
            print(f"SHOP_WARN {tab_name} tab has no status column; badges disabled")
            continue
        if cols["teamKey"] is None and cols["handle"] is None:
            print(f"SHOP_WARN {tab_name} tab has no team_key/handle column; badges disabled")
            continue
        for row in rows[1:]:
            status = _s(_cell(row, cols["status"]))
            if "解除" in status or "非表示" in status or "却下" in status:
                continue
            if any(w in status for w in ("비표시", "해제", "거부", "숨김")):
                continue
            # 한국어 '확인' 부분일치(‘확인중’·‘확인 필요’ 등)를 승인으로 오인하지 않는다.
            if status not in ("確認済", "承認", "승인"):
                continue
            badge = _verify_badge(row, cols)
            if badge != "公式":
                continue  # 本人 배지·미지정은 公式 배지가 아니다
            tk = _s(_cell(row, cols["teamKey"])).lower()
            hd = _norm_handle(_cell(row, cols["handle"]))
            at = _cell(row, cols["verifiedAt"])
            if tk:
                keys["teamKey"].add(tk)
                keys["verifiedAt"].setdefault(("k", tk), at)
            if hd:
                keys["handle"].add(hd)
                keys["verifiedAt"].setdefault(("h", hd), at)
    return keys


def _is_official(keys: dict, team_key: str, official_x: str, team: str = "") -> tuple:
    """(공식 인증 여부, 확인일) — team_key 또는 인증된 공식 X 핸들 일치로만 公式.

    팀명 문자열 단독 일치는 인정하지 않는다(폼에 팀명만 베낀 위장 공동구매 배지 위조 차단).
    """
    tk = _s(team_key).lower()
    hd = _norm_handle(official_x)
    if tk and tk in keys["teamKey"]:
        return True, keys["verifiedAt"].get(("k", tk), "")
    if hd and hd in keys["handle"]:
        return True, keys["verifiedAt"].get(("h", hd), "")
    return False, ""


# ---------------------------------------------------------------- 공동구매
def build_groupbuys(tabs: dict, today: datetime.date) -> tuple:
    """groupbuys(JA) + ko_groupbuys(KO) 탭 → 공개용 모금 목록. 공식 인증(公式)이 있는 팀의 募集中/完了만 게시한다."""
    keys = verified_keys(tabs)
    active, settled, private = [], [], []
    hidden = {"unverified": 0, "pending": 0, "hidden": 0, "cancelled": 0, "expired": 0, "pii": 0}
    for tab_name, is_ko in (("groupbuys", False), ("ko_groupbuys", True)):
        rows = tabs.get(tab_name) or []
        if len(rows) < 2:
            continue
        cols = _colmap(rows[0], GROUPBUY_SPEC)
        if cols["team"] is None or cols["goal"] is None:
            raise SourceError(f"{tab_name}: required headers are missing (팀명/목표액)")
        for idx, row in enumerate(rows[1:], start=2):
            team = _cell(row, cols["team"])
            if not team:
                continue
            op_handle = _cell(row, cols["opHandle"])
            if len(op_handle) >= 3:
                private.append(op_handle)
            status = norm_groupbuy_status(_cell(row, cols["status"]))
            official_x = _cell(row, cols["officialX"])
            the_official_x = unicodedata.normalize("NFKC", official_x).strip().lstrip("@").strip()
            team_key = _cell(row, cols["teamKey"])
            if status == "非表示":
                hidden["hidden"] += 1
                continue
            if status == "申請":
                hidden["pending"] += 1
                continue
            ok, verified_at = _is_official(keys, team_key, official_x, team)
            if not ok:
                hidden["unverified"] += 1
                continue
            created = parse_timestamp(_cell(row, cols["created"]))
            goal = _int(_cell(row, cols["goal"]))
            raised = _int(_cell(row, cols["raised"]))
            deadline = parse_date(_cell(row, cols["deadline"]))
            if status == GROUPBUY_STATUS_SHOW and deadline and deadline < today.isoformat():
                # 마감일이 지난 募集中 행은 입금 안내(paymentNote)가 계속 노출되지 않게 공개 목록에서 숨긴다.
                hidden["expired"] += 1
                continue
            days_left = (datetime.date.fromisoformat(deadline) - today).days if deadline else None
            progress = min(999, max(0, round(raised * 100 / goal))) if goal > 0 else 0
            anniversary = _cell(row, cols["anniversary"])[:120]
            payment_note = _cell(row, cols["paymentNote"])[:600]
            pii_bad = None
            for field_name, field_value in (("team", team), ("anniversary", anniversary),
                                            ("paymentNote", payment_note)):
                pii_bad = contact_violation(field_name, field_value)
                if pii_bad:
                    break
            if pii_bad:
                print("SHOP_REJECTED groupbuys row=%d %s" % (idx, pii_bad))
                hidden["pii"] += 1
                continue
            entry = {
                "id": f"GB-{_compact_date(created)}-{'K' if is_ko else ''}{idx:03d}",
                "team": team,
                "teamKey": team_key,
                "official": True,
                "badge": "公式",
                "verifiedAt": verified_at,
                "officialX": ("@" + the_official_x) if the_official_x else "",
                "anniversary": anniversary,
                "goal": goal,
                "raised": raised,
                "progress": progress,
                "deadline": deadline,
                "daysLeft": days_left,
                "paymentNote": payment_note,
                "status": status,
                "createdAt": created,
            }
            if status == GROUPBUY_STATUS_DONE:
                settled.append(entry)
            elif status == GROUPBUY_STATUS_SHOW:  # 募集中만
                active.append(entry)
            else:
                # 오타·미지정 상태(예: '募集終了')는 모집중으로 오인해 게시하지 않는다.
                hidden["hidden"] += 1
                print("SHOP_GROUPBUYS unknown status row=%d hidden" % idx)
    active.sort(key=lambda g: (g["deadline"] or "9999-99-99", g["id"]))
    settled.sort(key=lambda g: (g["deadline"] or "", g["id"]), reverse=True)
    return active, settled, hidden, private


# ---------------------------------------------------------------- 안전 검사
def assert_no_private(text: str, private_values: list, label: str) -> None:
    """공개 JSON 문자열에 비공개 값(핸들·이름·주소·전화·운영 핸들)이 없는지 확인한다.

    NFKC 정규화한 텍스트에서 비교해 전각/호환문자 우회까지 잡는다.
    """
    norm_text = unicodedata.normalize("NFKC", text)
    for value in private_values:
        needle = unicodedata.normalize("NFKC", _s(value))
        if len(needle) >= 3 and needle in norm_text:
            raise SourceError(f"private value leaked into {label} (value redacted)")
    bad = contact_violation("public", norm_text)
    if bad:
        raise SourceError(f"contact pattern ({bad.split(':')[-1]}) leaked into {label}")


# ---------------------------------------------------------------- 게이트
def input_hash() -> str:
    """이 스크립트가 바뀌면 게이트를 무시하도록 스크립트 지문을 쓴다."""
    try:
        with open(os.path.abspath(__file__), "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()[:16]
    except OSError:
        return ""


def _gate_age_minutes(now: datetime.datetime):
    try:
        with open(OUT_SHOP, encoding="utf-8") as handle:
            doc = json.load(handle)
        prev = datetime.datetime.fromisoformat(doc.get("generatedAt") or "")
        if prev.tzinfo is None:
            prev = prev.replace(tzinfo=JST)
        return (now - prev).total_seconds() / 60.0, doc.get("inputHash")
    except Exception:
        return None, None


def write_if_changed(path: str, content: str) -> bool:
    try:
        with open(path, encoding="utf-8") as handle:
            if handle.read() == content:
                return False
    except OSError:
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(content)
    os.replace(tmp, path)
    return True


def build_documents(tabs: dict, now: datetime.datetime) -> tuple:
    """탭 값 → (shop_doc, groupbuys_doc, private_values, stats)."""
    today = now.date()
    orders, order_private, order_stats = build_orders(tabs, today)
    items = build_items(tabs)
    active, settled, hidden, gb_private = build_groupbuys(tabs, today)
    private_values = order_private + gb_private
    teams = len({i["team"] for i in items})
    shop_doc = {
        "schema": 1,
        "generatedAt": now.isoformat(timespec="seconds"),
        "today": today.isoformat(),
        "inputHash": input_hash(),
        "summary": {
            "orders": len(orders),
            "ordersPickup": sum(1 for o in orders if o["method"] == "会場受取"),
            "ordersShipping": sum(1 for o in orders if o["method"] == "配送"),
            "cancelled": order_stats["cancelled"],
            "items": len(items),
            "itemTeams": teams,
            "byStatus": order_stats["byStatus"],
        },
        "items": items,
        "orders": orders[:100],
    }
    groupbuys_doc = {
        "schema": 1,
        "generatedAt": now.isoformat(timespec="seconds"),
        "today": today.isoformat(),
        "inputHash": input_hash(),
        "summary": {
            "active": len(active),
            "settled": len(settled),
            "hiddenUnverified": hidden["unverified"],
            "hiddenPending": hidden["pending"],
            "hidden": hidden["hidden"],
            "hiddenExpired": hidden["expired"],
            "hiddenPII": hidden["pii"],
        },
        "groupbuys": active,
        "settled": settled,
    }
    return shop_doc, groupbuys_doc, private_values


def main(argv=None) -> int:
    try:
        now = datetime.datetime.now(JST)
        dry = os.environ.get("DRY_RUN", "") == "1"
        try:
            gate = int(os.environ.get("SHOP_GATE_MINUTES", "25"))
        except ValueError:
            gate = 25
        if gate > 0 and not dry and os.environ.get("SHOP_FORCE", "") != "1":
            age, prev_hash = _gate_age_minutes(now)
            if age is not None and 0 <= age < gate and prev_hash == input_hash():
                print("SHOP deferred gate age=%.1f min (< %d)" % (age, gate))
                return 0

        tabs = load_tabs()
        shop_doc, groupbuys_doc, private_values = build_documents(tabs, now)
        shop_text = json.dumps(shop_doc, ensure_ascii=False, indent=1) + "\n"
        gb_text = json.dumps(groupbuys_doc, ensure_ascii=False, indent=1) + "\n"
        # 개인정보(이름·주소·전화·핸들)가 공개 JSON에 새지 않았는지 쓰기 전에 확인한다.
        assert_no_private(shop_text, private_values, "data/shop.json")
        assert_no_private(gb_text, private_values, "data/groupbuys.json")

        print("SHOP orders=%d pickup=%d shipping=%d cancelled=%d items=%d teams=%d" % (
            shop_doc["summary"]["orders"], shop_doc["summary"]["ordersPickup"],
            shop_doc["summary"]["ordersShipping"], shop_doc["summary"]["cancelled"],
            shop_doc["summary"]["items"], shop_doc["summary"]["itemTeams"]))
        print("SHOP_GROUPBUYS active=%d settled=%d hidden(unverified %d, pending %d, hidden %d, expired %d, pii %d)" % (
            groupbuys_doc["summary"]["active"], groupbuys_doc["summary"]["settled"],
            groupbuys_doc["summary"]["hiddenUnverified"], groupbuys_doc["summary"]["hiddenPending"],
            groupbuys_doc["summary"]["hidden"], groupbuys_doc["summary"]["hiddenExpired"],
            groupbuys_doc["summary"]["hiddenPII"]))

        if dry:
            print("DRY_RUN: files not written")
            return 0
        try:
            wrote_shop = write_if_changed(OUT_SHOP, shop_text)
            wrote_gb = write_if_changed(OUT_GROUPBUYS, gb_text)
        except OSError as exc:
            print("SHOP FAIL write: %s" % type(exc).__name__)
            return 3
        print("SHOP_FILES shop=%s groupbuys=%s" % (
            "changed" if wrote_shop else "same", "changed" if wrote_gb else "same"))
        return 0
    except SourceError as exc:
        print("SHOP FAIL " + str(exc)[:300])
        return 2
    except Exception as exc:  # noqa: BLE001 - workflow log stays one clean line
        print("SHOP FAIL unexpected %s: %s" % (type(exc).__name__, str(exc)[:200]))
        return 2


if __name__ == "__main__":
    sys.exit(main())
