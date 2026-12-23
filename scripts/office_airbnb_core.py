"""Pure Airbnb room/date/amount helpers shared by Office reporting.

Only calculation functions live here. Network access and Google Sheets are kept
in run_office_sync.py, preserving explicit data-source and failure handling.
"""
import calendar
import re
from datetime import date, datetime, timedelta
from collections import defaultdict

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



# Diagnostic evidence is deliberately independent of the legacy card calculation.
# No guest names, booking codes, or raw note strings are returned to the report.
LEDGER_ACTIVE = {"확정", "확정됨", "확정됨/메일", "이전 게스트", "현재 호스팅 중",
                 "오늘 체크아웃 예정", "체크아웃 예정", "체크인 예정", "오늘 체크인 예정",
                 "게스트 후기 기다리는 중", "완료", "confirmed", "hosting", "checked out"}
LEDGER_CANCELLED = {"취소", "취소됨", "취소됨/메일", "게스트가 취소함",
                    "호스트가 취소함", "cancelled", "canceled"}


def ledger_status(value):
    status = str(value or "").strip().lower()
    if status in LEDGER_CANCELLED:
        return "cancelled"
    if status in LEDGER_ACTIVE:
        return "active"
    return "unknown"


def ledger_room(value):
    match = re.fullmatch(r"(702|705|802|803|805)(?:\s*[\(（]\s*\d+\s*[\)）])?",
                         str(value or "").strip())
    return match.group(1) if match else ""


def ledger_header_matches(row):
    expected = {0: {"예약코드"}, 1: {"호실", "객실"}, 2: {"체크인"},
                3: {"체크아웃"}, 8: {"상태", "상태/원천"}}
    return all(i < len(row) and str(row[i]).strip() in names for i, names in expected.items())


def audit_reservation_ledger(rows, norm_date, detail_limit=100):
    def at(row, index):
        return row[index] if index < len(row) else ""

    header = next((i for i, row in enumerate(rows)
                   if str(at(row, 0)).strip() == "예약코드"), None)
    if header is None:
        return {"ok": False, "reason": "ledger_header_missing"}
    if not ledger_header_matches(rows[header]):
        return {"ok": False, "reason": "ledger_header_mapping_changed", "header_row": header + 1}

    groups = defaultdict(list)
    code_keys = defaultdict(set)
    invalid, unknown, zero_nights = [], [], []
    source_count = 0
    for offset, row in enumerate(rows[header + 1:], header + 2):
        code = str(at(row, 0) or "").strip()
        if not code:
            if any(str(at(row, i) or "").strip() for i in (1, 2, 3, 8)):
                invalid.append({"row": offset, "reason": "missing_reservation_code"})
            continue
        source_count += 1
        raw_room = str(at(row, 1) or "").strip()
        # Exact physical room or explicit listing suffix. Never guess from a
        # substring of another room number/address.
        room = ledger_room(raw_room)
        ci, co = norm_date(at(row, 2)), norm_date(at(row, 3))
        try:
            start, end = date.fromisoformat(ci), date.fromisoformat(co)
        except (ValueError, TypeError):
            start = end = None
        if not code.startswith("HM") or not room or start is None or end < start:
            invalid.append({"row": offset, "reason": "invalid_code_room_or_dates"})
            continue
        if (end - start).days > 3660:
            invalid.append({"row": offset, "reason": "unsupported_interval"})
            continue
        status = str(at(row, 8) or "").strip()
        kind = ledger_status(status)
        canceled = kind == "cancelled"
        known = kind != "unknown"
        if not known:
            unknown.append({"row": offset, "reason": "status_unverified"})
        if start == end and not canceled:
            zero_nights.append(offset)
        key = (code, room, start, end)
        code_keys[code].add(key)
        groups[key].append({"row": offset, "room": room,
                            "listing": raw_room, "status": status if known else "미확인",
                            "cancelled": canceled})

    duplicate_groups = []
    mixed_groups = []
    multi_interval = []
    active = []
    cancelled_groups = 0
    for key, group in groups.items():
        live = [r for r in group if not r["cancelled"]]
        row_numbers = [r["row"] for r in group]
        if len(group) > 1:
            duplicate_groups.append({"rows": row_numbers, "room": key[1],
                                     "checkin": key[2].isoformat(), "checkout": key[3].isoformat()})
        if live and len(live) != len(group):
            mixed_groups.append({"rows": row_numbers, "room": key[1],
                                 "reason": "active_and_cancelled_same_identity"})
        if live:
            active.append((key, live))
        else:
            cancelled_groups += 1
    for keys in code_keys.values():
        if len(keys) > 1:
            multi_interval.append({"rows": sorted(r["row"] for key in keys for r in groups[key]),
                                   "reason": "same_code_multiple_intervals_or_rooms"})

    # Prevent a malformed bulk sheet from exhausting the runner. Explicitly
    # refuse to assert complete audit rather than silently truncate nights.
    if sum((key[3] - key[2]).days * len(live) for key, live in active) > 500000:
        return {"ok": False, "reason": "audit_capacity_exceeded", "source_rows": source_count}
    nights = defaultdict(lambda: defaultdict(list))
    for key, live in active:
        _, room, start, end = key
        for i in range((end - start).days):
            d = start + timedelta(days=i)
            nights[d.strftime("%Y-%m")][(room, d.isoformat())].append(live)

    summary = defaultdict(list)
    for row_no, row in enumerate(rows[:header], 1):
        key = str(at(row, 0) or "").strip()
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", key):
            continue
        match = re.fullmatch(r"\s*(\d+)\s*/\s*(\d+)\s*", str(at(row, 4) or ""))
        summary[key].append({"row": row_no, "nights": int(match[1]) if match else None,
                             "capacity": int(match[2]) if match else None})

    months = []
    for key in sorted(set(summary) | set(nights)):
        slots = nights[key]
        physical = len(slots)
        reservation_nights = sum(len(v) for v in slots.values())
        raw_nights = sum(len(group) for v in slots.values() for group in v)
        year, month = map(int, key.split("-"))
        capacity = calendar.monthrange(year, month)[1] * len(NOOK_ROOMS)
        entries = summary[key]
        source = entries[0] if len(entries) == 1 else {}
        sheet_nights = source.get("nights")
        diff = sheet_nights - physical if sheet_nights is not None else None
        overlap_slots = []
        for (room, stamp), booking_groups in sorted(slots.items()):
            if len(booking_groups) <= 1:
                continue
            records = [x for g in booking_groups for x in g]
            overlap_slots.append({"room": room, "date": stamp,
                                  "distinct_reservations": len(booking_groups),
                                  "source_rows": sorted(x["row"] for x in records),
                                  "statuses": sorted({x["status"] for x in records}),
                                  "mail_derived": any("/메일" in x["status"] for x in records),
                                  "listing_alias_present": any(x["listing"] != room for x in records)})
        capacity_diff = (source["capacity"] - capacity
                         if source.get("capacity") is not None else None)
        if len(entries) > 1:
            result = "ambiguous_summary"
        elif sheet_nights is None:
            result = "summary_unavailable"
        elif diff == 0:
            result = "matches"
        elif sheet_nights == reservation_nights and reservation_nights > physical:
            result = "difference_explained_by_overlapping_reservation_nights"
        elif sheet_nights == raw_nights and raw_nights > reservation_nights:
            result = "difference_matches_raw_payment_rows"
        else:
            result = "unexplained_difference"
        months.append({"month": key, "summary_rows": [x["row"] for x in entries],
                       "summary_nights": sheet_nights, "summary_capacity": source.get("capacity"),
                       "physical_nights": physical, "reservation_nights": reservation_nights,
                       "raw_row_nights": raw_nights, "capacity": capacity,
                       "difference": diff, "capacity_difference": capacity_diff,
                       "overlap_days": len(overlap_slots), "extra_overlap_nights": reservation_nights - physical,
                       "duplicate_row_nights": raw_nights - reservation_nights,
                       "result": result, "overlaps": overlap_slots[:detail_limit],
                       "details_truncated": len(overlap_slots) > detail_limit})
    summary_ambiguous = sum(m["result"] == "ambiguous_summary" for m in months)
    differences = sum(m["difference"] not in (None, 0) for m in months)
    capacity_differences = sum(m["capacity_difference"] not in (None, 0) for m in months)
    overlaps = sum(m["overlap_days"] for m in months)
    return {"ok": True, "header_row": header + 1, "source_rows": source_count,
            "active_groups": len(active), "cancelled_groups": cancelled_groups,
            "invalid_count": len(invalid), "unknown_status_count": len(unknown),
            "zero_night_count": len(zero_nights), "duplicate_group_count": len(duplicate_groups),
            "mixed_status_group_count": len(mixed_groups), "multi_interval_code_count": len(multi_interval),
            "ambiguous_summary_count": summary_ambiguous, "difference_months": differences,
            "capacity_difference_months": capacity_differences, "overlap_days": overlaps,
            "invalid": invalid[:detail_limit], "unknown_status": unknown[:detail_limit],
            "zero_night_rows": zero_nights[:detail_limit], "duplicate_groups": duplicate_groups[:detail_limit],
            "mixed_status_groups": mixed_groups[:detail_limit], "multi_interval_codes": multi_interval[:detail_limit],
            "months": months,
            "basis": "unique physical room × local stay date; checkout excluded; distinct reservations preserved",
            "complete": not (invalid or unknown or mixed_groups or multi_interval or summary_ambiguous or zero_nights),
            "details_truncated": any(len(v) > detail_limit for v in
                                     (invalid, unknown, zero_nights, duplicate_groups, mixed_groups, multi_interval))}


def _strict_yen(value):
    """Unambiguous whole-JPY sheet cells; missing/error is never zero."""
    if type(value) is int:
        return value
    if not isinstance(value, str):
        return None
    s = value.strip().replace("¥", "").replace("￥", "").strip()
    if not re.fullmatch(r"-?(?:\d+|\d{1,3}(?:,\d{3})+)", s):
        return None
    return int(s.replace(",", ""))


def audit_payment_totals(rows, norm_date, official=None, today=None):
    """Reconcile money by payout date, independently of reservation occupancy.

    A lower ledger amount may be explained by split payouts or refunds, but
    the sign of a difference alone is not evidence. Keep unexplained shortfalls
    in a separate review queue, not certified scope differences or proven loss.
    Compare valid official and settlement totals even when the ledger is invalid.
    Never expose reservation codes, guest names or raw payment rows.
    """
    official = official or {}
    today_key = today.strftime("%Y-%m") if today is not None else None

    def at(row, i):
        return row[i] if i < len(row) else None

    header = next((i for i, row in enumerate(rows)
                   if str(at(row, 0) or "").strip() == "예약코드"), None)
    ledger_ok = header is not None and ledger_header_matches(rows[header])
    reason = "" if ledger_ok else "ledger_header_unavailable"
    if ledger_ok and (str(at(rows[header], 6) or "").strip() != "수령액"
                      or str(at(rows[header], 7) or "").strip() != "지급일"):
        ledger_ok, reason = False, "payment_header_mapping_changed"

    totals, cancelled, summaries = defaultdict(int), defaultdict(int), defaultdict(list)
    counts, ledger_issues = defaultdict(int), defaultdict(set)
    future_cancelled = defaultdict(int)
    pending_net, next_pending_date, latest_due_date = defaultdict(int), {}, {}
    unknown_rows, seen = 0, set()
    for i, row in enumerate(rows[:header] if header is not None else rows, 1):
        key = str(at(row, 0) or "").strip()
        if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", key):
            summaries[key].append((i, [_strict_yen(at(row, j)) for j in (1, 2, 3)]))

    for row in (rows[header+1:] if ledger_ok else []):
        if not any(str(v or "").strip() for v in row):
            continue
        code, room = str(at(row, 0) or "").strip(), ledger_room(at(row, 1))
        kind, amount = ledger_status(at(row, 8)), _strict_yen(at(row, 6))
        try:
            paid = date.fromisoformat(norm_date(at(row, 7)))
        except (ValueError, TypeError):
            paid = None
        if paid is None:
            unknown_rows += 1
            continue
        key = paid.strftime("%Y-%m")
        if not code.startswith("HM") or not room or amount is None or kind == "unknown":
            ledger_issues[key].add("unverified_payment_row")
            continue
        # Without transaction IDs, identical rows may be duplicated imports
        # or legitimate payments. Do not certify an incomplete total.
        # A status-only change does not prove a second payout.
        identity = (code, room, norm_date(at(row, 2)), norm_date(at(row, 3)), paid, amount)
        if identity in seen:
            ledger_issues[key].add("ambiguous_duplicate_payment")
            continue
        seen.add(identity)
        counts[key] += 1
        if kind == "cancelled":
            cancelled[key] += amount
            # A future payout date on a cancelled reservation is not proof of receipt.
            if today is not None and paid > today:
                future_cancelled[key] += 1
                if amount:
                    pending_net[key] += amount
                    next_pending_date[key] = min(paid, next_pending_date.get(key, paid))
            elif today is not None and amount:
                latest_due_date[key] = max(paid, latest_due_date.get(key, paid))
        else:
            totals[key] += amount

    months = []
    keys = set(summaries) | set(totals) | set(cancelled) | set(ledger_issues) | set(official)
    for key in sorted(keys):
        entries = summaries[key]
        received, expected, total = entries[0][1] if len(entries) == 1 else [None] * 3
        summary_valid = (len(entries) == 1 and None not in (received, expected, total)
                         and received + expected == total)
        issues = set(ledger_issues[key])
        if not ledger_ok:
            issues.add(reason)
        if unknown_rows:
            issues.add("undated_payment_rows")
        ledger_complete = ledger_ok and not issues
        if not summary_valid:
            issues.add("summary_unavailable_or_inconsistent")
        if len(entries) != 1:
            issues.add("summary_missing_or_duplicate")

        complete = ledger_complete and summary_valid
        observed = totals[key] + cancelled[key]
        paid_total = observed if ledger_complete else None
        delta = total - totals[key] if complete else None
        delta_paid = total - paid_total if complete else None
        entry = official.get(key)
        official_total = entry.get("total") if isinstance(entry, dict) else None
        if type(official_total) is not int:
            official_total = None
        official_difference = official_total - total if summary_valid and official_total is not None else None

        # Official/settlement comparison does not depend on ledger validity.
        if official_difference not in (None, 0):
            result = "official_summary_mismatch"
        elif not complete:
            result = "unverified"
        elif today_key is not None and key > today_key:
            result = "future_period"
        elif delta_paid == 0 and pending_net[key] != 0:
            # The arithmetic balances only with future cancellation amounts.
            # Keep the totals, but do not certify a scope difference or a loss.
            result = "cancellation_payment_pending"
        elif delta_paid == 0:
            result = "matches"
        elif delta_paid > 0:
            result = "ledger_shortfall_review"
        else:
            result = "ledger_exceeds_settlement"
        # Evidence only. A matching amount does not prove settlement or justify
        # removing a cancellation, even when the two reported totals agree.
        pending_match = None
        due_match = None
        if result == "ledger_exceeds_settlement" and official_difference == 0:
            if pending_net[key] == -delta_paid:
                pending_match = {"net": pending_net[key],
                                 "recheck_on": next_pending_date[key].isoformat()}
            elif (key in latest_due_date and key not in next_pending_date
                  and cancelled[key] == -delta_paid):
                # A scheduled date passing does not prove receipt.
                due_match = {"net": cancelled[key], "latest_due": latest_due_date[key].isoformat()}
        # If the ledger balances with settlement and its active-only component
        # equals the official total, flag an arithmetic lead, not proof of a
        # settled cancellation. Do not change the warning or the revenue basis.
        official_gap_candidate = bool(
            complete and result == "official_summary_mismatch" and delta_paid == 0
            and official_difference == -cancelled[key]
        )
        split_difference = None
        if (official_difference == 0 and type(entry.get("confirmed")) is int
                and type(entry.get("expected")) is int
                and entry["confirmed"] + entry["expected"] == official_total):
            # Equal totals can hide differing received/expected classifications.
            split_difference = entry["confirmed"] - received
        # An official mismatch must not suppress a concurrent unexplained shortfall.
        review = bool(complete and delta_paid > 0 and not (today_key is not None and key > today_key))
        months.append({"month": key, "summary_total": total if summary_valid else None,
                       "summary_valid": summary_valid, "summary_row_count": len(entries),
                       "active_payment_total": totals[key], "cancelled_payment_total": cancelled[key],
                       "ledger_paid_total": paid_total, "ledger_complete": ledger_complete,
                       "ledger_payment_row_count": counts[key],
                       "future_cancelled_payment_rows": future_cancelled[key], "difference": delta,
                       "difference_vs_paid": delta_paid, "official_total": official_total,
                       "pending_cancellation_match": pending_match,
                       "due_cancellation_match": due_match,
                       "official_gap_matches_cancellations": official_gap_candidate,
                       "received_difference_at_equal_total": split_difference,
                       "difference_vs_official": (official_total - paid_total
                                                  if official_total is not None and paid_total is not None else None),
                       "official_summary_difference": official_difference, "complete": complete,
                       "issues": sorted(issues), "result": result, "review_required": review,
                       "warning": result in ("official_summary_mismatch", "ledger_exceeds_settlement")})
    reviews = [m for m in months if m["review_required"]]
    # The only automatically explained difference is the one the dated
    # cancellation rows themselves reconcile exactly. No hardcoded allowances.
    explained = [m for m in months if m["result"] == "matches"
                 and m["difference"] not in (None, 0)
                 and m["difference"] == m["cancelled_payment_total"]]
    out = {"ok": ledger_ok, "complete": ledger_ok and all(m["complete"] for m in months) and not unknown_rows,
           "undated_rows": unknown_rows,
           "difference_months": sum(m["difference_vs_paid"] not in (None, 0) for m in months
                                    if m["result"] != "future_period"),
           "warning_months": sum(1 for m in months if m["warning"]),
           "official_months": sum(1 for m in months if m["official_total"] is not None),
           "warnings": [m["month"] for m in months if m["warning"]],
           "scope_difference_months": len(explained),
           "scope_difference_total": sum(m["difference"] for m in explained),
           "review_months": len(reviews), "review_total": sum(m["difference_vs_paid"] for m in reviews),
           "review_month_keys": [m["month"] for m in reviews],
           "months": months,
           "basis": "payout date; official and settlement independent of ledger; shortfall needs evidence"}
    if reason:
        out["reason"] = reason
    return out
