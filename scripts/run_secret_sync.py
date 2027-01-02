#!/usr/bin/env python3
import os, sys, json, base64, subprocess, time
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

JST = timezone(timedelta(hours=9))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "work"))
import secret_build_cards as sbc
import secret_fetch as sfc
import secret_sync_cache as sync_cache

ENC_PATH = os.path.join(ROOT, "secret_enc.json")
WEEK_CACHE = os.path.join(ROOT, "work", "secret_week_cache.json")
MONTHLY_STATE = os.path.join(ROOT, "work", "secret_monthly.json")
MONTHLY_TTL = timedelta(hours=168)      # 마지막 갱신 후 7일
MONTHLY_REFRESH_HOUR = 4                # 월요일 04:00 JST 이후 이번 주 미갱신이면 갱신


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def push_secret_enc(attempts=3):
    """워크플로 모드에서는 공통 게시 단계가 secret_enc.json을 커밋·push한다.

    SYNC_PUBLISH_MODE=workflow가 없는 기존 독립 GitHub Actions 실행은 이전의
    직접 게시 경로를 유지한다. 로컬 실행은 생성된 파일만 남긴다.
    """
    # Workflow mode gives the shared publisher sole ownership of commit/push.
    if os.environ.get("SYNC_PUBLISH_MODE") == "workflow":
        print("SECRET_PUBLISH deferred_to_workflow")
        return
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    if not os.path.isdir(os.path.join(ROOT, ".git")):
        print("[push] git 체크아웃 없음 — 건너뜀")
        return
    _git("config", "user.name", "github-actions[bot]")
    _git("config", "user.email", "github-actions[bot]@users.noreply.github.com")
    if _git("add", "secret_enc.json").returncode != 0:
        print("[push] git add 실패 — 워크플로 마지막 단계에 맡긴다")
        return
    if _git("diff", "--cached", "--quiet").returncode == 0:
        print("[push] secret_enc.json 변화 없음 — push 생략")
        return
    r = _git("commit", "-m", "Update secret_enc.json")
    if r.returncode != 0:
        print(f"[push] commit 실패: {r.stderr.strip()[:300]}")
        return
    for i in range(1, attempts + 1):
        r = _git("pull", "--rebase", "origin", "main")
        if r.returncode != 0:
            print(f"[push] pull --rebase 실패(시도 {i}): {r.stderr.strip()[:500]}")
            _git("rebase", "--abort")
            break
        r = _git("push", "origin", "main")
        if r.returncode == 0:
            print(f"[push] secret_enc.json push 완료(시도 {i})")
            return
        print(f"[push] push 거부(시도 {i}): {r.stderr.strip().splitlines()[:3]}")
        time.sleep(5)
    # 커밋만 남기고 넘기면 워크플로 마지막 단계가 '변화 없음'으로 통과해 데이터가 조용히 사라진다.
    # 실패는 실패로 드러내고 다음 5분 실행이 다시 긁게 한다.
    raise SystemExit("[push] secret_enc.json push 실패 — 다음 실행에서 재시도")


def _read_old_payload(pin):
    try:
        with open(ENC_PATH, encoding="utf-8") as handle:
            e = json.load(handle)
        key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32,
                         salt=base64.b64decode(e["s"]), iterations=100000).derive(pin.encode("utf-8"))
        pt = AESGCM(key).decrypt(base64.b64decode(e["i"]), base64.b64decode(e["c"]), None)
        payload = json.loads(pt)
        if not isinstance(payload, dict):
            raise ValueError("Invalid previous payload")
        return payload
    except Exception as ex:
        print(f"[week-cache] old payload unreadable ({type(ex).__name__}) — cold start")
        return None


def restore_week_cache(old):
    """직전 실행의 secret_enc.json 안 `_wc`(주간 스케줄 캐시)를 복원한다.
    보호된 실행 캐시가 없을 때의 이전 버전 호환 경로다.
    로컬에 이미 더 새 캐시가 있으면 그것을 살리고, 겹치는 항목은 ts 가 새것을 쓴다."""
    wc = (old or {}).get("_wc") or {}
    items = wc.get("items") if isinstance(wc, dict) else None
    if not isinstance(items, dict) or not items:
        return
    cur = {}
    try:
        with open(WEEK_CACHE, encoding="utf-8") as handle:
            d = json.load(handle)
        if isinstance(d.get("items"), dict):
            cur = d["items"]
    except Exception:
        cur = {}
    for k, v in items.items():
        if k not in cur or (v or {}).get("ts", 0) > (cur[k] or {}).get("ts", 0):
            cur[k] = v
    os.makedirs(os.path.dirname(WEEK_CACHE), exist_ok=True)
    with open(WEEK_CACHE, "w", encoding="utf-8") as handle:
        json.dump({"v": 2, "items": cur}, handle, ensure_ascii=False)
    print(f"[week-cache] restored {len(items)} entries from previous secret_enc.json")


def read_week_cache():
    try:
        import time as _t
        with open(WEEK_CACHE, encoding="utf-8") as handle:
            d = json.load(handle)
        items = d.get("items") or {}
        if not isinstance(items, dict):
            return None
        cutoff = _t.time() - 3 * 86400
        items = {k: v for k, v in items.items() if (v or {}).get("ts", 0) >= cutoff}
        return {"v": 2, "items": items}
    except Exception:
        return None


def _ts_jst(s):
    """'_monthly_shops.updated_at' 파싱 — JST 오프셋 포함/미포함 모두."""
    if not isinstance(s, str) or not s.strip():
        return None
    t = s.strip().replace("Z", "+00:00")
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"):
        try:
            dt = datetime.strptime(t, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=JST)
        except ValueError:
            continue
    return None


def restore_monthly_state(old):
    """직전 secret_enc.json payload 의 `_monthly_shops` 를 work/secret_monthly.json 으로 복원.
    보호된 실행 캐시와 함께 사용하며 더 최신인 상태를 유지한다."""
    ms = (old or {}).get("_monthly_shops")
    if not isinstance(ms, dict) or not isinstance(ms.get("shops"), list) or not ms["shops"]:
        return None
    cur = None
    try:
        with open(MONTHLY_STATE, encoding="utf-8") as handle:
            d = json.load(handle)
        if isinstance(d, dict) and isinstance(d.get("shops"), list):
            cur = d
    except Exception:
        cur = None
    a, b = _ts_jst((cur or {}).get("updated_at")), _ts_jst(ms.get("updated_at"))
    if cur and a and (b is None or a > b):
        print(f"[monthly] local state newer ({cur.get('updated_at')}) — kept")
        return cur
    os.makedirs(os.path.dirname(MONTHLY_STATE), exist_ok=True)
    with open(MONTHLY_STATE, "w", encoding="utf-8") as handle:
        json.dump(ms, handle, ensure_ascii=False, indent=1)
    print(f"[monthly] restored {len(ms['shops'])} shops from previous secret_enc.json ({ms.get('updated_at')})")
    return ms


def monthly_due(state, now):
    """월간 TOP5 갱신 시점 — ① 없음 ② 마지막 갱신 후 7일 경과 ③ 월요일 04:00 JST 이후 이번 주 미갱신."""
    ts = _ts_jst((state or {}).get("updated_at"))
    if not state or not isinstance(state.get("shops"), list) or not state["shops"] or not ts:
        return True, "no state"
    want_v = int(getattr(sfc, "MONTHLY_STATE_V", 1) or 1)
    try:
        have_v = int(state.get("v") or 1)
    except Exception:
        have_v = 1
    if have_v < want_v:
        return True, f"schema v{have_v} -> v{want_v} (인기 TOP5 + 접객 TOP3)"
    age = now - ts
    if age >= MONTHLY_TTL:
        return True, f"age {age.total_seconds() / 3600:.1f}h >= 168h"
    monday = (now - timedelta(days=now.weekday())).replace(hour=MONTHLY_REFRESH_HOUR, minute=0,
                                                          second=0, microsecond=0)
    if now >= monday and ts < monday and age >= timedelta(hours=24):
        return True, f"monday {monday:%Y-%m-%d %H:%M} JST anchor not passed"
    return False, f"fresh ({age.total_seconds() / 3600:.1f}h since {ts:%Y-%m-%d %H:%M} JST)"


def refresh_monthly(pin_state):
    """secret_fetch 의 수집기를 빌려 4지역 월간 TOP5 를 새로 긁고 상태를 저장한다."""
    state = sfc.refresh_monthly_top5(pin_state)
    if not state or not state.get("shops"):
        print("[monthly] refresh produced nothing — keeping previous state")
        return pin_state
    return state


def _set_cache_saved(saved):
    """Cache bookkeeping must never prevent the core collection/publication."""
    output = os.environ.get("GITHUB_OUTPUT")
    if not output:
        return
    try:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write("cache_saved=" + ("true" if saved else "false") + "\n")
    except Exception:
        print("SECRET_CACHE output_status=unavailable")


def missing_published_profiles(previous, live):
    """Count lost published identities only where a profile source was incomplete.

    Card selection may legitimately change, so compare the previous public union
    with all raw people collected this run, before display filters are applied.
    """
    if not isinstance(previous, dict) or not isinstance(previous.get("items"), list):
        return 0, 0
    incomplete = (live.get("meta") or {}).get("incomplete_profile_shops")
    if not isinstance(incomplete, list) or not incomplete:
        return 0, 0
    shops = {shop for shop in incomplete if isinstance(shop, str)}

    def identity(person):
        if not isinstance(person, dict) or person.get("is_shop"):
            return None
        shop, name = person.get("shop"), person.get("name")
        if not isinstance(shop, str) or not isinstance(name, str):
            return None
        name = sfc.norm_name(name)
        return (shop, name) if shop and name else None

    present = {key for person in (live.get("people") or []) if (key := identity(person))}
    missing = {key for person in previous["items"]
               if (key := identity(person)) and key[0] in shops and key not in present}
    return len(missing), len({shop for shop, name in missing})


def report_collection_quality(meta):
    """Report source coverage separately from Git publication and cache mode.

    planned = ok + failed + cooldown + deferred + unreleased.
      ok          collected (includes confirmed empty schedules; `empty` is its subset)
      failed      attempted but not usable this run (transport, parse, unconfirmed)
      cooldown    skipped: the source failed recently and is backing off (reported, not blocking)
      deferred    skipped: this run's capacity/congestion limit
      unreleased  external: the shop itself has not published shifts (phone-only, 調整中)
    The 80% publication guard compares ok against collectible targets
    (planned - unreleased - cooldown). A run where the reader rejected this
    runner's egress IP (reader_auth_blocked) holds publication outright.
    """
    quality = meta.get("collection_quality")
    if not isinstance(quality, dict):
        raise ValueError("Missing collection quality")
    state = quality["state"]
    keys = ("planned", "ok", "failed", "cooldown", "deferred", "retained", "unreleased", "empty")
    counts = {key: quality.get(key, 0) for key in keys}
    if any(type(v) is not int or v < 0 for v in counts.values()):
        raise ValueError("Invalid source counts")
    planned, ok = counts["planned"], counts["ok"]
    missing = counts["failed"] + counts["cooldown"] + counts["deferred"]
    unreleased = counts["unreleased"]
    expected = "failed" if not ok else "partial" if missing else "complete"
    if (state != expected or planned != ok + missing + unreleased
            or counts["retained"] > missing + unreleased or counts["empty"] > ok):
        raise ValueError("Inconsistent source coverage")
    # Compare integer counts, including paused and deferred tasks, before
    # writing either the published output or the good raw collection cache.
    collectible = planned - unreleased - counts["cooldown"]
    reader_blocked = bool(quality.get("reader_auth_blocked"))
    blocked = (not ok or reader_blocked
               or (collectible > 0 and 100 * ok < 80 * collectible))
    line = (f"Secret Sync collection {state} "
            + " ".join(f"{k}={v}" for k, v in counts.items()))
    if reader_blocked:
        line += " reader_auth_blocked=1"
    if blocked:
        line += " publication=blocked minimum_coverage=80%"
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        try:
            with open(summary, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            print("SECRET_QUALITY summary=unavailable")
    print(f"SECRET_COLLECT_COVERAGE ok={ok} attempted={ok + counts['failed'] + counts['deferred']} "
          f"collectible={collectible} unreleased={unreleased} cooldown={counts['cooldown']} "
          f"empty={counts['empty']}")
    if blocked:
        print("::error::" + line)
        raise SystemExit(1)
    if state == "partial":
        print("::warning::" + line)
    result = {"state": state}
    for key in keys:
        if key in quality:
            result[key] = counts[key]
    if "reader_auth_blocked" in quality:
        result["reader_auth_blocked"] = reader_blocked
    return result


def main():
    fetch_script = os.path.join(ROOT, "work", "secret_fetch.py")
    live_path = os.path.join(ROOT, "work", "secret_live.json")
    cache_path = os.path.join(ROOT, "work", "secret_cache.json")

    _set_cache_saved(False)
    pin = os.environ["SECRET_PIN"]
    cache_key = os.environ.get("SECRET_CACHE_KEY")
    fingerprint = None
    if sync_cache.validated_cache_key(cache_key) is None:
        cache_status = "disabled_missing_key" if not cache_key else "disabled_invalid_key"
    else:
        try:
            fingerprint = sync_cache.source_fingerprint(ROOT)
            cache_status = sync_cache.restore_cache(ROOT, cache_key, fingerprint)
        except Exception:
            cache_status = "unavailable"
    print(f"SECRET_CACHE restore={cache_status}")
    old = _read_old_payload(pin)
    try:
        restore_week_cache(old)
    except Exception:
        print("SECRET_CACHE legacy_week=unavailable")
    try:
        monthly_state = restore_monthly_state(old)
    except Exception:
        print("SECRET_CACHE legacy_monthly=unavailable")
        monthly_state = None
    if monthly_state is None:
        try:
            monthly_state = sfc.load_monthly_state()   # payload 못 읽어도 남아있는 로컬 상태는 살린다
        except Exception:
            monthly_state = None
    now_jst = datetime.now(JST)
    due, why = monthly_due(monthly_state, now_jst)
    if due:
        print(f"[monthly] refresh due — {why}")
        monthly_state = refresh_monthly(monthly_state) or monthly_state
    else:
        print(f"[monthly] cached — {why}")

    fetch_args = [sys.executable, fetch_script, "--max-age", "0", "--no-images", "--out", live_path]
    # Never reuse a leftover local raw file after missing/invalid keys or an
    # incomplete restore. Legacy UI weekly/monthly fallback remains available.
    if cache_status == "restored":
        fetch_args.append("--quick")
    failure_doc = sync_cache.restore_failure_cache(ROOT, cache_key, fingerprint)
    if failure_doc is not None:
        fetch_args.extend(["--failure-history", json.dumps(failure_doc, separators=(",", ":"))])
    subprocess.run(fetch_args, check=True)
    with open(live_path, encoding="utf-8") as handle:
        live = json.load(handle)
    # Only a real coverage rejection can request a later full refresh. Neither
    # the rejected collection nor its successful rows are reused as fresh data.
    blocked = False
    try:
        quality = report_collection_quality(live.get("meta") or {})
    except SystemExit:
        blocked = True
        raise
    finally:
        failure_status = sync_cache.save_failure_cache(
            ROOT, cache_key, fingerprint, live, previous=failure_doc, blocked=blocked)
        print(f"SECRET_RETRY restore={failure_doc is not None} save={failure_status}")
    raw_live = deepcopy(live)  # Card building adds display-only fields in place.
    missing_count, affected_shops = missing_published_profiles(old, raw_live)
    if missing_count:
        print(f"SECRET_QUALITY blocked missing_profiles={missing_count} affected_shops={affected_shops}")
        raise SystemExit(1)
    cache = {}
    if os.path.exists(cache_path):
        with open(cache_path, encoding="utf-8") as handle:
            cache = json.load(handle)
    now = datetime.now(JST).replace(tzinfo=None)

    sbc.SHOPS_LIVE = live.get("shops") or {}
    shops = sbc.SHOPS_LIVE
    b = sbc.build(live, cache, now)

    def person_obj(p, roles=None):
        sh_name = p.get("shop") or ""
        sh = shops.get(sh_name, {})
        img = p.get("img_url") or p.get("img") or ""
        if img.startswith("downloads/"):
            img = ""
        st = p.get("status") or sbc.status_of(p, now)
        tag = ", ".join(sorted(roles)) if roles else ("신입" if p.get("new") else "")
        if roles and "가게 순위" in roles:
            tag = sbc.ROLE_LABEL_FN["가게 순위"](p, sh)
        week = p.get("week") or []
        if not any(week):
            week = []
        return {
            "name": p.get("name") or "",
            "age": p.get("age"),
            "cup": p.get("cup") or "",
            "height": p.get("height"),
            "shop": sh_name,
            "area": sh.get("area") or "",
            "status": st,
            "today": " · ".join(filter(None, (sbc.today_text(p), p.get("last_known_note")))),
            "price": sbc.price_text(p) or (f"{sh.get('free_course','')} ¥{sh.get('price_free'):,}" if sh.get("price_free") else ""),
            "phone": sh.get("phone") or "",
            "url": p.get("url") or sh.get("official_url") or "",
            "img": img,
            "new": bool(p.get("new")),
            "registered": bool(p.get("registered")),
            "tag": tag,
            "week": week,
        }

    def shop_obj(s):
        pf = s.get("price_free")
        fc = s.get("free_course") or "120분"
        return {
            "is_shop": True,
            "name": s.get("name") or s.get("shop") or "",
            "shop": s.get("name") or s.get("shop") or "",
            "area": s.get("area") or "",
            "status": "🆓",
            "today": s.get("hours") or "",
            "price": f"{fc} ¥{pf:,}" if pf else "",
            "phone": s.get("phone") or "",
            "url": s.get("official_url") or s.get("url") or "",
            "img": s.get("logo_url") or "",
            "tag": sbc.home_badge(s.get("name") or "", s) or "",
        }

    def ord_key(p):
        """카드 안 순서: 🟢 → 🟡 → 📅 → ⚪ → ❔ (출근시간·다음 출근일 빠른 순)."""
        return sbc.display_order(p, now)

    c1 = sorted((b.get("card1") or []), key=lambda pr: ord_key(pr[0]))
    c2_people = sorted((b.get("reps2") or []), key=ord_key)
    c3 = sorted((b.get("card3") or []), key=ord_key)
    c4 = sorted((b.get("card4") or []), key=ord_key)
    c5 = sorted((b.get("card5") or []), key=ord_key)
    c6 = sorted((b.get("card6") or []), key=ord_key)
    c7 = sorted((b.get("card7") or []), key=ord_key)
    c8 = sorted((b.get("card8") or []), key=lambda v: ord_key(v["p"]))

    cards = [
        {"id": "card1", "title": "🟢 지금 가능 · 오늘 예정", "items": [person_obj(p, roles) for p, roles in c1]},
        {"id": "card2", "title": "🏪 가게별 랭킹 대표 (공식 랭킹 우선)", "items": [person_obj(p, {'가게 순위'}) for p in c2_people] + [shop_obj(s) for s in (b.get("shop_level") or [])]},
        {"id": "card3", "title": "🌱 신입·체입 최대 컵 TOP 10", "items": [person_obj(p) for p in c3]},
        {"id": "card4", "title": "💎 최대 컵 TOP 10", "items": [person_obj(p) for p in c4]},
        {"id": "card5", "title": "🌸 최연소·최대 컵 TOP 10", "items": [person_obj(p) for p in c5]},
        {"id": "card6", "title": "✨ 최대 컵·연상 우선 TOP 10", "items": [person_obj(p) for p in c6]},
        {"id": "card7", "title": "🔥 H컵 이상 · 155cm 이하 TOP 10", "items": [person_obj(p) for p in c7]},
        {"id": "card8", "title": "📋 전체 인원 리스트", "items": [person_obj(v["p"], v.get("roles")) for v in c8]},
        {"id": "card9", "title": "🆓 가게별 프리 (120분 가격순)", "items": [shop_obj(s) for s in (b.get("shops_sorted") or [])]},
    ]

    all_items = cards[7]["items"]  # card8 is full union
    if not all_items and (old or {}).get("items"):
        print("::error::SECRET_QUALITY blocked empty_display")
        raise SystemExit(1)
    if (live.get("meta") or {}).get("date_jst", now.date().isoformat()) != now.date().isoformat():
        print("::error::SECRET_QUALITY blocked day_changed")
        raise SystemExit(1)
    wc = read_week_cache() or {"v": 2, "items": {}}
    mon_out = monthly_state if isinstance(monthly_state, dict) else None
    if mon_out:
        mon_out = {k: mon_out.get(k) for k in ("v", "updated_at", "basis", "areas", "shops", "notes") if mon_out.get(k) is not None}
    payload_obj = {
        "updated": now.strftime("%Y-%m-%d %H:%M JST"),
        "week_days": live.get("meta", {}).get("week_days") or [],
        "_wc": wc,
        "counts": {
            "green": sum(1 for x in all_items if x["status"] == "🟢"),
            "yellow": sum(1 for x in all_items if x["status"] == "🟡"),
            "total": len(all_items),
        },
        "cards": cards,
        "items": all_items,
    }
    payload_obj["collection_quality"] = quality
    if mon_out:
        payload_obj["_monthly_shops"] = mon_out
    out_path = os.path.join(ROOT, "secret_enc.json")
    changed = sync_cache.write_output_if_changed(out_path, payload_obj, old, pin)
    print(f"SECRET_CONTENT {'updated' if changed else 'unchanged'}")
    print(f"SECRET_CHECKED {datetime.now(JST).isoformat(timespec='seconds')}")
    if changed:
        push_secret_enc()
    # Core output errors above remain fatal. Optional protected cache failures
    # below only disable this run's cache upload, including on unchanged output.
    save_status = cache_status
    if fingerprint is not None:
        try:
            save_status = sync_cache.save_cache(ROOT, cache_key, fingerprint, raw_live, wc, monthly_state)
        except Exception:
            save_status = "save_failed"
    print(f"SECRET_CACHE save={save_status}")
    if save_status == "saved":
        _set_cache_saved(True)
    if mon_out:
        act = [s for s in (live.get("shops") or {}).values() if s.get("active")]
        print(f"[monthly] payload `_monthly_shops` {mon_out.get('updated_at')} — "
              f"{len(mon_out.get('shops') or [])} slots, active shops {len(act)}")


if __name__ == "__main__":
    main()

