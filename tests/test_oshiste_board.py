"""오시스테 탭 — oshiste.com 공개 요약 JSON 읽기 전용 파서 테스트.

추정치·대체 숫자 없이 원천 값만 옮기고, 원천별 실패는 None(화면 '확인 불가')으로
분리되는지 확인한다. 실제 네트워크는 쓰지 않는다.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import run_office_sync as office


def fixture_docs():
    return {
        "idol_availability.json": {
            "generatedAt": "2027-01-01T10:55:07+09:00",
            "today": "2027-01-01",
            "sourceWindow": {"from": "2026-12-31", "to": "2027-07-25"},
            "summary": {"events": 2934, "open": 441, "full": 84, "na": 2409},
        },
        "targets/missing_profiles.json": {
            "updatedAt": "2027-01-01",
            "totalIdolTeams": 3776,
            "coveredIdolTeams": 3450,
            "coveragePct": 91.37,
            "totalEmpty": 326,
            "actionableCount": 324,
            "holdKidsCount": 2,
        },
        "idol_sns_totals.json": {
            "generatedAt": "2027-01-01T09:46:15+09:00",
            "counts": {"teams": 2, "x": 2, "youtube": 1, "instagram": 1, "tiktok": 1},
            "teams": [
                {"name": "A", "x": 100, "youtube": 50, "instagram": 30, "tiktok": 20, "total": 200},
                {"name": "B", "x": 10, "youtube": None, "instagram": 3, "tiktok": 4, "total": 17},
            ],
        },
        "idol_member_followers.json": {
            "generatedAt": "2027-01-01T09:44:48+09:00",
            "checkedAtLabel": "2026-12-31 23:55 JST",
            "counts": {"members": 6944, "totalMembers": 8077, "teams": 1385},
        },
        "idol_teams.json": {
            "generatedAt": "2027-01-01T10:55:07+09:00",
            "counts": {"teams": 5325, "target_type": {"idol": 3776, "artist": 1488}},
        },
    }


def make_fetcher(docs, fail=()):
    calls = []

    def fetch(path):
        calls.append(path)
        if path in fail:
            raise TimeoutError("simulated")
        return docs[path]

    fetch.calls = calls
    return fetch


class OshisteBoardTests(unittest.TestCase):
    def test_reads_only_public_summary_json_and_extracts_exact_values(self):
        fetch = make_fetcher(fixture_docs())
        board = office.build_oshiste_board(fetcher=fetch)
        self.assertEqual(sorted(fetch.calls), sorted(office.OSHISTE_SOURCES.values()))
        self.assertTrue(board["ok"])
        self.assertFalse(board["partial"])
        self.assertEqual(board["errors"], {})
        self.assertEqual(board["events"]["total"], 2934)
        self.assertEqual(board["events"]["open"], 441)
        self.assertEqual(board["events"]["as_of"], "2027-01-01T10:55:07+09:00")
        self.assertEqual(board["profile"]["pct"], 91.37)
        self.assertEqual(board["profile"]["covered"], 3450)
        self.assertEqual(board["profile"]["total"], 3776)
        self.assertEqual(board["profile"]["empty"], 326)
        self.assertEqual(board["profile"]["actionable"], 324)
        self.assertEqual(board["profile"]["hold_kids"], 2)
        self.assertEqual(board["sns"]["totals"], {"x": 110, "youtube": 50, "instagram": 33, "tiktok": 24})
        self.assertEqual(board["sns"]["total"], 217)
        self.assertEqual(board["sns"]["teams"], 2)
        self.assertEqual(board["sns"]["team_counts"], {"x": 2, "youtube": 1, "instagram": 1, "tiktok": 1})
        self.assertEqual(board["followers"]["members"], 6944)
        self.assertEqual(board["followers"]["total_members"], 8077)
        self.assertEqual(board["followers"]["teams"], 1385)
        self.assertEqual(board["teams"]["registered"], 5325)
        self.assertEqual(board["teams"]["idol"], 3776)

    def test_source_failure_stays_none_and_never_fabricates_numbers(self):
        fetch = make_fetcher(fixture_docs(), fail=("targets/missing_profiles.json",))
        board = office.build_oshiste_board(fetcher=fetch)
        self.assertFalse(board["ok"])
        self.assertTrue(board["partial"])
        self.assertEqual(board["errors"], {"profile": "TimeoutError"})
        self.assertFalse(board["profile"]["ok"])
        for key in ("pct", "covered", "total", "empty", "actionable", "hold_kids"):
            self.assertIsNone(board["profile"][key])
        # 다른 원천은 그대로 살아 있다
        self.assertTrue(board["events"]["ok"])
        self.assertEqual(board["events"]["total"], 2934)
        self.assertEqual(board["sns"]["total"], 217)

    def test_all_failures_leave_every_section_unverified(self):
        docs = fixture_docs()
        board = office.build_oshiste_board(fetcher=make_fetcher(docs, fail=tuple(docs)))
        self.assertFalse(board["ok"])
        self.assertFalse(board["partial"])
        self.assertEqual(sorted(board["errors"]), sorted(office.OSHISTE_SOURCES))
        for name in ("events", "profile", "sns", "followers", "teams"):
            self.assertFalse(board[name]["ok"])
        self.assertIsNone(board["events"]["total"])
        self.assertIsNone(board["sns"]["total"])
        self.assertIsNone(board["teams"]["registered"])

    def test_invalid_or_missing_values_are_not_treated_as_zero(self):
        docs = fixture_docs()
        docs["idol_availability.json"] = {"summary": {"events": "2934"}}
        docs["idol_sns_totals.json"] = {"teams": [{"name": "A", "x": None}]}
        docs["idol_member_followers.json"] = {"counts": {"members": True}}
        board = office.build_oshiste_board(fetcher=make_fetcher(docs))
        self.assertFalse(board["events"]["ok"])
        self.assertIsNone(board["events"]["total"])
        self.assertFalse(board["sns"]["ok"])
        self.assertIsNone(board["sns"]["total"])
        self.assertFalse(board["followers"]["ok"])
        self.assertIsNone(board["followers"]["members"])

    def test_core_hash_and_payload_carry_oshiste_section(self):
        board = office.build_oshiste_board(fetcher=make_fetcher(fixture_docs()))
        base = {"updated": "2027-01-01 11:00 JST", "tickets": []}
        with_section = dict(base, oshiste=board)
        self.assertNotEqual(office.office_core_hash(base), office.office_core_hash(with_section))
        self.assertEqual(office.office_core_hash(with_section),
                         office.office_core_hash(dict(with_section)))
        # build_payload 가 oshiste_board 를 받아 payload 에 싣는다
        source = (ROOT / "scripts" / "run_office_sync.py").read_text(encoding="utf-8")
        self.assertIn("oshiste_board: dict = None", source)
        self.assertIn('"oshiste": oshiste_board or {}', source)

    def test_default_fetcher_uses_public_oshiste_urls_read_only(self):
        self.assertEqual(office.OSHISTE_PUBLIC_BASE, "https://oshiste.com/data/")
        self.assertIn("idol_availability.json", office.OSHISTE_SOURCES.values())
        self.assertIn("targets/missing_profiles.json", office.OSHISTE_SOURCES.values())
        self.assertIn("idol_sns_totals.json", office.OSHISTE_SOURCES.values())
        self.assertIn("idol_member_followers.json", office.OSHISTE_SOURCES.values())
        self.assertIn("idol_teams.json", office.OSHISTE_SOURCES.values())


if __name__ == "__main__":
    unittest.main()
