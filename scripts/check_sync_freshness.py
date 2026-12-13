#!/usr/bin/env python3
"""MINT Office 동기화 무소식 감시 (2026-12-13 추가, Pickle 티켓 0장).

목적
  Apps Script의 5분 `workflow_dispatch`가 멈추면(예: Google 계정 비밀번호 변경으로
  MINT 자동화 권한이 끊김) GitHub 크론 지연 때문에 대시보드가 조용히 1시간 이상 낡는다.
  이 스크립트는 `office-sync.yml`의 실행 시각을 GitHub API로 확인해
  MAX_AGE_MIN(기본 30분) 넘게 소식이 없으면 ntfy로 즉시 알린다.
  같은 경고는 ALERT_GAP_MIN(기본 60분)에 한 번만 보낸다.

환경변수
  GH_TOKEN        GitHub 토큰 (Actions의 GITHUB_TOKEN, permissions: actions: read)
  NTFY_TOPIC      ntfy 토픽 (비어 있으면 로그만 남기고 발송 생략)
  REPO            기본 senatomatoma-glitch/sena-office
  WF              기본 office-sync.yml
  MAX_AGE_MIN     기본 30
  ALERT_GAP_MIN   기본 60
  STATE_FILE      기본 .sync-guard-state.json
  FORCE=1         상태와 무관하게 테스트 경고 1회 발송
  RUNS_JSON_FILE  (테스트용) API 대신 이 파일의 실행 목록 JSON을 사용

종료코드
  0  정상(신선함 또는 경고 발송 완료)
  1  GitHub API 조회 실패 등 감시 자체가 불가능한 경우
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))
OFFICE_URL = "https://senatomatoma-glitch.github.io/sena-office/"
DASH_SCOPE = "https://script.google.com/home/projects/1j2ZZ3AaHiKlmOLhew1jIdPdFdR1urJO9RHdoMuWxMwUbbRli1yaXTN45/edit"


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def _ago_minutes(dt: datetime | None, now: datetime) -> float | None:
    """직전 시각이 몇 분 전인지. 값이 없으면 None(=무소식)."""
    if dt is None:
        return None
    return (now - dt).total_seconds() / 60.0


def _fmt_jst(dt: datetime | None) -> str:
    if dt is None:
        return "기록 없음"
    return dt.astimezone(JST).strftime("%m-%d %H:%M JST")


def _load_runs(repo: str, wf: str) -> list[dict]:
    local = os.environ.get("RUNS_JSON_FILE", "").strip()
    if local:
        with open(local, encoding="utf-8") as fh:
            payload = json.load(fh)
        if isinstance(payload, dict):
            return payload.get("workflow_runs") or []
        return payload or []

    token = os.environ.get("GH_TOKEN", "").strip()
    if not token:
        raise RuntimeError("GH_TOKEN 이 없습니다")
    url = (
        f"https://api.github.com/repos/{repo}/actions/workflows/{urllib.parse.quote(wf)}"
        f"/runs?per_page=40&exclude_pull_requests=true"
    )
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "mint-office-sync-guard",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return payload.get("workflow_runs") or []

def _latest(runs: list[dict], predicate) -> datetime | None:
    stamps = []
    for run in runs:
        if not predicate(run):
            continue
        dt = _parse(run.get("created_at"))
        if dt is not None:
            stamps.append(dt)
    return max(stamps) if stamps else None


def _read_state(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh) or {}
    except Exception:
        return {}


def _write_state(path: str, state: dict) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=2)


def _notify(topic: str, title: str, message: str, tags: str, priority: str) -> str:
    if not topic:
        return "NO_TOPIC"
    req = urllib.request.Request(
        f"https://ntfy.sh/{urllib.parse.quote(topic)}",
        data=message.encode("utf-8"),
        headers={
            "Title": title.encode("utf-8"),
            "Click": OFFICE_URL,
            "Tags": tags,
            "Priority": priority,
            "Content-Type": "text/plain; charset=utf-8",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return f"SENT {resp.status}"
    except Exception as exc:  # 알림 실패가 감시 판정을 뒤집지 않게 한다
        return f"ERR {exc}"


def _emit_output(line: str) -> None:
    print(line, flush=True)
    out = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if out:
        try:
            with open(out, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except Exception:
            pass


def _set_output(name: str, value: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT", "").strip()
    if not path:
        return
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(f"{name}={value}\n")


def main() -> int:
    repo = os.environ.get("REPO", "senatomatoma-glitch/sena-office").strip()
    wf = os.environ.get("WF", "office-sync.yml").strip()
    max_age = _env_int("MAX_AGE_MIN", 30)
    alert_gap = _env_int("ALERT_GAP_MIN", 60)
    state_file = os.environ.get("STATE_FILE", ".sync-guard-state.json").strip()
    force = os.environ.get("FORCE", "").strip() in ("1", "true", "True", "yes")
    topic = os.environ.get("NTFY_TOPIC", "").strip()

    try:
        runs = _load_runs(repo, wf)
    except Exception as exc:
        _emit_output(f"### ⚠️ 동기화 감시 실패\nGitHub API 조회 오류: `{exc}`\n")
        return 1

    now = datetime.now(timezone.utc)
    any_last = _latest(runs, lambda r: True)
    dispatch_last = _latest(runs, lambda r: r.get("event") == "workflow_dispatch")
    success_last = _latest(runs, lambda r: r.get("conclusion") == "success")

    ages = {
        "실행 전체": _ago_minutes(any_last, now),
        "5분 발사(dispatch)": _ago_minutes(dispatch_last, now),
        "마지막 성공": _ago_minutes(success_last, now),
    }

    def _over(age: float | None) -> bool:
        return age is None or age > max_age

    stale = _over(ages["실행 전체"]) or _over(ages["5분 발사(dispatch)"]) or _over(ages["마지막 성공"])

    def _label(age: float | None) -> str:
        return "기록 없음" if age is None else f"{int(age)}분 전"

    summary = " · ".join(f"{k} {_label(v)}" for k, v in ages.items())

    if not stale and not force:
        _emit_output(f"### ✅ MINT Office 동기화 정상\n{summary} (기준 {max_age}분)\n")
        print(f"GUARD_OK {summary}")
        return 0

    state = _read_state(state_file)
    try:
        last_alert = float(state.get("last_alert_epoch") or 0)
    except (TypeError, ValueError):
        last_alert = 0.0

    worst = max((v for v in ages.values() if v is not None), default=None)
    title = "⛔ MINT Office 동기화 " + (f"{int(worst)}분째 정체" if worst is not None else "소식 없음")
    body_lines = [
        summary,
        "",
        "5분 자동화(Apps Script)가 멈춘 것으로 보입니다.",
        "원인 후보: Google 계정 보안 이벤트(비밀번호 변경·계정 복구)로 MINT 자동화 권한이 끊김.",
        f"조치: MINT 자동화 편집기에서 office5Setup 실행(권한 재승인) → 5분마다 자동 재개",
        f"편집기: {DASH_SCOPE}",
    ]
    body = "\n".join(body_lines)

    if force:
        code = _notify(topic, "✅ 동기화 감시 테스트 (무시하세요)", "감시 워크플로가 정상 동작합니다. " + summary,
                       "white_check_mark", "default")
        _emit_output(f"### 🧪 감시 테스트 발송\n{code} · {summary}\n")
        print(f"GUARD_TEST {code}")
        return 0

    waited = (time.time() - last_alert) / 60.0 if last_alert else 1e9
    if waited < alert_gap:
        _emit_output(
            f"### ⛔ 동기화 지연 (알림 중복 억제)\n{summary} · 마지막 경고 {int(waited)}분 전(간격 {alert_gap}분)\n"
        )
        print(f"GUARD_STALE_QUIET {summary}")
        return 0

    code = _notify(topic, title, body, "rotating_light", "high")
    _write_state(state_file, {"last_alert_epoch": time.time(), "last_alert_jst": _fmt_jst(now), "summary": summary})
    _set_output("changed", "true")
    _emit_output(f"### ⛔ 동기화 지연 — 알림 발송 ({code})\n{summary}\n\n`{_fmt_jst(any_last)}` 기준 · 임계 {max_age}분\n")
    print(f"GUARD_ALERT {code} {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
