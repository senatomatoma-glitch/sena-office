#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""오사카(다카쓰키 인근) 현재 날씨를 받아 data/weather.json 으로 저장한다.

MINT Office 화면은 이 JSON 만 읽는다(브라우저에서 날씨 API 를 직접 부르지 않음).
키가 필요 없는 Open-Meteo 를 쓴다. 모델은 ECMWF IFS 0.25° 로 고정했는데, 기본
best_match 보다 세나님 아이폰(Apple Weather)·기상청 예보와 기온이 잘 맞는다
(2026-12-03 14:15 현재: ECMWF 15.8℃ / Apple 16℃ / best_match 13.3℃).

실행:
    python3 scripts/fetch_weather.py              # 갱신(20분 게이트 + 변화 없으면 스킵)
    python3 scripts/fetch_weather.py --force      # 무조건 다시 받아 씀
    python3 scripts/fetch_weather.py --print      # 표준출력으로만 확인(파일 안 씀)

실패하면 기존 JSON 을 그대로 두고 경고만 남긴다(마지막 값 유지). 기존 파일이
아예 없을 때만 종료코드 1.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_PATH = os.path.join(ROOT, "data", "weather.json")

JST = timezone(timedelta(hours=9))
PLACE = {"name": "오사카", "name_ja": "大阪", "lat": 34.6699, "lon": 135.4975}
MODEL = "ecmwf_ifs025"
ENDPOINT = "https://api.open-meteo.com/v1/forecast"
GATE_MINUTES = int(os.environ.get("WEATHER_GATE_MINUTES", "20"))
# The source observation typically updates less often than Office's 5m runs.
# Keep a short read gate separate from the existing 20m publication gate.
READ_GATE_MINUTES = 10

# WMO weather_code → (condition, intensity, 한국어, 日本語, icon)
WMO = {
    0: ("clear", "none", "맑음", "晴れ", "☀️"),
    1: ("clear", "none", "대체로 맑음", "晴れ", "🌤️"),
    2: ("partly", "none", "구름 조금", "晴れ時々くもり", "⛅"),
    3: ("cloudy", "none", "흐림", "くもり", "☁️"),
    45: ("fog", "none", "안개", "霧", "🌫️"),
    48: ("fog", "none", "짙은 안개", "濃霧", "🌫️"),
    51: ("drizzle", "light", "이슬비", "霧雨", "🌦️"),
    53: ("drizzle", "moderate", "이슬비", "霧雨", "🌦️"),
    55: ("drizzle", "heavy", "이슬비", "霧雨", "🌦️"),
    56: ("drizzle", "moderate", "어는 이슬비", "着氷性の霧雨", "🌧️"),
    57: ("drizzle", "heavy", "어는 이슬비", "着氷性の霧雨", "🌧️"),
    61: ("rain", "light", "약한 비", "弱い雨", "🌧️"),
    63: ("rain", "moderate", "비", "雨", "🌧️"),
    65: ("rain", "heavy", "강한 비", "強い雨", "🌧️"),
    66: ("rain", "moderate", "어는 비", "着氷性の雨", "🌧️"),
    67: ("rain", "heavy", "어는 비", "着氷性の雨", "🌧️"),
    71: ("snow", "light", "약한 눈", "弱い雪", "🌨️"),
    73: ("snow", "moderate", "눈", "雪", "🌨️"),
    75: ("snow", "heavy", "강한 눈", "強い雪", "❄️"),
    77: ("snow", "moderate", "진눈깨비", "みぞれ", "🌨️"),
    80: ("showers", "light", "소나기", "にわか雨", "🌦️"),
    81: ("showers", "moderate", "소나기", "にわか雨", "🌧️"),
    82: ("showers", "heavy", "강한 소나기", "激しいにわか雨", "🌧️"),
    85: ("snow", "moderate", "소낙눈", "にわか雪", "🌨️"),
    86: ("snow", "heavy", "강한 소낙눈", "強いにわか雪", "❄️"),
    95: ("thunder", "moderate", "뇌우", "雷雨", "⛈️"),
    96: ("thunder", "heavy", "우박 동반 뇌우", "雷雨（ひょう）", "⛈️"),
    99: ("thunder", "heavy", "우박 동반 뇌우", "雷雨（ひょう）", "⛈️"),
}

COMPASS16 = [
    "북", "북북동", "북동", "동북동", "동", "동남동", "남동", "남남동",
    "남", "남남서", "남서", "서남서", "서", "서북서", "북서", "북북서",
]


def compass16(deg) -> str:
    try:
        d = float(deg) % 360.0
    except (TypeError, ValueError):
        return ""
    return COMPASS16[int((d + 11.25) // 22.5) % 16]


def wmo(code):
    try:
        code = int(code)
    except (TypeError, ValueError):
        code = 0
    return WMO.get(code, ("clear", "none", "맑음", "晴れ", "☀️"))


def hhmm(value: str) -> str:
    """'2026-12-03T06:48' → '06:48'."""
    s = str(value or "")
    return s[11:16] if len(s) >= 16 and "T" in s else ""


def fetch_json(url: str, attempts: int = 3) -> dict:
    """Open-Meteo 는 GitHub Actions 러너에서 SSL 핸드셰이크가 가끔 끊긴다(2026-12-03 확인).
    3회까지 조용히 재시도하고, 모두 실패하면 호출부가 마지막 JSON 을 유지한다."""
    last = None
    for i in range(1, attempts + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "MINT-Office-weather/1.0"})
            with urllib.request.urlopen(req, timeout=25) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"WEATHER_RETRY {i}/{attempts} {type(e).__name__}")
            if isinstance(e, urllib.error.HTTPError) and e.code not in (429, 500, 502, 503, 504):
                raise
            if i < attempts:
                time.sleep(3 * i)
    raise last  # type: ignore[misc]


def build_url(lat: float, lon: float) -> str:
    params = {
        "latitude": f"{lat}",
        "longitude": f"{lon}",
        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,is_day,"
                   "precipitation,weather_code,cloud_cover,wind_speed_10m,wind_direction_10m",
        "daily": "temperature_2m_max,temperature_2m_min,sunrise,sunset,"
                 "precipitation_probability_max,weather_code",
        "hourly": "precipitation_probability,relative_humidity_2m",
        "timezone": "Asia/Tokyo",
        "forecast_days": "2",
        "models": MODEL,
    }
    return ENDPOINT + "?" + urllib.parse.urlencode(params)


def build_payload(raw: dict) -> dict:
    cur = raw.get("current") or {}
    daily = raw.get("daily") or {}
    hourly = raw.get("hourly") or {}

    code = cur.get("weather_code")
    cond, intensity, label_ko, label_ja, icon = wmo(code)

    def first(key):
        seq = daily.get(key) or []
        return seq[0] if seq else None

    def second(key):
        seq = daily.get(key) or []
        return seq[1] if len(seq) > 1 else None

    sunrise = hhmm(first("sunrise"))
    sunset = hhmm(first("sunset"))

    # 지금 시각(JST)을 실제 일출·일몰과 비교해 낮/밤을 정한다(고정 시각 추정 금지).
    now = datetime.now(JST)
    is_day = True
    if sunrise and sunset:
        try:
            h_now = now.hour * 60 + now.minute
            h_rise = int(sunrise[:2]) * 60 + int(sunrise[3:])
            h_set = int(sunset[:2]) * 60 + int(sunset[3:])
            is_day = h_rise <= h_now < h_set
        except ValueError:
            is_day = bool(cur.get("is_day", 1))
    else:
        is_day = bool(cur.get("is_day", 1))

    # 현재 시각의 시간당 강수확률
    precip_prob = None
    times = hourly.get("time") or []
    probs = hourly.get("precipitation_probability") or []
    stamp = str(cur.get("time") or "")[:13]
    for i, t in enumerate(times):
        if str(t)[:13] == stamp and i < len(probs):
            precip_prob = probs[i]
            break
    if precip_prob is None:
        precip_prob = first("precipitation_probability_max")

    def num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    temp_raw = num(cur.get("temperature_2m"))
    feels_raw = num(cur.get("apparent_temperature"))
    payload = {
        "schema": 1,
        "place": {**PLACE, "timezone": "Asia/Tokyo"},
        "source": {
            "provider": "open-meteo",
            "model": MODEL,
            "endpoint": ENDPOINT,
            "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)",
        },
        "updated_at": now.isoformat(timespec="seconds"),
        "updated_at_unix": int(now.timestamp()),
        "current": {
            "time": str(cur.get("time") or ""),
            "temp": round(temp_raw) if temp_raw is not None else None,
            "temp_raw": temp_raw,
            "feels": round(feels_raw) if feels_raw is not None else None,
            "humidity": int(round(num(cur.get("relative_humidity_2m")) or 0)) or None,
            "code": code,
            "condition": cond,
            "intensity": intensity,
            "label_ko": label_ko,
            "label_ja": label_ja,
            "icon": icon,
            "precip": num(cur.get("precipitation")),
            "precip_prob": int(precip_prob) if precip_prob is not None else None,
            "cloud": int(round(num(cur.get("cloud_cover")) or 0)),
            "wind_speed": round(num(cur.get("wind_speed_10m")) or 0, 1),
            "wind_dir_deg": num(cur.get("wind_direction_10m")),
            "wind_dir": compass16(cur.get("wind_direction_10m")),
            "is_day": is_day,
        },
        "today": {
            "date": str(first("time") or now.strftime("%Y-%m-%d"))[:10],
            "min": round(num(first("temperature_2m_min"))) if num(first("temperature_2m_min")) is not None else None,
            "max": round(num(first("temperature_2m_max"))) if num(first("temperature_2m_max")) is not None else None,
            "min_raw": num(first("temperature_2m_min")),
            "max_raw": num(first("temperature_2m_max")),
            "precip_prob_max": int(precip_prob) if precip_prob is not None else None,
            "sunrise": sunrise,
            "sunset": sunset,
            "code": first("weather_code"),
        },
    }

    # 내일(daily[1]) — 날씨 카드의 '오늘'과 같은 골격(날씨명·최저/최고·강수·습도·일출·일몰)으로 보여준다.
    t_code = second("weather_code")
    t_cond, t_int, t_ko, t_ja, t_icon = wmo(t_code if t_code is not None else 0)
    t_min = num(second("temperature_2m_min"))
    t_max = num(second("temperature_2m_max"))
    t_prob = second("precipitation_probability_max")
    t_sunrise = hhmm(second("sunrise"))
    t_sunset = hhmm(second("sunset"))
    # 내일 하루(00~23시) 시간별 습도의 평균. 화면에는 '습도' 칩으로 보이고 툴팁에 평균임을 밝힌다.
    t_date = str(second("time") or "")[:10]
    t_rh = hourly.get("relative_humidity_2m") or []
    t_hums = [num(v) for tt, v in zip(times, t_rh) if str(tt)[:10] == t_date and num(v) is not None]
    t_humidity = int(round(sum(t_hums) / len(t_hums))) if t_hums else None
    if t_code is not None or t_min is not None or t_max is not None:
        payload["tomorrow"] = {
            "date": t_date,
            "min": round(t_min) if t_min is not None else None,
            "max": round(t_max) if t_max is not None else None,
            "min_raw": t_min,
            "max_raw": t_max,
            "precip_prob_max": int(t_prob) if t_prob is not None else None,
            "humidity": t_humidity,
            "sunrise": t_sunrise,
            "sunset": t_sunset,
            "code": t_code,
            "condition": t_cond,
            "intensity": t_int,
            "label_ko": t_ko,
            "label_ja": t_ja,
            "icon": t_icon,
        }
    return payload


def valid_observation(payload):
    """A missing/NaN temperature or weather code must not replace good data."""
    if not isinstance(payload, dict):
        return False
    current = payload.get("current")
    if not isinstance(current, dict):
        return False
    try:
        return (math.isfinite(float(current["temp_raw"]))
                and current["code"] is not None
                and int(current["code"]) in WMO
                and bool(current["time"]))
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def fetch_payload() -> dict:
    url = build_url(PLACE["lat"], PLACE["lon"])
    try:
        payload = build_payload(fetch_json(url))
        if valid_observation(payload):
            return payload
    except Exception as exc:
        print("WEATHER_PRIMARY_UNAVAILABLE", type(exc).__name__)
    # One bounded fallback to another model; do not publish fabricated values.
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    q.pop("models", None)
    payload = build_payload(fetch_json(ENDPOINT + "?" + urllib.parse.urlencode(q, doseq=True), attempts=1))
    if not valid_observation(payload):
        raise ValueError("Weather observation missing or invalid")
    payload["source"]["model"] = "best_match"
    return payload


def recently_fetched(old, now_epoch, gate_minutes):
    if not valid_observation(old) or gate_minutes <= 0:
        return False
    try:
        age = now_epoch - float(old["updated_at_unix"])
        source_date = datetime.fromtimestamp(float(old["updated_at_unix"]), JST).date()
        return (0 <= age < min(READ_GATE_MINUTES, gate_minutes) * 60
                and source_date == datetime.fromtimestamp(now_epoch, JST).date())
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return False


def read_json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def is_worth_updating(new: dict, old: dict, gate_minutes: int) -> bool:
    """값이 그대로면 커밋을 만들지 않는다. 게이트 시간이 지났으면 갱신."""
    if not valid_observation(old):
        return True
    try:
        age = time.time() - float(old.get("updated_at_unix") or 0)
    except (TypeError, ValueError):
        return True
    if age < 0 or age >= gate_minutes * 60:
        return True
    oc = old.get("current") or {}
    nc = new.get("current") or {}
    for key in ("condition", "intensity", "temp", "is_day"):
        if oc.get(key) != nc.get(key):
            return True
    ot = old.get("today") or {}
    nt = new.get("today") or {}
    for key in ("min", "max", "sunrise", "sunset"):
        if ot.get(key) != nt.get(key):
            return True
    om = old.get("tomorrow") or {}
    nm = new.get("tomorrow") or {}
    for key in ("min", "max", "code", "precip_prob_max", "humidity", "sunrise", "sunset"):
        if om.get(key) != nm.get(key):
            return True
    return False


def write_json(path: str, payload: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def push_weather(attempts: int = 3) -> None:
    """워크플로 모드에서는 최종 게시 단계가 Office·날씨를 함께 커밋한다.

    SYNC_PUBLISH_MODE=workflow가 없는 기존 독립 GitHub Actions 실행에 한해서만
    아래 직접 커밋·push 경로를 유지한다. 로컬 실행은 파일 생성만 한다.
    """
    # The repaired workflow publishes Office data and weather in one commit.
    # Keep the legacy standalone path available outside that workflow.
    if os.environ.get("SYNC_PUBLISH_MODE") == "workflow":
        print("WEATHER_PUBLISH deferred_to_workflow")
        return
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    if not os.path.isdir(os.path.join(ROOT, ".git")):
        print("[push] git 체크아웃 없음 — 건너뜀")
        return
    _git("config", "user.name", "github-actions[bot]")
    _git("config", "user.email", "github-actions[bot]@users.noreply.github.com")
    if _git("add", "data/weather.json").returncode != 0:
        print("[push] git add 실패")
        return
    if _git("diff", "--cached", "--quiet").returncode == 0:
        print("[push] weather.json 변화 없음 — push 생략")
        return
    r = _git("commit", "-m", "Update weather.json")
    if r.returncode != 0:
        print(f"[push] commit 실패: {r.stderr.strip()[:300]}")
        return
    # 사무실 동기화가 index.html 을 방금 다시 썼으면(아직 커밋 전) 작업트리가 더러워
    # pull --rebase 가 거부된다. 그때는 커밋만 해두고 push 는 워크플로 마지막 단계에 맡긴다
    # (그 단계가 index.html 과 함께 한 번에 올린다).
    dirty = [l for l in (_git("status", "--porcelain").stdout or "").splitlines() if l.strip()]
    if dirty:
        print("[push] 작업트리에 다른 변경 %d건 — push 는 워크플로 마지막 단계에 위임" % len(dirty))
        return
    for i in range(1, attempts + 1):
        r = _git("pull", "--rebase", "origin", "main")
        if r.returncode != 0:
            print(f"[push] pull --rebase 실패(시도 {i}): {r.stderr.strip()[:300]}")
            _git("rebase", "--abort")
            time.sleep(3)
            continue
        r = _git("push", "origin", "main")
        if r.returncode == 0:
            print(f"[push] weather.json push 완료(시도 {i})")
            return
        print(f"[push] push 거부(시도 {i}): {r.stderr.strip().splitlines()[:3]}")
        time.sleep(5)
    print("[push] weather.json push 실패 — 다음 실행에서 재시도")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    force = "--force" in argv
    dry = "--print" in argv
    out_path = OUT_PATH

    old = read_json(out_path)
    if not force and not dry and recently_fetched(old, time.time(), GATE_MINUTES):
        print("WEATHER_SKIP recent_valid_observation")
        return 0
    try:
        payload = fetch_payload()
    except Exception as e:  # 네트워크·파싱 실패 → 마지막 값 유지
        print(f"WEATHER_FETCH_FAILED {type(e).__name__}")
        if dry:
            return 1
        if valid_observation(old):
            print("WEATHER_KEEP_LAST updated_at=%s" % old.get("updated_at"))
            return 0
        return 1

    cur = payload["current"]
    tmr = payload.get("tomorrow") or {}
    print(
        "WEATHER %s %s(%s) %s℃ min%s/max%s rain%s%% hum%s%% wind %s %skm/h sun %s-%s day=%s | tomorrow %s(%s) min%s/max%s rain%s%% hum%s%% sun %s-%s"
        % (
            payload["updated_at"], cur["label_ko"], cur["condition"],
            cur["temp"], payload["today"]["min"], payload["today"]["max"],
            cur["precip_prob"], cur["humidity"], cur["wind_dir"], cur["wind_speed"],
            payload["today"]["sunrise"], payload["today"]["sunset"], cur["is_day"],
            tmr.get("label_ko", "-"), tmr.get("code"), tmr.get("min"), tmr.get("max"), tmr.get("precip_prob_max"),
            tmr.get("humidity"), tmr.get("sunrise"), tmr.get("sunset"),
        )
    )

    if dry:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if not force and not is_worth_updating(payload, old, GATE_MINUTES):
        # 게이트 안이고 값도 그대로면 파일을 건드리지 않는다(불필요한 커밋 방지).
        print("WEATHER_SKIP unchanged")
        return 0

    write_json(out_path, payload)
    print("WEATHER_WRITTEN %s" % out_path)
    push_weather()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

