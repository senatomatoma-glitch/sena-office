"""Read-only, business-level data quality snapshot; never invent missing values."""
from datetime import date


def summarize_source_health(payload: dict) -> dict:
    lodging = payload.get("airbnb_board") or {}
    ops = (payload.get("today_ops") or {}).get("airbnb") or {}
    source = lodging.get("quality") or {}
    if source.get("summary") and source.get("ledger") and ops.get("ok"):
        airbnb = "verified"
    elif lodging.get("ok") or ops.get("ok"):
        airbnb = "partial"
    else:
        airbnb = "unavailable"

    cleaning = payload.get("cleaning") or {}
    pay = payload.get("cleaning_pay") or {}
    revenue = payload.get("cleaning_revenue") or {}
    if cleaning.get("error"):
        clean = "partial" if (pay.get("ok") or revenue.get("ok")) else "unavailable"
    elif pay.get("ok") and revenue.get("ok"):
        clean = "verified"
    elif cleaning.get("days") or pay.get("ok") or revenue.get("ok"):
        clean = "partial"
    else:
        clean = "unavailable"

    real = payload.get("real_estate") or {}
    estate = "verified" if real.get("as_of") and real.get("rev_periods") else (
        "partial" if real else "unavailable")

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
                    "summary": bool(source.get("summary")), "ledger": bool(source.get("ledger"))},
        "cleaning": {"status": clean},
        "real_estate": {"status": estate},
        "homecare": {"status": homecare, "failed_tabs": failed_tabs,
                     "mismatches": (care.get("reconcile") or {}).get("count") or 0},
        "airbnb_insights": {"status": snapshot, "captured_at": captured_at,
                           "age_days": age_days},
    }
