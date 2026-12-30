"""Cleaning payroll and billed revenue aggregation.

Reads are batched by the Office runner. The functions here never own API
tokens or write results and remain compatible with the original sheet layout.
"""
import re
from office_homecare_core import _parse_num
def build_cleaning_pay(token: str, *, fetch_ranges_grouped, norm_date, norm_stamp,
                       cell_date, clean_name, clean_room, pay_sheet_id: str) -> dict:
    """급여 시트(`給料計算(클리닝) new`)를 읽어 shiwa 교통비와 safe·OOKINI 지급 비용을 모은다.

    - shiwa 교통비: 급여 시트 `Shiwa` 상세 행의 H열(비용1)·K열(비용2) 두 구간의 합(행마다 From/To 짝).
    - safe·OOKINI 비용: 급여 시트 `safe`·`OOKINI` 탭 행마다 실제 나간 돈.
      급여(M) + 교통비(G+J) + 세탁비(K) + 그 외 비용(O) = 최종지급액(Q).
      (A3:R 범위 — B 날짜 · D 담당자 · G/J 교통 · K 세탁 · M 급여 · O 그 외 · Q 최종지급액)
    - 정산 기간(전월 25일~당월 24일) 구분은 화면이 날짜로 하므로 여기서는 날짜 단위로만 넘긴다.
    - 시트를 읽지 못하면 ok=False 로 두어 화면이 '교통비 확인 필요'로 표시하게 한다.
    """
    out = {
        "ok": False,
        "source": "給料計算 > Shiwa H+K · safe·OOKINI 급여+교통+세탁",
        "transport": [],
        "costs": [],
        "cost_ok": {},
        "cost_error": "",
        "last_date": "",
        "error": "",
    }
    # 급여 시트 3탭(Shiwa·safe·OOKINI)을 batchGet 한 번으로 읽는다.
    pay_results = fetch_ranges_grouped(
        token, ["Shiwa!A27:K"] + [rng for _, rng in PAY_COST_TABS], pay_sheet_id)
    rows, pay_err = pay_results[0] if pay_results else ([], None)
    if pay_err is not None:
        out["error"] = f"{type(pay_err).__name__}: {str(pay_err)[:120]}"
        print("PAY_ERR", out["error"])
        rows = []
    agg = {}
    last = ""
    for r in rows:
        if len(r) < 5:
            continue
        nd = norm_date(r[1])
        if not nd:
            st = norm_stamp(r[1])
            if re.match(r"^\d{4}-\d{2}-\d{2}$", st):
                nd = st
        name = clean_name(r[3])
        if not nd or not name:
            continue
        h = _parse_num(r[7]) if len(r) > 7 else 0.0
        k = _parse_num(r[10]) if len(r) > 10 else 0.0
        amount = h + k
        if amount <= 0:
            continue
        key = (nd, name)
        agg[key] = agg.get(key, 0.0) + amount
        if nd > last:
            last = nd
    out["transport"] = [
        {"n": name, "d": nd, "a": int(round(amount))}
        for (nd, name), amount in sorted(agg.items())
    ]
    out["last_date"] = last
    out["ok"] = bool(rows)

    # safe·OOKINI: 급여 시트의 같은 이름 탭. 행마다 급여·교통·세탁·그 외를 나눠 담는다.
    cost_agg = {}   # (client, date) -> 합계 묶음
    for (client, rng), (rows, cost_err) in zip(PAY_COST_TABS, pay_results[1:]):
        if cost_err is not None:
            out["cost_ok"][client] = False
            out["cost_error"] = (out["cost_error"] + " " if out["cost_error"] else "") + f"{client} {type(cost_err).__name__}"
            print("PAY_COST_ERR", client, cost_err)
            continue
        out["cost_ok"][client] = True
        n_rows = 0
        for raw in rows:
            r = list(raw) + [""] * (18 - len(raw))
            nd = cell_date(r[1])
            if not nd:
                continue
            if not (clean_room(r[2]) or clean_name(r[3])):
                continue
            sal = _parse_num(r[12])   # M 급여
            tr = _parse_num(r[6]) + _parse_num(r[9])   # G·J 교통비
            la = _parse_num(r[10])    # K 세탁비
            ot = _parse_num(r[14])    # O 그 외 비용
            tot = sal + tr + la + ot
            q = _parse_num(r[16])     # Q 최종지급액(확인용)
            if tot <= 0 and q <= 0:
                continue
            key = (client, nd)
            e = cost_agg.get(key)
            if e is None:
                e = {"c": client, "d": nd, "sal": 0.0, "tr": 0.0, "la": 0.0, "ot": 0.0, "tot": 0.0, "n": 0}
                cost_agg[key] = e
            e["sal"] += sal
            e["tr"] += tr
            e["la"] += la
            e["ot"] += ot
            e["tot"] += tot
            e["n"] += 1
            n_rows += 1
        print("PAY_COST", client, n_rows, "rows", "(ok)" if out["cost_ok"].get(client) else "(err)")
    out["costs"] = [
        {"c": e["c"], "d": e["d"], "sal": round(e["sal"], 1), "tr": round(e["tr"], 1),
         "la": round(e["la"], 1), "ot": round(e["ot"], 1), "tot": round(e["tot"], 1), "n": e["n"]}
        for _, e in sorted(cost_agg.items(), key=lambda kv: (kv[0][1], kv[0][0]))
    ]
    print("CLEAN_PAY", len(out["transport"]), "transport rows · last", last,
          "· costs", len(out["costs"]))
    return out


# safe·OOKINI 지급 비용 탭(A3:R — B 날짜 · D 담당자 · G/J 교통 · K 세탁 · M 급여 · O 그 외 · Q 최종지급액)
PAY_COST_TABS = [("safe", "safe!A3:R"), ("OOKINI", "OOKINI!A3:R")]


PAY_EXCLUDE = {"EVELYN", "mari"}

# 매출 집계에서만 빼는 7층·8층 호실(세나님 Airbnb 5실 — 702·705·802·803·805).
# shiwa 탭 호실은 숫자만 적히고('702'·'803'·'1201(Two room)'), 다른 건물 호실은
# '心斎橋702'·'セレ803'·'龍ビル6D1'처럼 건물 이름이 붙어 이 규칙에 걸리지 않는다.
# safe·OOKINI 탭은 다른 건물 호실이 섞여 있어 이 규칙을 적용하지 않는다(2026-12-30 실측:
# safe = 心斎橋402·心斎橋702·セレ803·セレ902 등, OOKINI = 龍ビル6D1 뿐 → 규칙에 맞는 행 0개).
EXCLUDED_FLOOR_ROOM_RE = re.compile(r"^[78]\d{2}(?:\D|$)")


def is_excluded_floor_room(room) -> bool:
    """매출 집계에서만 빼는 7층·8층(7xx·8xx) 호실인지 — 숫자만 적힌 shiwa 호실."""
    return bool(EXCLUDED_FLOOR_ROOM_RE.match(str(room or "").strip()))


def build_cleaning_revenue(token: str, *, fetch_ranges_grouped, cell_date,
                           clean_name, clean_room, clean_sheet_id: str) -> dict:
    """정산월 매출(고객 청구)을 날짜별로 모은다. 시트는 읽기만 한다.

    - shiwa: 최종청구금액 Z(=청구비용 M=F+L + 금액 V + daily leader allowance P)를 그대로 쓴다.
      방 청구(sr)와 리더 수당(sl=Z-M-V)을 나눠 담고, EVELYN·mari 가 청소한 행 몫(ex)도 따로 센다.
      급료 카드가 두 사람을 빼고 계산하므로, 같은 기준으로 차액을 내려면 필요하다.
    - 7·8층 호실(shiwa 탭의 702·705·802·803·805): 매출 집계에서만 뺀다(전 기간).
      방 청구(sr·sv·Z)·방 수(sn)·EVELYN/mari 몫(ex)을 세지 않고, 뺀 금액·건수를 날마다
      x78·n78 에 남긴다. 데일리 리더 수당(sl)은 인건비 성격이라 그대로 남긴다 — 달력·요약이
      같은 값을 쓰도록 s 에도 sl 만 더한다(s = sr + sl + sv 유지). 시트 실측: 7·8층 104행 중
      1행(2026-12-26 705 アリ)에 P열 리더 수당 ¥1,500이 붙어 있다.
      청소 배정·방 수 달력·급여(build_cleaning_pay)는 이 함수와 무관하게 그대로다.
    - safe: 청구비용 O(=단가+교통비1·2+세탁비+그외), OOKINI: 최종 청구 금액 T(=단가+교통비1·2+그외).
      두 탭은 교통비가 이미 청구액에 들어 있으므로 여기서 따로 더하지 않는다(이중 합산 금지).
      safe·OOKINI 탭의 호실은 다른 건물이 섞여 있어 7·8층 제외를 적용하지 않는다.
      2026-12-30 세나님 지시("시이와세만 카운트 해줘"): 화면의 매출·방 수 합계는 shiwa 만 쓴다.
      safe(f·fn)·OOKINI(o·on)는 여기서 그대로 넘기되(참고용)·합계에는 넣지 않는다.
    - shiwa 실비 교통비는 급여 시트에서 날짜·담당자별로 오므로(build_cleaning_pay) 여기 담지 않는다.
    - 날짜가 지난 정산월 구분은 화면이 한다(정산월 = 전월 25일 ~ 당월 24일).
    """
    out = {
        "ok": True,
        "source": "클리닝 관리 시트 · shiwa Z / safe O · OOKINI T(참고·합계 제외) · 7·8층(702·705·802·803·805) 매출 제외 · 합계는 shiwa만",
        "days": [],
        "first": "",
        "last": "",
        "error": "",
    }
    by = {}

    def day(ds: str) -> dict:
        e = by.get(ds)
        if e is None:
            e = {
                "d": ds,
                "sr": 0.0, "sl": 0.0, "sv": 0.0, "s": 0.0, "ex": 0.0, "sn": 0,
                "x78": 0.0, "n78": 0,
                "f": 0.0, "fe": 0.0, "fl": 0.0, "fn": 0,
                "o": 0.0, "oe": 0.0, "ol": 0.0, "on": 0,
            }
            by[ds] = e
        return e

    errs = []
    # 세 탭을 batchGet 한 번으로 읽는다(같은 파일·같은 표시형식).
    rev = fetch_ranges_grouped(
        token, ["shiwa!B99:Z", "safe!A3:W", "OOKINI!A3:W"],
        clean_sheet_id, render="UNFORMATTED_VALUE")
    shiwa_rows, shiwa_err = rev[0]
    safe_rows, safe_err = rev[1]
    ookini_rows, ookini_err = rev[2]

    if shiwa_err is not None:
        errs.append(f"shiwa {type(shiwa_err).__name__}")
        print("REV_SHIWA_ERR", shiwa_err)
    # B열부터 읽으므로 인덱스는 B=0, C=1 … Z=24 다.
    excl_rows = 0
    excl_amount = 0.0
    excl_leader = 0.0
    for raw in shiwa_rows:
        r = list(raw) + [""] * (25 - len(raw))
        ds = cell_date(r[0])
        if not ds:
            continue
        e = day(ds)
        m = _parse_num(r[11])   # M 청구비용(=F 단가 + L 추가금)
        v = _parse_num(r[20])   # V 금액
        z = _parse_num(r[24])   # Z 최종청구금액
        sl_row = max(0.0, z - m - v) if z > 0 else 0.0   # 데일리 리더 수당
        if is_excluded_floor_room(r[1]):
            # 7·8층 호실은 매출에서만 뺀다(방 청구·방 수·ex). 데일리 리더 수당(sl)은 남긴다.
            e["sl"] += sl_row
            e["s"] += sl_row
            e["x78"] += max(0.0, z - sl_row)
            e["n78"] += 1
            excl_rows += 1
            excl_amount += max(0.0, z - sl_row)
            excl_leader += sl_row
            continue
        e["sr"] += m
        e["sv"] += v
        e["s"] += z
        if z > 0:
            e["sl"] += sl_row
        # 청구 방 수(sn)는 담당이 적힌 행만 센다. 달력은 미배정 호실도 방 수에 넣지만,
        # 매출은 실제 청구가 잡힌 줄로 세야 하므로 여기서는 미배정을 빼 둔다.
        if clean_room(r[1]) and clean_name(r[2]):
            e["sn"] += 1
        if clean_name(r[2]) in PAY_EXCLUDE:
            e["ex"] += z

    if safe_err is not None:
        errs.append(f"safe {type(safe_err).__name__}")
        print("REV_SAFE_ERR", safe_err)
    for raw in safe_rows:
        r = list(raw) + [""] * (23 - len(raw))
        ds = cell_date(r[1])
        if not ds:
            continue
        e = day(ds)
        e["f"] += _parse_num(r[14])
        e["fe"] += _parse_num(r[7]) + _parse_num(r[10])
        e["fl"] += _parse_num(r[11])
        e["fn"] += 1

    if ookini_err is not None:
        errs.append(f"OOKINI {type(ookini_err).__name__}")
        print("REV_OOKINI_ERR", ookini_err)
    for raw in ookini_rows:
        r = list(raw) + [""] * (23 - len(raw))
        ds = cell_date(r[1])
        if not ds:
            continue
        e = day(ds)
        e["o"] += _parse_num(r[19]) or _parse_num(r[14])
        e["oe"] += _parse_num(r[7]) + _parse_num(r[10])
        e["ol"] += _parse_num(r[11])
        e["on"] += 1

    if not by:
        out["ok"] = False
        out["error"] = ", ".join(errs) or "no rows"
        return out

    days = []
    for ds in sorted(by):
        e = by[ds]
        for k in ("sr", "sl", "sv", "s", "ex", "x78", "f", "fe", "fl", "o", "oe", "ol"):
            e[k] = round(e[k], 1)
        days.append(e)
    out["days"] = days
    out["first"] = days[0]["d"]
    out["last"] = days[-1]["d"]
    if errs:
        out["ok"] = False
        out["error"] = ", ".join(errs)
    print("CLEAN_REV", len(days), "days ·", out["first"], "~", out["last"],
          "· 7·8층 매출 제외", excl_rows, "rows", round(excl_amount, 1),
          "(리더 수당 유지", round(excl_leader, 1), ")")
    return out


