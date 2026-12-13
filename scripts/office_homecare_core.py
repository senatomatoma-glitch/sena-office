"""Homecare monthly revenue and billing reconciliation.

All sheet access is injected by the Office runner, so financial grouping can be
tested independently without credentials or network calls.
"""
import math
import re
from datetime import datetime, timedelta, timezone
JST = timezone(timedelta(hours=9))
HOMECARE_LEFT_TAB = "統計照合"     # 월별 売上 블록(정본) — 利用月·事業区分·이용자별 금액
HOMECARE_BILL_TAB = "請求データ"   # 청구 1행 = 이용자×서비스 (利用月·入金予定日·総費用額·給付費請求額·利用者負担額)
HOMECARE_MONTH_TAB = "月別集計"    # 월별 件数·금액 + 入金額(2개월 뒤)·返戻金
HOMECARE_USERS_TAB = "訪問介護利用者"

def _parse_num(val) -> float:
    if isinstance(val, (int, float)):
        return float(val)
    s = re.sub(r"[^\d.-]", "", str(val or ""))
    try:
        return float(s) if s else 0.0
    except ValueError:
        return 0.0



def _hc_key(value) -> str:
    """'2026/11'·'2026-11'·'2026. 11.' 류를 'YYYY/MM'으로 맞춘다. 못 읽으면 ''."""
    m = re.match(r"^(\d{4})\D{1,2}(\d{1,2})", str(value or "").strip())
    if not m:
        return ""
    y, mo = int(m.group(1)), int(m.group(2))
    return f"{y}/{mo:02d}" if 1 <= mo <= 12 else ""


def _hc_shift_key(key: str, delta: int) -> str:
    """'2026/11' 을 delta 달 만큼 옮긴다(2026/11 + 2 → 2027/01)."""
    m = re.match(r"^(\d{4})/(\d{2})$", key or "")
    if not m:
        return ""
    t = int(m.group(1)) * 12 + (int(m.group(2)) - 1) + delta
    return f"{t // 12}/{t % 12 + 1:02d}"


def _hc_num(value):
    """빈 칸은 None(0 아님), 숫자·'1,043,116' 은 정수."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(round(value)) if math.isfinite(value) else None
    text = re.sub(r"[,¥￥円\s]", "", str(value))
    if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", text):
        return None
    number = float(text)
    return int(round(number)) if math.isfinite(number) else None


HOMECARE_CATEGORIES = ("障害者総合支援", "地域生活支援事業")


def parse_stat_categories(row, row_number):
    """Accept the observed C/D + E/F layout, or legacy inline amounts."""
    result = {}
    duplicate = []
    for idx in range(2, min(len(row), 6)):
        cell = str(row[idx] or "").strip()
        m = re.fullmatch(r"(障害者総合支援|地域生活支援事業)(?:\s*[：:]?\s*([+-]?[\d,]+))?", cell)
        if not m:
            continue
        name, inline = m.groups()
        amount_idx = idx if inline is not None else idx + 1
        amount = _hc_num(inline if inline is not None else (row[amount_idx] if amount_idx < len(row) else None))
        if name in result:
            duplicate.append(name)
            continue
        result[name] = {"amount": amount, "label_cell": f"統計照合!{chr(65+idx)}{row_number}",
                        "amount_cell": f"統計照合!{chr(65+amount_idx)}{row_number}" if amount_idx < 6 else ""}
    return result, duplicate


def category_reconciliation(stats, bills, stats_total, bill_total):
    """Compare the same month and category; a missing amount is not zero."""
    if not stats or not bills:
        return {"status": "unavailable", "items": [], "complete": False}
    by_cat = {}
    for bill in bills:
        by_cat.setdefault(bill["jigyo"] or "미기재", []).append(bill)
    items = []
    for name in sorted(set(stats) | set(by_cat)):
        source = stats.get(name) or {}
        rows = by_cat.get(name, [])
        amount = sum(b["total"] for b in rows) if rows and all(b["total"] is not None for b in rows) else None
        manual = source.get("amount")
        items.append({"category": name, "statistics": manual, "billing": amount,
                      "difference": manual - amount if manual is not None and amount is not None else None,
                      "statistics_cell": source.get("amount_cell", ""),
                      "billing_rows": [b["source_row"] for b in rows]})
    complete = (all(x["difference"] is not None for x in items)
                and stats_total is not None and bill_total is not None
                and sum(x["statistics"] for x in items) == stats_total
                and sum(x["billing"] for x in items) == bill_total)
    different = [x for x in items if x["difference"] not in (None, 0)]
    return {"status": ("reconciled_by_category" if complete and different
                       else "matches" if complete else "incomplete"),
            "items": items, "complete": complete,
            "difference_categories": [x["category"] for x in different]}


def formula_matches_monthly(value, row, column):
    """Recognize the exact SUMIF/COUNTIF formula semantics in the current source."""
    if not isinstance(value, str) or not value.startswith("="):
        return "literal_or_missing"
    f = re.sub(r"\s+", "", value).upper()
    if column == "D":
        expected = f"=COUNTIF('請求データ'!$B:$B,$B{row})"
    else:
        source_col = {"E": "H", "F": "I", "G": "J"}[column]
        expected = f"=SUMIF('請求データ'!$B:$B,$B{row},'請求データ'!${source_col}:${source_col})"
    # Absolute row reference is equivalent for the formula's own cell.
    return "verified" if f.replace(f"$B${row}", f"$B{row}") == expected.upper() else "different_formula"


def _hc_label(key: str) -> str:
    return f"{key} 利用月" if key else "利用月 확인 불가"


def build_homecare_board(token: str, *, fetch_range, fetch_ranges_grouped,
                         norm_date, cell_date, sheet_id: str, now=None) -> dict:
    """🏥 방문개호사업부 탭 — `介護グループ　管理シート` 의 집계 세 탭 + 이용자 탭을 읽는다.

    - 統計照合: 'YYYY/MM 売上' 머리 ~ '利用者合計' 행의 월별 블록. 월 売上과 事業区分(障害者総合支援·
      地域生活支援事業), 이용자별 금액, 시트에 적힌 경고 문구를 그대로 보존한다. ← 월 매출 정본
    - 請求データ: 청구 1행 = 이용자×서비스. 利用月·入金予定日·総費用額·給付費請求額·利用者負担額.
      월별 건수·이용자 수·서비스/사업구분 구성·이용자별 내역을 여기서 만든다.
    - 月別集計: 월별 件数·総費用額·給付費請求額·利用者負担額·移動支援請求額 + 入金額·返戻金.
      입금은 **그 행의 利用月 매출에 대한 입금이 아니라 두 달 전 利用月의 정산**이다
      (검증: 入金額 + 返戻金 == 利用月-2개월의 給付費請求額). 그래서 매출에 더하지 않고
      利用月+2개월 행에서만 읽어 '입금(2개월 후)'로 따로 둔다.
    - 訪問介護利用者: 진행 상태·지역·소개자 파이프라인(기존과 동일).
    읽지 못한 탭·값은 0이 아니라 None/오류로 남긴다(화면이 '확인 불가'로 드러나게).
    """
    now = now if now is not None else datetime.now(JST)
    today_iso = now.strftime("%Y-%m-%d")
    out = {
        "ok": False,
        # generated 는 해시에서 빠지지만 as_of 같은 새 시각 키를 보드에 넣으면 5분마다 커밋이 생긴다.
        # 화면 기준 시각은 payload.updated(매 동기화 갱신)를 쓴다.
        "generated": now.strftime("%Y-%m-%d %H:%M JST"),
        "state": "集計中",
        "source": "介護グループ　管理シート · 統計照合 / 請求データ / 月別集計 / 訪問介護利用者",
        "basis": "利用月",
        "tabs": {},
        "total_sales": None,
        "total_count": None,
        "months": [],
        "by_user": [],
        "latest_month": {},
        "deposit_basis": {},
        "analytics": {},
        "pipeline": {},
        "monthly_report": {},
        "reconcile": {"ok": False, "count": 0, "items": []},
        "error": "",
    }
    errs = []

    def read_tab(tab: str, rng: str, render: str = ""):
        try:
            rows = fetch_range(token, f"{tab}!{rng}", sheet_id=sheet_id, render=render)
            out["tabs"][tab] = {"ok": True, "rows": len(rows)}
            return rows
        except Exception as e:
            msg = f"{type(e).__name__}: {str(e)[:90]}"
            out["tabs"][tab] = {"ok": False, "rows": 0, "error": msg}
            errs.append(f"{tab} {msg}")
            return None

    # ── 1) 세 집계 탭 읽기 ──
    # 같은 파일·같은 표시형식이라 batchGet 한 번으로 읽는다. 탭 하나가 사라져도
    # fetch_ranges_grouped 가 탭별로 다시 읽어 어느 탭이 실패했는지 그대로 남긴다.
    agg_specs = [(HOMECARE_LEFT_TAB, "A1:F"), (HOMECARE_BILL_TAB, "A1:K"),
                 (HOMECARE_MONTH_TAB, "A1:L")]
    agg_rows = {}
    for (tab, _rng), (rows, err) in zip(agg_specs, fetch_ranges_grouped(
            token, [f"{tab}!{rng}" for tab, rng in agg_specs],
            sheet_id, render="UNFORMATTED_VALUE")):
        if err is not None:
            msg = f"{type(err).__name__}: {str(err)[:90]}"
            out["tabs"][tab] = {"ok": False, "rows": 0, "error": msg}
            errs.append(f"{tab} {msg}")
            agg_rows[tab] = None
        else:
            out["tabs"][tab] = {"ok": True, "rows": len(rows)}
            agg_rows[tab] = rows
    toukei_rows = agg_rows[HOMECARE_LEFT_TAB]
    bill_rows = agg_rows[HOMECARE_BILL_TAB]
    month_rows = agg_rows[HOMECARE_MONTH_TAB]

    # ── 1-1) 統計照合 → 월별 블록 ──
    toukei = {}
    duplicate_stats_months = []
    for source_row, raw in enumerate(toukei_rows or [], start=1):
        r = list(raw) + [""] * max(0, 6 - len(raw))
        a = str(r[0] or "").strip()
        m = re.match(r"^(\d{4})\D{1,2}(\d{1,2})\s*売上", a)
        if m:
            key = _hc_key(a[:7] if re.match(r"^\d{4}/\d{1,2}", a) else f"{m.group(1)}/{m.group(2)}")
            if key in toukei:
                duplicate_stats_months.append({"month": key, "row": source_row})
            blk = toukei.get(key) or {"key": key, "sales": None, "jigyo": {}, "users": [], "goukei": None, "warnings": []}
            blk["sales"] = _hc_num(r[1])
            blk["source_cell"] = f"{HOMECARE_LEFT_TAB}!B{source_row}"
            categories, duplicates = parse_stat_categories(r, source_row)
            blk["category_evidence"] = categories
            blk["category_duplicates"] = duplicates
            blk["jigyo"] = {name: value["amount"] for name, value in categories.items()}
            if duplicates:
                blk["warnings"].append("統計照合 사업구분 중복 표기")
            used_cells = {value[k] for value in categories.values() for k in ("label_cell", "amount_cell")}
            for idx in range(2, 6):
                if f"統計照合!{chr(65+idx)}{source_row}" not in used_cells and isinstance(r[idx], str) and r[idx].strip():
                    blk["warnings"].append(r[idx].strip())
            toukei[key] = blk
            continue
        if not a or not toukei:
            continue
        cur = list(toukei.values())[-1]
        if a in ("利用者合計", "利用者計", "合計"):
            cur["goukei"] = _hc_num(r[1])
            for cell in (r[2], r[3]):
                s = str(cell or "").strip()
                if s:
                    cur["warnings"].append(s)
            continue
        amount = _hc_num(r[1])
        if amount is None:
            continue
        cur["users"].append({"user": a, "sales": amount})
        for cell in (r[2], r[3]):
            s = str(cell or "").strip()
            if s:
                cur["warnings"].append(f"{a}: {s}")

    # ── 1-2) 請求データ → 청구 행 ──
    bills = []
    invalid_bill_rows = []
    billing_arithmetic_rows = []
    for source_row, raw in enumerate(bill_rows or [], start=1):
        r = list(raw) + [""] * (11 - len(raw))
        if str(r[0] or "").strip() == "申請日":
            continue
        key = _hc_key(r[1])
        user = re.sub(r"\s+", " ", str(r[6] or "")).strip()
        if not key or not user:
            if any(str(r[i] or "").strip() for i in (1, 6, 7, 8, 9)):
                invalid_bill_rows.append(source_row)
            continue
        amounts = [_hc_num(r[i]) for i in (7, 8, 9)]
        if all(x is not None for x in amounts) and amounts[0] != amounts[1] + amounts[2]:
            billing_arithmetic_rows.append(source_row)
        bills.append({
            "apply": norm_date(r[0]) or "",
            "source_row": source_row,
            "key": key,
            "pay_due": norm_date(r[2]) or "",
            "jigyo": str(r[3] or "").strip(),
            "service": str(r[4] or "").strip(),
            "city": str(r[5] or "").strip(),
            "user": user,
            "total": _hc_num(r[7]),
            "benefit": _hc_num(r[8]),
            "copay": _hc_num(r[9]),
            "note": str(r[10] or "").strip(),
        })

    # ── 1-3) 月別集計 → 월별 정산 행 ──
    monthly = {}
    duplicate_monthly_rows = []
    for source_row, raw in enumerate(month_rows or [], start=1):
        r = list(raw) + [""] * (12 - len(raw))
        if str(r[0] or "").strip() == "申請日":
            continue
        key = _hc_key(r[1])
        if not key:
            continue
        if key in monthly:
            duplicate_monthly_rows.append({"month": key, "row": source_row})
        monthly[key] = {
            "key": key,
            "total_cell": f"{HOMECARE_MONTH_TAB}!E{source_row}",
            "source_row": source_row,
            "apply": norm_date(r[0]) or "",
            "pay_due": norm_date(r[2]) or "",
            "count": _hc_num(r[3]),
            "total": _hc_num(r[4]),
            "benefit": _hc_num(r[5]),
            "copay": _hc_num(r[6]),
            "mobile": _hc_num(r[7]),
            "pay_month": cell_date(r[8]),
            "amount": _hc_num(r[9]),
            "returned": _hc_num(r[10]),
            "returned_cum": _hc_num(r[11]),
        }

    if not toukei and not bills and not monthly:
        out["pipeline"] = {"ok": False, "total": 0, "statuses": [], "regions": [], "referrers": [],
                           "error": "집계 세 탭을 모두 읽지 못함"}
        out["error"] = " · ".join(errs) or "統計照合·請求データ·月別集計 모두 비어 있음"
        return out

    # ── 2) 월별 정리 ──
    bill_by_month = {}
    for b in bills:
        bill_by_month.setdefault(b["key"], []).append(b)

    all_keys = sorted(set(toukei) | set(bill_by_month) | set(monthly), reverse=True)
    reconcile_items = []
    incomplete_months = []

    def add_diff(key, what, a_label, a_val, b_label, b_val, a_cell="", b_cell="", note="", evidence=None):
        if a_val is None or b_val is None:
            return
        if int(a_val) == int(b_val):
            return
        reconcile_items.append({
            "month": key, "label": _hc_label(key), "what": what,
            "a_label": a_label, "a": int(a_val), "b_label": b_label, "b": int(b_val),
            "diff": int(a_val) - int(b_val),
            "a_cell": a_cell, "b_cell": b_cell, "review_note": note,
            **(evidence or {}),
        })

    months = []
    for key in all_keys:
        tk = toukei.get(key) or {}
        mk = monthly.get(key) or {}
        bl = bill_by_month.get(key) or []
        def complete_sum(field):
            return (sum(b[field] for b in bl)
                    if bl and all(b[field] is not None for b in bl) else None)
        sum_total = complete_sum("total")
        sum_benefit = complete_sum("benefit")
        sum_copay = complete_sum("copay")
        if tk or bl or mk.get("total") is not None:
            missing = []
            if tk.get("sales") is None:
                missing.append("statistics_sales")
            if sum_total is None or sum_benefit is None or sum_copay is None:
                missing.append("billing_amount")
            if any(mk.get(k) is None for k in ("total", "benefit", "copay", "count")):
                missing.append("monthly_amount")
            if missing:
                incomplete_months.append({"month": key, "missing": missing})

        sales = tk.get("sales")
        sales_source = "統計照合"
        if sales is None:
            sales = mk.get("total")
            sales_source = "月別集計"
        if sales is None:
            sales = sum_total
            sales_source = "請求データ"
        if sales is None:
            sales_source = "확인 불가"

        count = mk.get("count")
        count_source = "月別集計"
        if count is None:
            count = len(bl) if bl else None
            count_source = "請求データ"
        if count is None:
            count_source = "확인 불가"

        total_cost = mk.get("total")
        if total_cost is None:
            total_cost = sum_total
        benefit = mk.get("benefit")
        if benefit is None:
            benefit = sum_benefit
        copay = mk.get("copay")
        if copay is None:
            copay = sum_copay
        mobile = mk.get("mobile")

        # 사업구분·서비스 구성 (請求データ)
        jigyo, services = {}, {}
        for b in bl:
            for bucket, name in ((jigyo, b["jigyo"] or "미기재"), (services, b["service"] or "미기재")):
                e = bucket.setdefault(name, {"name": name, "sales": 0, "benefit": 0, "copay": 0, "count": 0})
                e["sales"] += b["total"] or 0
                e["benefit"] += b["benefit"] or 0
                e["copay"] += b["copay"] or 0
                e["count"] += 1

        # 이용자별 내역 (請求データ)
        users_map = {}
        for b in bl:
            u = users_map.setdefault(b["user"], {
                "user": b["user"], "sales": 0, "benefit": 0, "copay": 0, "mobile": 0, "count": 0,
                "services": [], "_svc_map": {},
            })
            u["sales"] += b["total"] or 0
            u["benefit"] += b["benefit"] or 0
            u["copay"] += b["copay"] or 0
            u["count"] += 1
            if b["service"] == "移動支援":
                u["mobile"] += b["total"] or 0
            if b["service"]:
                u["services"].append(b["service"])
            sv_name = b["service"] or "미기재"
            sv = u["_svc_map"].setdefault(sv_name, {"name": sv_name, "sales": 0, "benefit": 0, "copay": 0})
            sv["sales"] += b["total"] or 0
            sv["benefit"] += b["benefit"] or 0
            sv["copay"] += b["copay"] or 0
        for u in users_map.values():
            u["service_details"] = list(u.pop("_svc_map").values())
        items = sorted(users_map.values(), key=lambda x: (-x["sales"], x["user"]))

        # 입금(2개월 후) — 利用月 key+2 행의 入金額·返戻金이 이 달 정산이다.
        dep_key = _hc_shift_key(key, 2)
        dep_row = monthly.get(dep_key) or {}
        dep_amount = dep_row.get("amount")
        dep_returned = dep_row.get("returned")
        pay_due = mk.get("pay_due") or (bl[0]["pay_due"] if bl and bl[0]["pay_due"] else "")
        deposit = {
            "status": "확인 불가",
            "label": "확인 불가",
            "date": pay_due,
            "record_month": dep_key if dep_row else "",
            "amount": dep_amount,
            "returned": dep_returned,
            "benefit": benefit,
            "rate_pct": None,
            "check_ok": None,
            "note": "",
        }
        if dep_amount is not None or dep_returned is not None:
            amt = int(dep_amount or 0)
            ret = int(dep_returned or 0)
            deposit["status"] = "입금 완료"
            deposit["label"] = "입금 완료"
            if benefit:
                deposit["rate_pct"] = round(amt * 100.0 / benefit, 1)
                deposit["check_ok"] = abs(amt + ret - benefit) <= 1
                if not deposit["check_ok"]:
                    deposit["note"] = f"入金+返戻 ≠ 給付費請求 (차 {amt + ret - benefit:+,})"
                    reconcile_items.append({
                        "month": key, "label": _hc_label(key), "what": "入金+返戻 vs 給付費請求",
                        "a_label": f"{dep_key} 入金 {amt:,} + 返戻 {ret:,}", "a": amt + ret,
                        "b_label": f"{key} 給付費請求", "b": benefit, "diff": amt + ret - benefit,
                    })
            else:
                deposit["note"] = "給付費請求額 확인 불가"
            if amt == 0 and ret == 0:
                deposit["label"] = "입금 0 기록"
        elif pay_due:
            if pay_due >= today_iso:
                deposit["status"] = "입금 전"
                deposit["label"] = f"입금 전({pay_due[:7]} 예정)"
            else:
                deposit["status"] = "확인 불가"
                deposit["label"] = f"입금 기록 없음({pay_due[:7]} 예정일 경과)"
        else:
            deposit["note"] = "入金予定日 없음"

        # 이 달 자체의 照合 (탭끼리 어긋나면 숨기지 않고 남긴다)
        # Tell reviewers whether the monthly summary matches independent
        # billing rows. Never infer which accounting basis is authoritative.
        monthly_matches_bills = (mk.get("total") is not None and sum_total is not None
                                 and int(mk["total"]) == int(sum_total))
        review_note = (
            "月別集計와 請求データ 총액은 일치. 統計照合 売上의 집계 기준 확인 필요."
            if monthly_matches_bills else
            "月別集計와 請求データ 합계도 대조 필요."
        )
        billing_rows = [b["source_row"] for b in bl]
        if billing_rows:
            # Range endpoints are navigation aids; the month filter is still
            # required if rows from different periods are interleaved.
            billing_range = f"{HOMECARE_BILL_TAB}!B{min(billing_rows)}:H{max(billing_rows)}"
            review_note += f" · 청구 원장 {billing_range} ({len(bl)}행)"
        else:
            billing_range = ""
        if sum_total is None:
            review_note += " · 청구 총액 미확인(누락 또는 미조회)"
        else:
            review_note += f" · 청구 총액 ¥{sum_total:,}"
        category_audit = category_reconciliation(tk.get("category_evidence") or {}, bl,
                                                 tk.get("sales"), sum_total)
        if tk.get("category_duplicates"):
            category_audit["complete"] = False
            category_audit["status"] = "duplicate_category"
        if category_audit["complete"] and category_audit["difference_categories"]:
            review_note += " · 사업구분 차이: " + ", ".join(
                f"{x['category']} {x['difference']:+,}엔"
                for x in category_audit["items"] if x["difference"])
        add_diff(key, "매출(売上 vs 総費用額)", "統計照合 売上", tk.get("sales"), "月別集計 総費用額", mk.get("total"),
                 tk.get("source_cell", ""), mk.get("total_cell", ""), note=review_note,
                 evidence={"billing_range": billing_range, "billing_rows": billing_rows,
                           "billing_count": len(bl), "billing_total": sum_total,
                           "category_reconciliation": category_audit,
                           "monthly_source_row": mk.get("source_row"),
                           "billing_comparison": ("unknown" if sum_total is None or mk.get("total") is None
                                                  else "matches_monthly" if monthly_matches_bills
                                                  else "differs_from_monthly")})
        if (category_audit["complete"] and category_audit["difference_categories"]
                and tk.get("sales") == mk.get("total")):
            # Offsetting category differences are real even when the total agrees.
            for item in category_audit["items"]:
                add_diff(key, "사업구분별 상계 차이", "統計照合 " + item["category"], item["statistics"],
                         "請求データ", item["billing"], item["statistics_cell"],
                         note="월 합계가 같아도 사업구분별 금액이 다름", evidence={"category_reconciliation": category_audit})
        add_diff(key, "総費用額(月別集計 vs 請求データ)", "月別集計", mk.get("total"), "請求データ 합", sum_total)
        add_diff(key, "件数(月別集計 vs 請求データ)", "月別集計 件数", mk.get("count"), "請求データ 행수", len(bl) if bl else None)
        add_diff(key, "給付費請求額", "月別集計", mk.get("benefit"), "請求データ 합", sum_benefit)
        add_diff(key, "利用者負担額", "月別集計", mk.get("copay"), "請求データ 합", sum_copay)

        # 확정/중간 판정은 시트 상태로만: 입금(정산)이 기록된 달만 確定, 아직이면 集計中,
        # 예정일이 지났는데 기록이 없으면 확인 불가. 코드가 임의로 '확정'을 만들지 않는다.
        if deposit["status"] == "입금 완료":
            month_state = "確定"
        elif deposit["status"] == "입금 전":
            month_state = "集計中"
        else:
            month_state = "확인 불가"
        months.append({
            "month": key.replace("/", "-"),
            "key": key,
            "label": _hc_label(key),
            "state": month_state,
            "sales": sales,
            "sales_source": sales_source,
            "count": count,
            "count_source": count_source,
            "users": len(items) if bl else None,
            "total_cost": total_cost,
            "benefit": benefit,
            "copay": copay,
            "mobile": mobile,
            "goukei": tk.get("goukei"),
            "jigyo": sorted(jigyo.values(), key=lambda x: -x["sales"]),
            "services": sorted(services.values(), key=lambda x: -x["sales"]),
            "items": items,
            "deposit": deposit,
            "warnings": [w for w in (tk.get("warnings") or []) if w],
        })

    # ── 3) 누계·이용자별·분석 ──
    known = [m for m in months if m["sales"] is not None]
    total_sales = sum(m["sales"] for m in known) if known else None
    total_count = sum(m["count"] for m in months if m["count"] is not None) or None
    out["total_sales"] = total_sales
    out["total_count"] = total_count
    out["months"] = months

    by_user = {}
    for m in months:
        for it in m["items"]:
            u = by_user.setdefault(it["user"], {"user": it["user"], "sales": 0, "benefit": 0, "copay": 0,
                                                "count": 0, "latest": "", "months": set()})
            u["sales"] += it["sales"]
            u["benefit"] += it["benefit"]
            u["copay"] += it["copay"]
            u["count"] += it["count"]
            u["months"].add(m["key"])
            if m["key"] > u["latest"]:
                u["latest"] = m["key"]
    user_total = sum(u["sales"] for u in by_user.values())
    by_user_list = []
    for u in by_user.values():
        by_user_list.append({
            "user": u["user"], "sales": u["sales"], "benefit": u["benefit"], "copay": u["copay"],
            "count": u["count"], "month_count": len(u["months"]),
            "share_pct": round(u["sales"] * 100.0 / user_total, 1) if user_total else None,
            "latest_month": u["latest"],
            "latest_deposit_month": u["latest"],   # 옛 키 유지(이제는 최근 利用月)
            "latest_deposit_label": _hc_label(u["latest"]) if u["latest"] else "",
        })
    by_user_list.sort(key=lambda x: (-x["sales"], x["user"]))
    out["by_user"] = by_user_list

    # 최신 利用月 (매출 기준)
    latest = months[0] if months else {}
    out["latest_month"] = {
        "month": latest.get("key", ""),
        "key": latest.get("key", ""),
        "label": latest.get("label", ""),
        "role": "최신 利用月",
        "sales": latest.get("sales"),
        "count": latest.get("count"),
        "users": latest.get("users"),
        "benefit": latest.get("benefit"),
        "deposit_label": (latest.get("deposit") or {}).get("label", ""),
        "state": latest.get("state", ""),
    }

    dated = [m for m in months if m["key"] and m["sales"] is not None]

    # 이번 달 입금 기준 — 入金予定日이 이번 달인 利用月(예: 2026-12 → 2026/09, 12/14 입금).
    # 入金予定日이 없으면 이번 달-3개월 利用月, 그것도 없으면 최신 利用月로 폴백한다.
    # 표시 금액은 실입금(入金額)이 있으면 그 값, 아직이면 給付費請求額(benefit)이다.
    cur_ym = now.strftime("%Y-%m")
    dep_target = None
    dep_source = "pay_due"
    for m in months:
        if str((m.get("deposit") or {}).get("date") or "")[:7] == cur_ym:
            dep_target = m
            break
    if dep_target is None:
        fb_key = _hc_shift_key(cur_ym.replace("-", "/"), -3)
        dep_target = next((m for m in months if m.get("key") == fb_key), None)
        dep_source = "fallback"
    if dep_target is None and months:
        dep_target = months[0]
        dep_source = "latest"
    dep_row = (dep_target or {}).get("deposit") or {}
    dep_actual = dep_row.get("amount")
    dep_benefit = (dep_target or {}).get("benefit")
    out["deposit_basis"] = {
        "month": cur_ym,
        "key": (dep_target or {}).get("key", ""),
        "label": (dep_target or {}).get("label", ""),
        "due": dep_row.get("date", ""),
        "status": dep_row.get("status", ""),
        "source": dep_source if dep_target else "none",
        "is_actual": dep_actual is not None,
        "actual": dep_actual,
        "benefit": dep_benefit,
        "value": dep_actual if dep_actual is not None else dep_benefit,
        "total_cost": (dep_target or {}).get("total_cost"),
        "returned": dep_row.get("returned"),
        "rate_pct": dep_row.get("rate_pct"),
        "count": (dep_target or {}).get("count"),
        "users": (dep_target or {}).get("users"),
    }

    mom = {"ok": False, "reason": "전월 데이터가 아직 없어요"}
    if len(dated) >= 2 and _hc_shift_key(dated[1]["key"], 1) != dated[0]["key"]:
        mom = {"ok": False, "reason": "전월과 이어진 달이 없어 비교하지 않아요"}
    elif len(dated) >= 2:
        cur_m, prev_m = dated[0], dated[1]
        diff = cur_m["sales"] - prev_m["sales"]
        mom = {
            "ok": True,
            "cur_month": cur_m["key"], "cur_label": cur_m["label"], "cur_sales": cur_m["sales"],
            "prev_month": prev_m["key"], "prev_label": prev_m["label"], "prev_sales": prev_m["sales"],
            "diff": diff,
            "pct": round(diff * 100.0 / prev_m["sales"], 1) if prev_m["sales"] else None,
        }
    top3 = by_user_list[:3]
    top3_sales = sum(u["sales"] for u in top3)
    out["analytics"] = {
        "avg_per_case": int(round(total_sales / total_count)) if (total_sales and total_count) else None,
        "avg_per_user": int(round(user_total / len(by_user_list))) if by_user_list else None,
        "avg_month_sales": int(round(total_sales / len(known))) if known else None,
        "user_count": len(by_user_list),
        "month_count": len(known),
        "top_user": ({"user": by_user_list[0]["user"], "sales": by_user_list[0]["sales"],
                      "share_pct": by_user_list[0]["share_pct"]} if by_user_list else {}),
        "top3": top3,
        "top3_share_pct": round(top3_sales * 100.0 / user_total, 1) if user_total else None,
        "mom": mom,
    }

    # ── 4) 📄 월간 보고용 표 (미유 월 1회 검토) ──
    rep_months = []
    prev_key, prev_sales = "", None
    for m in sorted([x for x in months if x["sales"] is not None], key=lambda x: x["key"]):
        # 전월 비교는 달이 실제로 이어질 때만(중간에 빈 달이 있으면 비교하지 않는다).
        mom_pct = None
        if prev_sales and prev_key and _hc_shift_key(prev_key, 1) == m["key"]:
            mom_pct = round((m["sales"] - prev_sales) * 100.0 / prev_sales, 1)
        rep_months.append({
            "key": m["key"], "label": m["label"], "month": m["month"],
            "sales": m["sales"], "count": m["count"], "users": m["users"],
            "mom_pct": mom_pct, "state": m["state"],
        })
        prev_key, prev_sales = m["key"], m["sales"]
    rep_months.reverse()

    comp_month = months[0] if months else {}
    comp_services = comp_month.get("services") or []
    comp_total = sum(s["sales"] for s in comp_services) or (comp_month.get("sales") or 0)
    deposits = []
    dep_warnings = []
    for m in months:
        d = m.get("deposit") or {}
        if m.get("benefit") is None:
            continue
        rate = d.get("rate_pct")
        warn = bool(rate is not None and rate < 60)
        deposits.append({
            "key": m["key"], "label": m["label"], "benefit": m.get("benefit"),
            "amount": d.get("amount"), "returned": d.get("returned"),
            "rate_pct": rate, "warn": warn, "status": d.get("status"), "date": d.get("date"),
            "state": m["state"],
        })
        if warn:
            dep_warnings.append(f"{m['key']} 회수율 {rate}% ({d.get('amount'):,} / {m.get('benefit'):,})")
    out["monthly_report"] = {
        "state": "集計中",
        "basis": "利用月",
        "months": rep_months,
        "total": total_sales,
        "avg": int(round(total_sales / len(rep_months))) if (total_sales and rep_months) else None,
        "month_n": len(rep_months),
        "composition": {
            "label": comp_month.get("label", ""),
            "key": comp_month.get("key", ""),
            "services": [
                {"name": s["name"], "sales": s["sales"], "count": s["count"],
                 "pct": round(s["sales"] * 100.0 / comp_total, 1) if comp_total else None}
                for s in comp_services
            ],
            "jigyo": [
                {"name": s["name"], "sales": s["sales"], "count": s["count"],
                 "pct": round(s["sales"] * 100.0 / comp_total, 1) if comp_total else None}
                for s in (comp_month.get("jigyo") or [])
            ],
            "top3": [{"user": u["user"], "sales": u["sales"],
                      "pct": round(u["sales"] * 100.0 / comp_total, 1) if comp_total else None}
                     for u in (comp_month.get("items") or [])[:3]],
            "top3_pct": round(sum(i["sales"] for i in (comp_month.get("items") or [])[:3]) * 100.0 / comp_total, 1)
                        if comp_total else None,
            "total": comp_total,
        },
        "deposits": deposits,
        "deposit_warnings": dep_warnings,
        "deposit_note": "입금은 申請 2개월 뒤. 入金額+返戻金 = 같은 利用月의 給付費請求額(회수율 100%).",
    }

    # 글로벌 照合 결과
    # Verify the actual monthly formula cells for mismatched sales only.
    formula_items = [item for item in reconcile_items if item.get("monthly_source_row")]
    if formula_items:
        first = min(item["monthly_source_row"] for item in formula_items)
        last = max(item["monthly_source_row"] for item in formula_items)
        try:
            formula_rows = fetch_range(token, f"{HOMECARE_MONTH_TAB}!D{first}:G{last}",
                                       sheet_id=sheet_id, render="FORMULA")
            value_rows = fetch_range(token, f"{HOMECARE_MONTH_TAB}!D{first}:G{last}",
                                     sheet_id=sheet_id, render="UNFORMATTED_VALUE")
        except Exception:
            formula_rows, value_rows = [], []
        for item in formula_items:
            row_number = item["monthly_source_row"]
            idx = row_number - first
            formula_row = formula_rows[idx] if idx < len(formula_rows) else []
            states = {col: formula_matches_monthly(formula_row[i], row_number, col)
                      if i < len(formula_row) else "unavailable" for i, col in enumerate("DEFG")}
            item["monthly_formula_checks"] = states
            old_values = month_rows[row_number - 1][3:7] if month_rows and row_number <= len(month_rows) else []
            checked_values = value_rows[idx] if idx < len(value_rows) else []
            value_match = (len(old_values) == len(checked_values) == 4
                           and all(_hc_num(x) is not None for x in old_values)
                           and [_hc_num(x) for x in old_values] == [_hc_num(x) for x in checked_values])
            item["monthly_formula_value_recheck"] = value_match
            if all(v == "verified" for v in states.values()) and value_match:
                item["review_note"] += " · 월별집계 COUNTIF/SUMIF 및 금액 재조회 일치"
            else:
                item["review_note"] += " · 월별집계 수식 또는 재조회 금액 일부 미확인"
    aggregate_quality = {
        "duplicate_statistics_months": duplicate_stats_months,
        "duplicate_monthly_rows": duplicate_monthly_rows,
        "invalid_bill_rows": invalid_bill_rows,
        "billing_arithmetic_rows": billing_arithmetic_rows,
        "incomplete_months": incomplete_months,
    }
    aggregate_quality["complete"] = not any(aggregate_quality.values())
    out["reconcile"] = {
        "ok": not reconcile_items and aggregate_quality["complete"],
        "aggregate_quality": aggregate_quality,
        "count": len(reconcile_items),
        "items": reconcile_items,
        "note": "같은 달인데 탭끼리 숫자가 다르면 0으로 덮지 않고 여기에 남깁니다.",
    }

    # ── 5) 訪問介護利用者 → 진행 상태·지역·소개자 분포 (기존 로직 유지) ──
    pipeline = {"ok": False, "total": 0, "statuses": [], "regions": [], "referrers": [], "error": ""}
    urows = read_tab(HOMECARE_USERS_TAB, "A1:N")
    if urows is not None:
        STATUS_ORDER = [
            ("fixed", "확정"),
            ("review", "심사중"),
            ("progress", "진행·팔로업"),
            ("cancel", "취소"),
            ("blank", "미기재"),
        ]
        counts = {k: 0 for k, _ in STATUS_ORDER}
        regions, referrers = {}, {}
        seen = 0
        for raw in urows:
            r = list(raw) + [""] * (14 - len(raw))
            name = re.sub(r"\s+", " ", str(r[1] or "")).strip()
            if not name or name in ("名前", "氏名"):
                continue
            seen += 1
            progress = str(r[12] or "").strip()
            reason = str(r[13] or "").strip()
            if "キャンセル" in progress or "キャンセル" in reason:
                key = "cancel"
            elif "決まった" in progress or "決定" in progress or "契約" in progress:
                key = "fixed"
            elif "審査中" in progress or "審査" in progress:
                key = "review"
            elif progress:
                key = "progress"
            else:
                key = "blank"
            counts[key] += 1
            region = re.sub(r"\s+", " ", str(r[8] or "")).strip() or "미기재"
            referrer = re.sub(r"\s+", " ", str(r[10] or "")).strip() or "미기재"
            regions[region] = regions.get(region, 0) + 1
            referrers[referrer] = referrers.get(referrer, 0) + 1

        def dist(d: dict):
            return [
                {"name": k, "count": v, "pct": round(v * 100.0 / seen, 1) if seen else 0.0}
                for k, v in sorted(d.items(), key=lambda kv: (-kv[1], kv[0]))
            ]

        pipeline["total"] = seen
        pipeline["statuses"] = [
            {"key": k, "label": lbl, "count": counts[k],
             "pct": round(counts[k] * 100.0 / seen, 1) if seen else 0.0}
            for k, lbl in STATUS_ORDER
        ]
        pipeline["regions"] = dist(regions)
        pipeline["referrers"] = dist(referrers)
        pipeline["ok"] = seen > 0
        if not pipeline["ok"]:
            pipeline["error"] = "이용자 행 없음"
    out["pipeline"] = pipeline

    out["ok"] = bool(months) or bool(pipeline.get("total"))
    if not out["ok"]:
        out["error"] = " · ".join(errs) or "統計照合·請求データ·月別集計 모두 비어 있음"
    elif errs:
        out["error"] = "일부 탭 읽기 실패 — " + " · ".join(errs)
    if not months:
        out["ok"] = False
        out["error"] = out["error"] or "월별 집계 행 없음"
    return out


