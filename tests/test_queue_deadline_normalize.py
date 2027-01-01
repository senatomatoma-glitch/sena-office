"""접수 큐 마감 기한(N열) 정규화·열 밀림 감지 회귀 테스트 (오프라인 합성 데이터).

2027-01-01 사고 재발 방지:
- 날짜 서식을 잃은 시리얼 숫자(46389.99931) → '2027-01-02 23:59'
- 한 자리 시('2027-01-01 5:00') → '2027-01-01 05:00'
- N~Q열 밀림(N열에 제목, P열에 T-번호)은 조용히 넘기지 않고 note로 드러낸다.
"""
from copy import deepcopy
from io import StringIO
from contextlib import redirect_stdout
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import run_office_sync as sync
from office_source_audit import deadline_looks_valid, normalize_deadline, normalize_queue_rows
from test_office_efficiency import CORE_ROWS


HEADER = ["접수 시각", "영역", "구분", "지시 담당", "실행 담당", "상태", "실행 시작",
          "실행 완료", "검증 담당", "검증 시작", "최종 완료 담당", "최종 완료 시각",
          "우선순위", "마감 기한", "제목·요청 요약", "원본·결과 링크 & 비고", "티켓 번호"]


def qrow(deadline="2027-01-01 23:59", title="합성 티켓", memo="합성 비고", ticket="T-900",
         status="검증 중", owner="미유"):
    return ["2026-12-31 10:00", "운영", "단발", "미카", owner, status, "", "", "", "", "", "",
            "1", deadline, title, memo, ticket]


class NormalizeDeadlineTests(unittest.TestCase):
    def test_sheet_serial_number_date_is_converted(self):
        # 1899-12-30 기준 46389.99931 = 2027-01-02 23:59 (소수부 = 하루 안의 시각)
        self.assertEqual(normalize_deadline("46389.99931"), "2027-01-02 23:59")
        self.assertEqual(normalize_deadline(46389.99931), "2027-01-02 23:59")
        self.assertEqual(normalize_deadline(46389), "2027-01-02")
        self.assertEqual(normalize_deadline("46389.5"), "2027-01-02 12:00")

    def test_single_digit_hour_is_zero_padded(self):
        self.assertEqual(normalize_deadline("2027-01-01 5:00"), "2027-01-01 05:00")
        self.assertEqual(normalize_deadline("2027-01-01 0:58"), "2027-01-01 00:58")
        self.assertEqual(normalize_deadline("2027-01-01 05:00"), "2027-01-01 05:00")
        self.assertEqual(normalize_deadline("2026-12-30 23:59"), "2026-12-30 23:59")

    def test_non_deadline_values_are_preserved(self):
        for value in ("", "상시", "미정", "-", "2026-12-14", "2026-12-14 09:00", "다음 주"):
            self.assertEqual(normalize_deadline(value), value)

    def test_overdue_accepts_serial_and_unpadded_hour(self):
        self.assertTrue(sync.deadline_is_overdue("2027-01-01 5:00", "2027-01-01 13:06"))
        self.assertTrue(sync.deadline_is_overdue("46389.99931", "2027-01-03 13:00"))
        self.assertFalse(sync.deadline_is_overdue("2027-01-01 5:00", "2027-01-01 05:00"))
        self.assertFalse(sync.deadline_is_overdue("46389.99931", "2027-01-02 23:59"))

    def test_deadline_shape_check(self):
        for value in ("", "상시", "미정", "2027-01-02", "2027-01-02 23:59", "2027-01-01 05:00"):
            self.assertTrue(deadline_looks_valid(value), value)
        for value in ("[GA4 일별 점검] 2026-12-29 집계", "제목처럼 긴 글", "2027-13-40 10:00"):
            self.assertFalse(deadline_looks_valid(value), value)


class NormalizeQueueRowsTests(unittest.TestCase):
    def build(self, *data):
        return [HEADER] + list(data)

    def test_normalizes_deadline_and_reports_sheet_row_number(self):
        rows = self.build(qrow(deadline="2027-01-01 5:00", ticket="T-901"),
                          qrow(deadline="46389.99931", ticket="T-902"))
        out, notes = normalize_queue_rows(rows, first_row=5)
        self.assertEqual(out[1][13], "2027-01-01 05:00")
        self.assertEqual(out[2][13], "2027-01-02 23:59")
        self.assertEqual(rows[1][13], "2027-01-01 5:00")  # 원본 배치 불변
        self.assertEqual([(n["row"], n["kind"]) for n in notes],
                         [(6, "deadline_hour"), (7, "deadline_serial")])

    def test_shifted_columns_are_flagged_not_ignored(self):
        shifted = qrow(deadline="[GA4 일별 점검] 2026-12-29 집계", title="정형 기록: 합성 메모",
                       memo="T-425\n[미카 재촉] 열 밀림", ticket="")
        rows = self.build(qrow(ticket="T-901"), shifted)
        _, notes = normalize_queue_rows(rows, first_row=5)
        self.assertEqual([(n["row"], n["kind"]) for n in notes],
                         [(7, "deadline_not_date"), (7, "ticket_in_memo")])

    def test_healthy_rows_and_blank_separator_have_no_notes(self):
        rows = self.build(qrow(), [], qrow(deadline="", ticket="", title="상시 티켓", status="실행 중"),
                          qrow(deadline="", ticket="", title="접수 티켓", status="접수"))
        out, notes = normalize_queue_rows(rows, first_row=5)
        self.assertEqual(notes, [])
        self.assertEqual(out, rows)

    def test_projection_passes_after_normalizing(self):
        source = deepcopy(CORE_ROWS)
        source[0] = source[0] + [qrow(deadline="2027-01-01 5:00", ticket="T-903"),
                                 qrow(deadline="46389.99931", ticket="T-904")]
        normalized, notes = normalize_queue_rows(source[0], first_row=5)
        self.assertEqual(len(notes), 2)
        patched = [normalized] + source[1:]
        payload = sync.build_payload(*patched)
        sync.validate_core_projection(*patched, payload)
        self.assertEqual(payload["tickets"][-2]["deadline"], "2027-01-01 05:00")
        self.assertEqual(payload["tickets"][-1]["deadline"], "2027-01-02 23:59")

    def test_report_prints_note_and_warns_only_for_shifted_rows(self):
        with redirect_stdout(StringIO()) as log:
            sync.report_queue_normalization([{"row": 7, "kind": "ticket_in_memo", "ticket": False}])
        text = log.getvalue()
        self.assertIn("QUEUE_NOTE", text)
        self.assertIn("QUEUE_NORMALIZE normalized=0 shifted=1", text)
        self.assertIn("::warning title=접수 큐 데이터 정합::7행", text)
        with redirect_stdout(StringIO()) as quiet:
            sync.report_queue_normalization([])
        self.assertEqual(quiet.getvalue().strip(), "QUEUE_NORMALIZE ok")


if __name__ == "__main__":
    unittest.main()
