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
    audit = lodging.get("ledger_reconciliation") or {}
    audit_issues = bool(audit and (not audit.get("ok") or not audit.get("complete")
                                  or audit.get("difference_months") or audit.get("capacity_difference_months")
                                  or audit.get("overlap_days") or audit.get("zero_night_count")))
    payment_audit = audit.get("payment_audit") or {}
    official_mismatch_keys = {m.get("key") for m in lodging.get("months") or []
                              if m.get("official_summary_difference") not in (None, 0)}
    official_mismatch_keys.update(m.get("month") for m in payment_audit.get("months") or []
                                  if m.get("official_summary_difference") not in (None, 0))
    official_differences = len(official_mismatch_keys)
    current_official_pending = any(
        m.get("role") == "당월" and (m.get("revenue_basis") == "official_pending"
                                   or m.get("revenue_state") == "waiting"
                                   or m.get("has_rev") is False)
        for m in lodging.get("months") or [])
    pending_payments = [m["month"] for m in payment_audit.get("months") or []
                        if m.get("result") == "cancellation_payment_pending"]
    # A shortfall is a review item, not a proven financial loss or verified scope difference.
    payment_issues = bool(payment_audit and (not payment_audit.get("ok") or not payment_audit.get("complete")
                                            or payment_audit.get("warning_months")
                                            or payment_audit.get("review_months")))
    if (source.get("summary") and source.get("ledger") and ops.get("ok")
            and (ops.get("tomorrow") or {}).get("ok") is not False
            and not night_differences and not overlaps and not audit_issues and not payment_issues
            and not official_differences and not current_official_pending and not pending_payments):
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
                    "occupancy_overlaps": overlaps,
                    "all_month_differences": audit.get("difference_months"),
                    "all_month_overlaps": audit.get("overlap_days"),
                    "ledger_audit_complete": audit.get("complete"),
                    "payment_audit_complete": payment_audit.get("complete"),
                    "payment_scope_difference_months": payment_audit.get("scope_difference_months"),
                    "payment_review_months": payment_audit.get("review_months"),
                    "payment_review_month_keys": payment_audit.get("review_month_keys") or [],
                    "payment_warning_months": payment_audit.get("warning_months"),
                    "payment_warnings": payment_audit.get("warnings") or [],
                    "current_official_pending": current_official_pending,
                    "cancellation_payment_pending_months": pending_payments,
                    "official_gap_cancellation_candidate_months": [
                        m["month"] for m in payment_audit.get("months") or []
                        if m.get("official_gap_matches_cancellations")],
                    "pending_cancellation_match_months": [
                        m["month"] for m in payment_audit.get("months") or []
                        if m.get("pending_cancellation_match")],
                    "due_cancellation_match_months": [
                        m["month"] for m in payment_audit.get("months") or []
                        if m.get("due_cancellation_match")],
                    "payment_split_difference_months": [
                        m["month"] for m in payment_audit.get("months") or []
                        if m.get("received_difference_at_equal_total")],
                    "official_summary_difference_months": official_differences},
        "cleaning": {"status": clean, "failed_tabs": cleaning.get("failed_tabs") or [],
                     "pay_cost_complete": cost_complete},
        "real_estate": {"status": estate},
        "homecare": {"status": homecare, "failed_tabs": failed_tabs,
                     "mismatches": (care.get("reconcile") or {}).get("count") or 0,
                     "aggregate_complete": ((care.get("reconcile") or {}).get("aggregate_quality") or {}).get("complete")},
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


HISTORY_RETENTION_DAYS = {"airbnb_board": 7, "cleaning": 7, "cleaning_pay": 30,
                          "cleaning_revenue": 30, "real_estate": 30,
                          "homecare_board": 30, "airbnb_insights": 14}


def _historical_age(as_of, today):
    try:
        return (date.fromisoformat(str(today)[:10]) - date.fromisoformat(str(as_of)[:10])).days
    except (TypeError, ValueError):
        return None


def retain_business_snapshots(payload, previous):
    """Keep authenticated previous business values on read failure only.

    Preserve independently readable components; never replace a genuine accounting
    mismatch or rewrite the original sheet. Same-day fallback is visibly stale.
    On a later day, keep the bounded encrypted historical snapshot separately
    from all live cards. Its original as-of never advances during an outage.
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
    history = {}
    old_history = previous.get("historical_sources") or {}
    for field, domain in domains.items():
        if current_ok[field]:
            continue
        prior_meta = prior_retained.get(field) or {}
        old_value = previous.get(field) if (prior_ok[field] or field in prior_retained) else None
        as_of = prior_meta.get("as_of") or previous.get("updated") or ""
        old_status = prior_meta.get("original_status") or (previous.get("source_health") or {}).get(domain, {}).get("status", "unverified")
        saved = old_history.get(field) or {}
        if not isinstance(old_value, dict) or not old_value:
            old_value = saved.get("snapshot")
            as_of = saved.get("as_of", "")
            old_status = saved.get("original_status", "unverified")
        if not isinstance(old_value, dict) or not old_value:
            continue
        age = _historical_age(as_of, payload["today"])
        limit = HISTORY_RETENTION_DAYS[field]
        if age is None or age < 0 or age > limit:
            continue
        if age > 0:
            # Long-term outage archive is part of the existing authenticated
            # encrypted payload. It is never injected into current-day cards.
            history[field] = {"domain": domain, "as_of": as_of, "retention_days": limit,
                              "original_status": old_status, "snapshot": deepcopy(old_value)}
            continue
        payload[field] = deepcopy(old_value)
        if field == "airbnb_board":
            payload["airbnb_monthly"] = deepcopy(previous.get("airbnb_monthly") or [])
        if field == "cleaning":
            # Live today_ops is intentionally not carried or recomputed.
            pass
        retained[field] = {"domain": domain, "as_of": as_of, "original_status": old_status}
    if history:
        payload["historical_sources"] = history
        for field, entry in history.items():
            item = payload["source_health"].setdefault(entry["domain"], {})
            item.setdefault("historical_available", []).append(
                {"field": field, "as_of": entry["as_of"], "retention_days": entry["retention_days"],
                 "original_status": entry["original_status"]})
    if retained:
        payload["retained_sources"] = retained
        for domain in sorted({item["domain"] for item in retained.values()}):
            health = payload["source_health"].setdefault(domain, {})
            health["live_status"] = health.get("status", "unavailable")
            health["status"] = "stale"
            health["retained"] = sorted(field for field, item in retained.items() if item["domain"] == domain)
            health["last_good_as_of"] = min(retained[field]["as_of"] for field in health["retained"])
