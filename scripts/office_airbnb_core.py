"""Pure Airbnb room/date/amount helpers shared by Office reporting.

Only calculation functions live here. Network access and Google Sheets are kept
in run_office_sync.py, preserving explicit data-source and failure handling.
"""
import calendar
import re
from datetime import datetime, timedelta

NOOK_ROOMS = ["702", "705", "802", "803", "805"]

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

