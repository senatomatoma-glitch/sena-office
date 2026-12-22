"""Offline checks for the 오시스테 掲示板 sync (no real Sheets access)."""
import datetime
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sync_board as sb  # noqa: E402
import apply_submissions as apply  # noqa: E402

TODAY = datetime.date(2026, 12, 22)

POST_HEADER = [
    "타임스탬프", "種類 (종류)", "公演名 (공연명)", "公演日 (공연일)", "会場 (회장)", "枚数 (매수)",
    "定価(円) (정가)", "譲渡価格(円) (양도가)", "席・チケット種別 (좌석/티켓 종류)",
    "連絡ハンドル (연락 핸들)", "ひとことメモ (한 줄 메모)", "同意 (동의)",
    "check (auto)", "status", "admin_note",
]
AGREE = "定価以下・転売禁止・個人情報を書きません / 정가 이하·전매 금지·개인정보 미기재에 동의합니다"

CONFIG_ROWS = [
    ["key", "value", "memo"],
    ["expire_days", "14", ""],
    ["report_hide_threshold", "3", ""],
    ["board_form_url", "https://docs.google.com/forms/d/e/FORM1/viewform", ""],
    ["submission_form_url", "https://docs.google.com/forms/d/e/FORM2/viewform", ""],
    ["verify_form_url", "https://docs.google.com/forms/d/e/FORM3/viewform", ""],
    ["report_form_url", "https://docs.google.com/forms/d/e/FORM4/viewform", ""],
    ["report_entry_post_id", "283328137", ""],
]

VERIFY_HEADER = ["타임스탬프", "認証したいチーム名 / アーティスト名", "認証の種類 (인증 종류)",
                 "申請ハンドル（X / Instagram）", "公式サイト / 公式XのURL", "連絡用ハンドル（任意）",
                 "同意 (동의)", "team_key", "code", "status", "requested_at", "verified_at",
                 "method", "url", "admin_note"]
SUB_HEADER = ["타임스탬프", "チーム名（日本語・正式表記）", "チーム名（韓国語・別表記）", "公式Xアカウント",
              "公式サイト / YouTube", "活動拠点 (활동 거점)", "公演名", "公演日時", "会場", "チケット情報",
              "チケット販売URL", "出典URL（必須）", "제보자 핸들 (선택)", "team_key", "status",
              "reviewed_at", "admin_note"]
REPORT_HEADER = ["타임스탬프", "対象の投稿ID (게시글 ID)", "種類 (종류)", "理由・メモ (사유·메모)",
                 "通報者ハンドル（任意）"]


def post_row(ts="2026. 12. 22 오전 11:00:00", kind="定価譲渡 / 정가양도", concert="テスト公演",
             ev_date="2027. 1. 15", venue="アメリカ村 DROP", qty="1", face="3500", price="3500",
             seat="A 200番台", handle="@oshiste_test", note="メモ", agree=AGREE, check="OK",
             status="", admin_note=""):
    return [ts, kind, concert, ev_date, venue, qty, face, price, seat, handle, note, agree,
            check, status, admin_note]


def workbook(posts=None, submissions=None, verifications=None, reports=None):
    tabs = [
        {"title": "guide", "values": [["안내"]]},
        {"title": "config", "values": CONFIG_ROWS},
        {"title": "posts", "values": [POST_HEADER] + list(posts or [])},
    ]
    if submissions is not None:
        tabs.append({"title": "submissions", "values": [SUB_HEADER] + submissions})
    if verifications is not None:
        tabs.append({"title": "verifications", "values": [VERIFY_HEADER] + verifications})
    if reports is not None:
        tabs.append({"title": "reports", "values": [REPORT_HEADER] + reports})
    return {"timezone": "Asia/Tokyo", "tabs": tabs}


class PriceRuleTests(unittest.TestCase):
    def test_over_face_price_is_rejected(self):
        out = sb.build_all(workbook(posts=[post_row(price="4500")]), today=TODAY)
        self.assertEqual(out["board_doc"]["posts"], [])
        self.assertEqual(out["stats"]["rejected"], 1)
        self.assertIn("rejected:over_face_price", out["stats"]["reasons"])

    def test_equal_or_below_face_price_is_kept(self):
        out = sb.build_all(workbook(posts=[post_row(price="3500"), post_row(ts="2026. 12. 22 오후 1:00:00",
                                                                             concert="安く譲ります", price="3000")]),
                           today=TODAY)
        self.assertEqual(len(out["board_doc"]["posts"]), 2)
        self.assertEqual(out["stats"]["rejected"], 0)

    def test_free_transfer_with_positive_price_is_rejected(self):
        out = sb.build_all(workbook(posts=[post_row(kind="無料譲渡 / 무료양도", face="3500", price="500")]),
                           today=TODAY)
        self.assertEqual(out["board_doc"]["posts"], [])
        self.assertIn("rejected:free_with_price", out["stats"]["reasons"])

    def test_price_over_zero_face_is_rejected(self):
        out = sb.build_all(workbook(posts=[post_row(kind="無料譲渡 / 무료양도", face="0", price="100")]),
                           today=TODAY)
        self.assertEqual(out["board_doc"]["posts"], [])

    def test_buddy_recruit_zero_price_kept(self):
        out = sb.build_all(workbook(posts=[post_row(kind="同行募集 / 같이 가기", face="0", price="0")]),
                           today=TODAY)
        posts = out["board_doc"]["posts"]
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["kind"], "buddy")
        self.assertEqual(posts[0]["kindJa"], "同行募集")
        self.assertEqual(posts[0]["price"], 0)

    def test_missing_agree_is_rejected(self):
        out = sb.build_all(workbook(posts=[post_row(agree="")]), today=TODAY)
        self.assertEqual(out["board_doc"]["posts"], [])
        self.assertIn("rejected:no_agree", out["stats"]["reasons"])

    def test_bad_header_fails_loudly(self):
        wb = workbook(posts=[post_row()])
        wb["tabs"][2]["values"][0] = ["타임스탬프", "公演名 (공연명)"]
        with self.assertRaises(sb.BoardError):
            sb.build_all(wb, today=TODAY)


class ExpiryAndStatusTests(unittest.TestCase):
    def test_post_expires_after_14_days(self):
        # 12/7 → expires 12/21 < today 12/22 → 숨김. 12/8 → expires 12/22 = today → 아직 표시.
        out = sb.build_all(workbook(posts=[
            post_row(ts="2026. 12. 7 오전 10:00:00", concert="만료된 글"),
            post_row(ts="2026. 12. 8 오전 10:00:00", concert="마지막 날 글"),
        ]), today=TODAY)
        posts = out["board_doc"]["posts"]
        self.assertEqual([p["concert"] for p in posts], ["마지막 날 글"])
        self.assertEqual(posts[0]["expiresAt"], "2026-12-22")
        self.assertEqual(posts[0]["daysLeft"], 0)
        self.assertIn("hidden:expired", out["stats"]["reasons"])

    def test_expired_post_hidden_log_reason(self):
        out = sb.build_all(workbook(posts=[post_row(ts="2026. 12. 1 오전 9:00:00")]), today=TODAY)
        self.assertEqual(out["board_doc"]["posts"], [])
        self.assertEqual(out["stats"]["hidden"], 1)
        self.assertIn("hidden:expired", out["stats"]["reasons"])

    def test_past_event_is_hidden(self):
        out = sb.build_all(workbook(posts=[post_row(ev_date="2026. 12. 20")]), today=TODAY)
        self.assertEqual(out["board_doc"]["posts"], [])
        self.assertIn("hidden:past_event", out["stats"]["reasons"])

    def test_admin_status_hidden_and_closed(self):
        out = sb.build_all(workbook(posts=[
            post_row(concert="비표시 글", status="非表示"),
            post_row(ts="2026. 12. 22 오전 11:10:00", concert="성립된 글", status="成立"),
            post_row(ts="2026. 12. 22 오전 11:20:00", concert="모집중 글"),
        ]), today=TODAY)
        posts = out["board_doc"]["posts"]
        self.assertEqual(set(p["concert"] for p in posts), {"성립된 글", "모집중 글"})
        closed = [p for p in posts if p["status"] == "closed"]
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["concert"], "성립된 글")

    def test_report_threshold_and_trade_done(self):
        rows = [post_row(ts="2026. 12. 22 오전 11:00:00", concert="신고 대상")]
        pid = sb.post_id_for("2026. 12. 22 오전 11:00:00", "oshiste_test", "신고 대상")
        reports = [
            ["2026. 12. 22 오후 12:00:00", pid, "通報 / 신고", "정가 초과예요", "@reporter_a"],
            ["2026. 12. 22 오후 12:01:00", pid, "通報 / 신고", "반복", "@reporter_b"],
        ]
        out = sb.build_all(workbook(posts=rows, reports=reports), today=TODAY)
        self.assertEqual(len(out["board_doc"]["posts"]), 1)
        self.assertEqual(out["board_doc"]["posts"][0]["reportCount"], 2)
        # 3건째(서로 다른 검증된 신고자) → 자동 비표시
        reports.append(["2026. 12. 22 오후 12:02:00", pid, "通報 / 신고", "세번째", "@reporter_c"])
        out2 = sb.build_all(workbook(posts=rows, reports=reports), today=TODAY)
        self.assertEqual(out2["board_doc"]["posts"], [])
        self.assertIn("hidden:reports", out2["stats"]["reasons"])

        # 取引完了는 무인증 폼에서 오므로 즉시 종료하지 않고 운영자 확인 대기 플래그만 남긴다.
        done_reports = [["2026. 12. 22 오후 12:00:00", pid, "取引完了 / 거래 완료", "", ""]]
        out3 = sb.build_all(workbook(posts=rows, reports=done_reports), today=TODAY)
        post3 = out3["board_doc"]["posts"][0]
        self.assertEqual(post3["status"], "active")
        self.assertEqual(post3["pendingDoneCount"], 1)
        # 운영자가 status=成立 로 바꿔야만 종료된다.
        out4 = sb.build_all(workbook(posts=[post_row(ts="2026. 12. 22 오전 11:00:00", concert="신고 대상",
                                                       status="成立")], reports=done_reports), today=TODAY)
        self.assertEqual(out4["board_doc"]["posts"][0]["status"], "closed")

    def test_report_requires_valid_distinct_reporter_and_dedupes(self):
        rows = [post_row(ts="2026. 12. 22 오전 11:00:00", concert="신고 대상")]
        pid = sb.post_id_for("2026. 12. 22 오전 11:00:00", "oshiste_test", "신고 대상")
        # 같은 신고자의 반복 제출은 1건으로만 센다.
        same = [["2026. 12. 22 오후 12:00:00", pid, "通報 / 신고", "도배", "@same_user"],
                ["2026. 12. 22 오후 12:01:00", pid, "通報 / 신고", "도배2", "@same_user"],
                ["2026. 12. 22 오후 12:02:00", pid, "通報 / 신고", "도배3", "@SAME_USER"]]
        out = sb.build_all(workbook(posts=rows, reports=same), today=TODAY)
        self.assertEqual(out["board_doc"]["posts"][0]["reportCount"], 1)
        # 신고자 핸들이 비었거나 형식 오류면 미검증 카운트만 오르고 자동 숨김에 쓰이지 않는다.
        invalid = [["2026. 12. 22 오후 12:00:00", pid, "通報 / 신고", "", ""],
                   ["2026. 12. 22 오후 12:01:00", pid, "通報 / 신고", "", "not a handle!"],
                   ["2026. 12. 22 오후 12:02:00", pid, "通報 / 신고", "", "mail@example.com"],
                   ["2026. 12. 22 오후 12:03:00", pid, "通報 / 신고", "", "@"]]
        out2 = sb.build_all(workbook(posts=rows, reports=invalid), today=TODAY)
        post = out2["board_doc"]["posts"][0]
        self.assertEqual(post["reportCount"], 0)
        self.assertEqual(post["status"], "active")
        idx = sb.build_report_index({"values": [REPORT_HEADER] + invalid})
        self.assertEqual(idx[pid]["report"], 0)
        self.assertEqual(idx[pid]["unverified"], 4)

    def test_admin_status_allowlist_blocks_typos(self):
        out = sb.build_all(workbook(posts=[
            post_row(concert="오타 종료", status="募集終了"),
            post_row(ts="2026. 12. 22 오전 11:05:00", concert="오타 완료", status="未完了"),
            post_row(ts="2026. 12. 22 오전 11:10:00", concert="모집중", status="募集中"),
            post_row(ts="2026. 12. 22 오전 11:15:00", concert="성립", status="成立"),
            post_row(ts="2026. 12. 22 오전 11:20:00", concert="비표시", status="非表示"),
        ]), today=TODAY)
        posts = {p["concert"]: p for p in out["board_doc"]["posts"]}
        self.assertEqual(set(posts), {"모집중", "성립"})
        self.assertEqual(posts["모집중"]["status"], "active")
        self.assertEqual(posts["성립"]["status"], "closed")
        self.assertEqual(out["stats"]["reasons"].get("hidden:status:募集終了"), 1)
        self.assertEqual(out["stats"]["reasons"].get("hidden:status:未完了"), 1)


class PrivacyAndHandleTests(unittest.TestCase):
    def test_phone_email_url_in_note_are_rejected(self):
        out = sb.build_all(workbook(posts=[
            post_row(note="電話 090-1234-5678 まで"),
            post_row(note="メール test@example.com まで"),
            post_row(note="https://example.com/dm へ"),
        ]), today=TODAY)
        self.assertEqual(out["board_doc"]["posts"], [])
        reasons = out["stats"]["reasons"]
        self.assertIn("rejected:note:phone", reasons)
        self.assertIn("rejected:note:email", reasons)
        self.assertIn("rejected:note:url", reasons)

    def test_pii_filter_blocks_fullwidth_and_mixed_separator_bypasses(self):
        phone_cases = [
            "090-1234-5678",
            "０９０-１２３４-５６７８",
            "０９０１２３４５６７８",
            "０９０ １２３４ ５６７８",
            "090 1234 5678",
            "090.1234.5678",
            "(090)1234-5678",
            "０９０（１２３４）５６７８",
            "090ー1234ー5678",
            "090/1234/5678",
            "090 - 1234 - 5678",
            "+81 90-1234-5678",
            "+81 90 1234 5678",
            "03-1234-5678",
        ]
        for value in phone_cases:
            self.assertEqual(sb.pii_violation("note", "連絡 " + value + " まで"), "note:phone", value)
            out = sb.build_all(workbook(posts=[post_row(note="連絡 " + value + " まで")]), today=TODAY)
            self.assertEqual(out["board_doc"]["posts"], [], value)
            self.assertIn("rejected:note:phone", out["stats"]["reasons"], value)
        email_cases = [
            "test＠example.com",
            "t.e.s.t @ gmail.com",
            "ｔｅｓｔ＠ｅｘａｍｐｌｅ．ｃｏｍ",
            "test @ example . com",
        ]
        for value in email_cases:
            self.assertEqual(sb.pii_violation("note", "메일 " + value), "note:email", value)
            out = sb.build_all(workbook(posts=[post_row(note="메일 " + value)]), today=TODAY)
            self.assertEqual(out["board_doc"]["posts"], [], value)
            self.assertIn("rejected:note:email", out["stats"]["reasons"], value)
        # 일시·날짜·금액·평범한 문장은 전화번호로 오인하지 않는다.
        for ok in ("2026-12-22 11:30 開催", "2027. 1. 15 19:00", "定価 3500円 / 2枚", "座席 A 200番台"):
            self.assertIsNone(sb.pii_violation("note", ok), ok)

    def test_handle_must_be_sns_handle_or_x_instagram_url(self):
        ok1 = sb.build_all(workbook(posts=[post_row(handle="@Oshi_Fan")]), today=TODAY)["board_doc"]["posts"]
        self.assertEqual(ok1[0]["handle"], "@oshi_fan")
        self.assertEqual(ok1[0]["links"]["x"], "https://x.com/oshi_fan")
        ok2 = sb.build_all(workbook(posts=[post_row(ts="2026. 12. 22 오전 11:05:00",
                                                     handle="https://instagram.com/oshiste_ig")]),
                           today=TODAY)["board_doc"]["posts"]
        self.assertEqual(ok2[0]["handle"], "@oshiste_ig")
        self.assertEqual(ok2[0]["handlePlatform"], "instagram")
        for bad in ("090-1234-5678", "https://example.com/foo", "mail@example.com"):
            out = sb.build_all(workbook(posts=[post_row(handle=bad)]), today=TODAY)
            self.assertEqual(out["board_doc"]["posts"], [], bad)
            self.assertIn("rejected:handle", out["stats"]["reasons"], bad)

    def test_region_is_classified_from_venue(self):
        out = sb.build_all(workbook(posts=[
            post_row(venue="心斎橋 BIGCAT", concert="大阪の公演"),
            post_row(ts="2026. 12. 22 오전 11:05:00", venue="Zepp Shinjuku", concert="東京の公演"),
            post_row(ts="2026. 12. 22 오전 11:06:00", venue="バンテリンドーム ナゴヤ", concert="名古屋の公演"),
        ]), today=TODAY)
        regions = {p["concert"]: p["region"] for p in out["board_doc"]["posts"]}
        self.assertEqual(regions, {"大阪の公演": "osaka", "東京の公演": "tokyo", "名古屋の公演": "nagoya"})


class VerificationTests(unittest.TestCase):
    def test_code_is_deterministic_and_matches_sheet_formula(self):
        self.assertEqual(sb.verify_code_for_row(2), "OSHISTE-SRK8D")
        self.assertEqual(sb.verify_code_for_row(3), "OSHISTE-P5BZ2")
        self.assertEqual(sb.verify_code_for_row(100), "OSHISTE-Y92WF")

    def test_pending_verification_shows_code_and_no_badge(self):
        rows = [["2026. 12. 22 오전 11:00:00", "TEST TEAM", "公式 / 팀 공식 계정・사무소",
                 "@test_team", "https://example.com", "", "同意", "", "", "", "", "", "", "", ""]]
        out = sb.build_all(workbook(posts=[post_row(handle="@test_team")], verifications=rows), today=TODAY)
        doc = out["board_doc"]
        self.assertEqual(doc["posts"][0]["badge"], None)
        self.assertEqual(len(doc["verifications"]), 1)
        self.assertEqual(doc["verifications"][0]["code"], "OSHISTE-SRK8D")
        self.assertEqual(doc["verifications"][0]["team"], "TEST TEAM")

    def test_verified_badge_is_attached_and_post_sorted_first(self):
        ver = [
            ["2026. 12. 21 오전 11:00:00", "TEST TEAM", "本人 / 멤버 본인 계정", "@test_team",
             "https://example.com", "", "同意", "", "OSHISTE-SRK8D", "確認済", "2026-12-21", "2026-12-22",
             "X post", "https://x.com/test_team/status/1", ""],
        ]
        posts = [
            post_row(ts="2026. 12. 22 오전 11:00:00", concert="일반 글", handle="@someone_else", ev_date="2027. 1. 10"),
            post_row(ts="2026. 12. 22 오전 11:10:00", concert="인증 계정 글", handle="@test_team", ev_date="2027. 2. 10"),
        ]
        out = sb.build_all(workbook(posts=posts, verifications=ver), today=TODAY)
        doc = out["board_doc"]["posts"]
        # 공연일이 더 늦어도 인증 배지 글이 먼저
        self.assertEqual(doc[0]["concert"], "인증 계정 글")
        self.assertEqual(doc[0]["badge"], "本人")
        self.assertEqual(doc[0]["verifiedAt"], "2026-12-22")
        self.assertEqual(doc[1]["badge"], None)
        self.assertEqual(out["board_doc"]["badges"][0]["badge"], "本人")
        # 배지의 확인 URL 은 폼의 '公式サイト' 열이 아니라 admin url 열에서 온다
        self.assertEqual(out["board_doc"]["badges"][0]["url"], "https://x.com/test_team/status/1")

    def test_admin_url_column_missing_does_not_fall_back_to_form_url(self):
        header = [h for h in VERIFY_HEADER if h != "url"]
        self.assertIn("公式サイト / 公式XのURL", header)
        ver = [
            ["2026. 12. 21 오전 11:00:00", "TEST TEAM", "公式 / 팀 공식 계정・사무소", "@test_team",
             "https://x.com/test_team", "", "同意", "", "OSHISTE-SRK8D", "確認済", "2026-12-21", "2026-12-22",
             "X post", "https://x.com/test_team/status/1", ""],
        ]
        wb = workbook(posts=[post_row(handle="@test_team")], verifications=[ver[0][:13]])
        wb["tabs"][3]["values"][0] = header
        out = sb.build_all(wb, today=TODAY)
        self.assertEqual(out["board_doc"]["posts"][0]["badge"], "公式")
        # admin url 열이 없으면 폼의 公式サイト URL 을 url 로 쓰지 않는다.
        self.assertEqual(out["board_doc"]["badges"][0]["url"], "")

    def test_status_column_missing_means_no_approval(self):
        header = [h for h in VERIFY_HEADER if h != "status"]
        ver = [
            ["2026. 12. 21 오전 11:00:00", "TEST TEAM", "公式 / 팀 공식 계정・사무소", "@test_team",
             "https://x.com/test_team", "", "同意", "", "OSHISTE-SRK8D", "確認済", "2026-12-21", "2026-12-22",
             "X post", "", ""],
        ]
        wb = workbook(posts=[post_row(handle="@test_team")], verifications=ver)
        wb["tabs"][3]["values"][0] = header
        out = sb.build_all(wb, today=TODAY)
        self.assertIsNone(out["board_doc"]["posts"][0]["badge"])
        self.assertEqual(out["board_doc"]["badges"], [])
        self.assertEqual(len(out["board_doc"]["verifications"]), 1)

    def test_verification_requires_exact_approved_status(self):
        for raw_status in ("確認中", "確認", "確認済み", "確認済 (pending)"):
            ver = [
                ["2026. 12. 21 오전 11:00:00", "TEST TEAM", "公式 / 팀 공식 계정・사무소", "@test_team",
                 "", "", "同意", "", "OSHISTE-SRK8D", raw_status, "2026-12-21", "2026-12-22", "X post", "", ""],
            ]
            out = sb.build_all(workbook(posts=[post_row(handle="@test_team")], verifications=ver), today=TODAY)
            self.assertIsNone(out["board_doc"]["posts"][0]["badge"], raw_status)
            self.assertEqual(out["board_doc"]["badges"], [], raw_status)
        for raw_status in ("確認済", " 確認済 ", "承認"):
            ver = [
                ["2026. 12. 21 오전 11:00:00", "TEST TEAM", "公式 / 팀 공식 계정・사무소", "@test_team",
                 "", "", "同意", "", "OSHISTE-SRK8D", raw_status, "2026-12-21", "2026-12-22", "X post", "", ""],
            ]
            out = sb.build_all(workbook(posts=[post_row(handle="@test_team")], verifications=ver), today=TODAY)
            self.assertEqual(out["board_doc"]["posts"][0]["badge"], "公式", raw_status)

    def test_revoked_verification_removes_badge(self):
        ver = [
            ["2026. 12. 21 오전 11:00:00", "TEST TEAM", "公式 / 팀 공식 계정・사무소", "@test_team",
             "", "", "同意", "", "OSHISTE-SRK8D", "解除", "2026-12-21", "2026-12-22", "X post", "", ""],
        ]
        out = sb.build_all(workbook(posts=[post_row(handle="@test_team")], verifications=ver), today=TODAY)
        self.assertIsNone(out["board_doc"]["posts"][0]["badge"])
        self.assertEqual(out["board_doc"]["badges"], [])
        self.assertEqual(out["board_doc"]["verifications"], [])


class SubmissionTests(unittest.TestCase):
    def sub_row(self, ts="2026. 12. 22 오전 11:00:00", team_ja="TEST IDOL", team_ko="테스트 아이돌",
                x="@test_idol", site="https://test-idol.jp", region="大阪", name="定期公演 Vol.1",
                dt="2027-01-15 19:00", venue="Osaka MUSE", ticket="前売 ¥3,000",
                ticket_url="https://ticket.example.com/1", source="https://x.com/test_idol/status/1",
                submitter="@fan_one", team_key="", status="反映済"):
        return [ts, team_ja, team_ko, x, site, region, name, dt, venue, ticket, ticket_url, source,
                submitter, team_key, status, "", ""]

    def test_only_applied_submissions_are_reflected(self):
        rows = [self.sub_row(status=""), self.sub_row(team_ja="PENDING TEAM", ts="2026. 12. 22 오전 11:05:00",
                                                       status=""), self.sub_row(team_ja="HIDDEN TEAM", status="非表示")]
        out = sb.build_all(workbook(posts=[], submissions=rows), today=TODAY)
        events = out["events_doc"]["events"]
        teams = out["teams_doc"]["teams"]
        self.assertEqual(len(events), 0)
        self.assertEqual(len(teams), 0)
        self.assertEqual(out["submission_stats"]["pending"], 2)
        self.assertEqual(out["submission_stats"]["hidden"], 1)

    def test_applied_submission_builds_team_and_event(self):
        out = sb.build_all(workbook(posts=[], submissions=[self.sub_row(status="反映済")]), today=TODAY)
        events = out["events_doc"]["events"]
        teams = out["teams_doc"]["teams"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["date"], "2027-01-15")
        self.assertEqual(events[0]["time"], "19:00")
        self.assertEqual(events[0]["sourceUrl"], "https://x.com/test_idol/status/1")
        self.assertEqual(events[0]["region"], "osaka")
        self.assertEqual(len(teams), 1)
        self.assertEqual(teams[0]["nameJa"], "TEST IDOL")
        self.assertEqual(teams[0]["nameKo"], "테스트 아이돌")
        self.assertEqual(teams[0]["officialXUrl"], "https://x.com/test_idol")

    def test_duplicate_team_and_date_are_merged(self):
        rows = [
            self.sub_row(name="定期公演 Vol.1", status="反映済"),
            self.sub_row(ts="2026. 12. 22 오전 11:10:00", name="定期公演 vol.1 (追加情報)",
                         dt="2027-01-15 19:30", venue="", ticket="", source="https://test-idol.jp/news/2",
                         submitter="@fan_two", status="反映済"),
        ]
        out = sb.build_all(workbook(posts=[], submissions=rows), today=TODAY)
        self.assertEqual(len(out["events_doc"]["events"]), 1)
        ev = out["events_doc"]["events"][0]
        self.assertEqual(ev["time"], "19:00")  # 먼저 값 유지
        self.assertEqual(len(ev["sourceUrls"]), 2)
        self.assertEqual(out["submission_stats"]["merged_events"], 1)

    def test_submission_without_source_url_is_skipped(self):
        rows = [self.sub_row(source="", status="反映済")]
        out = sb.build_all(workbook(posts=[], submissions=rows), today=TODAY)
        self.assertEqual(out["events_doc"]["events"], [])
        self.assertEqual(out["submission_stats"]["skipped"], 1)

    def test_verified_team_gets_badge_and_events_sorted_first(self):
        ver = [
            ["2026. 12. 21 오전 11:00:00", "TEST IDOL", "公式 / 팀 공식 계정・사무소", "@test_idol",
             "https://test-idol.jp", "", "同意", "", "OSHISTE-SRK8D", "確認済", "2026-12-21", "2026-12-22",
             "X post", "https://x.com/test_idol/status/1", ""],
        ]
        rows = [
            self.sub_row(team_ja="OTHER TEAM", x="@other_team", name="先行公演", dt="2027-01-01 19:00", status="反映済"),
            self.sub_row(team_ja="TEST IDOL", x="@test_idol", name="後の公演", dt="2027-02-01 19:00", status="反映済"),
        ]
        out = sb.build_all(workbook(posts=[], submissions=rows, verifications=ver), today=TODAY)
        teams = {t["nameJa"]: t for t in out["teams_doc"]["teams"]}
        self.assertEqual(teams["TEST IDOL"]["badge"], "公式")
        self.assertIsNone(teams["OTHER TEAM"]["badge"])
        ev = {e["name"]: e for e in out["events_doc"]["events"]}
        self.assertEqual(ev["後の公演"]["badge"], "公式")

    def test_apply_from_workbook_writes_nothing_when_dry(self):
        wb = workbook(posts=[], submissions=[self.sub_row(status="反映済")])
        res = apply.apply_from_workbook(wb, dry=True)
        self.assertEqual(res["stats"]["events"], 1)
        self.assertEqual(res["wrote"], [False, False])


class BoardDocumentTests(unittest.TestCase):
    def test_board_document_contains_counts_forms_and_badges(self):
        out = sb.build_all(workbook(posts=[post_row()], submissions=[], reports=[]), today=TODAY)
        doc = out["board_doc"]
        self.assertEqual(doc["schema"], 1)
        self.assertEqual(doc["meta"]["counts"]["active"], 1)
        self.assertEqual(doc["meta"]["forms"]["post"], CONFIG_ROWS[3][1])
        self.assertEqual(doc["meta"]["forms"]["reportEntryPostId"], "283328137")
        self.assertEqual(doc["meta"]["expireDays"], 14)
        self.assertEqual(doc["meta"]["reportHideThreshold"], 3)
        self.assertEqual(len(doc["posts"]), 1)
        self.assertIn("inputHash", doc)
        self.assertEqual(doc["posts"][0]["id"], sb.post_id_for("2026. 12. 22 오전 11:00:00", "oshiste_test", "テスト公演"))

    def test_posts_sort_badge_then_date_then_newest(self):
        out = sb.build_all(workbook(posts=[
            post_row(ts="2026. 12. 22 오전 11:00:00", concert="늦은 공연", ev_date="2027. 2. 10"),
            post_row(ts="2026. 12. 22 오전 11:01:00", concert="빠른 공연", ev_date="2027. 1. 5"),
            post_row(ts="2026. 12. 22 오전 11:02:00", concert="같은 날 최신", ev_date="2027. 1. 5"),
        ]), today=TODAY)
        names = [p["concert"] for p in out["board_doc"]["posts"]]
        self.assertEqual(names, ["같은 날 최신", "빠른 공연", "늦은 공연"])


if __name__ == "__main__":
    unittest.main()
