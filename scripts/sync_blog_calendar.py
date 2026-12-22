#!/usr/bin/env python3
"""Nook 예약가능일 — 에어비앤비 iCal 5개(+805 보조 1개) → 구글시트 'Nook 예약가능일' 갱신.

`blog-availability/refresh.py`의 핵심 로직을 GitHub Actions에서 그대로 돌도록 옮긴 것.
- iCal 주소(.ics)는 공개 저장소에 넣지 않는다. 사용자의 비공개 시트 `Nook 달력 ics 설정`(ics 탭)에서 읽는다.
- 시트에는 `room,date,blocked` 를 5개 방 × 창(이번 달 1일~다다음 달 말일) 순서로 쓰고, 700행까지 빈 줄로 메운다.
  blocked = 0 기본 리스팅으로 예약 가능 / 1 어느 리스팅으로도 불가(지난 날 포함) / 2 기본은 막혔고 보조(805(2))만 빈 날

환경변수
  GOOGLE_SA_JSON   서비스 계정 키 JSON (Secrets) — 필수
  SHEET_ID         대상 스프레드시트 ID (기본: config/nook_listings.json 값)
  ICS_SHEET_ID     ics 주소를 담은 비공개 시트 ID (기본: config 값)
  GATE_MINUTES     마지막 기록 후 이 분이 지나지 않았으면 건너뜀 (기본 25, 0=게이트 없음)
  DRY_RUN=1        시트에 쓰지 않고 계산 결과만 출력

종료코드: 0 정상(게이트로 건너뛴 경우 포함) / 2 설정·ics 취득/파싱 실패(시트는 건드리지 않음) / 3 시트 쓰기 실패
"""
import base64
import datetime
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JST = datetime.timezone(datetime.timedelta(hours=9))
UA = "Mozilla/5.0 (compatible; nook-availability-sync/1.0)"
SCOPE = "https://www.googleapis.com/auth/spreadsheets"

# Runtime-only status for the Office orchestrator. Never includes private iCal URLs.
LAST_RESULT = {"status": "not_started", "verified": False}


def scrub(text) -> str:
    """로그·오류 문구에 ics 주소나 토큰이 새지 않게 지운다."""
    s = str(text or "")
    s = re.sub(r"https?://\S+", "<url>", s)
    s = re.sub(r"t=[0-9a-f]{16,}", "t=<token>", s)
    return s[:400]


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def get_token(sa_info: dict, scope: str) -> str:
    now = int(time.time())
    header = b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claim = b64url(json.dumps({
        "iss": sa_info["client_email"],
        "scope": scope,
        "aud": "https://oauth2.googleapis.com/token",
        "exp": now + 3600,
        "iat": now,
    }).encode())
    signing_input = f"{header}.{claim}".encode("ascii")
    key = serialization.load_pem_private_key(sa_info["private_key"].encode("utf-8"), password=None)
    sig = key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    body = urllib.parse.urlencode({
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": f"{header}.{claim}.{b64url(sig)}",
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token", data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))["access_token"]


def sheets_get(token: str, sheet_id: str, rng: str) -> list:
    url = ("https://sheets.googleapis.com/v4/spreadsheets/%s/values/%s"
           % (urllib.parse.quote(sheet_id), urllib.parse.quote(rng, safe="!:")))
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8")).get("values", [])


def sheets_put(token: str, sheet_id: str, rng: str, rows: list) -> dict:
    url = ("https://sheets.googleapis.com/v4/spreadsheets/%s/values/%s?valueInputOption=RAW"
           % (urllib.parse.quote(sheet_id), urllib.parse.quote(rng, safe="!:")))
    body = json.dumps({"range": rng, "majorDimension": "ROWS", "values": rows}).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, method="PUT",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def sheets_batch_put(token: str, sheet_id: str, updates: list) -> dict:
    """Write changed contiguous rows in a single Sheets values.batchUpdate call."""
    url = ("https://sheets.googleapis.com/v4/spreadsheets/%s/values:batchUpdate"
           % urllib.parse.quote(sheet_id))
    body = json.dumps({
        "valueInputOption": "RAW",
        "data": [{"range": rng, "majorDimension": "ROWS", "values": values}
                 for rng, values in updates],
    }).encode("utf-8")
    request = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as response:
        result = json.loads(response.read().decode("utf-8"))
    if len(result.get("responses", [])) != len(updates):
        raise RuntimeError("Incomplete batch write acknowledgment")
    return result


def plan_sheet_update(wanted: list, current: list, full_threshold=150, span_threshold=24):
    """Return (mode, spans, changed_rows); compare written cell contents, not timestamps.

    Truncated empty rows and numeric vs displayed string types are normalized.
    A large or fragmented change uses the previous full-replacement path.
    """
    def as_text(row):
        return tuple(str(row[i]) if i < len(row) and row[i] is not None else ""
                     for i in range(3))

    differing = [i for i, row in enumerate(wanted)
                 if as_text(row) != as_text(current[i] if i < len(current) else [])]
    if not differing:
        return "unchanged", [], 0
    spans = []
    start = end = differing[0]
    for i in differing[1:]:
        if i == end + 1:
            end = i
        else:
            spans.append((start, end + 1))
            start = end = i
    spans.append((start, end + 1))
    if len(differing) > full_threshold or len(spans) > span_threshold:
        return "full", [(0, len(wanted))], len(differing)
    return "delta", spans, len(differing)


def verify_calendar_write(token: str, sheet_id: str, tab: str, wanted: list):
    """Read back changed rows before the collection gate advances."""
    actual = sheets_get(token, sheet_id, "%s!A1:C%d" % (tab, len(wanted)))
    mode, _, remaining = plan_sheet_update(wanted, actual)
    if mode != "unchanged":
        raise RuntimeError("Calendar readback differs in %d rows" % remaining)
    return True


def fetch_ics(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=45) as resp:
        code = resp.getcode()
        body = resp.read().decode("utf-8", "replace")
    if code != 200:
        raise RuntimeError("http %s" % code)
    if "BEGIN:VCALENDAR" not in body or "END:VCALENDAR" not in body:
        raise RuntimeError("truncated or invalid iCal response")
    if not re.search(r"(?m)^VERSION:2\.0\s*$", body):
        raise RuntimeError("iCal version marker is missing")
    return body


def parse_ics(raw: str):
    """모든 VEVENT는 '그 날짜는 예약 불가'. (start, end_exclusive) 목록."""
    raw = re.sub(r"\r?\n[ \t]", "", raw)  # 줄 접기 해제
    spans = []
    for block in raw.split("BEGIN:VEVENT")[1:]:
        if "END:VEVENT" not in block:
            raise ValueError("unfinished iCal event")
        body = block.split("END:VEVENT")[0]
        # Match real DTSTART/DTEND property lines only, never words in a note.
        ds = re.search(r"(?m)^DTSTART(?:;[^\r\n:]*)?:(\d{8}(?:T\d{6}Z?)?)\r?$", body)
        de = re.search(r"(?m)^DTEND(?:;[^\r\n:]*)?:(\d{8}(?:T\d{6}Z?)?)\r?$", body)
        if not ds:
            raise ValueError("iCal event without parsable start date")
        if re.search(r"(?m)^DTEND(?:;[^\r\n:]*)?:", body) and not de:
            raise ValueError("iCal event with malformed end date")

        def d(value):
            return datetime.date(int(value[:4]), int(value[4:6]), int(value[6:8]))
        start = d(ds.group(1))
        end = d(de.group(1)) if de else start + datetime.timedelta(days=1)
        if end < start:
            raise ValueError("iCal event ends before it begins")
        if end == start:
            if "T" in ds.group(1) and de and "T" in de.group(1):
                end = start + datetime.timedelta(days=1)
            else:
                raise ValueError("iCal date-only event has zero or negative duration")
        spans.append((start, end))
    return spans


def add_months(y, m, n):
    total = y * 12 + (m - 1) + n
    return total // 12, total % 12 + 1


def window_of(today, months=3):
    start = datetime.date(today.year, today.month, 1)
    y3, m3 = add_months(today.year, today.month, months)
    end = datetime.date(y3, m3, 1) - datetime.timedelta(days=1)
    return start, end


_LISTING_ID_IN_URL = re.compile(r"/rooms/(\d+)")


def listing_id_from_url(url: str) -> str:
    """공개 Airbnb URL(/rooms/<id>)에서 리스팅 ID를 꺼낸다."""
    match = _LISTING_ID_IN_URL.search(str(url or ""))
    return match.group(1) if match else ""


def room_listing_id(room: dict) -> str:
    return str(room.get("listing_id") or listing_id_from_url(room.get("rooms_url")))


def resolve_calendar_name(ics_map: dict, legacy_name, listing_id: str) -> str:
    """config 방 설정 → 비공개 ics 시트의 calendar 열쇠(호실 번호)를 찾는다.

    공개 저장소의 config 에는 호실 번호를 두지 않는다. ics 시트의 URL
    (…/calendar/ical/<listing_id>.ics?…)에 들어 있는 공개 리스팅 ID 로 열쇠를 고른다.
    옛 config 처럼 'room'/'calendar' 이름이 남아 있고 ics 시트에 있으면 그 값을 먼저 쓴다.
    """
    ics_map = ics_map or {}
    if legacy_name and legacy_name in ics_map:
        return legacy_name
    listing_id = str(listing_id or "")
    if listing_id:
        for name, url in ics_map.items():
            if listing_id in str(url or ""):
                return name
    if legacy_name:
        return legacy_name  # ics_map 에 없음 → 호출부에서 'ics url missing' 으로 멈춘다
    raise RuntimeError("ics url missing for listing %s" % (listing_id or "?"))


def room_calendar_names(room: dict, ics_map: dict) -> list:
    """config 방 1개(기본 리스팅 + 보조 리스팅)에 대응하는 ics 시트 calendar 열쇠 목록."""
    names = [resolve_calendar_name(ics_map, room.get("room"), room_listing_id(room))]
    for extra in room.get("extra_listings") or []:
        extra_id = str(extra.get("listing_id") or listing_id_from_url(extra.get("rooms_url")))
        names.append(resolve_calendar_name(ics_map, extra.get("calendar"), extra_id))
    for name in room.get("extra_calendars") or []:  # 옛 config 호환
        if name not in names:
            names.append(name)
    return names


def build_rows(cfg: dict, ics_map: dict, today: datetime.date):
    """시트에 쓸 행들 + 요약. 실패는 RuntimeError(설정/ics)."""
    months = int(cfg.get("months_shown", 3))
    start, end = window_of(today, months)
    dates = [start + datetime.timedelta(days=i) for i in range((end - start).days + 1)]
    rows = [["room", "date", "blocked"]]
    summary = {"window": {"from": start.isoformat(), "to": end.isoformat(), "days": len(dates)},
               "today": today.isoformat(), "rooms": {}, "empty_calendars": []}
    for room in cfg["rooms"]:
        cal_names = room_calendar_names(room, ics_map)
        per_cal = []
        for cname in cal_names:
            url = ics_map.get(cname)
            if not url:
                raise RuntimeError("ics url missing for calendar %r" % cname)
            try:
                raw = fetch_ics(url)
            except urllib.error.HTTPError as e:
                raise RuntimeError("ics fetch failed %r: http %s" % (cname, e.code))
            except Exception as e:
                raise RuntimeError("ics fetch failed %r: %s" % (cname, type(e).__name__))
            spans = parse_ics(raw)
            if not spans:
                # Empty calendars are legitimate, but an outage must not unlock rooms.
                # Validate the response twice before accepting a zero-event export.
                try:
                    again = fetch_ics(url)
                    if parse_ics(again):
                        raise RuntimeError("empty iCal changed between confirmations")
                except Exception as exc:
                    raise RuntimeError("empty iCal confirmation failed %r: %s" %
                                       (cname, type(exc).__name__))
                summary["empty_calendars"].append(cname)
            per_cal.append({d for d in dates if any(s <= d < e for s, e in spans)})
        base_blocked = per_cal[0]
        alt_blocked = per_cal[1] if len(per_cal) > 1 else None
        slug = room["slug"]
        free = alt = 0
        for d in dates:
            if d < today:
                code = 1  # 지난 날은 예약 불가로 본다
            elif d not in base_blocked:
                code = 0
            elif alt_blocked is not None and d not in alt_blocked:
                code = 2
            else:
                code = 1
            if d >= today and code != 1:
                free += 1
            if code == 2:
                alt += 1
            rows.append([slug, d.isoformat(), code])
        summary["rooms"][slug] = {"free": free, "alt": alt}
    rows_total = int(cfg.get("sheet_rows", 700))
    while len(rows) < rows_total:
        rows.append(["", "", ""])
    summary["rows_total"] = rows_total
    return rows, summary



def empty_source_unblocks(wanted: list, current: list, slugs: set, today: datetime.date) -> int:
    """Hold empty-export results that would newly unlock a previously blocked future night."""
    def num(value):
        try:
            return int(str(value).strip())
        except (ValueError, TypeError):
            return None

    old = {(str(r[0]), str(r[1])): num(r[2]) for r in current
           if len(r) > 2 and r[0] and r[1]}
    risk = 0
    for r in wanted:
        if len(r) < 3 or str(r[0]) not in slugs:
            continue
        try:
            day = datetime.date.fromisoformat(str(r[1]))
        except ValueError:
            continue
        if day < today:
            continue
        previous = old.get((str(r[0]), str(r[1])))
        newer = num(r[2])
        if previous in (1, 2) and newer is not None and newer != previous and newer != 1:
            risk += 1
    return risk


def load_ics_map(token: str, ics_sheet_id: str, tab: str) -> dict:
    values = sheets_get(token, ics_sheet_id, "%s!A1:B100" % tab)
    out = {}
    for row in values[1:] if values and values[0] and values[0][0].lower() == "calendar" else values:
        if len(row) >= 2 and row[0].strip() and row[1].startswith("http"):
            out[row[0].strip()] = row[1].strip()
    return out


def read_last_write(token: str, ics_sheet_id: str, state_tab: str):
    values = sheets_get(token, ics_sheet_id, "%s!A1:B1" % state_tab)
    try:
        return values[0][1]
    except Exception:
        return ""


def main() -> int:
    LAST_RESULT.clear()
    LAST_RESULT.update(status="failed", phase="config", verified=False,
                       mode="unknown", rows_total=0, changed_rows=0)
    with open(os.path.join(BASE, "config/nook_listings.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    sheet_id = (os.environ.get("SHEET_ID") or cfg["sheet_id"]).strip()
    tab = cfg.get("sheet_tab", "시트1")
    ics_sheet_id = (os.environ.get("ICS_SHEET_ID") or cfg.get("ics_sheet_id", "")).strip()
    ics_tab = cfg.get("ics_tab", "ics")
    state_tab = cfg.get("state_tab", "state")
    dry = os.environ.get("DRY_RUN", "") == "1"
    try:
        gate = int(os.environ.get("GATE_MINUTES", "25"))
    except ValueError:
        gate = 25
    now = datetime.datetime.now(JST)
    today = now.date()

    sa_raw = os.environ.get("GOOGLE_SA_JSON", "").strip()
    if not sa_raw:
        print("FAIL GOOGLE_SA_JSON is empty")
        return 2
    try:
        sa_info = json.loads(sa_raw)
    except Exception:
        print("FAIL GOOGLE_SA_JSON is not valid JSON")
        return 2
    if not ics_sheet_id:
        print("FAIL ICS_SHEET_ID is empty")
        return 2

    LAST_RESULT["phase"] = "auth"
    try:
        token = get_token(sa_info, SCOPE)
    except Exception as e:
        print("FAIL google auth: " + scrub(f"{type(e).__name__}: {e}"))
        return 2

    # 게이트: 마지막으로 이 스크립트가 시트를 쓴 시각이 gate분 안이면 건너뛴다(5분 크론에 얹혀 30분 간격이 되게)
    if gate > 0 and not dry:
        try:
            last = read_last_write(token, ics_sheet_id, state_tab)
            if last:
                age = (now.astimezone(datetime.timezone.utc).replace(tzinfo=None)
                       - datetime.datetime.fromisoformat(last.replace("Z", ""))).total_seconds() / 60.0
                if 0 <= age < gate:
                    LAST_RESULT.update(status="deferred", phase="gate",
                                       age_minutes=round(age, 1), gate_minutes=gate)
                    print("SKIP last write %.0f min ago (< %d min)" % (age, gate))
                    return 0
        except Exception as e:
            print("gate: state read failed, running anyway: " + scrub(type(e).__name__))

    LAST_RESULT["phase"] = "source"
    try:
        ics_map = load_ics_map(token, ics_sheet_id, ics_tab)
        if not ics_map:
            raise RuntimeError("ics sheet has no rows")
    except Exception as e:
        print("FAIL ics config read: " + scrub(f"{type(e).__name__}: {e}"))
        return 2

    LAST_RESULT["phase"] = "parse"
    try:
        rows, summary = build_rows(cfg, ics_map, today)
    except RuntimeError as e:
        print("FAIL " + scrub(e))
        return 2
    except Exception as e:
        print("FAIL build: " + scrub(f"{type(e).__name__}: {e}"))
        return 2

    print("window %(from)s ~ %(to)s (%(days)d일)" % summary["window"])
    for slug, v in summary["rooms"].items():
        print("  %s free=%d alt=%d" % (slug, v["free"], v["alt"]))

    if dry:
        LAST_RESULT.update(status="dry_run", phase="preview", rows_total=len(rows))
        print("DRY_RUN: sheet not updated (%d rows prepared)" % len(rows))
        return 0

    # Compare against the actual sheet so external edits and restored rows are not missed.
    # Failed comparisons fall back to the previous complete write, not to a guessed NO_CHANGE.
    LAST_RESULT.update(phase="compare", rows_total=len(rows))
    try:
        existing = sheets_get(token, sheet_id, "%s!A1:C%d" % (tab, len(rows)))
        if summary.get("empty_calendars"):
            affected = {room["slug"] for room in cfg["rooms"]
                        if any(name in summary["empty_calendars"]
                               for name in room_calendar_names(room, ics_map))}
            unlocked = empty_source_unblocks(rows, existing, affected, today)
            if unlocked:
                print("FAIL unverified empty iCal would unlock %d blocked future nights; keeping previous sheet" %
                      unlocked)
                return 2
        mode, spans, changed = plan_sheet_update(rows, existing)
    except Exception as e:
        if summary.get("empty_calendars"):
            print("FAIL empty iCal could not be checked against existing sheet")
            return 2
        mode, spans, changed = "full", [(0, len(rows))], len(rows)
        print("SHEET_COMPARE unavailable — full write: " + scrub(type(e).__name__))

    LAST_RESULT.update(phase="write", mode=mode, changed_rows=changed,
                       span_count=len(spans))
    try:
        if mode == "unchanged":
            print("NO_CHANGES calendar rows=%d" % len(rows))
        elif mode == "delta":
            updates = [("%s!A%d:C%d" % (tab, lo + 1, hi), rows[lo:hi])
                       for lo, hi in spans]
            res = sheets_batch_put(token, sheet_id, updates)
            print("SHEET_DELTA changed_rows=%d spans=%d updated_cells=%s" %
                  (changed, len(spans), res.get("totalUpdatedCells", "?")))
        else:
            res = sheets_put(token, sheet_id, "%s!A1:C%d" % (tab, len(rows)), rows)
            if not res.get("updatedRange"):
                raise RuntimeError("Full write acknowledgment missing")
            print("SHEET_FULL changed_rows=%d updated_cells=%s" %
                  (changed, res.get("updatedCells", "?")))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        print("FAIL sheet update: http %s %s" % (e.code, scrub(detail)))
        return 3
    except Exception as e:
        print("FAIL sheet update: " + scrub(f"{type(e).__name__}: {e}"))
        return 3

    # Google Sheets acknowledges requests before downstream users confirm data.
    # Confirm the actual cells after changed writes, without re-reading a NO_CHANGES.
    if mode != "unchanged":
        LAST_RESULT["phase"] = "readback"
        try:
            verify_calendar_write(token, sheet_id, tab, rows)
            print("CALENDAR_VERIFIED rows=%d changed_rows=%d" % (len(rows), changed))
        except Exception as e:
            print("FAIL calendar readback: " + scrub(type(e).__name__))
            return 3

    # Update the gate even when unchanged. Otherwise the next five-minute run
    # repeats every iCal fetch instead of honoring the desired ~30-minute interval.
    gate_ok = True
    try:
        sheets_put(token, ics_sheet_id, "%s!B1" % state_tab,
                   [[now.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")]])
    except Exception as e:
        gate_ok = False
        print("warn: state write failed: " + scrub(type(e).__name__))
    LAST_RESULT.update(status="verified", phase="complete", verified=True,
                       gate_ok=gate_ok, mode=mode, rows_total=len(rows),
                       changed_rows=changed, span_count=len(spans),
                       write_requests=(0 if mode == "unchanged" else 1))
    print("OK " + now.strftime("%Y-%m-%d %H:%M") + " free=" +
          json.dumps({k: v["free"] for k, v in summary["rooms"].items()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
