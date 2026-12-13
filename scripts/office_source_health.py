"""Read-only, business-level data quality snapshot; never invent missing values."""
from datetime import date
from copy import deepcopy


def summarize_source_health(payload: dict) -> dict:
    lodging = payload.get("airbnb_board") or {}
    ops = (payload.get("today_ops") or {}).get("airbnb") or {}
    source = lodging.get("quality") or {}
    comparable = [m for m in lodging.get("months") or []
                  if m.get("summary_nights") is not None and m.get("ledger_nights") is not None]
    night_differences = sum(m["summary_nights"] != m["ledger_nights"] for m in comparable)
    overlaps = sum(len(m.get("occupancy_overlaps") or []) for m in lodging.get("months") or [])
    if source.get("summary") and source.get("ledger") and ops.get("ok") and not night_differences and not overlaps:
        airbnb = "verified"
    elif lodging.get("ok") or ops.get("ok"):
        airbnb = "partial"
    else:
        airbnb = "unavailable"

    cleaning = payload.get("cleaning") or {}
    pay = payload.get("cleaning_pay") or {}
    revenue = payload.get("cleaning_revenue") or {}
    cost_complete = all((pay.get("cost_ok") or {}).values())
    schedule_complete = cleaning.get("source_complete") is not False and not cleaning.get("error")
    if not schedule_complete:
        clean = "partial" if (pay.get("ok") or revenue.get("ok") or cleaning.get("days")) else "unavailable"
    elif cleaning.get("days") and pay.get("ok") and revenue.get("ok") and cost_complete:
        clean = "verified"
    elif cleaning.get("days") or pay.get("ok") or revenue.get("ok"):
        clean = "partial"
    else:
        clean = "unavailable"

    real = payload.get("real_estate") or {}
    form = real.get("form") or {}
    estate = "verified" if real.get("as_of") and real.get("rev_periods") and form.get("periods") and (form.get("managed") or {}).get("ok") else (
        "partial" if real.get("as_of") or form.get("periods") else "unavailable")

    care = payload.get("homecare_board") or {}
    tabs = care.get("tabs") or {}
    failed_tabs = sorted(k for k, item in tabs.items() if not item.get("ok"))
    if care.get("ok") and not failed_tabs and (care.get("reconcile") or {}).get("ok") is True:
        homecare = "verified"
    elif care.get("ok"):
        homecare = "partial"
    else:
        homecare = "unavailable"

    insights = payload.get("airbnb_insights") or {}
    captured_at = str(insights.get("captured_at") or "")
    age_days = None
    try:
        if len(captured_at) >= 10:
            age_days = (date.fromisoformat(str(payload.get("today") or "")[:10])
                        - date.fromisoformat(captured_at[:10])).days
    except ValueError:
        pass
    snapshot = "snapshot" if insights.get("ok") else "unavailable"

    return {
        "lodging": {"status": airbnb, "source_as_of": lodging.get("as_of") or "",
                    "summary": bool(source.get("summary")), "ledger": bool(source.get("ledger")),
                    "night_comparisons": len(comparable), "night_differences": night_differences,
                    "occupancy_overlaps": overlaps},
        "cleaning": {"status": clean, "failed_tabs": cleaning.get("failed_tabs") or [],
                     "pay_cost_complete": cost_complete},
        "real_estate": {"status": estate},
        "homecare": {"status": homecare, "failed_tabs": failed_tabs,
                     "mismatches": (care.get("reconcile") or {}).get("count") or 0},
        "airbnb_insights": {"status": snapshot, "captured_at": captured_at,
                           "age_days": age_days},
    }


def _components_ok(payload):
    lodging = payload.get("airbnb_board") or {}
    quality = lodging.get("quality") or {}
    cleaning = payload.get("cleaning") or {}
    pay = payload.get("cleaning_pay") or {}
    revenue = payload.get("cleaning_revenue") or {}
    estate = payload.get("real_estate") or {}
    care = payload.get("homecare_board") or {}
    tabs = care.get("tabs") or {}
    return {
        "airbnb_board": bool(lodging.get("ok") and quality.get("summary") and quality.get("ledger")),
        "cleaning": bool(cleaning.get("days") and not cleaning.get("error") and cleaning.get("source_complete") is not False),
        "cleaning_pay": bool(pay.get("ok") and all((pay.get("cost_ok") or {}).values())),
        "cleaning_revenue": bool(revenue.get("ok")),
        "real_estate": bool(estate.get("as_of") and estate.get("rev_periods")),
        "homecare_board": bool(care.get("ok") and tabs and all(v.get("ok") for v in tabs.values())),
        "airbnb_insights": bool((payload.get("airbnb_insights") or {}).get("ok")),
    }


def retain_business_snapshots(payload, previous):
    """Keep authenticated previous business values on read failure only.

    Preserve independently valid components; never replace a genuine accounting
    mismatch, rewrite the original sheet, or carry today's operations across a
    calendar-day boundary. Retained components stay explicitly stale, and their
    original as-of never advances during repeated failure.
    """
    if not isinstance(previous, dict) or not payload.get("today"):
        return
    current_ok = _components_ok(payload)
    prior_ok = _components_ok(previous)
    prior_retained = previous.get("retained_sources") or {}
    domains = {
        "airbnb_board": "lodging", "cleaning": "cleaning",
        "cleaning_pay": "cleaning", "cleaning_revenue": "cleaning",
        "real_estate": "real_estate", "homecare_board": "homecare",
        "airbnb_insights": "airbnb_insights",
    }
    retained = {}
    for field, domain in domains.items():
        if current_ok[field] or not (prior_ok[field] or field in prior_retained):
            continue
        old_value = previous.get(field)
        if not isinstance(old_value, dict) or not old_value:
            continue
        as_of = (prior_retained.get(field) or {}).get("as_of") or previous.get("updated") or ""
        # A previous-day schedule/relative-period board must never be presented
        # as today's values. The encrypted repository history remains available.
        if str(as_of)[:10] != str(payload["today"])[:10]:
            continue
        payload[field] = deepcopy(old_value)
        if field == "airbnb_board":
            payload["airbnb_monthly"] = deepcopy(previous.get("airbnb_monthly") or [])
        if field == "cleaning":
            # Live today_ops is intentionally not carried or recomputed.
            pass
        retained[field] = {"domain": domain, "as_of": as_of}
    if retained:
        payload["retained_sources"] = retained
        for domain in sorted({item["domain"] for item in retained.values()}):
            health = payload["source_health"].setdefault(domain, {})
            health["live_status"] = health.get("status", "unavailable")
            health["status"] = "stale"
            health["retained"] = sorted(field for field, item in retained.items() if item["domain"] == domain)
            health["last_good_as_of"] = min(retained[field]["as_of"] for field in health["retained"])
