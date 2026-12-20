"""Independent checks on the Office source tables. No row data in errors or logs."""
from datetime import date
import re


class IncompleteBatch(RuntimeError):
    """An unusable successful response, not a transport or permissions error."""


CORE_RANGES = ("접수 큐!A5:Q", "의견 정리!A1:G", "완료 보관!A1:R", "💬 라운지!A1:D")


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
