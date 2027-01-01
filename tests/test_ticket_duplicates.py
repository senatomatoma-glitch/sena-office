"""티켓 번호(T-숫자) 중복 감지 회귀 테스트 (오프라인 합성 데이터).

2027-01-01 사고 재발 방지:
- `접수 큐` 115행 T-444가 `완료 보관` 621행 T-444와 겹쳐 자동 이관이 skip되던 일
- `완료 보관`은 새 17열 행(P=티켓)과 옛 18열 행(Q=티켓)이 섞여 있어 두 열을 모두 봐야 한다
"""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import run_office_sync as sync


def qrow(ticket=""):
    return ["2026-12-31 14:52", "블로그·맛집", "단발", "미카", "미유", "완료", "", "", "", "", "", "",
            "3", "2026-12-31 23:59", "합성 티켓", "합성 비고", ticket]


def arow(ticket="", legacy=False):
    """완료 보관 행: 새 17열(P=티켓) 또는 옛 18열(Q=티켓)."""
    row = [""] * (18 if legacy else 17)
    row[0], row[5], row[13] = "2026-12-31 15:00", "완료", "합성 보관 행"
    if legacy:
        row[16] = ticket
        row[17] = "2026-12-31"
    else:
        row[15] = ticket
        row[16] = "2026-12-31"
    return row


class TicketDuplicateTests(unittest.TestCase):
    def test_clean_data_has_no_duplicates(self):
        self.assertEqual(sync.find_ticket_duplicates([qrow("T-467")], [arow("T-444")]), {})
        with redirect_stdout(StringIO()) as log:
            sync.report_ticket_duplicates({})
        self.assertEqual(log.getvalue().strip(), "TICKET_DUPLICATES ok")

    def test_queue_and_archive_duplicate_reports_both_rows(self):
        queue = [qrow("T-444")]  # queue_first_row=5 → 5행(머리글) 자리지만 행 번호 계산만 본다
        archive = [arow("T-446")] + [arow("") for _ in range(619)] + [arow("T-444")]  # 621행 P열
        found = sync.find_ticket_duplicates(queue, archive)
        self.assertEqual(found, {"T-444": ["접수 큐 5행 Q", "완료 보관 621행 P"]})
        # main()은 접수 큐를 5행부터 읽는다 — idx 110이면 115행.
        padded = [qrow("") for _ in range(110)] + [qrow("T-444")]
        found = sync.find_ticket_duplicates(padded, archive)
        self.assertEqual(found["T-444"][0], "접수 큐 115행 Q")

    def test_legacy_archive_row_ticket_in_q_column_is_checked(self):
        archive = [arow("T-193", legacy=True)] + [arow("") for _ in range(189)] + [arow("T-193")]
        found = sync.find_ticket_duplicates([], archive)
        self.assertEqual(found, {"T-193": ["완료 보관 1행 Q", "완료 보관 191행 P"]})

    def test_duplicates_inside_archive_are_listed_in_order(self):
        archive = [arow("T-063"), arow("T-063"), arow("T-063"), arow("T-063")]
        found = sync.find_ticket_duplicates([], archive)
        self.assertEqual(found["T-063"], ["완료 보관 1행 P", "완료 보관 2행 P",
                                          "완료 보관 3행 P", "완료 보관 4행 P"])

    def test_non_ticket_text_is_ignored(self):
        archive = [arow("미유(T-073)"), arow("T-073(미유)"), arow("T-073")]
        queue = [qrow("T-073 ")]  # 앞뒤 공백뿐 — 실제 번호는 T-073이지만 보관 쪽은 정규 형식이 아니다
        self.assertEqual(sync.find_ticket_duplicates([], archive), {})
        queue = [qrow("T-073 ")]
        archive = [arow("미유(T-073)"), arow("T-073(미유)")]
        self.assertEqual(sync.find_ticket_duplicates(queue, archive), {})

    def test_report_prints_warning_with_rows(self):
        dup = {"T-444": ["접수 큐 115행 Q", "완료 보관 621행 P"]}
        with redirect_stdout(StringIO()) as log:
            sync.report_ticket_duplicates(dup)
        text = log.getvalue()
        self.assertIn("TICKET_DUPLICATE T-444 접수 큐 115행 Q / 완료 보관 621행 P", text)
        self.assertIn("TICKET_DUPLICATES count=1", text)
        self.assertIn("::warning title=티켓 번호 중복::T-444(접수 큐 115행 Q·완료 보관 621행 P)", text)


if __name__ == "__main__":
    unittest.main()
