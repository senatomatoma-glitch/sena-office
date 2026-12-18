"""Pure property-management KPIs, staff conversion and FY sales periods.

This module does not fetch/write Google Sheets. The Office runner supplies
the source rows, JST date and the generic period bucket builder.
"""
import re
from datetime import datetime, timedelta, timezone
from form_regions import REGION_META
from office_homecare_core import _parse_num

MANAGED_TAB = "FY24관리용시트(24.11~)"
MANAGED_MIN = (24, 12)   # 24/12부터. 24/11 이전(24년)은 뺀다.
# ＃(A열, 행 번호)는 채워져 있어도 '날짜만 있는 빈 줄'로 본다.
MANAGED_BLANK_IGNORE = (0,)
# _re_region_key 는 한글 라벨을 돌려주고, 화면 시리즈 키는 form_regions.REGION_META 의 영문 키다.
RE_REGION_TO_META = {"오사카": "osaka", "도쿄": "tokyo", "후쿠오카": "fukuoka",
                     "홋카이도": "hokkaido", "나고야": "nagoya", "기타": "etc"}


def _is_date_only_row(row: list, date_col: int = 1, entry_end: int = 14) -> bool:
    """입력일(date_col, B열) 말고 **입력 칸(＃~重説実施日, A~O열)**이 전부 빈 줄인지.

    2026-12-14 세나님 지시("날짜만 있는 빈 줄은 집계에서 빼줘"): 시트 아래쪽
    297~352행에 26/12 날짜만 56줄 있어 설문 추이가 26/12 111건으로 부풀었다.
    그 줄들은 T·V·W열에 드롭다운 기본값('안내전'·'미확인'·'서류계약')이,
    AD~AF열에 #N/A 수식이 따라 넘어와 있어 '전쳬가 빈 줄'로는 걸러지지 않는다.
    그래서 담당자·지역·진행도·고객 이름처럼 사람이 접수할 때 적는 A~O열만 보고,
    한 칸이라도 값이 있으면 실제 접수 건으로 1건 센다(진행도만 공란인 건도 그대로 센다).
    """
    last = max(entry_end, date_col)
    for i in range(min(len(row), last + 1)):
        if i == date_col or i in MANAGED_BLANK_IGNORE:
            continue
        if str(row[i] if row[i] is not None else "").strip():
            return False
    return True


def _fy_key(yy: str, mm: str) -> int:
    """'26/12' → 2027, '26/11' → 2026 — 회계연도(12/1~익년 11/30) 끝나는 해."""
    y = 2000 + int(yy)
    return y + 1 if mm == "12" else y


def build_managed_periods(rows: list, today_d, *, _form_buckets) -> dict:
    """FY24관리용시트 B열(입력일)·K열(지역)로 월별(최근 12개월)·분기별·회계연도별을 만든다."""
    months, years = {}, {}
    quarters = {}
    region_months, region_years = {}, {}
    region_quarters = {}
    blank_rows = 0   # 날짜만 있는 빈 줄(집계 제외) — 확인용으로 화면 데이터에 남긴다.
    # 지역 열은 머리글로 찾는다 — 2026-12-11 현재 실제 위치는 7번째(지역\n地域)이고,
    # 예전 고정값 10번째는 메모 열이라 모든 건이 '기타'로 빠졌다.
    hdr = rows[11] if len(rows) > 11 else []
    rcol = None
    entry_end = None   # 重説実施日/契約実施日 = 입력 칸의 마지막 열(O열)
    for i, h in enumerate(hdr):
        head = str(h).replace("\n", "").replace(" ", "")
        if rcol is None and head.startswith("지역"):
            rcol = i
        elif entry_end is None and head.startswith("重説実施日"):
            entry_end = i
    if rcol is None:
        rcol = 7
    if entry_end is None:
        entry_end = 14
    for row in rows:
        b = str(row[1] if len(row) > 1 else "").strip()
        if not re.match(r"^\d{2}/\d{2}$", b):
            continue
        yy, mm = b[:2], b[3:5]
        if not yy.isdigit() or (int(yy), int(mm)) < MANAGED_MIN:  # 24/11 이전은 제외
            continue
        if _is_date_only_row(row, entry_end=entry_end):   # 날짜만 있고 입력 칸이 전부 빈 줄은 세지 않는다
            blank_rows += 1
            continue
        fy = _fy_key(yy, mm)
        mk, yk = f"20{yy}-{mm}", f"FY{fy}"
        qk = (fy, _re_quarter_no(int(mm)))          # 회계연도 분기 Q1(12~2월)~Q4(9~11월)
        reg = RE_REGION_TO_META.get(_re_region_key(row[rcol] if len(row) > rcol else ""), "etc")
        months[mk] = months.get(mk, 0) + 1
        years[yk] = years.get(yk, 0) + 1
        quarters[qk] = quarters.get(qk, 0) + 1
        rm = region_months.setdefault(reg, {})
        rm[mk] = rm.get(mk, 0) + 1
        ry = region_years.setdefault(reg, {})
        ry[yk] = ry.get(yk, 0) + 1
        rq = region_quarters.setdefault(reg, {})
        rq[qk] = rq.get(qk, 0) + 1
    if not months:
        return {}

    out = {"excluded_blank": blank_rows}
    buckets = _form_buckets(today_d, "month", [12])  # 기존 월별 창(예: 26/01~26/12) 그대로
    series = {"all": []}
    for key, _, _ in REGION_META:
        series[key] = []
    for b in buckets:
        series["all"].append(months.get(b["key"], 0))
        for key, _, _ in REGION_META:
            series[key].append(region_months.get(key, {}).get(b["key"], 0))
    b0, bn = buckets[0], buckets[-1]
    out["month"] = {
        "label": "월별",
        "span": f"{b0['key'][2:4]}/{b0['key'][5:7]}~{bn['key'][2:4]}/{bn['key'][5:7]}",
        "buckets": buckets,
        "series": series,
        "sum": sum(series["all"]),
        "src": "fy24",
    }

    # 분기별 = 회계연도 분기(Q1 12~2월·Q2 3~5월·Q3 6~8월·Q4 9~11월).
    # 데이터가 처음 잡힌 분기부터 이번 분기까지 **한 칸도 빼지 않고** 0 막대까지 채운다
    # (매출 `💰 매출` 분기별과 같은 방식 — 실적이 없던 분기가 사라지지 않고 보이게).
    cur_fy = _re_fy(today_d.year, today_d.month)
    cur_q = (cur_fy, _re_quarter_no(today_d.month))
    qkeys = []
    if quarters:
        fy, q = min(quarters)
        if (fy, q) <= cur_q:
            while (fy, q) <= cur_q:
                qkeys.append((fy, q))
                q += 1
                if q > 4:
                    fy, q = fy + 1, 1
    def _q_span(fy: int, q: int) -> str:
        """Q1만 해를 넘긴다(12~2월). 나머지는 회계연도 안에서 석 달씩."""
        return (f"{str(fy - 1)[2:]}/12~{str(fy)[2:]}/02" if q == 1
                else f"{str(fy)[2:]}/{3 * (q - 1):02d}~{str(fy)[2:]}/{3 * q - 1:02d}")
    qbuckets = []
    for fy, q in qkeys:
        cur = (fy, q) == cur_q
        span = _q_span(fy, q)
        qbuckets.append({
            "key": f"FY{fy}Q{q}",
            "label": f"FY{str(fy)[2:]}Q{q}",
            "full": (f"FY{fy} Q{q} ({span.split('~')[0]}~진행)" if cur
                     else f"FY{fy} Q{q} ({span})"),
            "current": cur,
        })
    qseries = {"all": []}
    for key, _, _ in REGION_META:
        qseries[key] = []
    for (fy, q) in qkeys:
        qseries["all"].append(quarters.get((fy, q), 0))
        for key, _, _ in REGION_META:
            qseries[key].append(region_quarters.get(key, {}).get((fy, q), 0))
    out["quarter"] = {
        "label": "분기별",
        "span": (f"FY{str(qkeys[0][0])[2:]} Q{qkeys[0][1]}~FY{str(qkeys[-1][0])[2:]} Q{qkeys[-1][1]}"
                 if qkeys else ""),
        "buckets": qbuckets,
        "series": qseries,
        "sum": sum(qseries["all"]),
        "src": "fy24",
        "note": "회계연도 Q1(12~2월)·Q2(3~5월)·Q3(6~8월)·Q4(9~11월)",
    }

    # 연도별 = 회계연도: FY25(2024.12~2025.11) 처럼 라벨을 짧게, 툴팁에 기간을 적는다.
    ybuckets = [{
        "key": y,
        "label": y,
        "full": f"{y}({int(y[2:]) - 1}.12~{y[2:]}.11)",
    } for y in sorted(years, key=lambda s: int(s[2:]))]
    yseries = {"all": []}
    for key, _, _ in REGION_META:
        yseries[key] = []
    for b in ybuckets:
        yseries["all"].append(years.get(b["key"], 0))
        for key, _, _ in REGION_META:
            yseries[key].append(region_years.get(key, {}).get(b["key"], 0))
    out["year"] = {
        "label": "연도별",
        "span": f"{ybuckets[0]['label']}~{ybuckets[-1]['label']}" if ybuckets else "",
        "buckets": ybuckets,
        "series": yseries,
        "sum": sum(yseries["all"]),
        "src": "fy24",
    }
    return out


RE_STAGES = [
    ("10-1", "① 신청중"),
    ("10-2", "② 서류 작성중"),
    ("10-3", "③ 重説 대기"),
    ("13", "④ 입주 대기"),
    ("14", "⑤ 중개료 입금·AD 미입금"),
    ("15", "⑥ 입주완료·AD 대기"),
    ("16", "⑦ 중개료·AD 입금완료"),
    ("17", "⑧ AD서류 미입수"),
    ("18", "⑨ 완료"),
]


def _re_stage_code(status: str) -> str:
    """'10-1. 모시코미중（①申し込む中）' → '10-1'."""
    m = re.match(r"^\s*(\d{2}(?:-\d)?)\s*\.", str(status or ""))
    return m.group(1) if m else ""


# ───────── 담당자별 성약률 (🏢 부동산사업 탭 맨 아래 '🎯 멤버별 성약률') ─────────
# 진행도(L열) 앞머리 코드로 성약/실패/진행중을 가른다.
RE_CONV_WON = {"13", "14", "15", "16", "17", "18"}    # 입주 대기 ~ 완료 = 성약
RE_CONV_LOST = {"19", "20", "21"}                       # 실패·이탈
# 지역(K열)은 5대 지역으로 묶고 나머지(교토·카나가와·효고·공란 등)는 기타로.
RE_CONV_REGIONS = [("오사카", "오사카"), ("도쿄", "도쿄"), ("후쿠오카", "후쿠오카"),
                   ("홋카이도", "홋카이도"), ("아이치", "나고야")]
RE_CONV_ETC = "기타"
RE_CONV_MONTHS = 12
RE_CONV_YEARS = 3
# 세나 대표가 직접 넣은 건과 金城·宮下 등 관리 건은 영업 멤버 성약률에서 뺀다(사용자 지시 2026-12-05).
RE_CONV_SKIP = ("セナ", "세나", "金城", "宮下")


def _re_staff_name(raw: str) -> str:
    """'07イム' → '07 イム' — 공백만 정리해 같은 담당자를 한 이름으로 모은다."""
    t = re.sub(r"\s+", " ", str(raw or "")).strip()
    m = re.match(r"^(\d{2})\s*(.+)$", t)
    return f"{m.group(1)} {m.group(2).strip()}" if m else t


def _re_region_key(raw: str) -> str:
    s = str(raw or "").strip()
    for needle, label in RE_CONV_REGIONS:
        if s.startswith(needle):
            return label
    return RE_CONV_ETC


def _re_outcome(raw: str) -> str:
    """진행도 문자열 → 'won' | 'lost' | 'open' (공란은 '')."""
    m = re.match(r"^\s*(\d{2}(?:-\d)?)\s*\.", str(raw or ""))
    if not m:
        return ""
    code = m.group(1)
    if code in RE_CONV_WON:
        return "won"
    if code in RE_CONV_LOST:
        return "lost"
    return "open"


def _re_conv_block(c: dict) -> dict:
    total = c.get("total", 0)
    won = c.get("won", 0)
    lost = c.get("lost", 0)
    return {
        "total": total,
        "won": won,
        "lost": lost,
        "open": total - won - lost,
        "rate": round(won * 100.0 / total, 1) if total else 0,
    }


def _re_rev_add(store: dict, key: str, amount: float) -> None:
    """매출 버킷(전체·연도·월·지역)에 한 건을 더한다 — 건수와 금액을 같이 센다."""
    c = store.setdefault(key, {"revenue": 0.0, "cases": 0})
    c["revenue"] += amount
    c["cases"] += 1


def _re_staff_conversion(rows: list, today) -> dict:
    """FY24관리용시트 데이터로 담당자별 성약률·매출(전체·연도·월·지역)을 만든다.

    성약률은 입력일(B열) 기준으로 센다 — 모시코미 들어간 달(D열)은 실패·이탈 건이 비어 있어 빠진다.
    진행도(L열)가 공란인 행은 '아직 단계가 안 적힌 줄'이라 집계에서 뺀다.
    연도별은 회계연도(12/1~익년 11/30) 기준 — 24/12~25/11 = FY2025, 25/12~26/11 = FY2026
    (설문 추이 연도별과 같은 기준, 세나님 지시 2026-12-08).
    24/11 이전(95건)은 누적·월별·지역별·연도별 **모든 집계**에서 뺀다 — 상단 누적과
    연도별 합이 같은 1,896건이 되도록 통일(세나님 지시 2026-12-08 01:13).

    멤버별 매출(2026-12-18 세나님 요청 "여기에 멤버별 매출도 넣어줘")은 위 매출 카드와
    같은 규칙으로 센다 — 모시코미 들어간 달(D열) · 매출(1)(2) 칸이 있는 행만 · 24/12 이후.
    진행도가 비어 있어도 매출이 잡힌 행은 매출에 넣는다(매출 카드 합계와 맞추기 위해).
    담당자는 성약률과 같이 정리한 이름으로 묶고, 세나·金城·宮下·관리 건은 뺀다.
    """
    # 진행도 열도 시트가 바뀌면 밀린다 — 머리글로 찾고, 없을 때만 기존 위치(8, 구 11)를 쓴다.
    hdr = rows[11] if len(rows) > 11 else []
    def _cov(prefix, default):
        for i, h in enumerate(hdr):
            if str(h).replace("\n", "").replace(" ", "").startswith(prefix):
                return i
        return default

    # 지역(K열)도 시트가 바뀌면 밀린다 — 2026-12-11 현재 실제 위치는 7번째(지역\n地域)인데
    # 코드가 10번째(なんでも뭐든지 메모)를 읽어 모든 건이 '기타'로 빠지고 지역별 차트가 비었다.
    region_col = _cov("지역", 10)
    stage_col = _cov("진행도進捗状況", 8)
    # 매출도 열이 밀린다(2026-12-10 매출 열 두 칸 밀림) — 매출 카드와 같은 머리글로 찾는다.
    rev_month_col = _cov("모시코미들어간달", 3)
    rev1_col = _cov("매출売上(1)", 28)
    rev2_col = _cov("매출売上(2)", 37)

    cur = today.replace(day=1)
    tmon = cur.year * 12 + (cur.month - 1)
    months = []
    for i in range(RE_CONV_MONTHS - 1, -1, -1):
        t = tmon - i
        months.append(f"{(t // 12) % 100:02d}/{t % 12 + 1:02d}")

    years_seen = set()
    agg = {}   # name -> {"all": {...}, "y": {...}, "m": {...}, "r": {...}, "rev": {...}}
    rev_excluded = {}   # 성약률 카드에 없는 담당자(진행도가 모두 빈 줄)의 매출 — 확인용
    for row in rows:
        name = _re_staff_name(row[4] if len(row) > 4 else "")
        if not name or any(s in name for s in RE_CONV_SKIP):
            continue
        a = agg.setdefault(name, {"all": {}, "y": {}, "m": {}, "r": {},
                                  "rev": {"all": {}, "y": {}, "m": {}, "r": {}}})
        region = _re_region_key(row[region_col] if len(row) > region_col else "")

        # ① 성약률 — 입력일(B열) + 진행도(L열), 24/12 이후.
        b = str(row[1] if len(row) > 1 else "").strip()
        out = _re_outcome(row[stage_col] if len(row) > stage_col else "")
        if re.match(r"^\d{2}/\d{2}$", b) and out and (int(b[:2]), int(b[3:5])) >= MANAGED_MIN:
            fy = f"FY{_fy_key(b[:2], b[3:5])}"
            years_seen.add(fy)
            bags = [(a["all"], ""), (a["m"], b), (a["r"], region), (a["y"], fy)]
            for bag, key in bags:
                c = bag.setdefault(key, {"total": 0, "won": 0, "lost": 0, "open": 0})
                c["total"] += 1
                c[out] += 1

        # ② 멤버별 매출 — 모시코미 들어간 달(D열) + 매출(1)(2), 24/12 이후(매출 카드와 같은 규칙).
        mk = str(row[rev_month_col] if len(row) > rev_month_col else "").strip()
        if not re.match(r"^\d{2}/\d{2}$", mk) or (int(mk[:2]), int(mk[3:5])) < MANAGED_MIN:
            continue
        r1 = _parse_num(row[rev1_col] if len(row) > rev1_col else 0)
        r2 = _parse_num(row[rev2_col] if len(row) > rev2_col else 0)
        rev = r1 if r1 > 0 else r2
        if rev <= 0:
            continue
        rfy = f"FY{_fy_key(mk[:2], mk[3:5])}"
        years_seen.add(rfy)
        store = a["rev"]
        for bag, key in ((store["all"], ""), (store["m"], mk),
                         (store["r"], region), (store["y"], rfy)):
            _re_rev_add(bag, key, rev)

    years = sorted(years_seen)[-RE_CONV_YEARS:]
    members = []
    for name, a in sorted(agg.items(), key=lambda kv: -kv[1]["all"].get("", {}).get("total", 0)):
        base = _re_conv_block(a["all"].get("", {}))
        rev_agg = a["rev"]
        rev_all = rev_agg["all"].get("", {"revenue": 0.0, "cases": 0})
        if not base["total"]:
            # 진행도가 모두 빈 담당자는 카드가 없다 — 매출만 남으므로 조용히 빼고 기록한다.
            if rev_all["cases"]:
                rev_excluded[name] = round(rev_all["revenue"])
            continue
        closed = base["won"] + base["lost"]
        base["closed_rate"] = round(base["won"] * 100.0 / closed, 1) if closed else 0
        base["name"] = name
        # 라벨은 설문 추이 연도별과 같은 FY2025, 툴팁에는 그 기간(FY2025(2024.12~2025.11))을 적는다.
        base["years"] = [
            dict(_re_conv_block(a["y"].get(y, {})), label=y,
                 full=f"{y}({int(y[2:]) - 1}.12~{y[2:]}.11)")
            for y in years
        ]
        base["months"] = [dict(_re_conv_block(a["m"].get(m, {})), label=m) for m in months]
        base["regions"] = [
            dict(_re_conv_block(a["r"].get(label, {})), label=label)
            for _, label in RE_CONV_REGIONS + [("", RE_CONV_ETC)]
        ]
        # 누적 매출 + 탭(연도·월·지역)마다 같은 버킷에 매출을 붙인다(없는 달은 0).
        base["revenue"] = {
            "total": round(rev_all["revenue"]),
            "cases": rev_all["cases"],
            "avg": round(rev_all["revenue"] / rev_all["cases"]) if rev_all["cases"] else 0,
        }
        for buckets, kind in ((base["years"], "y"), (base["months"], "m"),
                              (base["regions"], "r")):
            for bucket in buckets:
                c = rev_agg[kind].get(bucket["label"], {"revenue": 0.0, "cases": 0})
                bucket["revenue"] = round(c["revenue"])
                bucket["rev_cases"] = c["cases"]
        members.append(base)

    out = {
        "as_of": today.strftime("%Y-%m-%d"),
        "years": years,
        "members": members,
        "revenue_total": sum(m["revenue"]["total"] for m in members),
        "revenue_cases": sum(m["revenue"]["cases"] for m in members),
    }
    if rev_excluded:
        out["revenue_excluded"] = rev_excluded
    return out


RE_REV_MONTHS = 12      # 월별 탭: 오늘 기준 최근 12개월
RE_REV_QUARTERS = 12    # 분기별 탭: 최근 12분기(=3회계연도)
RE_REV_YEARS = 5        # 연도별 탭: 최근 5회계연도


def _re_fy(y: int, m: int) -> int:
    """(2026, 12) → 2027 — 회계연도(12/1~익년 11/30) 끝나는 해."""
    return y + 1 if m == 12 else y


def _re_quarter_no(m: int) -> int:
    """회계연도 분기: Q1(12~2월)·Q2(3~5월)·Q3(6~8월)·Q4(9~11월)."""
    return ((m - 12) % 12) // 3 + 1


def _re_rev_periods(by_month: dict, today_d) -> dict:
    """`FY24관리용시트`의 매출(D열 모시코미 들어간 달)을 월별·분기별·연도별로 묶는다.

    - 월별: 오늘 기준 최근 12개월(예: 26/01~26/12)
    - 분기별: 회계연도 분기 — Q1(12~2월)·Q2(3~5월)·Q3(6~8월)·Q4(9~11월), 예: FY25Q1~FY27Q1
    - 연도별: 회계연도(12/1~익년 11/30), 예: FY2025(24/12~25/11)
    24/11 이전 행은 설문 추이·성약률과 같은 기준으로 뺀다(대상 = 24/12 이후).
    매출이 안 잡힌 달도 0 막대로 남겨 '그 달 실적이 없었다'가 보이게 한다.
    """
    def mkey(t: int) -> str:
        return f"{(t // 12) % 100:02d}/{t % 12 + 1:02d}"

    cur_t = today_d.year * 12 + (today_d.month - 1)
    cur_key = mkey(cur_t)
    floor_t = (2000 + MANAGED_MIN[0]) * 12 + (MANAGED_MIN[1] - 1)          # 24/12
    first_t = max(floor_t, cur_t - (RE_REV_MONTHS - 1))

    def cell(key):
        b = by_month.get(key) or {}
        rev = float(b.get("revenue", 0.0) or 0.0)
        cases = int(b.get("rev_cases", 0) or 0)
        return rev, cases, (round(rev / cases) if cases else 0)

    # ── 월별: 오늘 기준 최근 12개월 ──
    month_b = []
    for t in range(first_t, cur_t + 1):
        k = mkey(t)
        rev, cases, avg = cell(k)
        y, m = 2000 + int(k[:2]), int(k[3:5])
        cur = k == cur_key
        month_b.append({
            "id": k, "label": k,
            "full": f"{y}년 {m}월 ({k})" + (" · 진행" if cur else ""),
            "revenue": round(rev), "cases": cases, "avg_unit": avg,
            "current": cur,
        })

    # ── 분기별: 24/12가 속한 분기(FY2025 Q1)부터 이번 분기까지 ──
    qagg = {}
    for t in range(floor_t, cur_t + 1):
        k = mkey(t)
        y, m = 2000 + int(k[:2]), int(k[3:5])
        qk = (_re_fy(y, m), _re_quarter_no(m))
        rev, cases, _ = cell(k)
        a = qagg.setdefault(qk, {"revenue": 0.0, "cases": 0})
        a["revenue"] += rev
        a["cases"] += cases
    qkeys = sorted(qagg)[-RE_REV_QUARTERS:]
    cur_q = (_re_fy(today_d.year, today_d.month), _re_quarter_no(today_d.month))
    quarter_b = []
    for fy, q in qkeys:
        a = qagg[(fy, q)]
        rev, cases = a["revenue"], a["cases"]
        # Q1만 해를 넘긴다(12~2월). 나머지는 회계연도 안에서 석 달씩: Q2 3~5월·Q3 6~8월·Q4 9~11월.
        span = (f"{str(fy - 1)[2:]}/12~{str(fy)[2:]}/02" if q == 1
                else f"{str(fy)[2:]}/{3 * (q - 1):02d}~{str(fy)[2:]}/{3 * q - 1:02d}")
        cur = (fy, q) == cur_q
        quarter_b.append({
            "id": f"FY{fy}Q{q}", "label": f"FY{str(fy)[2:]}Q{q}",
            "full": f"FY{fy} Q{q} ({span.split('~')[0]}~진행)" if cur else f"FY{fy} Q{q} ({span})",
            "revenue": round(rev), "cases": cases,
            "avg_unit": round(rev / cases) if cases else 0,
            "current": cur,
        })

    # ── 연도별: 회계연도(12/1~익년 11/30) ──
    yagg = {}
    for t in range(floor_t, cur_t + 1):
        k = mkey(t)
        y, m = 2000 + int(k[:2]), int(k[3:5])
        fy = _re_fy(y, m)
        rev, cases, _ = cell(k)
        a = yagg.setdefault(fy, {"revenue": 0.0, "cases": 0})
        a["revenue"] += rev
        a["cases"] += cases
    ykeys = sorted(yagg)[-RE_REV_YEARS:]
    cur_fy = _re_fy(today_d.year, today_d.month)
    year_b = []
    for fy in ykeys:
        a = yagg[fy]
        rev, cases = a["revenue"], a["cases"]
        cur = fy == cur_fy
        year_b.append({
            "id": f"FY{fy}", "label": f"FY{fy}",
            "full": (f"FY{fy} ({str(fy - 1)[2:]}/12~진행)" if cur
                     else f"FY{fy} ({str(fy - 1)[2:]}/12~{str(fy)[2:]}/11)"),
            "revenue": round(rev), "cases": cases,
            "avg_unit": round(rev / cases) if cases else 0,
            "current": cur,
        })

    def block(key, title, buckets, span, note):
        rev = sum(b["revenue"] or 0 for b in buckets)
        cases = sum(b["cases"] or 0 for b in buckets)
        return {
            "key": key, "title": title, "span": span, "buckets": buckets,
            "sum_revenue": rev, "sum_cases": cases,
            "avg_unit": round(rev / cases) if cases else 0, "note": note,
        }

    return {
        "month": block("month", "월별", month_b,
                       f"{month_b[0]['label']}~{month_b[-1]['label']}" if month_b else "",
                       f"최근 {RE_REV_MONTHS}개월"),
        "quarter": block("quarter", "분기별", quarter_b,
                         (f"FY{str(qkeys[0][0])[2:]} Q1~FY{str(qkeys[-1][0])[2:]} Q{qkeys[-1][1]}"
                          if qkeys else ""),
                         "회계연도 Q1(12~2월)·Q2(3~5월)·Q3(6~8월)·Q4(9~11월)"),
        "year": block("year", "연도별", year_b,
                      f"FY{ykeys[0]}~FY{ykeys[-1]}" if ykeys else "",
                      "회계연도(12/1~익년 11/30)"),
        "base": "24/12 이후(24/11 이전 제외)",
    }


def build_real_estate_rows(rows: list, today_d) -> dict:
    """'FY24관리용시트(24.11~)'의 매출·진행 정보를 뽑는다(미수금·월별 매출·담당자별 매출).

    rows 를 넘기면 main 이 읽어 둔 값을 그대로 쓴다(설문 추이와 같은 시트를 두 번 읽지 않게).
    """
    if not rows or len(rows) < 13:
        return {}

    # 미수금은 열 위치가 밀려도 찾을 수 있게 머리글("未収入金")로 열을 찾는다.
    uncollected = 0.0
    if len(rows) > 1:
        for i, h in enumerate(rows[0]):
            if "未収" in str(h):
                uncollected = _parse_num(rows[1][i]) if i < len(rows[1]) else 0.0
                break

    # 열 위치는 시트가 바뀌면 밀린다(2026-12-10 매출 열이 두 칸 밀려 12월이 0건으로 보였다).
    # 머리글로 열을 찾고, 못 찾을 때만 기존 고정 위치를 쓴다.
    hdr = rows[11] if len(rows) > 11 else []
    def col_of(prefix, default):
        for i, h in enumerate(hdr):
            if str(h).replace("\n", "").replace(" ", "").startswith(prefix):
                return i
        return default
    C_MONTH = col_of("모시코미들어간달", 3)
    C_STAGE = col_of("진행도進捗状況", 11)
    C_STAFF = col_of("담당자", 4)
    C_REV1 = col_of("매출売上(1)", 28)
    C_REV2 = col_of("매출売上(2)", 37)

    by_month = {}
    all_cases = {}  # 매출이 비어 있어도 이번 달 신청 건수는 세기 위해 따로 센다
    stages = {}  # month -> {code: count}
    for row in rows[12:]:
        m = str(row[C_MONTH] if len(row) > C_MONTH else "").strip()
        if not re.match(r"^\d{2}/\d{2}$", m):
            continue
        all_cases[m] = all_cases.get(m, 0) + 1
        code = _re_stage_code(row[C_STAGE] if len(row) > C_STAGE else "")
        if code:
            c = stages.setdefault(m, {})
            c[code] = c.get(code, 0) + 1
        staff = str(row[C_STAFF] if len(row) > C_STAFF else "").strip() or "미지정"
        rev1 = _parse_num(row[C_REV1] if len(row) > C_REV1 else 0)
        rev2 = _parse_num(row[C_REV2] if len(row) > C_REV2 else 0)
        rev = rev1 if rev1 > 0 else rev2
        if rev <= 0:  # 매출이 잡히지 않은 행은 매출 지표에서 뺀다
            continue
        b = by_month.setdefault(m, {"month": m, "rev_cases": 0, "revenue": 0.0, "staff": {}})
        b["rev_cases"] += 1
        b["revenue"] += rev
        s = b["staff"].setdefault(staff, {"name": staff, "cases": 0, "revenue": 0.0})
        s["cases"] += 1
        s["revenue"] += rev

    months_sorted = sorted(by_month.keys(), reverse=True)
    recent_months = []
    for m in months_sorted[:3]:
        b = by_month[m]
        avg = (b["revenue"] / b["rev_cases"]) if b["rev_cases"] else 0.0
        recent_months.append({
            "month": m,
            "rev_cases": b["rev_cases"],
            "revenue": round(b["revenue"]),
            "avg_unit": round(avg),
        })

    def staff_list_of(month_key):
        b = by_month.get(month_key)
        if not b:
            return []
        tot = b["revenue"] or 1.0
        out = []
        for s in sorted(b["staff"].values(), key=lambda x: -x["revenue"]):
            out.append({
                "name": s["name"],
                "cases": s["cases"],
                "revenue": round(s["revenue"]),
                "share": round(s["revenue"] * 100 / tot),
            })
        return out

    # The runner supplies a JST date, so offline comparisons remain deterministic.
    cur_key = today_d.strftime("%y/%m")
    prev_key = (today_d.replace(day=1) - timedelta(days=1)).strftime("%y/%m")
    prev2_key = (today_d.replace(day=1) - timedelta(days=1)).replace(day=1)
    prev2_key = (prev2_key - timedelta(days=1)).strftime("%y/%m")
    # 담당자별 매출은 '완료된 지난달'을 기본으로, 이번 달 진행분은 따로 붙인다.
    full_key = prev_key if by_month.get(prev_key) else next(
        (m for m in months_sorted if m != cur_key), (months_sorted[0] if months_sorted else "")
    )
    cur_info = by_month.get(cur_key) or {}
    prev_info = by_month.get(prev_key) or {}

    def stage_list_of(month_key):
        counts = stages.get(month_key) or {}
        return [
            {"code": code, "label": label, "count": counts[code]}
            for code, label in RE_STAGES if counts.get(code)
        ]

    def month_block(month_key, info):
        cases = info.get("rev_cases", 0) or 0
        rev = info.get("revenue", 0.0) or 0.0
        return {
            "month": month_key,
            "rev_cases": cases,
            "revenue": round(rev),
            "avg_unit": round(rev / cases) if cases else 0,
            "all_cases": all_cases.get(month_key, 0),
        }

    # 담당자별 매출 비교: 당월 + 과거 2개월(총 3개월)을 달마다 같은 모양으로 담는다.
    staff_months = [
        {
            "month": m,
            "staff": staff_list_of(m),
            "rev_cases": (by_month.get(m) or {}).get("rev_cases", 0) or 0,
            "revenue": round((by_month.get(m) or {}).get("revenue", 0.0) or 0.0),
            "current": m == cur_key,
        }
        for m in (prev2_key, prev_key, cur_key)
    ]

    return {
        "uncollected": round(uncollected),
        "months": recent_months,
        "staff_month": full_key,
        "staff": staff_list_of(full_key),
        "staff_months": staff_months,
        "rev_periods": _re_rev_periods(by_month, today_d),
        "staff_conversion": _re_staff_conversion(rows, today_d),
        "cur_month": cur_key if (cur_info or all_cases.get(cur_key)) else "",
        "cur_staff": staff_list_of(cur_key),
        "cur_revenue": round(cur_info.get("revenue", 0)),
        "cur_rev_cases": cur_info.get("rev_cases", 0),
        "cur_block": month_block(cur_key, cur_info),
        "cur_stages": stage_list_of(cur_key),
        "prev_month": prev_key,
        "prev_block": month_block(prev_key, prev_info),
        "prev_stages": stage_list_of(prev_key),
        "as_of": today_d.strftime("%Y-%m-%d"),
    }


