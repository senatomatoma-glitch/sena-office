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


def fixture_teams():
    return [
        {"name": "TokyoMajor", "target_type": "idol", "base": "東京", "category": "major"},
        {"name": "TokyoUnder", "target_type": "idol", "base": "東京都", "category": "underground"},
        {"name": "OsakaUnder", "target_type": "idol", "base": "大阪", "category": "underground"},
        {"name": "EventOnly", "target_type": "idol", "base": "", "category": "underground"},
        {"name": "EventAuto", "target_type": "idol", "base": "", "category": "underground"},
        {"name": "Nowhere", "target_type": "idol", "base": "", "category": None},
        {"name": "ArtistIdol", "target_type": "idol", "base": "福岡", "category": "artist"},
        {"name": "NonIdolArtist", "target_type": "artist", "base": "東京", "category": "artist"},
    ]


def fixture_docs():
    return {
        "idol_availability.json": {
            "generatedAt": "2027-01-01T10:55:07+09:00",
            "today": "2027-01-01",
            "sourceWindow": {"from": "2026-12-31", "to": "2027-07-25"},
            "summary": {"events": 2934, "open": 441, "full": 84, "na": 2409},
            "events": [
                {"id": "e1", "status": "open"}, {"id": "e2", "status": "open"},
                {"id": "a1", "status": "full"}, {"id": "x1", "status": "na"},
                {"id": "x2", "status": "na"}, {"id": "z1", "status": "na"},
            ],
        },
        "targets/missing_profiles.json": {
            "updatedAt": "2027-01-01",
            "totalIdolTeams": 7,
            "coveredIdolTeams": 5,
            "coveragePct": 71.43,
            "totalEmpty": 2,
            "actionableCount": 2,
            "holdKidsCount": 0,
            "items": [
                {"name": "OsakaUnder", "status": "actionable"},
                {"name": "EventOnly", "status": "actionable"},
            ],
        },
        "idol_sns_totals.json": {
            "generatedAt": "2027-01-01T09:46:15+09:00",
            "counts": {"teams": 2, "x": 2, "youtube": 1, "instagram": 1, "tiktok": 1},
            "teams": [
                {"name": "A", "x": 100, "youtube": 50, "instagram": 30, "tiktok": 20, "total": 200},
                {"name": "B", "x": 10, "youtube": None, "instagram": 3, "tiktok": 4, "total": 17},
            ],
        },
        "idol_member_sns.json": {
            "generatedAt": "2027-01-01T09:44:48+09:00",
            "counts": {"members": 2, "x": 2, "instagram": 1, "tiktok": 1,
                       "uncollected": {"instagram": 1, "tiktok": 1}},
            "members": [
                {"handle": "a", "x": 100, "instagram": 50, "tiktok": None},
                {"handle": "b", "x": 10, "instagram": None, "tiktok": 4},
            ],
        },
        "idol_member_followers.json": {
            "generatedAt": "2027-01-01T09:44:48+09:00",
            "checkedAtLabel": "2026-12-31 23:55 JST",
            "counts": {"members": 6944, "totalMembers": 8077, "teams": 1385},
        },
        "idol_teams.json": {
            "generatedAt": "2027-01-01T10:55:07+09:00",
            "counts": {"teams": 8, "target_type": {"idol": 7, "artist": 1}},
            "teams": fixture_teams(),
        },
        "idol_portal_events.json": {
            "generatedAt": "2027-01-01T10:55:07+09:00",
            "events": [
                {"id": "e1", "region": "tokyo", "lineup": ["EventOnly", "TokyoMajor"], "artist": "Some Fest"},
                {"id": "e2", "region": "osaka", "lineup": [], "artist": "ロックバンド"},
            ],
        },
        "idol_events_auto.json": {
            "generatedAt": "2027-01-01T10:55:07+09:00",
            "events": [
                {"id": "a1", "region": "kobe", "lineup": ["EventAuto"], "artist": "主催イベント"},
            ],
        },
        "idol_planner_events.json": {
            "generatedAt": "2027-01-01T10:55:07+09:00",
            "count": 5,
            "events": [
                {"id": "e1", "region": "tokyo"}, {"id": "e2", "region": "osaka"},
                {"id": "a1", "region": "kobe"}, {"id": "x1", "region": "other"},
                {"id": "x2", "region": "korea"},
            ],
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
        self.assertEqual(board["profile"]["pct"], 71.43)
        self.assertEqual(board["profile"]["covered"], 5)
        self.assertEqual(board["profile"]["total"], 7)
        self.assertEqual(board["profile"]["empty"], 2)
        self.assertEqual(board["profile"]["actionable"], 2)
        self.assertEqual(board["profile"]["hold_kids"], 0)
        self.assertEqual(board["sns"]["totals"], {"x": 110, "youtube": 50, "instagram": 33, "tiktok": 24})
        self.assertEqual(board["sns"]["total"], 217)
        self.assertEqual(board["sns"]["teams"], 2)
        self.assertEqual(board["sns"]["team_counts"], {"x": 2, "youtube": 1, "instagram": 1, "tiktok": 1})
        # 멤버 3대 SNS 보유 현황 — counts 와 멤버별 팔로워 합계를 그대로 옮긴다(null 은 0으로 바꾸지 않는다)
        self.assertTrue(board["member_sns"]["ok"])
        self.assertEqual(board["member_sns"]["members"], 2)
        self.assertEqual(board["member_sns"]["counts"], {"x": 2, "instagram": 1, "tiktok": 1})
        self.assertEqual(board["member_sns"]["followers"], {"x": 110, "instagram": 50, "tiktok": 4})
        self.assertEqual(board["member_sns"]["uncollected"], {"instagram": 1, "tiktok": 1})
        self.assertEqual(board["member_sns"]["as_of"], "2027-01-01T09:44:48+09:00")
        self.assertEqual(board["followers"]["members"], 6944)
        self.assertEqual(board["followers"]["total_members"], 8077)
        self.assertEqual(board["followers"]["teams"], 1385)
        self.assertEqual(board["teams"]["registered"], 8)
        self.assertEqual(board["teams"]["idol"], 7)
        er = board["event_regions"]
        self.assertTrue(er["ok"])
        self.assertEqual(er["total"], 6)
        self.assertEqual(er["unknown"], 1)
        self.assertEqual(er["mapped"], 5)
        self.assertEqual([r["key"] for r in er["rows"]], ["tokyo", "osaka", "kobe", "other", "korea", "unknown"])
        self.assertEqual(er["rows"][0], {"key": "tokyo", "label": "도쿄·요코하마", "count": 1, "pct": 16.7})
        self.assertEqual(er["rows"][5], {"key": "unknown", "label": "지역 미상", "count": 1, "pct": 16.7})
        tt = board["top_teams"]
        self.assertTrue(tt["ok"])
        self.assertEqual(tt["events"], 3, "availability 와 id 가 맞는 portal·auto 이벤트( lineup 포함) 3건")
        self.assertEqual(tt["teams"], 2)
        self.assertEqual([r["key"] for r in tt["regions"]], ["all", "tokyo", "kobe"])
        self.assertEqual([(x["name"], x["count"]) for x in tt["regions"][0]["teams"]],
                         [("EventAuto", 1), ("EventOnly", 1)])
        self.assertEqual([(x["name"], x["count"]) for x in tt["regions"][1]["teams"]],
                         [("EventOnly", 1)])
        self.assertEqual([(x["name"], x["count"]) for x in tt["regions"][2]["teams"]],
                         [("EventAuto", 1)])

    def test_region_breakdown_uses_base_then_event_primary_region(self):
        board = office.build_oshiste_board(fetcher=make_fetcher(fixture_docs()))
        reg = board["regions"]
        self.assertTrue(reg["ok"])
        self.assertTrue(reg["event_map"])
        # 활동 거점(base) 4팀 + 공연 지역 보완 2팀(EventOnly→tokyo, EventAuto→kobe=other) + 미분류 1팀
        self.assertEqual(reg["sources"], {"direct": 4, "event": 2, "unknown": 1})
        rows = {r["key"]: r for r in reg["rows"]}
        # 나고야는 0팀이라 행이 없다 · 미분류는 항상 맨 아래 · 나머지는 낮은 커버리지 순
        self.assertEqual([r["key"] for r in reg["rows"]],
                         ["osaka", "tokyo", "fukuoka", "other", "unknown"])
        self.assertNotIn("nagoya", rows)
        self.assertEqual(rows["osaka"], {"key": "osaka", "label": "오사카", "covered": 0,
                                         "total": 1, "empty": 1, "pct": 0.0})
        # EventOnly(빈 팀)가 공연 지역 tokyo 로 보완되며 도쿄 2/3 이 된다
        self.assertEqual(rows["tokyo"], {"key": "tokyo", "label": "도쿄", "covered": 2,
                                         "total": 3, "empty": 1, "pct": 66.67})
        # 고베 공연만 있는 EventAuto 는 기타 버킷
        self.assertEqual(rows["other"], {"key": "other", "label": "기타", "covered": 1,
                                         "total": 1, "empty": 0, "pct": 100.0})
        self.assertEqual(rows["fukuoka"]["total"], 1)
        self.assertEqual(rows["fukuoka"]["pct"], 100.0)
        self.assertEqual(rows["unknown"]["total"], 1)
        self.assertEqual(rows["unknown"]["covered"], 1)
        self.assertEqual(rows["unknown"]["empty"], 0)
        # 합계는 프로필 요약과 일치한다
        self.assertEqual(sum(r["total"] for r in reg["rows"]), 7)
        self.assertEqual(sum(r["covered"] for r in reg["rows"]), 5)
        self.assertEqual(sum(r["empty"] for r in reg["rows"]), 2)

    def test_tier_breakdown_uses_real_category_field(self):
        board = office.build_oshiste_board(fetcher=make_fetcher(fixture_docs()))
        tiers = board["tiers"]
        self.assertTrue(tiers["ok"])
        self.assertEqual([r["key"] for r in tiers["rows"]], ["major", "underground", "other"])
        rows = {r["key"]: r for r in tiers["rows"]}
        self.assertEqual(rows["major"], {"key": "major", "label": "메이저", "covered": 1,
                                         "total": 1, "empty": 0, "pct": 100.0})
        self.assertEqual(rows["underground"], {"key": "underground", "label": "지하아이돌",
                                               "covered": 2, "total": 4, "empty": 2, "pct": 50.0})
        # category 가 artist 또는 없는 팀은 '그 외' 로 분리하고 내역을 남긴다
        self.assertEqual(rows["other"], {"key": "other", "label": "그 외", "covered": 2,
                                         "total": 2, "empty": 0, "pct": 100.0})
        self.assertEqual(tiers["other_detail"], {"artist": 1, "unclassified": 1})
        self.assertEqual(sum(r["total"] for r in tiers["rows"]), 7)

    def test_event_source_failure_falls_back_to_base_only_mapping(self):
        docs = fixture_docs()
        fetch = make_fetcher(docs, fail=("idol_portal_events.json", "idol_events_auto.json"))
        board = office.build_oshiste_board(fetcher=fetch)
        self.assertFalse(board["ok"])
        self.assertTrue(board["partial"])
        self.assertEqual(sorted(board["errors"]), ["auto_events", "portal_events"])
        reg = board["regions"]
        self.assertTrue(reg["ok"], "활동 거점만으로 지역별 집계는 계속 가능하다")
        self.assertFalse(reg["event_map"])
        self.assertEqual(reg["sources"], {"direct": 4, "event": 0, "unknown": 3})
        rows = {r["key"]: r for r in reg["rows"]}
        self.assertEqual(rows["tokyo"]["total"], 2)
        self.assertEqual(rows["tokyo"]["pct"], 100.0)
        self.assertEqual(rows["unknown"]["total"], 3)
        self.assertEqual(rows["unknown"]["covered"], 2)
        self.assertEqual(rows["unknown"]["pct"], 66.67)
        # 공연 문서가 빠지면 출연 횟수 순위가 기울 수 있어 TOP 10 은 집계하지 않는다
        self.assertFalse(board["top_teams"]["ok"])
        self.assertEqual(board["top_teams"]["regions"], [])

    def test_missing_items_or_teams_leaves_breakdown_unverified(self):
        docs = fixture_docs()
        docs["targets/missing_profiles.json"] = {
            "updatedAt": "2027-01-01", "totalIdolTeams": 7, "coveredIdolTeams": 5,
            "coveragePct": 71.43, "totalEmpty": 2, "actionableCount": 2, "holdKidsCount": 0,
        }
        board = office.build_oshiste_board(fetcher=make_fetcher(docs))
        self.assertTrue(board["profile"]["ok"])
        self.assertFalse(board["regions"]["ok"])
        self.assertEqual(board["regions"]["rows"], [])
        self.assertFalse(board["tiers"]["ok"])

        docs = fixture_docs()
        docs["idol_teams.json"] = {"generatedAt": "2027-01-01T10:55:07+09:00", "counts": {"teams": 8}}
        board = office.build_oshiste_board(fetcher=make_fetcher(docs))
        self.assertTrue(board["teams"]["ok"])
        self.assertFalse(board["regions"]["ok"])
        self.assertFalse(board["tiers"]["ok"])

    def test_event_regions_falls_back_to_portal_and_reports_unknown(self):
        docs = fixture_docs()
        # planner 가 실패하면 portal(e1·e2) · auto(a1) 로 id 매칭하고, 나머지는 지역 미상으로 남긴다
        board = office.build_oshiste_board(
            fetcher=make_fetcher(docs, fail=("idol_planner_events.json",)))
        self.assertEqual(sorted(board["errors"]), ["planner_events"])
        self.assertTrue(board["ok"] is False)
        er = board["event_regions"]
        self.assertTrue(er["ok"])
        self.assertEqual(er["total"], 6)
        self.assertEqual(er["mapped"], 3)
        self.assertEqual(er["unknown"], 3)
        rows = {r["key"]: r for r in er["rows"]}
        self.assertEqual(rows["unknown"]["count"], 3)
        self.assertEqual(er["rows"][-1]["key"], "unknown", "지역 미상은 항상 맨 아래")

    def test_event_regions_unverified_when_no_region_source_available(self):
        docs = fixture_docs()
        board = office.build_oshiste_board(fetcher=make_fetcher(
            docs, fail=("idol_planner_events.json", "idol_portal_events.json", "idol_events_auto.json")))
        er = board["event_regions"]
        self.assertFalse(er["ok"])
        self.assertEqual(er["rows"], [])
        self.assertEqual(er["total"], 6)
        self.assertEqual(er["unknown"], 6)
        self.assertEqual(er["mapped"], 0)

    def test_source_failure_stays_none_and_never_fabricates_numbers(self):
        fetch = make_fetcher(fixture_docs(), fail=("targets/missing_profiles.json",))
        board = office.build_oshiste_board(fetcher=fetch)
        self.assertFalse(board["ok"])
        self.assertTrue(board["partial"])
        self.assertEqual(board["errors"], {"profile": "TimeoutError"})
        self.assertFalse(board["profile"]["ok"])
        for key in ("pct", "covered", "total", "empty", "actionable", "hold_kids"):
            self.assertIsNone(board["profile"][key])
        self.assertFalse(board["regions"]["ok"])
        self.assertFalse(board["tiers"]["ok"])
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
        for name in ("events", "profile", "sns", "member_sns", "followers", "teams", "regions", "tiers", "event_regions", "top_teams"):
            self.assertFalse(board[name]["ok"])
        self.assertIsNone(board["events"]["total"])
        self.assertIsNone(board["sns"]["total"])
        self.assertIsNone(board["member_sns"]["members"])
        self.assertEqual(board["member_sns"]["counts"], {"x": None, "instagram": None, "tiktok": None})
        self.assertEqual(board["member_sns"]["followers"], {"x": None, "instagram": None, "tiktok": None})
        self.assertIsNone(board["teams"]["registered"])
        self.assertEqual(board["regions"]["rows"], [])

    def test_invalid_or_missing_values_are_not_treated_as_zero(self):
        docs = fixture_docs()
        docs["idol_availability.json"] = {"summary": {"events": "2934"}}
        docs["idol_sns_totals.json"] = {"teams": [{"name": "A", "x": None}]}
        docs["idol_member_sns.json"] = {"counts": {"members": True, "x": True, "instagram": None, "tiktok": None}}
        docs["idol_member_followers.json"] = {"counts": {"members": True}}
        board = office.build_oshiste_board(fetcher=make_fetcher(docs))
        self.assertFalse(board["events"]["ok"])
        self.assertIsNone(board["events"]["total"])
        self.assertFalse(board["sns"]["ok"])
        self.assertIsNone(board["sns"]["total"])
        self.assertFalse(board["followers"]["ok"])
        self.assertIsNone(board["followers"]["members"])
        self.assertFalse(board["member_sns"]["ok"])
        self.assertEqual(board["member_sns"]["counts"], {"x": None, "instagram": None, "tiktok": None})
        self.assertEqual(board["member_sns"]["followers"], {"x": None, "instagram": None, "tiktok": None})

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
        self.assertIn("idol_member_sns.json", office.OSHISTE_SOURCES.values())
        self.assertIn("idol_teams.json", office.OSHISTE_SOURCES.values())
        self.assertIn("idol_portal_events.json", office.OSHISTE_SOURCES.values())
        self.assertIn("idol_events_auto.json", office.OSHISTE_SOURCES.values())
        self.assertIn("idol_planner_events.json", office.OSHISTE_SOURCES.values())


if __name__ == "__main__":
    unittest.main()
