#!/usr/bin/env python3
"""Nook 예약가능일 — 에어비앤비 iCal 5개(+805 보조 1개) → 구글시트 'Nook 예약가능일' 갱신.

`blog-availability/refresh.py`의 핵심 로직을 GitHub Actions에서 그대로 돌도록 옮긴 것.
- iCal 주소(.ics)는 공개 저장소에 넣지 않는다. Google Drive의 비공개 JSON(서비스 계정만 읽기)에서 받는다.
- 시트에는 `room,date,blocked` 를 5개 방 × 창(이번 달 1일~다다음 달 말일) 순서로 쓰고, 700행까지 빈 줄로 메운다.
  blocked = 0 기본 리스팅으로 예약 가능 / 1 어느 리스팅으로도 불가(지난 날 포함) / 2 기본은 막혔고 보조(805(2))만 빈 날

환경변수
  GOOGLE_SA_JSON       서비스 계정 키 JSON (Secrets) — 필수
  ICS_CONFIG_FILE_ID   ics 주소 JSON의 Drive 파일 ID (기본: config/nook_listings.json 값)
  SHEET_ID             대상 스프레드시트 ID (기본: config 값)
  GATE_MINUTES         마지막 시트 변경 후 이 분이 지나지 않았으면 건너뜀 (기본 25, 0=게이트 없음)
  DRY_RUN=1            시트에 쓰지 않고 계산 결과만 출력

종료코드: 0 정상 / 2 ics 취득·파싱 또는 설정 실패(시트는 건드리지 않음) / 3 시트 쓰기 실패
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
SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.readonly"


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


def drive_modified(token: str, file_id: str):
    """파일의 마지막 수정 시각(UTC aware). 실패하면 None."""
    url = (f"https://www.googleapis.com/drive/v3/files/{urllib.parse.quote(file_id)}"
           "?fields=modifiedTime")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = json.loads(resp.read().decode("utf-8")).get("modifiedTime", "")
    if not raw:
        return None
    return datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))


def drive_get_json(token: str, file_id: str) -> dict:
    url = f"https://www.googleapis.com/drive/v3/files/{urllib.parse.quote(file_id)}?alt=media"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_ics(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=45) as resp:
        code = resp.getcode()
        body = resp.read().decode("utf-8", "replace")
    if code != 200:
        raise RuntimeError("http %s" % code)
    if "BEGIN:VCALENDAR" not in body:
        raise RuntimeError("not an ics (no BEGIN:VCALENDAR)")
    return body


def parse_ics(raw: str):
    """모든 VEVENT는 '그 날짜는 예약 불가'. (start, end_exclusive) 목록."""
    raw = re.sub(r"\r?\n[ \t]", "", raw)  # 줄 접기 해제
    spans = []
    for block in raw.split("BEGIN:VEVENT")[1:]:
        body = block.split("END:VEVENT")[0]
        ds = re.search(r"DTSTART(?:;VALUE=DATE|;TZID=[^:;]+)?[^:]*:(\d{8})", body)
        de = re.search(r"DTEND(?:;VALUE=DATE|;TZID=[^:;]+)?[^:]*:(\d{8})", body)
        if not ds:
            continue

        def d(y):
            return datetime.date(int(y[:4]), int(y[4:6]), int(y[6:]))
        start = d(ds.group(1))
        end = d(de.group(1)) if de else start + datetime.timedelta(days=1)
        if end <= start:
            end = start + datetime.timedelta(days=1)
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


def build_rows(cfg: dict, ics_map: dict, today: datetime.date):
    """시트에 쓸 행들 + 요약. 실패는 RuntimeError(설정/ics)."""
    months = int(cfg.get("months_shown", 3))
    start, end = window_of(today, months)
    dates = [start + datetime.timedelta(days=i) for i in range((end - start).days + 1)]
    rows = [["room", "date", "blocked"]]
    summary = {"window": {"from": start.isoformat(), "to": end.isoformat(), "days": len(dates)},
               "today": today.isoformat(), "rooms": {}}
    for room in cfg["rooms"]:
        cal_names = [room["room"]] + list(room.get("extra_calendars") or [])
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
                raise RuntimeError("ics has no VEVENT %r" % cname)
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


def put_values(token: str, sheet_id: str, tab: str, rows: list) -> dict:
    rng = "%s!A1:C%d" % (tab, len(rows))
    url = ("https://sheets.googleapis.com/v4/spreadsheets/%s/values/%s"
           % (urllib.parse.quote(sheet_id), urllib.parse.quote(rng, safe="!:")))
    body = json.dumps({"range": rng, "majorDimension": "ROWS", "values": rows}).encode("utf-8")
    req = urllib.request.Request(
        url + "?valueInputOption=RAW", data=body, method="PUT",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    cfg_path = os.path.join(BASE, "config/nook_listings.json")
    with open(cfg_path, encoding="utf-8") as f:
        cfg = json.load(f)
    sheet_id = (os.environ.get("SHEET_ID") or cfg["sheet_id"]).strip()
    tab = cfg.get("sheet_tab", "시트1")
    file_id = (os.environ.get("ICS_CONFIG_FILE_ID") or cfg.get("ics_config_file_id", "")).strip()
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
    if not file_id:
        print("FAIL ICS_CONFIG_FILE_ID is empty")
        return 2

    try:
        token = get_token(sa_info, SHEETS_SCOPE + " " + DRIVE_SCOPE)
    except Exception as e:
        print("FAIL google auth: " + scrub(f"{type(e).__name__}: {e}"))
        return 2

    # 게이트: 다른 실행(예: 사무실 동기화 5분 크론)이 방금 시트를 썼으면 이번은 건너뛴다
    if gate > 0 and not dry:
        try:
            mod = drive_modified(token, sheet_id)
        except Exception as e:
            mod = None
            print("gate: modifiedTime read failed, running anyway: " + scrub(type(e).__name__))
        if mod is not None:
            age = (datetime.datetime.now(datetime.timezone.utc) - mod).total_seconds() / 60.0
            if age < gate:
                print("SKIP sheet was updated %.0f min ago (< %d min)" % (age, gate))
                return 0

    try:
        secret_cfg = drive_get_json(token, file_id)
        ics_map = {k: v for k, v in (secret_cfg.get("ics") or {}).items() if isinstance(v, str)}
    except Exception as e:
        print("FAIL ics config download: " + scrub(f"{type(e).__name__}: {e}"))
        return 2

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
        print("DRY_RUN: sheet not updated (%d rows prepared)" % len(rows))
        return 0

    try:
        res = put_values(token, sheet_id, tab, rows)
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

    print("sheet: %s updated %s cells" % (res.get("updatedRange", "?"), res.get("updatedCells", "?")))
    print("OK " + now.strftime("%Y-%m-%d %H:%M") + " free=" +
          json.dumps({k: v["free"] for k, v in summary["rooms"].items()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
