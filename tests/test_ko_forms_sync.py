"""오프라인 단위 테스트: 오시스테 KO/JA 폼 14종 분리 — ko_* 탭 동기화(sync_board · sync_shop).

실제 Sheets·네트워크는 쓰지 않는다(가짜 워크북·가짜 탭 값).
- ko_* 탭이 비어 있어도 기존 JA 동작과 동일(에러 0).
- ko_* 탭에 응답이 있으면 JA 와 같은 규칙(정가 이하·동의·신고자 중복·인증 승인 등)으로 병합된다.
"""
import datetime
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sync_board as sb  # noqa: E402
import sync_shop as shop  # noqa: E402

TODAY = datetime.date(2026, 12, 22)
JST = datetime.timezone(datetime.timedelta(hours=9))
NOW = datetime.datetime(2026, 12, 22, 15, 30, 0, tzinfo=JST)
KO_AGREE = "정가 이하·전매 금지·개인정보 미기재에 동의합니다"

KO_POSTS_HEADER = [
    "타임스탬프", "종류", "공연명", "공연일", "회장", "매수", "정가(엔)", "양도가(엔)",
    "좌석·티켓 종류", "연락 핸들", "한 줄 메모", "동의", "status", "admin_note",
]
KO_SUB_HEADER = [
    "타임스탬프", "팀명(일본어·원어 표기)", "팀명(한국어·별칭)", "공식 X 계정",
    "공식 사이트 / YouTube", "활동 거점", "공연명", "공연 일시", "회장", "티켓 정보",
    "티켓 판매 URL", "출처 URL(필수)", "제보자 핸들(선택)", "team_key", "status",
    "reviewed_at", "admin_note",
]
KO_VERIFY_HEADER = [
    "타임스탬프", "인증하려는 팀명 / 아티스트명", "인증 종류", "신청 핸들(X / Instagram)",
    "공식 사이트 / 공식 X URL", "연락용 핸들(선택)", "동의", "team_key", "code", "status",
    "requested_at", "verified_at", "method", "url", "admin_note",
]
KO_REPORT_HEADER = ["타임스탬프", "대상 게시글 ID", "종류", "사유·메모", "신고자 핸들(선택)"]

KO_ORDERS_HEADER = [
    "타임스탬프", "종류", "팀명", "공연일", "회장", "주문 아이템", "수량", "합계 금액(엔)",
    "수령 방법", "SNS 핸들(X / Instagram)", "확인", "status", "admin_note",
]
KO_TOMOHAN_HEADER = [
    "타임스탬프", "종류", "팀명", "공연일", "회장", "주문 아이템", "수량", "합계 금액(엔)",
    "수령 방법", "받는 분 이름", "우편번호", "주소", "전화번호",
    "SNS 핸들(X / Instagram)", "확인", "status", "発送追跡番号", "admin_note",
]
KO_GROUPBUY_HEADER = [
    "타임스탬프", "팀명", "공식 X 계정", "기념일·기획", "목표 금액(엔)", "모금 마감일",
    "입금 계좌·안내 문구", "운영 핸들", "확인", "status", "모인금액", "team_key", "admin_note",
]

CONFIG_ROWS = [
    ["key", "value", "memo"],
    ["expire_days", "14", ""],
    ["report_hide_threshold", "3", ""],
    ["board_form_url", "https://docs.google.com/forms/d/e/JA_POST/viewform", ""],
    ["submission_form_url", "https://docs.google.com/forms/d/e/JA_SUB/viewform", ""],
    ["verify_form_url", "https://docs.google.com/forms/d/e/JA_VERIFY/viewform", ""],
    ["report_form_url", "https://docs.google.com/forms/d/e/JA_REPORT/viewform", ""],
    ["report_entry_post_id", "283328137", ""],
    ["board_form_url_ko", "https://docs.google.com/forms/d/e/KO_POST/viewform", ""],
    ["submission_form_url_ko", "https://docs.google.com/forms/d/e/KO_SUB/viewform", ""],
    ["verify_form_url_ko", "https://docs.google.com/forms/d/e/KO_VERIFY/viewform", ""],
    ["report_form_url_ko", "https://docs.google.com/forms/d/e/KO_REPORT/viewform", ""],
    ["report_entry_post_id_ko", "7835dde8", ""],
]


def ko_post_row(ts="2026. 12. 22 오전 11:00:00", kind="정가양도", concert="테스트 공연",
                ev_date="2027. 1. 15", venue="오사카 BIGCAT", qty="1", face="3500", price="3500",
                seat="A", handle="@test_ko", note="메모", agree=KO_AGREE, status="", admin_note=""):
    return [ts, kind, concert, ev_date, venue, qty, face, price, seat, handle, note, agree,
            status, admin_note]


def ko_sub_row(ts="2026. 12. 22 오전 11:00:00", team_ja="KO TEST IDOL", team_ko="코테스트",
               x="@ko_test_idol", site="https://ko-test.jp", region="오사카", name="정기 공연",
               dt="2027-01-15 19:00", venue="Osaka MUSE", ticket="전매 ¥3,000",
               ticket_url="https://ticket.example.com/ko", source="https://x.com/ko_test_idol/status/1",
               submitter="@ko_fan", team_key="", status="반영됨"):
    return [ts, team_ja, team_ko, x, site, region, name, dt, venue, ticket, ticket_url, source,
            submitter, team_key, status, "", ""]


def ko_verify_row(ts="2026. 12. 21 오전 11:00:00", team="KO TEST IDOL", kind="공식(팀 공식 계정·사무소)",
                  handle="@ko_test_idol", site="https://ko-test.jp", status="", verified_at=""):
    return [ts, team, kind, handle, site, "", "동의", "", "", status, "", verified_at, "", "", ""]


def ko_report_row(ts, post_id, action, reason="", reporter="@ko_reporter"):
    return [ts, post_id, action, reason, reporter]


def shop_ko_verify_row(team, kind, handle, team_key, status, verified_at=""):
    return ["2026. 12. 20 오전 9:00:00", team, kind, handle, "https://x.com/" + handle.lstrip("@"),
            "", "동의", team_key, "", status, "2026-12-20", verified_at, "X", "", ""]


def workbook(**ko):
    tabs = [{"title": "config", "values": CONFIG_ROWS}]
    for name, rows in ko.items():
        tabs.append({"title": name, "values": rows})
    return {"timezone": "Asia/Tokyo", "tabs": tabs}


class KoBoardSyncTests(unittest.TestCase):
    def test_detect_tables_finds_ko_tabs_without_confusing_ja(self):
        wb = workbook(
            ko_posts=[KO_POSTS_HEADER], ko_submissions=[KO_SUB_HEADER],
            ko_verifications=[KO_VERIFY_HEADER], ko_reports=[KO_REPORT_HEADER],
        )
        tables = sb.detect_tables(wb)
        for key in ("ko_posts", "ko_submissions", "ko_verifications", "ko_reports"):
            self.assertIsNotNone(tables.get(key), key)
            self.assertEqual(tables[key]["title"], key)

    def test_empty_ko_tabs_are_harmless(self):
        wb = workbook(ko_posts=[KO_POSTS_HEADER], ko_submissions=[KO_SUB_HEADER],
                      ko_verifications=[KO_VERIFY_HEADER], ko_reports=[KO_REPORT_HEADER])
        out = sb.build_all(wb, today=TODAY)
        self.assertEqual(out["board_doc"]["posts"], [])
        self.assertEqual(out["stats"]["rows"], 0)
        self.assertEqual(out["events_doc"]["events"], [])

    def test_ko_post_is_parsed_with_same_rules(self):
        wb = workbook(ko_posts=[KO_POSTS_HEADER, ko_post_row(kind="정가양도"),
                                ko_post_row(ts="2026. 12. 22 오전 11:05:00", kind="같이 가기",
                                            face="0", price="0", handle="@ko_buddy")])
        out = sb.build_all(wb, today=TODAY)
        posts = {p["handle"]: p for p in out["board_doc"]["posts"]}
        self.assertEqual(set(posts), {"@test_ko", "@ko_buddy"})
        self.assertEqual(posts["@test_ko"]["kind"], "face_transfer")
        self.assertEqual(posts["@test_ko"]["kindKo"], "정가양도")
        self.assertEqual(posts["@test_ko"]["kindJa"], "定価譲渡")
        self.assertEqual(posts["@test_ko"]["price"], 3500)
        self.assertEqual(posts["@test_ko"]["region"], "osaka")
        self.assertEqual(posts["@ko_buddy"]["kind"], "buddy")
        self.assertEqual(posts["@ko_buddy"]["status"], "active")

    def test_ko_post_over_face_price_is_rejected(self):
        wb = workbook(ko_posts=[KO_POSTS_HEADER, ko_post_row(price="4500")])
        out = sb.build_all(wb, today=TODAY)
        self.assertEqual(out["board_doc"]["posts"], [])
        self.assertIn("rejected:over_face_price", out["stats"]["reasons"])

    def test_ko_admin_status_and_reports_are_merged(self):
        row = ko_post_row(ts="2026. 12. 22 오전 11:00:00", concert="신고 대상", handle="@ko_target")
        pid = sb.post_id_for("2026. 12. 22 오전 11:00:00", "ko_target", "신고 대상")
        reports = [
            ko_report_row("2026. 12. 22 오후 12:00:00", pid, "신고", "정가 초과", "@ko_a"),
            ko_report_row("2026. 12. 22 오후 12:01:00", pid, "신고", "반복", "@ko_a"),  # 같은 신고자 1건
            ko_report_row("2026. 12. 22 오후 12:02:00", pid, "거래 완료", "", ""),
        ]
        wb = workbook(ko_posts=[KO_POSTS_HEADER, row], ko_reports=[KO_REPORT_HEADER] + reports)
        out = sb.build_all(wb, today=TODAY)
        post = out["board_doc"]["posts"][0]
        self.assertEqual(post["reportCount"], 1)
        self.assertEqual(post["pendingDoneCount"], 1)
        self.assertEqual(post["status"], "active")
        closed = workbook(ko_posts=[KO_POSTS_HEADER, ko_post_row(status="성립")])
        self.assertEqual(sb.build_all(closed, today=TODAY)["board_doc"]["posts"][0]["status"], "closed")

    def test_ko_verification_공식_본인_uses_same_badge_logic(self):
        wb = workbook(
            ko_posts=[KO_POSTS_HEADER, ko_post_row(handle="@ko_test_idol")],
            ko_verifications=[KO_VERIFY_HEADER,
                              ko_verify_row(handle="@ko_test_idol", status=""),
                              ko_verify_row(team="HONIN", kind="본인(멤버 본인 계정)",
                                            handle="@ko_honin", status="승인", verified_at="2026-12-21")],
        )
        doc = sb.build_all(wb, today=TODAY)["board_doc"]
        # 아직 승인 전인 공식 신청은 대기 목록(코드 발급)만
        self.assertIsNone(doc["posts"][0]["badge"])
        self.assertEqual(len(doc["verifications"]), 1)
        self.assertEqual(doc["verifications"][0]["badge"], "公式")
        self.assertTrue(doc["verifications"][0]["code"].startswith("OSHISTE-"))
        # 승인된 본인 신청은 배지로
        self.assertEqual([b["badge"] for b in doc["badges"]], ["本人"])

    def test_ko_submission_is_applied_when_status_is_korean_approved(self):
        wb = workbook(ko_submissions=[KO_SUB_HEADER, ko_sub_row(status="반영됨"),
                                      ko_sub_row(ts="2026. 12. 22 오전 11:05:00", team_ja="WAITING",
                                                 status="")])
        out = sb.build_all(wb, today=TODAY)
        self.assertEqual(out["submission_stats"]["applied"], 1)
        self.assertEqual(out["submission_stats"]["pending"], 1)
        ev = out["events_doc"]["events"][0]
        self.assertEqual(ev["date"], "2027-01-15")
        self.assertEqual(ev["time"], "19:00")
        self.assertEqual(ev["region"], "osaka")
        self.assertEqual(ev["submitterHandle"], "@ko_fan")
        team = out["teams_doc"]["teams"][0]
        self.assertEqual(team["nameJa"], "KO TEST IDOL")
        self.assertEqual(team["nameKo"], "코테스트")
        self.assertEqual(team["officialXUrl"], "https://x.com/ko_test_idol")
        self.assertEqual(team["region"], "osaka")

    def test_board_forms_include_ko_urls_from_config(self):
        out = sb.build_all(workbook(ko_posts=[KO_POSTS_HEADER]), today=TODAY)
        forms = out["board_doc"]["meta"]["forms"]
        self.assertEqual(forms["post"], "https://docs.google.com/forms/d/e/JA_POST/viewform")
        self.assertEqual(forms["postKo"], "https://docs.google.com/forms/d/e/KO_POST/viewform")
        self.assertEqual(forms["submissionKo"], "https://docs.google.com/forms/d/e/KO_SUB/viewform")
        self.assertEqual(forms["verifyKo"], "https://docs.google.com/forms/d/e/KO_VERIFY/viewform")
        self.assertEqual(forms["reportKo"], "https://docs.google.com/forms/d/e/KO_REPORT/viewform")
        self.assertEqual(forms["reportEntryPostIdKo"], "7835dde8")

    def test_ko_forms_keys_absent_are_empty_strings(self):
        wb = {"timezone": "Asia/Tokyo", "tabs": [
            {"title": "config", "values": CONFIG_ROWS[:8]},
        ]}
        forms = sb.build_all(wb, today=TODAY)["board_doc"]["meta"]["forms"]
        self.assertEqual(forms["postKo"], "")
        self.assertEqual(forms["reportEntryPostIdKo"], "")


class KoShopSyncTests(unittest.TestCase):
    def tabs(self, **over):
        base = {
            "orders": [], "orders_tomohan": [], "groupbuys": [], "order_items": [],
            "verifications": [], "ko_orders": [], "ko_orders_tomohan": [],
            "ko_groupbuys": [], "ko_verifications": [],
        }
        base.update(over)
        return base

    def test_ko_orders_are_merged_and_private_values_never_exported(self):
        pickup = ["2026. 12. 22 오전 11:00:05", "체키사전", "코팀", "2027. 1. 15", "회장",
                  "생체키 1장", "2", "2000", "공연장 수령", "@ko_fan_pick", "확인", "", ""]
        tomohan = ["2026. 12. 22 오전 11:32:01", "통판체키", "코팀", "2027. 1. 15", "회장",
                   "생체키 1장", "1", "1000", "배송", "코수신인", "542-0086", "오사카시 주소",
                   "090-0000-0000", "@ko_fan_ship", "확인", "", "", ""]
        cancelled = list(pickup)
        cancelled[2] = "취소코팀"
        cancelled[11] = "취소"
        data = self.tabs(ko_orders=[KO_ORDERS_HEADER, pickup, cancelled],
                         ko_orders_tomohan=[KO_TOMOHAN_HEADER, tomohan])
        shop_doc, _, private = shop.build_documents(data, NOW)
        self.assertEqual(shop_doc["summary"]["orders"], 2)
        self.assertEqual(shop_doc["summary"]["cancelled"], 1)
        orders = {o["kind"]: o for o in shop_doc["orders"]}
        self.assertEqual(orders["체키사전"]["method"], "会場受取")
        self.assertEqual(orders["체키사전"]["status"], "受付")
        self.assertEqual(orders["통판체키"]["method"], "配送")
        self.assertTrue(orders["체키사전"]["orderId"].endswith("K002"))
        self.assertTrue(orders["통판체키"]["orderId"].endswith("TK002"))
        text = str(shop_doc)
        for secret in ("@ko_fan_pick", "@ko_fan_ship", "코수신인", "542-0086", "090-0000-0000"):
            self.assertNotIn(secret, text)
            self.assertIn(secret, private)

    def test_ko_groupbuy_requires_official_verification(self):
        gb = ["2026. 12. 22 오전 11:20:00", "코팀", "@ko_official", "생일 기획", "30000",
              "2027-01-10", "팀 계좌로 직접 송금", "@ko_runner", "확인", "모집중", "12000", "ko-team", ""]
        unverified = list(gb)
        unverified[1] = "미인증팀"
        unverified[2] = "@unknown"
        unverified[11] = "unknown-key"
        data = self.tabs(
            ko_groupbuys=[KO_GROUPBUY_HEADER, gb, unverified],
            ko_verifications=[KO_VERIFY_HEADER,
                              shop_ko_verify_row("코팀", "공식(팀 공식 계정·사무소)", "@ko_official",
                                                 "ko-team", "승인", "2026-12-21")],
        )
        _, gb_doc, private = shop.build_documents(data, NOW)
        self.assertEqual([g["team"] for g in gb_doc["groupbuys"]], ["코팀"])
        self.assertEqual(gb_doc["summary"]["hiddenUnverified"], 1)
        active = gb_doc["groupbuys"][0]
        self.assertEqual(active["progress"], 40)
        self.assertEqual(active["daysLeft"], 19)
        self.assertNotIn("@ko_runner", str(gb_doc))
        self.assertIn("@ko_runner", private)

    def test_ko_tabs_absent_keep_existing_behavior(self):
        data = {"orders": [], "orders_tomohan": [], "groupbuys": [], "order_items": [],
                "verifications": []}
        shop_doc, gb_doc, _ = shop.build_documents(data, NOW)
        self.assertEqual(shop_doc["summary"]["orders"], 0)
        self.assertEqual(gb_doc["groupbuys"], [])


if __name__ == "__main__":
    unittest.main()
