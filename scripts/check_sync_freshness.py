#!/usr/bin/env python3
"""MINT Office 동기화 무소식 감시 (2026-12-13 추가, Pickle 티켓 0장).

목적
  Apps Script의 5분 `workflow_dispatch`가 멈추면(예: Google 계정 비밀번호 변경으로
  MINT 자동화 권한이 끊김) GitHub 크론 지연 때문에 대시보드가 조용히 1시간 이상 낡는다.
  이 스크립트는 `office-sync.yml`의 실행 시각을 GitHub API로 확인해
  MAX_AGE_MIN(기본 30분) 넘게 소식이 없으면 ntfy로 즉시 알린다.
  같은 이상은 복구되거나 새 이상 유형이 추가될 때만 다시 알린다.
  예약된 Guard 또는 같은 저장소 main의 Secret 성공 시 450초 이상 공백을 확인한다.
  지연 요청이 하나라면 실제 작업이 배정되지 않았음을 두 번 확인해야 보완 실행한다.

환경변수
  GH_TOKEN        GitHub 토큰 (조회 actions: read, 보완 실행 actions: write)
  OFFICE_RECOVERY_ONLY=1  추가 예약·Secret 완료 시 알림·상태 변경 없이 Office만 점검
  NTFY_TOPIC      ntfy 토픽 (비어 있으면 로그만 남기고 발송 생략)
  REPO            기본 senatomatoma-glitch/sena-office
  WF              기본 office-sync.yml
  MAX_AGE_MIN     기본 30
  SECRET_MAX_AGE_MIN  Secret Sync 마지막 성공 완료 경보 기준(기본 60분). 최근 3회 완료가 모두 실패여도 즉시 경보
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
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))
OFFICE_WORKFLOW = "office-sync.yml"
OFFICE_PATH = ".github/workflows/office-sync.yml"
SECRET_WORKFLOW = "secret-sync.yml"
SECRET_PATH = ".github/workflows/secret-sync.yml"
SECRET_MAX_AGE_MIN = 60      # Secret 성공 완료가 이보다 오래되면 경보(정상 간격은 약 25분)
SECRET_FAIL_STREAK = 3       # 최근 완료 실행이 모두 실패면 즉시 경보
OFFICE_GAP_SECONDS = 450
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
        stamp = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return stamp if stamp.tzinfo is not None else None
    except (ValueError, TypeError, AttributeError):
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
    if wf == OFFICE_WORKFLOW:
        url += "&branch=main"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "mint-office-sync-guard",
        },
    )
    if wf == OFFICE_WORKFLOW:
        req.add_header("Cache-Control", "no-cache")
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if wf != OFFICE_WORKFLOW:
        return payload.get("workflow_runs") or []
    runs = payload.get("workflow_runs")
    count = payload.get("total_count")
    # History is intentionally bounded. A separate full live-status scan below
    # catches older active publishers outside the newest 40 runs.
    if (type(count) is not int or not isinstance(runs, list) or len(runs) != min(count, 40)
            or any(r.get("head_branch") != "main" for r in runs)):
        raise RuntimeError("invalid or incomplete Office run list")
    return runs


def _is_bot_dispatch(run: dict) -> bool:
    return (run.get("event") == "workflow_dispatch" and
            (run.get("actor") or {}).get("login") == "github-actions[bot]")


def office_recovery_plan(runs: list[dict], now: datetime) -> str:
    """Only a known gap qualifies. Completion timestamps and requests have separate gates."""
    main_runs = [r for r in runs if r.get("head_branch") == "main"]
    if not main_runs:
        return "unknown_history"
    # Unknown statuses and queued, requested, waiting or active jobs all block dispatch.
    if any(r.get("status") != "completed" for r in main_runs):
        return "active_or_pending"
    latest_success = None
    latest_request = None
    for run in main_runs:
        created, finished = _parse(run.get("created_at")), _parse(run.get("updated_at"))
        if not run.get("conclusion") or not created or not finished or not created <= finished <= now:
            return "unknown_history"
        latest_request = max(latest_request or created, created)
        if run["conclusion"] == "success":
            latest_success = max(latest_success or finished, finished)
        elif _is_bot_dispatch(run) and (now - finished).total_seconds() < 1800:
            # A failing recovery must not trigger a chain of retries.
            return "failed_recovery_cooldown"
    if latest_success is None:
        return "unknown_history"
    if (now - latest_success).total_seconds() < OFFICE_GAP_SECONDS:
        return "fresh"
    if (now - latest_request).total_seconds() < OFFICE_GAP_SECONDS:
        return "recent_request"
    return "dispatch"


def _recovery_target(repo, runs, now):
    """Return a provisional plan and the sole jobless candidate ID, if any."""
    plan = office_recovery_plan(runs, now)
    unfinished = [r for r in runs if r.get("status") != "completed"]
    if plan != "active_or_pending" or len(unfinished) != 1:
        return plan, None
    run = unfinished[0]
    created, updated = _parse(run.get("created_at")), _parse(run.get("updated_at"))
    # Workflow run_started_at can precede job allocation by tens of minutes.
    # Reject holds, retries, bot requests and changes in the last 450 seconds.
    if (run.get("status") not in {"requested", "queued", "in_progress"}
            or run.get("event") not in {"workflow_dispatch", "schedule"}
            or run.get("path") != OFFICE_PATH or run.get("head_branch") != "main"
            or (run.get("head_repository") or {}).get("full_name") != repo
            or not (run.get("actor") or {}).get("login") or _is_bot_dispatch(run)
            or type(run.get("id")) is not int or run["id"] <= 0
            or run.get("run_attempt") != 1 or run.get("conclusion") is not None
            or not created or not updated or not created <= updated <= now
            or (now - updated).total_seconds() < OFFICE_GAP_SECONDS):
        return plan, None
    others = [r for r in runs if r is not run]
    # Any newer completion, including a previous fallback, retires this candidate.
    if (office_recovery_plan(others, now) != "dispatch"
            or any(_parse(r["updated_at"]) >= created for r in others)):
        return plan, None
    return "dispatch", run["id"]


def _actions_get(repo, headers, path):
    url = f"https://api.github.com/repos/{repo}/actions/{path}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=10) as resp:
        if resp.status != 200:
            raise RuntimeError("unverified_actions_response")
        return json.load(resp)


def _no_jobs(repo, headers, run_id):
    # An allocated but still queued job also vetoes a duplicate.
    data = _actions_get(repo, headers, f"runs/{run_id}/jobs?filter=all&per_page=1")
    return (type(data.get("total_count")) is int and data["total_count"] == 0
            and data.get("jobs") == [])


def _publishers_clear(repo, headers, candidate):
    """Check all open statuses across both publishers, including older requests."""
    seen = []
    for status in ("requested", "waiting", "pending", "queued", "in_progress"):
        data = _actions_get(repo, headers, f"runs?status={status}&per_page=100&exclude_pull_requests=true")
        rows = data.get("workflow_runs")
        if (type(data.get("total_count")) is not int or not isinstance(rows, list)
                or len(rows) != data["total_count"]):
            return False
        for run in rows:
            if not run.get("path") or run.get("status") != status:
                return False
            if run["path"] == SECRET_PATH:
                return False
            if run["path"] == OFFICE_PATH:
                if not candidate or run.get("id") != candidate or status in {"waiting", "pending"}:
                    return False
                seen.append(candidate)
    return seen == ([candidate] if candidate else [])


def _recover_office(repo: str, runs: list[dict], now: datetime) -> int:
    """Recheck before a single POST. A timeout is ambiguous, so never retry the POST."""
    try:
        plan, candidate = _recovery_target(repo, runs, now)
        if plan == "dispatch":
            url = f"https://api.github.com/repos/{repo}/actions/workflows/{OFFICE_WORKFLOW}"
            headers = {"Authorization": "Bearer " + os.environ["GH_TOKEN"],
                       "Accept": "application/vnd.github+json", "Content-Type": "application/json",
                       "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "mint-office-sync-guard",
                       "Cache-Control": "no-cache"}
            workflow = _actions_get(repo, headers, "workflows/" + OFFICE_WORKFLOW)
            if workflow.get("state") != "active":
                plan = "disabled_or_unknown"
            elif candidate and not _no_jobs(repo, headers, candidate):
                plan = "job_present_or_unknown"
            elif not _publishers_clear(repo, headers, candidate):
                plan = "publisher_busy_or_unknown"
            else:
                current = _load_runs(repo, OFFICE_WORKFLOW)
                plan, confirmed = _recovery_target(repo, current, datetime.now(timezone.utc))
                if plan == "dispatch" and confirmed != candidate:
                    plan = "request_changed"
                elif plan == "dispatch" and candidate and not _no_jobs(repo, headers, candidate):
                    plan = "job_present_or_unknown"
        if plan == "dispatch":
            req = urllib.request.Request(url + "/dispatches", data=b'{"ref":"main"}',
                                         headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=20) as resp:
                if resp.status not in (200, 201, 204):
                    raise RuntimeError("dispatch_not_accepted")
            plan = "requested_completion_unverified" + (f" jobless_run={candidate}" if candidate else "")
        _emit_output("OFFICE_RECOVERY " + plan.upper())
        return 0
    except Exception as exc:
        _emit_output("OFFICE_RECOVERY API_ERROR " + type(exc).__name__)
        return 1


def _latest(runs: list[dict], predicate, timestamp: str = "created_at") -> datetime | None:
    stamps = []
    for run in runs:
        if not predicate(run):
            continue
        dt = _parse(run.get(timestamp))
        if dt is not None:
            stamps.append(dt)
    return max(stamps) if stamps else None


REASON_LABELS = {
    "run": "새 실행 요청 없음",
    "dispatch": "5분 자동 실행 요청 지연",
    "success": "성공 완료 기록 지연",
    "secret_success": "Secret Sync 성공 완료 기록 지연",
    "secret_streak": "Secret Sync 연속 실패",
}


def _secret_stale_reasons(runs: list[dict], now: datetime, max_age_min: int = SECRET_MAX_AGE_MIN,
                          streak: int = SECRET_FAIL_STREAK) -> set[str]:
    """Secret Sync 가 조용히 멈춘 상태(장기간 성공 없음·연속 실패)를 경보 사유로 돌려준다.

    Office 감시와 같은 저장소·알림 경로를 쓰며, main 브랜치의 완료 실행만 본다.
    """
    main_runs = [r for r in runs if isinstance(r, dict) and r.get("head_branch", "main") == "main"]
    if not main_runs:
        return set()  # 실행 기록 자체가 없으면 판단 보류(오탐 방지)
    completed = [r for r in main_runs if r.get("status") == "completed" and r.get("conclusion")]
    reasons: set[str] = set()
    success_last = _latest(completed, lambda r: r.get("conclusion") == "success", "updated_at")
    age = _ago_minutes(success_last, now)
    if age is None or age >= max_age_min:
        reasons.add("secret_success")
    finished = sorted(completed, key=lambda r: _parse(r.get("updated_at")) or now, reverse=True)
    recent = finished[:streak]
    if len(recent) == streak and all(r.get("conclusion") != "success" for r in recent):
        reasons.add("secret_streak")
    return reasons


def _secret_summary(runs: list[dict], now: datetime) -> str:
    main_runs = [r for r in runs if isinstance(r, dict) and r.get("head_branch", "main") == "main"]
    completed = [r for r in main_runs if r.get("status") == "completed" and r.get("conclusion")]
    success_last = _latest(completed, lambda r: r.get("conclusion") == "success", "updated_at")
    finished = sorted(completed, key=lambda r: _parse(r.get("updated_at")) or now, reverse=True)
    age = _ago_minutes(success_last, now)
    tail = ", ".join(str(r.get("conclusion")) for r in finished[:SECRET_FAIL_STREAK]) or "기록 없음"
    return f"마지막 Secret 성공 {_fmt_jst(success_last)} ({'기록 없음' if age is None else f'{max(0, int(age))}분 전'}) · 최근 {SECRET_FAIL_STREAK}회: {tail}"


def _stale_reasons(ages: dict, max_age: int) -> set[str]:
    return {key for key, age in ages.items()
            if age is None or age >= max_age}


def _alerted_reasons(state: dict) -> set[str]:
    if not isinstance(state, dict):
        return set()
    saved = state.get("alerted_reasons")
    if not isinstance(saved, list):
        return set()
    return {key for key in REASON_LABELS if key in saved}


def _save_alerted(path: str, reasons: set[str], now: datetime) -> None:
    _write_state(path, {"alerted_reasons": sorted(reasons), "checked_at": now.isoformat()})
    _set_output("changed", "true")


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


def _trusted_secret_wakeup(repo):
    if os.environ.get("GITHUB_EVENT_NAME") != "workflow_run" or os.environ.get("OFFICE_RECOVERY_ONLY") != "1":
        return False
    try:
        with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as fh:
            event = json.load(fh)
        run = event["workflow_run"]
        return (event["action"] == "completed" and run["status"] == "completed"
                and run["conclusion"] == "success" and run["path"] == SECRET_PATH
                and run["name"] == "Secret Sync (5m)" and run["head_branch"] == "main"
                and run["head_repository"]["full_name"] == repo)
    except (KeyError, TypeError, ValueError, OSError):
        return False


def main() -> int:
    repo = os.environ.get("REPO", "senatomatoma-glitch/sena-office").strip()
    wf = os.environ.get("WF", OFFICE_WORKFLOW).strip()
    max_age = _env_int("MAX_AGE_MIN", 30)
    state_file = os.environ.get("STATE_FILE", ".sync-guard-state.json").strip()
    force = os.environ.get("FORCE", "").strip() in ("1", "true", "True", "yes")
    topic = os.environ.get("NTFY_TOPIC", "").strip()

    try:
        runs = _load_runs(repo, wf)
    except Exception as exc:
        _emit_output(f"### ⚠️ 동기화 감시 실패\nGitHub API 조회 오류: `{exc}`\n")
        return 1

    now = datetime.now(timezone.utc)
    # Office completion events must never redispatch Office.
    recovery_status = 0
    if (not force and not os.environ.get("RUNS_JSON_FILE") and wf == OFFICE_WORKFLOW
            and (os.environ.get("GITHUB_EVENT_NAME") == "schedule" or _trusted_secret_wakeup(repo))
            and repo == os.environ.get("GITHUB_REPOSITORY")
            and os.environ.get("GITHUB_REF") == "refs/heads/main"):
        recovery_status = _recover_office(repo, runs, now)
    if os.environ.get("OFFICE_RECOVERY_ONLY") == "1":
        return recovery_status
    any_last = _latest(runs, lambda r: True)
    # Bot fallback is not evidence that the external 5-minute trigger is healthy.
    dispatch_last = _latest(runs, lambda r: r.get("event") == "workflow_dispatch"
                            and not _is_bot_dispatch(r))
    # REST updated_at is the completion/update time, not the request time.
    success_last = _latest(runs, lambda r: r.get("conclusion") == "success"
                           and r.get("status") == "completed", "updated_at")

    ages = {
        "run": _ago_minutes(any_last, now),
        "dispatch": _ago_minutes(dispatch_last, now),
        "success": _ago_minutes(success_last, now),
    }
    active = _stale_reasons(ages, max_age)

    def _label(age: float | None) -> str:
        return "기록 없음" if age is None else f"{max(0, int(age))}분 전"

    labels = {"run": "실행 요청", "dispatch": "5분 실행 요청", "success": "성공 완료"}
    summary = " · ".join(f"{labels[k]} {_label(v)}" for k, v in ages.items())

    if force:
        code = _notify(topic, "✅ 동기화 감시 테스트 (무시하세요)", "감시 워크플로가 정상 동작합니다. " + summary,
                       "white_check_mark", "default")
        _emit_output(f"### 🧪 감시 테스트 발송\n{code} · {summary}\n")
        print(f"GUARD_TEST {code}")
        return 0

    alerted = _alerted_reasons(_read_state(state_file))

    # Secret Sync 가 조용히 멈춘 경우(성공 기록 장기 없음·연속 실패)도 같은 알림 경로로 알린다.
    secret_runs = None
    secret_reasons: set[str] = set()
    if not force:
        try:
            secret_runs = _load_runs(repo, SECRET_WORKFLOW)
            secret_reasons = _secret_stale_reasons(
                secret_runs, now, _env_int("SECRET_MAX_AGE_MIN", SECRET_MAX_AGE_MIN))
        except Exception as exc:  # Secret 조회 실패가 Office 감시를 막지 않는다
            _emit_output("SECRET_GUARD_LOOKUP_ERROR " + type(exc).__name__)
    active = active | secret_reasons
    # Persist silent recovery so a later recurrence can be reported.
    retained = alerted & active
    if not active:
        if retained != alerted:
            _save_alerted(state_file, retained, now)
        _emit_output(f"### ✅ MINT Office 실행 기록 정상\n{summary} (기준 {max_age}분)\n")
        print(f"GUARD_OK {summary}")
        return recovery_status

    new = active - alerted
    if not new:
        if retained != alerted:
            _save_alerted(state_file, retained, now)
        _emit_output(f"### ⚠️ 기존 실행 지연 유지 (중복 알림 억제)\n{summary}\n")
        print(f"GUARD_STALE_QUIET {summary}")
        return recovery_status

    # A missing dispatch route is not a stale successful workflow.
    dispatch_only = active == {"dispatch"}
    secret_only = bool(active) and active <= {"secret_success", "secret_streak"}
    secret_note = _secret_summary(secret_runs, now) if secret_reasons and secret_runs is not None else None
    title = ("⚠️ MINT Office 5분 자동 실행 경로 확인 필요" if dispatch_only
             else "⛔ Secret Sync 갱신 정지 — 수집 실패 확인 필요" if secret_only
             else "⛔ MINT Office 실행 기록 지연")
    body_lines = [
        secret_note if secret_only else summary,
        "신규 이상: " + ", ".join(REASON_LABELS[k] for k in sorted(new)),
        "기준: " + str(max_age) + "분",
        "",
    ]
    if secret_note and not secret_only:
        body_lines.append(secret_note)
    if secret_reasons:
        body_lines.append("Secret Sync 는 실패 실행을 게시하지 않고 이전 게시본을 유지합니다. "
                          "실행 로그의 SECRET_COLLECTION·SECRET_TRANSPORT(예: reader_http_401)를 확인하세요.")
    if dispatch_only:
        body_lines.append("최근 성공 완료 기록은 있습니다. 자동 실행 요청 경로를 점검하세요.")
    else:
        body_lines.append("실행 기록 기준 경보입니다. 원본 조회·배포·화면 일치는 별도 확인이 필요합니다.")
    if "dispatch" in active:
        body_lines.extend([
            "Apps Script 트리거 실행 이력과 권한을 확인하세요. 원인은 아직 확정되지 않았습니다.",
            f"편집기: {DASH_SCOPE}",
        ])
    body = "\n".join(body_lines)
    code = _notify(topic, title, body, "warning" if dispatch_only else "rotating_light",
                   "default" if dispatch_only else "high")
    # Failed notifications must not suppress future delivery attempts.
    if code.startswith("SENT 2"):
        retained |= active
    if retained != alerted:
        _save_alerted(state_file, retained, now)
    _emit_output(f"### ⚠️ 실행 기록 지연 — 알림 결과 ({code})\n{summary}\n\n`{_fmt_jst(any_last)}` 기준 · 임계 {max_age}분\n")
    print(f"GUARD_ALERT {code} {summary}")
    return recovery_status


if __name__ == "__main__":
    sys.exit(main())
