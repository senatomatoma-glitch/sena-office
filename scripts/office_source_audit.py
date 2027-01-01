"""Independent checks on the Office source tables. No row data in errors or logs."""
from datetime import date, datetime, timedelta
import re


class IncompleteBatch(RuntimeError):
    """An unusable successful response, not a transport or permissions error."""


CORE_RANGES = ("접수 큐!A5:Q", "의견 정리!A1:G", "완료 보관!A1:R", "💬 라운지!A1:F")


def core_row_counts(batch):
    """Interior blank rows cannot conceal a missing record of the same extent."""
    return [max(0, sum(bool(row) for row in rows) - 1) for rows in batch]


def read_core_batch(token, fetch, previous):
    """Re-read a short or malformed batch once, never mix two different reads.

    A shrinking queue can be legitimate. Require confirmation before accepting
    reductions. A previously populated history returned as headers alone is
    not usable evidence of a reset. Keep the published copy in that case.
    """
    sizes = previous.get("_core_row_counts") or [
        len(previous.get("tickets") or []), len(previous.get("opinions") or []),
        max(0, (previous.get("done_total") or 0) - len(previous.get("tickets") or [])),
        len(previous.get("lounge") or [])]
    short = None
    for attempt in range(2):
        try:
            batch = fetch(token, list(CORE_RANGES))
            if (not isinstance(batch, list) or len(batch) != len(CORE_RANGES)
                    or any(not isinstance(rows, list) or not rows or not any(rows)
                           or not all(isinstance(row, list) for row in rows) for rows in batch)):
                raise IncompleteBatch("OFFICE_CORE_INCOMPLETE")
            counts = core_row_counts(batch)
            if any(sizes[i] and not counts[i] for i in (1, 2, 3)):
                raise IncompleteBatch("OFFICE_CORE_EMPTY_HISTORY")
            if any(n < old for n, old in zip(counts, sizes)):
                if attempt == 0:
                    short = counts
                    raise IncompleteBatch("OFFICE_CORE_SHRANK")
                if counts != short:
                    raise IncompleteBatch("OFFICE_CORE_UNCONFIRMED_REDUCTION")
            if attempt:
                print("OFFICE_CORE_REREAD recovered")
            return batch
        except IncompleteBatch:
            if attempt:
                print("OFFICE_CORE_REREAD unverified keep_previous")
                raise
            print("OFFICE_CORE_REREAD requested")


def _label(cell):
    return re.sub(r"[\s·ㆍ]", "", str(cell or "")).lower()


# ── 접수 큐 마감 기한(N열) 정규화·열 밀림 감지 ─────────────────────────────
# 2027-01-01 사고: 시트에서 `46389.99931`(날짜 서식을 잃은 시리얼)과
# `2027-01-01 5:00`(한 자리 시)이 그대로 대시보드에 들어와 기한 초과 판정이
# 빠졌고, N~Q열이 한 칸 밀린 행(T-425)은 제목이 마감 자리로 읽혔다.
# 여기서 표준형으로 맞추고, 밀린 행은 조용히 넘기지 않고 note로 드러낸다.
DEADLINE_PLACEHOLDERS = {"", "상시", "미정", "-"}
DEADLINE_SERIAL_MIN = 36526   # 2000-01-01 (엑셀/구글 시트 시리얼)
DEADLINE_SERIAL_MAX = 73051   # 2100-01-01
_DEADLINE_TEXT_RE = re.compile(
    r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})"
    r"(?:[ T]+(\d{1,2}):(\d{2})(?::\d{2})?)?(?:\s*JST)?$")
_DEADLINE_SERIAL_RE = re.compile(r"^\d{4,6}(?:\.\d+)?$")
_TICKET_LINE_RE = re.compile(r"^T-\d+$", re.I)


def normalize_deadline(raw):
    """마감 기한 셀을 대시보드가 읽는 'YYYY-MM-DD HH:MM' 꼴로 맞춘다.

    ① 시트가 날짜 서식을 잃고 숫자(시리얼)로 돌려준 값(예: 46389.99931)을
       1899-12-30 기준 날짜·시각으로 환산한다(소수부 = 하루 안의 시각, 시트 시간대 기준).
       46389.99931 → '2027-01-02 23:59'. 소수부가 없으면 날짜만('2027-01-02').
    ② 한 자리 시('2027-01-01 5:00')는 0을 채워 '2027-01-01 05:00'으로 만든다.
    빈 값·'상시'·'미정'·이미 표준형·알아볼 수 없는 글자는 그대로 돌려준다.
    """
    if raw is None or isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        text = ("%f" % raw).rstrip("0").rstrip(".") if isinstance(raw, float) else str(raw)
        was_number = True
    else:
        text = str(raw).strip()
        was_number = False
    if not text:
        return raw
    if _DEADLINE_SERIAL_RE.match(text):
        serial = float(text)
        if DEADLINE_SERIAL_MIN <= serial < DEADLINE_SERIAL_MAX:
            days = int(serial)
            minutes = int(round((serial - days) * 1440))
            if minutes >= 1440:
                days += 1
                minutes -= 1440
            try:
                day = date(1899, 12, 30) + timedelta(days=days)
            except (OverflowError, ValueError):
                return raw
            if minutes == 0:
                return day.isoformat()
            return "%s %02d:%02d" % (day.isoformat(), minutes // 60, minutes % 60)
    if was_number:
        return raw
    match = _DEADLINE_TEXT_RE.match(text)
    if not match:
        return raw
    year, month, day_no = int(match.group(1)), int(match.group(2)), int(match.group(3))
    try:
        datetime(year, month, day_no)
    except ValueError:
        return raw
    if not match.group(4):
        iso = "%04d-%02d-%02d" % (year, month, day_no)
        return iso if text != iso else raw
    hour, minute = int(match.group(4)), match.group(5)
    if hour > 23 or int(minute) > 59:
        return raw
    return "%04d-%02d-%02d %02d:%s" % (year, month, day_no, hour, minute)


def deadline_looks_valid(value):
    """N열 값이 마감으로 읽을 수 있는 값(빈칸·상시/미정·날짜)인지."""
    text = str(value or "").strip()
    if text in DEADLINE_PLACEHOLDERS:
        return True
    match = _DEADLINE_TEXT_RE.match(text)
    if not match:
        return False
    try:
        date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return False
    if match.group(4) and (int(match.group(4)) > 23 or int(match.group(5)) > 59):
        return False
    return True


def normalize_queue_rows(q_rows, first_row=5):
    """접수 큐 행에서 마감 기한을 정규화하고 열 밀림 같은 이상을 note로 모은다.

    반환은 (rows, notes). 원본 배치는 건드리지 않고, 바뀐 행만 복사한다.
    notes 항목은 {"row": 시트 행 번호, "kind": ..., "ticket": bool} 뿐이며
    업무 내용·사람 이름처럼 민감할 수 있는 값은 담지 않는다.
      - deadline_serial   : 시리얼 숫자 → 'YYYY-MM-DD HH:MM' 정규화
      - deadline_hour     : 한 자리 시 → 0패딩 정규화
      - deadline_not_date : N열이 마감이 아닌 글자(제목 등) — 열 밀림 의심
      - ticket_in_memo    : Q열 티켓 번호가 비었는데 P열이 T-번호로 시작 — 열 밀림 의심
    """
    rows = list(q_rows)
    if not rows:
        return rows, []
    header = None
    for idx, row in enumerate(rows[:20]):
        cells = [re.sub(r"\s+", "", str(c or "")) for c in row]
        if "상태" in cells and any("티켓" in c for c in cells):
            header = idx
            break
    if header is None:
        return rows, []
    notes = []
    for idx in range(header + 1, len(rows)):
        row = rows[idx]
        if not any(str(c or "").strip() for c in row):
            continue
        if len(row) <= 13:
            continue
        row_no = first_row + idx
        copied = None
        n_raw = row[13]
        n_val = normalize_deadline(n_raw)
        if n_val != n_raw:
            copied = list(row) if copied is None else copied
            copied[13] = n_val
            kind = "deadline_serial" if _DEADLINE_SERIAL_RE.match(str(n_raw).strip()) else "deadline_hour"
            notes.append({"row": row_no, "kind": kind, "ticket": bool(str(row[16] if len(row) > 16 else "").strip())})
        n_text = str(n_val or "").strip()
        if n_text and not deadline_looks_valid(n_text):
            notes.append({"row": row_no, "kind": "deadline_not_date", "ticket": bool(str(row[16] if len(row) > 16 else "").strip())})
        q_text = str(row[16] if len(row) > 16 else "").strip()
        p_text = str(row[15] if len(row) > 15 else "").strip()
        first_p_line = p_text.splitlines()[0].strip() if p_text else ""
        if not q_text and _TICKET_LINE_RE.match(first_p_line):
            notes.append({"row": row_no, "kind": "ticket_in_memo", "ticket": False})
        if copied is not None:
            rows[idx] = copied
    return rows, notes


def _is_date(text):
    match = re.fullmatch(r"(\d{4})[-./]\s*(\d\d?)[-./]\s*(\d\d?)\.?"
                         r"(?:[ T]+\d\d?:\d\d(?::\d\d)?)?(?:\s*JST)?", text)
    if not match:
        return False
    try:
        date(*map(int, match.groups()))
    except ValueError:
        return False
    return True


def _is_id(value):
    return bool(re.fullmatch(r"T-\d+", value, re.I))


def _archive_columns(rows):
    labels = {
        "title": ("제목요청요약", "제목", "title"),
        "ticket": ("티켓번호", "ticket"),
        "archived_at": ("보관일", "보관시각", "보관일시", "archived_at"),
        "status": ("상태", "status"),
        "done_time": ("최종완료시각", "done_time"),
        "owner": ("실행담당", "owner"),
        "area": ("영역", "area"),
    }
    for i, row in enumerate(rows[:20]):
        columns = {}
        for j, raw in enumerate(row):
            for key, choices in labels.items():
                if _label(raw) in choices:
                    if key in columns:
                        raise RuntimeError("OFFICE_PROJECTION_MISMATCH archive_ambiguous_header")
                    columns[key] = j
        if {"title", "ticket", "archived_at", "status"} <= columns.keys():
            return i, columns
    raise RuntimeError("OFFICE_PROJECTION_MISMATCH archive_header")


def _layout(row, default):
    """Infer N/P/Q or O/Q/R from ID position, then dated cells and evidence.

    A historical ticketless layout has title O, link P and date Q. In this
    layout N must be a timed deadline. A date-like title alone is ambiguous.
    """
    if default not in ((13, 15, 16), (14, 16, 17)):
        return default
    n, o, p, q, r = row[13:18]
    ids = [i for i in (15, 16) if _is_id(row[i])]
    if len(ids) > 1:
        raise RuntimeError("OFFICE_PROJECTION_MISMATCH archive_ambiguous_id")
    if ids:
        col = ids[0]
        return col - 2, col, col + 1
    if _is_date(q):
        if (not r and ":" in n and _is_date(n) and o and not _is_date(o)
                and not re.search(r"https?://", o, re.I) and not _is_id(o)
                and re.search(r"https?://", p, re.I)):
            return 14, None, 16
        return 13, 15, 16
    if o and (not n or _is_date(n)) and (_is_date(r) or not (q or r)):
        return 14, 16, 17
    if o and n in ("미정", "상시") and _is_date(r) and not q:
        return 14, 16, 17
    return default


def archive_projection(rows):
    """Reconstruct records directly from cells, without the publishing parser."""
    index, cols = _archive_columns(rows)
    defaults = tuple(cols[k] for k in ("title", "ticket", "archived_at"))
    records, decisions = [], 0
    for raw in rows[index + 1:]:
        cells = [str(c or "").strip() for c in raw]
        cells.extend([""] * (max(18, len(rows[index])) - len(cells)))
        status = _label(cells[cols["status"]])
        if status not in ("완료", "결정필요"):
            continue
        title, ticket, archived = _layout(cells, defaults)
        if not cells[title]:
            if ticket is not None and _is_id(cells[ticket]):
                raise RuntimeError("OFFICE_PROJECTION_MISMATCH archive_missing_title")
            continue
        if status == "결정필요":
            decisions += 1
            continue
        item = {k: cells[cols[k]] if k in cols else "" for k in ("area", "owner", "done_time")}
        item.update(title=cells[title], archived_at=cells[archived],
                    ticket=cells[ticket] if ticket is not None and _is_id(cells[ticket]) else "")
        item["done_time"] = item["done_time"] or cells[archived]
        records.append(item)
    return records, decisions


def briefing_projection(opinions, normalize_stamp):
    """Audit the first record for each round, including older non-visible opinions."""
    rounds = {}
    for op in opinions:
        title, author = op["topic"].strip(), op["author"].strip()
        text = " ".join(str(op[k] or "") for k in ("topic", "author", "conclusion"))
        if not ("CEO 브리핑" in title or "[브리핑]" in text or "[CEO 브리핑]" in text
                or (author == "아카네" and re.match(r"^\[[^\]]*브리핑[^\]]*\]", title))):
            continue
        stamp = normalize_stamp(op["date"])
        body = str(op["conclusion"] or "").strip()
        if len(body) < 20:
            body = max((str(op[k] or "") for k in ("conclusion", "mihyang", "miyu", "aimi")), key=len)
        rounds.setdefault((stamp, title), dict(date=stamp, title=title, author=author or "아카네", body=body))
    return [rounds[k] for k in sorted(rounds, reverse=True)[:14]]
