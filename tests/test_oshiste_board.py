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
            "counts": {"teams": 2, "x": 2, "youtube": 1, "instagram": 2, "tiktok": 2},
            "teams": [
                {"name": "TokyoMajor", "teamKey": "tokyomajor", "x": 100, "youtube": 50, "instagram": 30, "tiktok": 20, "total": 200},
                {"name": "OsakaUnder", "teamKey": "osakaunder", "x": 10, "youtube": None, "instagram": 3, "tiktok": 4, "total": 17},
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
            "counts": {"members": 2, "totalMembers": 12, "teams": 2},
            "members": [
                {"handle": "a", "team": "TokyoMajor", "teamKey": "tokyomajor", "region": "tokyo", "followers": 100},
                {"handle": "b", "team": "OsakaUnder", "teamKey": "osakaunder", "region": "osaka", "followers": 10},
            ],
        },
        # 팀 프로필 memberProfiles 12명 = idol_member_followers.json counts.totalMembers(12) 와 같은 원천
        "idol_team_profiles.json": {
            "version": 1,
            "teams": [
                {"name": "TokyoMajor", "base": "東京", "memberProfiles": [{"name": "tm1"}, {"name": "tm2"}, {"name": "tm3"}]},
                {"name": "TokyoUnder", "base": "東京都", "memberProfiles": [{"name": "tu1"}]},
                {"name": "OsakaUnder", "base": "大阪", "memberProfiles": [{"name": "os1"}, {"name": "os2"}]},
                {"name": "EventOnly", "memberProfiles": [{"name": "ev1"}]},
                {"name": "EventAuto", "memberProfiles": [{"name": "ea1"}]},
                {"name": "Nowhere", "memberProfiles": [{"name": "nw1"}]},
                {"name": "ArtistIdol", "base": "福岡", "memberProfiles": [{"name": "ai1"}]},
                {"name": "ExtraGhost", "base": "北海道", "memberProfiles": [{"name": "eg1"}, {"name": "eg2"}]},
                {"name": "EmptyProfileTeam", "base": "東京"},
            ],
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
            "count": 9,
            "events": [
                {"id": "e1", "region": "tokyo", "start": "2027-01-01", "end": "2027-01-01", "cat": "chika", "ticketUrl": "https://ticketdive.com/event/e1"},
                {"id": "e2", "region": "osaka", "start": "2027-01-03", "end": "2027-01-03", "cat": "chika", "ticketUrl": "https://livepocket.jp/e/e2"},
                {"id": "a1", "region": "kobe", "start": "2027-01-20", "end": "2027-01-20", "cat": "chika", "ticketUrl": "https://livepocket.jp/e/a1"},
                {"id": "x1", "region": "other", "start": "2027-01-05", "end": "2027-01-05", "cat": "chika", "ticketUrl": "https://ticketdive.com/event/x1"},
                {"id": "x2", "region": "korea", "start": "2027-01-02", "end": "2027-01-02", "cat": "kpop", "ticketUrl": "https://world.nol.com/en/ticket/products/x2"},
                {"id": "y1", "region": "tokyo", "start": "2027-01-04", "end": "2027-01-04", "cat": "chika", "ticketUrl": "https://tiget.net/events/y1"},
                {"id": "y2", "region": "tokyo", "start": "2027-01-06", "end": "2027-01-06", "cat": "chika", "ticketUrl": "https://eplus.jp/sf/detail/y2"},
                {"id": "y3", "region": "tokyo", "start": "2026-12-31", "end": "2026-12-31", "cat": "chika", "ticketUrl": "https://ticketdive.com/event/y3"},
                {"id": "y4", "region": "tokyo", "start": "2027-02-10", "end": "2027-02-10", "cat": "chika", "ticketUrl": "https://ticketvillage.jp/y4"},
            ],
        },
        # 이벤트 포스터 수집률 — 공개 사이드카(ok 이벤트 posters) + 수집 캐시 state(상태별).
        "idol_event_posters.json": {
            "schema": "oshiste-event-posters-v1",
            "generatedAt": "2027-01-01T10:50:00+09:00",
            "count": 3,
            "posters": {
                "e1": {"thumb": "https://example.test/e1_line.jpeg", "full": "https://example.test/e1.webp", "source": "TicketDive"},
                "e2": {"thumb": "https://example.test/e2.webp", "full": "https://example.test/e2.webp", "source": "LivePocket"},
                "y2": {"thumb": "https://example.test/y2.jpg", "full": "https://example.test/y2.jpg", "source": "e+"},
            },
        },
        "idol_event_posters_state.json": {
            "schema": "oshiste-event-posters-state-v1",
            "updatedAt": "2027-01-01T10:40:00+09:00",
            "entries": {
                "e1": {"status": "ok"}, "e2": {"status": "ok"}, "y2": {"status": "ok"},
                "x1": {"status": "no_poster"}, "x2": {"status": "failed"}, "y1": {"status": "blocked"},
                "y3": {"status": "ok"}, "y4": {"status": "ok"},
            },
        },
        # 6칸 SNS 상태 스냅샷 — 팀 분모(지역 3·1·1·1·1 = 7) · 멤버 분모(5·2·1·3·1 = 12), 6칸 합 == 분모.
        "targets/sns_status_summary.json": fixture_sns_status(),
    }


def _st(denom, measured=0, **kw):
    c = {"measured": measured, "private": 0, "suspended": 0, "no_account": 0, "unchecked": 0, "excluded": 0}
    c.update(kw)
    c["unchecked"] = denom - (c["measured"] + c["private"] + c["suspended"] + c["no_account"] + c["excluded"])
    return c


def fixture_sns_status():
    def team_region(denom, counts, **kw):
        return {"denom": denom, "platforms": {p: _st(denom, counts.get(p, 0), **kw.get(p, {})) for p in ("x", "youtube", "instagram", "tiktok")}}

    def member_region(denom, counts, **kw):
        return {"denom": denom, "platforms": {p: _st(denom, counts.get(p, 0), **kw.get(p, {})) for p in ("x", "instagram", "tiktok")}}

    team = {
        "all": team_region(7, {"x": 2, "youtube": 1, "instagram": 2, "tiktok": 2}, youtube={"no_account": 1}),
        "tokyo": team_region(3, {"x": 1, "youtube": 1, "instagram": 1, "tiktok": 1}),
        "osaka": team_region(1, {"x": 1, "youtube": 0, "instagram": 1, "tiktok": 1}, youtube={"no_account": 1}),
        "fukuoka": team_region(1, {}),
        "other": team_region(1, {}),
        "unknown": team_region(1, {}),
    }
    member = {
        "all": member_region(12, {"x": 2, "instagram": 1, "tiktok": 1}),
        "tokyo": member_region(5, {"x": 1, "instagram": 1, "tiktok": 0}),
        "osaka": member_region(2, {"x": 1, "instagram": 0, "tiktok": 1}),
        "fukuoka": member_region(1, {}),
        "other": member_region(3, {}),
        "unknown": member_region(1, {}),
    }
    return {
        "schema": "oshiste-sns-status-summary/1", "version": 1,
        "generatedAt": "2027-01-01T11:30:00+09:00",
        "statusOrder": ["measured", "private", "suspended", "no_account", "unchecked", "excluded"],
        "statusLabels": {"measured": "실측 완료", "private": "비공개", "suspended": "정지",
                         "no_account": "계정 없음", "unchecked": "미확인", "excluded": "대상 아님"},
        "team": team, "member": member,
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
        self.assertEqual(board["sns"]["team_counts"], {"x": 2, "youtube": 1, "instagram": 2, "tiktok": 2})
        # 멤버 3대 SNS 보유 현황 — counts 와 멤버별 팔로워 합계를 그대로 옮긴다(null 은 0으로 바꾸지 않는다)
        self.assertTrue(board["member_sns"]["ok"])
        self.assertEqual(board["member_sns"]["members"], 2)
        self.assertEqual(board["member_sns"]["counts"], {"x": 2, "instagram": 1, "tiktok": 1})
        self.assertEqual(board["member_sns"]["followers"], {"x": 110, "instagram": 50, "tiktok": 4})
        self.assertEqual(board["member_sns"]["uncollected"], {"instagram": 1, "tiktok": 1})
        self.assertEqual(board["member_sns"]["as_of"], "2027-01-01T09:44:48+09:00")
        self.assertEqual(board["followers"]["members"], 2)
        self.assertEqual(board["followers"]["total_members"], 12)
        self.assertEqual(board["followers"]["teams"], 2)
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

    def test_sns_by_region_reuses_region_breakdown_and_sums_to_totals(self):
        board = office.build_oshiste_board(fetcher=make_fetcher(fixture_docs()))
        by = board["sns"]["by_region"]
        self.assertEqual(sorted(by), sorted(office.OS_REGION_ORDER))
        cov = {r["key"]: r["total"] for r in board["regions"]["rows"]}
        self.assertEqual({k: v["denom"] for k, v in by.items()},
                         {"tokyo": 3, "osaka": 1, "nagoya": 0, "fukuoka": 1, "other": 1, "unknown": 1})
        # 지역별 커버리지 카드의 같은 지역 팀 수와 정확히 일치한다
        for k, total in cov.items():
            self.assertEqual(by[k]["denom"], total)
        self.assertEqual(sum(v["denom"] for v in by.values()), board["profile"]["total"])
        self.assertEqual(sum(v["teams"] for v in by.values()), board["sns"]["teams"])
        for p in ("x", "youtube", "instagram", "tiktok"):
            self.assertEqual(sum(v["team_counts"][p] for v in by.values()), board["sns"]["team_counts"][p])
            self.assertEqual(sum(v["totals"][p] for v in by.values() if v["totals"][p] is not None),
                             board["sns"]["totals"][p])
        self.assertEqual(sum(v["total"] for v in by.values() if v["total"] is not None), board["sns"]["total"])
        self.assertEqual(by["tokyo"], {"key": "tokyo", "label": "도쿄", "denom": 3, "teams": 1,
                                       "team_counts": {"x": 1, "youtube": 1, "instagram": 1, "tiktok": 1},
                                       "totals": {"x": 100, "youtube": 50, "instagram": 30, "tiktok": 20},
                                       "total": 200})
        self.assertEqual(by["osaka"]["team_counts"], {"x": 1, "youtube": 0, "instagram": 1, "tiktok": 1})
        # YouTube 실측 팀이 0팀인 오사카는 youtube 합계를 0이 아니라 None(미수집)으로 둔다
        self.assertEqual(by["osaka"]["totals"], {"x": 10, "youtube": None, "instagram": 3, "tiktok": 4})
        self.assertEqual(by["osaka"]["total"], 17)
        # 실측 행이 하나도 없는 지역은 0 이 아니라 None
        for k in ("nagoya", "fukuoka", "other", "unknown"):
            self.assertEqual(by[k]["teams"], 0)
            self.assertIsNone(by[k]["total"])
            self.assertEqual(by[k]["totals"], {"x": None, "youtube": None, "instagram": None, "tiktok": None})

    def test_member_sns_by_region_uses_team_region_and_member_profile_denominator(self):
        board = office.build_oshiste_board(fetcher=make_fetcher(fixture_docs()))
        by = board["member_sns"]["by_region"]
        # 분모 = 팀 프로필 memberProfiles 의 지역별 합. 공연 지역 보완(EventOnly→tokyo)과
        # 색인에 없는 팀의 거점 보완(ExtraGhost 北海道→other)까지 지역별 커버리지와 같은 규칙이다.
        self.assertEqual({k: v["total_members"] for k, v in by.items()},
                         {"tokyo": 5, "osaka": 2, "nagoya": 0, "fukuoka": 1, "other": 3, "unknown": 1})
        self.assertEqual(sum(v["total_members"] for v in by.values()), board["followers"]["total_members"])
        self.assertEqual(by["tokyo"], {"key": "tokyo", "label": "도쿄", "total_members": 5, "members": 1,
                                       "counts": {"x": 1, "instagram": 1, "tiktok": 0},
                                       "followers": {"x": 100, "instagram": 50, "tiktok": None},
                                       "uncollected": {"instagram": 0, "tiktok": 1}})
        self.assertEqual(by["osaka"], {"key": "osaka", "label": "오사카", "total_members": 2, "members": 1,
                                       "counts": {"x": 1, "instagram": 0, "tiktok": 1},
                                       "followers": {"x": 10, "instagram": None, "tiktok": 4},
                                       "uncollected": {"instagram": 1, "tiktok": 0}})
        # total_members 가 있어도 실측 멤버가 없는 지역은 counts 를 0 이 아니라 None 으로 둔다
        self.assertEqual(by["other"]["total_members"], 3)
        self.assertEqual(by["other"]["members"], 0)
        for k in ("nagoya", "fukuoka", "other", "unknown"):
            self.assertEqual(by[k]["counts"], {"x": None, "instagram": None, "tiktok": None})
            self.assertEqual(by[k]["followers"], {"x": None, "instagram": None, "tiktok": None})
            self.assertEqual(by[k]["uncollected"], {"instagram": None, "tiktok": None})
        # 전 지역 합 = 전체 카드 숫자
        for p in ("x", "instagram", "tiktok"):
            self.assertEqual(sum(v["counts"][p] for v in by.values() if v["counts"][p] is not None),
                             board["member_sns"]["counts"][p])
            self.assertEqual(sum(v["followers"][p] for v in by.values() if v["followers"][p] is not None),
                             board["member_sns"]["followers"][p])
        for p in ("instagram", "tiktok"):
            self.assertEqual(sum(v["uncollected"][p] for v in by.values() if v["uncollected"][p] is not None),
                             board["member_sns"]["uncollected"][p])
        self.assertEqual(sum(v["members"] for v in by.values()), board["member_sns"]["members"])

    def test_by_region_follows_event_fallback_when_event_sources_fail(self):
        docs = fixture_docs()
        board = office.build_oshiste_board(fetcher=make_fetcher(
            docs, fail=("idol_portal_events.json", "idol_events_auto.json")))
        sns_by = board["sns"]["by_region"]
        # 공연 지역을 못 읽으면 활동 거점만 → EventOnly·EventAuto·Nowhere 가 미분류로 간다
        self.assertEqual({k: v["denom"] for k, v in sns_by.items()},
                         {"tokyo": 2, "osaka": 1, "nagoya": 0, "fukuoka": 1, "other": 0, "unknown": 3})
        cov = {r["key"]: r["total"] for r in board["regions"]["rows"]}
        for k, total in cov.items():
            self.assertEqual(sns_by[k]["denom"], total)
        self.assertEqual(sns_by["tokyo"]["teams"], 1)
        ms_by = board["member_sns"]["by_region"]
        self.assertEqual({k: v["total_members"] for k, v in ms_by.items()},
                         {"tokyo": 4, "osaka": 2, "nagoya": 0, "fukuoka": 1, "other": 2, "unknown": 3})
        self.assertEqual(sum(v["total_members"] for v in ms_by.values()), 12)

    def test_by_region_empty_when_team_profiles_or_teams_missing(self):
        docs = fixture_docs()
        board = office.build_oshiste_board(fetcher=make_fetcher(docs, fail=("idol_team_profiles.json",)))
        self.assertTrue(board["sns"]["ok"])
        self.assertEqual(len(board["sns"]["by_region"]), 6, "팀 SNS 지역별 집계는 팀 프로필 없이도 계산된다")
        self.assertTrue(board["member_sns"]["ok"])
        self.assertEqual(board["member_sns"]["by_region"], {}, "총 멤버 분모를 확인할 수 없으면 지역별 멤버 집계는 비운다")

        docs = fixture_docs()
        board = office.build_oshiste_board(fetcher=make_fetcher(docs, fail=("idol_teams.json",)))
        self.assertEqual(board["sns"]["by_region"], {})
        self.assertEqual(board["member_sns"]["by_region"], {})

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
        for name in ("events", "profile", "sns", "member_sns", "followers", "teams", "regions", "tiers", "event_regions", "top_teams", "posters"):
            self.assertFalse(board[name]["ok"])
        self.assertIsNone(board["events"]["total"])
        self.assertIsNone(board["sns"]["total"])
        self.assertIsNone(board["member_sns"]["members"])
        self.assertEqual(board["member_sns"]["counts"], {"x": None, "instagram": None, "tiktok": None})
        self.assertEqual(board["member_sns"]["followers"], {"x": None, "instagram": None, "tiktok": None})
        self.assertIsNone(board["teams"]["registered"])
        self.assertEqual(board["regions"]["rows"], [])
        self.assertEqual(board["sns"]["by_region"], {})
        self.assertEqual(board["member_sns"]["by_region"], {})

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

    def test_sns_status_six_segment_snapshot_is_passed_through(self):
        board = office.build_oshiste_board(fetcher=make_fetcher(fixture_docs()))
        st = board["sns_status"]
        self.assertTrue(st["ok"])
        self.assertEqual(st["statuses"], ["measured", "private", "suspended", "no_account", "unchecked", "excluded"])
        self.assertEqual(st["labels"]["measured"], "실측 완료")
        self.assertEqual(st["as_of"], "2027-01-01T11:30:00+09:00")
        # 팀 전체 — 실측은 team_counts 와 같은 수, 6칸 합 == 분모 7
        t = st["team"]["all"]
        self.assertEqual(t["denom"], 7)
        self.assertEqual(t["platforms"]["x"], {"measured": 2, "private": 0, "suspended": 0, "no_account": 0, "unchecked": 5, "excluded": 0})
        self.assertEqual(t["platforms"]["youtube"], {"measured": 1, "private": 0, "suspended": 0, "no_account": 1, "unchecked": 5, "excluded": 0})
        self.assertEqual(st["team"]["tokyo"]["denom"], 3)
        self.assertEqual(st["team"]["osaka"]["platforms"]["youtube"]["no_account"], 1)
        # 멤버 전체 — 분모 12 · X 실측 2 · 미확인 10
        m = st["member"]["all"]
        self.assertEqual(m["denom"], 12)
        self.assertEqual(m["platforms"]["x"]["measured"], 2)
        self.assertEqual(m["platforms"]["x"]["unchecked"], 10)
        for scope in ("team", "member"):
            for r, reg in st[scope].items():
                for p, cell in reg["platforms"].items():
                    self.assertEqual(sum(cell.values()), reg["denom"], (scope, r, p))

    def test_sns_status_rejects_inconsistent_snapshot_instead_of_guessing(self):
        docs = fixture_docs()
        bad = docs["targets/sns_status_summary.json"]
        bad["team"]["all"]["platforms"]["x"] = {"measured": 2, "private": 0, "suspended": 0, "no_account": 0, "unchecked": 99, "excluded": 0}
        bad["team"]["all"]["platforms"]["youtube"]["measured"] = -1
        board = office.build_oshiste_board(fetcher=make_fetcher(docs))
        st = board["sns_status"]
        # 합이 분모와 다른 셀·음수 셀은 버린다(다른 플랫폼은 유지)
        self.assertTrue(st["ok"])
        self.assertNotIn("x", st["team"]["all"]["platforms"])
        self.assertNotIn("youtube", st["team"]["all"]["platforms"])
        self.assertIn("instagram", st["team"]["all"]["platforms"])
        # 팀 전체가 통째로 비면 ok=False (화면은 fallback — 실측+미확인만)
        docs2 = fixture_docs()
        del docs2["targets/sns_status_summary.json"]
        board2 = office.build_oshiste_board(fetcher=make_fetcher(docs2))
        self.assertFalse(board2["sns_status"]["ok"])
        self.assertEqual(board2["sns_status"]["team"], {})

    def test_sns_status_missing_or_wrong_order_is_unverified(self):
        docs = fixture_docs()
        docs["targets/sns_status_summary.json"] = {"generatedAt": "x", "statusOrder": ["measured", "private"], "team": {}, "member": {}}
        board = office.build_oshiste_board(fetcher=make_fetcher(docs))
        self.assertFalse(board["sns_status"]["ok"])
        self.assertEqual(board["sns_status"]["team"], {})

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
        self.assertIn("idol_team_profiles.json", office.OSHISTE_SOURCES.values())
        self.assertIn("idol_portal_events.json", office.OSHISTE_SOURCES.values())
        self.assertIn("idol_events_auto.json", office.OSHISTE_SOURCES.values())
        self.assertIn("idol_planner_events.json", office.OSHISTE_SOURCES.values())
        self.assertIn("targets/sns_status_summary.json", office.OSHISTE_SOURCES.values())
        self.assertIn("idol_event_posters.json", office.OSHISTE_SOURCES.values())
        self.assertIn("idol_event_posters_state.json", office.OSHISTE_SOURCES.values())

    def test_posters_coverage_counts_supported_domains_statuses_and_windows(self):
        board = office.build_oshiste_board(fetcher=make_fetcher(fixture_docs()))
        ps = board["posters"]
        self.assertTrue(ps["ok"])
        self.assertEqual(ps["covered"], 3)
        self.assertEqual(ps["total"], 7)
        self.assertEqual(ps["pct"], 42.86)
        # 지원 도메인·비종료 공연 7건: e1·e2·y2 완료, x1 포스터 없음, a1 대기(state 없음), x2 일시 실패, y1 차단
        self.assertEqual(ps["statuses"], {"ok": 3, "no_poster": 1, "pending": 1, "failed": 1, "blocked": 1})
        self.assertEqual(sum(ps["statuses"].values()), ps["total"])
        self.assertEqual(ps["status_order"], ["ok", "no_poster", "pending", "failed", "blocked"])
        self.assertEqual(ps["status_labels"]["ok"], "완료")
        self.assertEqual(ps["ticket_url_total"], 8, "끝난 y3 는 빠지고 미지원 y4 는 티켓 URL 합계에 남는다")
        self.assertEqual(ps["today"], {"date": "2027-01-01", "covered": 1, "total": 1, "pct": 100.0})
        self.assertEqual(ps["window"], {"from": "2027-01-01", "to": "2027-01-08",
                                         "covered": 3, "total": 6, "pct": 50.0})
        self.assertEqual(ps["generated_at"], "2027-01-01T10:50:00+09:00")
        self.assertEqual(ps["state_updated_at"], "2027-01-01T10:40:00+09:00")

    def test_posters_missing_empty_or_unverified_sources_never_show_zero(self):
        # state 원천 실패 → 수집률은 확인 불가(None), 게시판 전체는 partial
        board = office.build_oshiste_board(
            fetcher=make_fetcher(fixture_docs(), fail=("idol_event_posters_state.json",)))
        self.assertFalse(board["ok"])
        self.assertTrue(board["partial"])
        self.assertIn("poster_state", board["errors"])
        self.assertFalse(board["posters"]["ok"])
        for key in ("pct", "covered", "total"):
            self.assertIsNone(board["posters"][key])
        self.assertEqual(board["posters"]["statuses"],
                         {"ok": None, "no_poster": None, "pending": None, "failed": None, "blocked": None})
        self.assertIsNone(board["posters"]["today"]["pct"])
        self.assertIsNone(board["posters"]["window"]["pct"])
        # 사이드카·state 가 있어도 비어 있으면 0% 를 지어내지 않고 확인 불가
        docs = fixture_docs()
        docs["idol_event_posters.json"] = {"generatedAt": "2027-01-01T10:50:00+09:00", "posters": {}}
        docs["idol_event_posters_state.json"] = {"updatedAt": "2027-01-01T10:40:00+09:00", "entries": {}}
        board = office.build_oshiste_board(fetcher=make_fetcher(docs))
        self.assertFalse(board["posters"]["ok"])
        self.assertIsNone(board["posters"]["pct"])
        # 지원 도메인 공연이 0건이어도 0% 가 아니라 확인 불가
        docs = fixture_docs()
        for ev in docs["idol_planner_events.json"]["events"]:
            ev["ticketUrl"] = "https://ticketvillage.jp/x"
        board = office.build_oshiste_board(fetcher=make_fetcher(docs))
        self.assertFalse(board["posters"]["ok"])
        self.assertIsNone(board["posters"]["pct"])
        self.assertEqual(board["posters"]["ticket_url_total"], 8)


if __name__ == "__main__":
    unittest.main()
