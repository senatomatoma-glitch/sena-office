"""라운지 리액션(E열)·스레드 답글(F열) 동기화 투영 검증.

- `💬 라운지!A1:F` 를 읽고, 각 글에 row·reaction·replyTo 를 담는다.
- F열 `R381` / `381` / `시각|이름` → 부모 행 번호(R381)로 해석하고,
  부모가 없으면 빈 값(일반 말풍선)으로 둔다.
- 발행 투영과 독립 검증 투영이 같은 결과를 내야 한다.
"""
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import office_source_audit as audit
import run_office_sync as sync


QUEUE_HEADER = ["접수 시각", "영역", "구분", "지시 담당", "실행 담당", "상태", "실행 시작",
                "실행 완료", "검증 담당", "검증 시작", "최종 완료 담당", "최종 완료 시각",
                "우선순위", "마감 기한", "제목·요청 요약", "원본·결과 링크 & 비고", "티켓 번호"]
OP_HEADER = ["날짜", "안건", "작성자", "", "", "", "결론"]
ARCHIVE_HEADER = ["날짜", "영역", "구분", "지시 담당", "실행 담당", "상태", "실행 시작", "완료 시각",
                  "검증 담당", "검증 시작", "최종 완료 담당", "최종 완료 시각", "우선순위",
                  "제목·요청 요약", "원본·결과 링크 & 비고", "티켓 번호", "보관일"]
LOUNGE_HEADER = ["시각", "이름", "구분", "내용", "리액션", "답글대상"]


def source():
    lounge = [
        LOUNGE_HEADER,
        ["2027-01-01 10:00", "미카", "업무", "첫 글", "👀미유 ✅아카네", ""],
        ["2027-01-01 10:01", "유키", "답글", "R2 답글", "👍1", "R2"],
        ["2027-01-01 10:02", "아이미", "답글", "번호만", "", "2"],
        ["2027-01-01 10:03", "미유", "답글", "시각|이름", "", "2027-01-01 10:00|미카"],
        ["2027-01-01 10:04", "아카네", "잡담", "다른 글", "🔥세나, 미카", ""],
        ["2027-01-01 10:05", "미카", "답글", "없는 부모", "", "R999"],
    ]
    return [[QUEUE_HEADER], [OP_HEADER], [ARCHIVE_HEADER], lounge]


class LoungeProjectionTests(unittest.TestCase):
    def test_core_range_reads_reaction_and_reply_columns(self):
        self.assertIn("💬 라운지!A1:F", audit.CORE_RANGES)
        self.assertEqual(audit.CORE_RANGES[3], "💬 라운지!A1:F")

    def test_reaction_is_trimmed_and_reply_target_resolved(self):
        rows = source()
        payload = sync.build_payload(*rows)
        lounge = payload["lounge"]
        self.assertEqual([e["row"] for e in lounge], [2, 3, 4, 5, 6, 7])
        self.assertEqual(lounge[0]["reaction"], "👀미유 ✅아카네")
        self.assertEqual(lounge[0]["replyTo"], "")
        # R2 · 2 · 시각|이름 모두 같은 부모(R2)로 묶인다
        self.assertEqual(lounge[1]["replyTo"], "R2")
        self.assertEqual(lounge[2]["replyTo"], "R2")
        self.assertEqual(lounge[3]["replyTo"], "R2")
        self.assertEqual(lounge[4]["replyTo"], "")
        # 없는 부모는 일반 글로 남긴다
        self.assertEqual(lounge[5]["replyTo"], "")
        # 쉼표 뒤 공백도 하나로 정리
        self.assertEqual(lounge[4]["reaction"], "🔥세나, 미카")

    def test_reaction_whitespace_normalized_and_missing_columns_tolerated(self):
        rows = source()
        rows[3][1] = ["2027-01-01 10:00", "미카", "업무", "첫 글"]
        payload = sync.build_payload(*rows)
        self.assertEqual(payload["lounge"][0]["reaction"], "")
        self.assertEqual(payload["lounge"][0]["replyTo"], "")
        rows[3][1] = ["2027-01-01 10:00", "미카", "업무", "첫 글", "👀  미유\n✅아카네 ", "  "]
        payload = sync.build_payload(*rows)
        self.assertEqual(payload["lounge"][0]["reaction"], "👀 미유 ✅아카네")

    def test_self_reference_is_not_a_parent(self):
        rows = source()
        rows[3][1][5] = "R2"
        payload = sync.build_payload(*rows)
        self.assertEqual(payload["lounge"][0]["replyTo"], "")

    def test_independent_projection_matches_published_payload(self):
        rows = source()
        payload = sync.build_payload(*rows)
        sync.validate_core_projection(*rows, payload)
        bad = copy.deepcopy(payload)
        bad["lounge"][0]["reaction"] = "👍세나"
        with self.assertRaisesRegex(RuntimeError, "OFFICE_PROJECTION_MISMATCH lounge_rows"):
            sync.validate_core_projection(*rows, bad)
        bad = copy.deepcopy(payload)
        bad["lounge"][1]["replyTo"] = ""
        with self.assertRaisesRegex(RuntimeError, "OFFICE_PROJECTION_MISMATCH lounge_rows"):
            sync.validate_core_projection(*rows, bad)

    def test_rows_without_text_are_still_skipped(self):
        rows = source()
        rows[3].insert(1, ["2027-01-01 10:00", "미카", "잡담", "", "👀세나", ""])
        payload = sync.build_payload(*rows)
        self.assertEqual(len(payload["lounge"]), 6)
        # 빈 D행 뒤의 행 번호는 시트 행 그대로 유지된다
        self.assertEqual(payload["lounge"][0]["row"], 3)
        self.assertEqual(payload["lounge"][0]["replyTo"], "")
        # 밀린 R2 부모(빈 행)는 해석하지 못하므로 일반 글로 남는다
        self.assertEqual(payload["lounge"][1]["replyTo"], "")


if __name__ == "__main__":
    unittest.main()
