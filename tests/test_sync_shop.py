"""오프라인 단위 테스트: 오시스테 굿즈·체키 주문 / 공동구매 동기화(sync_shop).

실제 Sheets·네트워크는 쓰지 않는다(SHOP_SOURCE_JSON 가짜 탭 값).
"""
import datetime
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sync_shop as shop  # noqa: E402

JST = datetime.timezone(datetime.timedelta(hours=9))
NOW = datetime.datetime(2026, 12, 22, 11, 30, 0, tzinfo=JST)

ORDERS_HEADER = [
    "타임스탬프", "種類 (종류)", "チーム名 (팀명)", "公演日 (공연일)", "会場 (회장)",
    "注文アイテム (주문 아이템)", "数量 (수량)", "合計金額 円 (합계 금액)",
    "受け取り方法 (수령방법)", "SNS 핸들 (X / Instagram)", "確認 (확인)", "status", "admin_note",
]
TOHOHAN_HEADER = [
    "타임스탬프", "種類 (종류)", "チーム名 (팀명)", "公演日 (공연일)", "会場 (회장)",
    "注文アイテム (주문 아이템)", "数量 (수량)", "合計金額 円 (합계 금액)",
    "受け取り方法 (수령방법)", "お届け先 氏名 (받는 분 이름)", "郵便番号 (우편번호)",
    "住所 (주소)", "電話番号 (전화번호)", "SNS 핸들 (X / Instagram)", "確認 (확인)",
    "status", "発送追跡番号", "admin_note",
]
GROUPBUY_HEADER = [
    "타임스탬프", "チーム名 (팀명)", "公式 X アカウント (팀 공식 X 핸들)", "記念日・企画 (기념일·기획)",
    "目標金額 円 (목표액)", "集金締切 (마감일)", "入金先・案内文 (입금 안내 문구)",
    "運営ハンドル (운영 핸들)", "確認 (확인)", "status", "모인금액", "team_key", "admin_note",
]
ITEMS_HEADER = ["팀명", "team_key", "종류", "아이템명", "가격(엔)", "재고", "판매",
                "공연일", "회장", "비고", "updated_at"]
VERIFY_HEADER = ["타임스탬프", "認証したいチーム名 / アーティスト名", "認証の種類 (인증 종류)",
                 "申請ハンドル（X / Instagram）", "公式サイト / 公式XのURL", "連絡用ハンドル（任意）",
                 "同意 (동의)", "team_key", "code", "status", "requested_at", "verified_at",
                 "method", "url", "admin_note"]

def verify_row(team, kind, handle, team_key, status, verified_at=""):
    return ["2026. 12. 20 오전 9:00:00", team, kind, handle, "https://x.com/" + handle.lstrip("@"),
            "", "동의", team_key, "OSHISTE-AAAAA", status, "2026-12-20", verified_at,
            "X", "", ""]


def pickup_row(team="星屑パレード", status="", handle="@fan_pick", ts="2026. 12. 22 오전 11:00:05"):
    return [ts, "체키사전 (チェキ事前)", team, "2027. 1. 15", "DROP", "生チェキ 1枚", "2", "2000",
            "会場受取", handle, "", status, ""]


def tomohan_row(team="星屑パレード", status="", handle="@fan_ship", ts="2026. 12. 22 오전 11:32:01"):
    return [ts, "통판체키 (通販チェキ)", team, "2027. 1. 15", "DROP", "生チェキ 1枚", "1", "1000",
            "配送", "山田 テスト", "542-0086", "大阪市中央区西心斎橋1-1-1 テスト101", "090-0000-0000",
            handle, "", status, "", ""]


def gb_row(team, official_x, status, raised, team_key, deadline="2027-01-10",
           op_handle="@fan_runner", ts="2026. 12. 22 오전 11:20:00"):
    return [ts, team, official_x, "メンバー生誕祭 2027-01-15", "30000", deadline,
            "팀 지정 계좌로 직접 송금해 주세요.", op_handle, "", status, raised, team_key, ""]


def tabs(**overrides):
    base = {
        "orders": [ORDERS_HEADER, pickup_row()],
        "orders_tomohan": [TOHOHAN_HEADER, tomohan_row()],
        "groupbuys": [GROUPBUY_HEADER],
        "order_items": [ITEMS_HEADER],
        "verifications": [VERIFY_HEADER],
    }
    base.update(overrides)
    return base


class ParseTests(unittest.TestCase):
    def test_timestamp_korean_meridiem(self):
        self.assertEqual(shop.parse_timestamp("2026. 12. 22 오전 11:32:01"),
                         "2026-12-22T11:32:01+09:00")
        self.assertEqual(shop.parse_timestamp("2026. 12. 22 오후 2:30:13"),
                         "2026-12-22T14:30:13+09:00")
        self.assertEqual(shop.parse_timestamp("2026. 12. 22 오전 12:05:00"),
                         "2026-12-22T00:05:00+09:00")

    def test_date_formats(self):
        self.assertEqual(shop.parse_date("2027. 1. 27"), "2027-01-27")
        self.assertEqual(shop.parse_date("2027-01-15"), "2027-01-15")
        self.assertEqual(shop.parse_date(""), "")

    def test_kind_and_status_normalization(self):
        self.assertEqual(shop.norm_kind("체키사전 (チェキ事前)"), "체키사전")
        self.assertEqual(shop.norm_kind("굿즈픽업 (グッズ受け取り)"), "굿즈픽업")
        self.assertEqual(shop.norm_kind("통판체키 (通販チェキ)"), "통판체키")
        self.assertEqual(shop.norm_order_status(""), "受付")
        self.assertEqual(shop.norm_order_status("キャンセル"), "キャンセル")
        self.assertEqual(shop.norm_order_status("발송완료"), "発送済")
        self.assertEqual(shop.norm_groupbuy_status(""), "申請")


class OrderTests(unittest.TestCase):
    def test_public_order_fields_and_no_private_data(self):
        data = tabs(
            orders=[ORDERS_HEADER, pickup_row()],
            orders_tomohan=[TOHOHAN_HEADER, tomohan_row()],
        )
        shop_doc, gb_doc, private = shop.build_documents(data, NOW)
        shop_text = json.dumps(shop_doc, ensure_ascii=False)
        gb_text = json.dumps(gb_doc, ensure_ascii=False)
        # 공개 주문 2건(픽업 1 + 통판 1)
        self.assertEqual(shop_doc["summary"]["orders"], 2)
        self.assertEqual(shop_doc["summary"]["ordersPickup"], 1)
        self.assertEqual(shop_doc["summary"]["ordersShipping"], 1)
        orders = {o["kind"]: o for o in shop_doc["orders"]}
        self.assertEqual(set(orders), {"체키사전", "통판체키"})
        self.assertEqual(orders["체키사전"]["quantity"], 2)
        self.assertEqual(orders["체키사전"]["amount"], 2000)
        self.assertEqual(orders["체키사전"]["method"], "会場受取")
        self.assertEqual(orders["체키사전"]["status"], "受付")
        self.assertEqual(orders["체키사전"]["eventDate"], "2027-01-15")
        self.assertEqual(orders["통판체키"]["method"], "配送")
        # 공개 허용 키만 들어가야 한다(이름·주소·전화·핸들 없음)
        allowed = {"orderId", "kind", "team", "eventDate", "venue", "item",
                   "quantity", "amount", "method", "status", "createdAt"}
        for order in shop_doc["orders"]:
            self.assertEqual(set(order), allowed)
        for secret in ("@fan_pick", "@fan_ship", "山田 テスト", "542-0086",
                       "大阪市中央区", "090-0000-0000"):
            self.assertNotIn(secret, shop_text)
            self.assertNotIn(secret, gb_text)
        # 비공개 값 목록에는 잡혀야 한다
        for secret in ("@fan_pick", "@fan_ship", "山田 テスト", "090-0000-0000"):
            self.assertIn(secret, private)

    def test_cancelled_order_is_hidden(self):
        data = tabs(
            orders=[ORDERS_HEADER, pickup_row(), pickup_row(team="취소팀", status="キャンセル")],
            orders_tomohan=[TOHOHAN_HEADER],
        )
        shop_doc, _, _ = shop.build_documents(data, NOW)
        self.assertEqual(shop_doc["summary"]["orders"], 1)
        self.assertEqual(shop_doc["summary"]["cancelled"], 1)
        self.assertEqual([o["team"] for o in shop_doc["orders"]], ["星屑パレード"])
        self.assertEqual(shop_doc["summary"]["byStatus"]["キャンセル"], 1)

    def test_orders_sorted_newest_first_and_limited_to_100(self):
        rows = [ORDERS_HEADER]
        for i in range(105):
            rows.append(pickup_row(team=f"팀{i}", ts=f"2026. 12. 22 오전 11:{i % 60:02d}:00"))
        data = tabs(orders=rows, orders_tomohan=[TOHOHAN_HEADER])
        shop_doc, _, _ = shop.build_documents(data, NOW)
        self.assertEqual(shop_doc["summary"]["orders"], 105)
        self.assertEqual(len(shop_doc["orders"]), 100)

    def test_private_leak_guard_trips(self):
        with self.assertRaises(shop.SourceError):
            shop.assert_no_private('{"note":"@fan_runner"}', ["@fan_runner"], "data/groupbuys.json")
        shop.assert_no_private('{"note":"ok"}', ["@fan_runner"], "data/groupbuys.json")
        # NFKC 정규화 후 비교: 전각으로 적은 비공개 값·연락처 패턴도 잡는다.
        with self.assertRaises(shop.SourceError):
            shop.assert_no_private('{"note":"＠fan_runner"}', ["@fan_runner"], "data/groupbuys.json")
        for leaked in ("０９０-１２３４-５６７８", "090.1234.5678", "090ー1234ー5678", "test＠example.com"):
            with self.assertRaises(shop.SourceError, msg=leaked):
                shop.assert_no_private('{"note":"' + leaked + '"}', [], "data/groupbuys.json")


class ItemTests(unittest.TestCase):
    def test_only_on_sale_items_exported(self):
        data = tabs(order_items=[
            ITEMS_HEADER,
            ["星屑パレード", "hoshikuzu-parade", "체키", "生チェキ 1枚", "1000", "50", "ON",
             "2027. 1. 15", "DROP", "메모", "2026-12-22"],
            ["星屑パレード", "hoshikuzu-parade", "굿즈", "Tシャツ", "3000", "0", "ON",
             "2027. 1. 15", "DROP", "", "2026-12-22"],
            ["(예시) 팀", "example", "체키", "예시", "1000", "50", "OFF",
             "2027-01-15", "DROP", "예시", "2026-12-22"],
            ["팀", "", "체키", "재고미정", "500", "", "ON", "", "", "", ""],
        ])
        shop_doc, _, _ = shop.build_documents(data, NOW)
        items = {i["name"]: i for i in shop_doc["items"]}
        self.assertEqual(set(items), {"生チェキ 1枚", "Tシャツ", "재고미정"})
        self.assertEqual(items["生チェキ 1枚"]["price"], 1000)
        self.assertTrue(items["生チェキ 1枚"]["inStock"])
        self.assertFalse(items["Tシャツ"]["inStock"])
        self.assertIsNone(items["재고미정"]["stock"])
        self.assertIsNone(items["재고미정"]["inStock"])
        self.assertEqual(shop_doc["summary"]["itemTeams"], 2)


class GroupbuyTests(unittest.TestCase):
    def make_tabs(self):
        verifications = [
            VERIFY_HEADER,
            verify_row("星屑パレード", "公式 / 팀 공식 계정・사무소", "@hoshi_official", "hoshikuzu-parade",
                       "確認済", "2026-12-21"),
            verify_row("別人チーム", "本人 / 멤버 본인 계정", "@other_member", "other-team",
                       "確認済", "2026-12-21"),
            verify_row("申請中チーム", "公式 / 팀 공식 계정・사무소", "@pending_team", "pending-team",
                       "申請中"),
            verify_row("解除チーム", "公式 / 팀 공식 계정・사무소", "@removed_team", "removed-team",
                       "解除", "2026-12-21"),
        ]
        groupbuys = [
            GROUPBUY_HEADER,
            gb_row("星屑パレード", "@hoshi_official", "募集中", "12000", "hoshikuzu-parade"),
            gb_row("別人チーム", "@other_member", "募集中", "5000", "other-team"),
            gb_row("未確認チーム", "@unknown_team", "募集中", "5000", "unknown-team"),
            gb_row("申請中チーム", "@pending_team", "", "0", "pending-team"),
            gb_row("星屑パレード", "@hoshi_official", "完了", "30000", "hoshikuzu-parade",
                   deadline="2026-12-20"),
            gb_row("숨김팀", "@hoshi_official", "非表示", "0", "hoshikuzu-parade"),
        ]
        return tabs(groupbuys=groupbuys, verifications=verifications)

    def test_only_official_verified_active_groupbuys_are_published(self):
        shop_doc, gb_doc, private = shop.build_documents(self.make_tabs(), NOW)
        gb_text = json.dumps(gb_doc, ensure_ascii=False)
        self.assertEqual(gb_doc["summary"]["active"], 1)
        self.assertEqual(gb_doc["summary"]["settled"], 1)
        self.assertEqual(gb_doc["summary"]["hiddenUnverified"], 2)  # 本人 배지 + 미인증
        self.assertEqual(gb_doc["summary"]["hiddenPending"], 1)
        self.assertEqual(gb_doc["summary"]["hidden"], 1)
        active = gb_doc["groupbuys"][0]
        self.assertEqual(active["team"], "星屑パレード")
        self.assertIs(active["official"], True)
        self.assertEqual(active["badge"], "公式")
        self.assertEqual(active["verifiedAt"], "2026-12-21")
        self.assertEqual(active["goal"], 30000)
        self.assertEqual(active["raised"], 12000)
        self.assertEqual(active["progress"], 40)
        self.assertEqual(active["daysLeft"], 19)  # 2026-12-22 → 2027-01-10
        self.assertEqual(active["officialX"], "@hoshi_official")
        self.assertEqual(active["paymentNote"], "팀 지정 계좌로 직접 송금해 주세요.")
        settled = gb_doc["settled"][0]
        self.assertEqual(settled["status"], "完了")
        self.assertEqual(settled["progress"], 100)
        # 운영 핸들(개인)은 공개 JSON에 없다
        self.assertNotIn("@fan_runner", gb_text)
        self.assertIn("@fan_runner", private)

    def test_team_name_only_spoof_and_korean_partial_approval_rejected(self):
        verifications = [
            VERIFY_HEADER,
            verify_row("星屑パレード", "公式 / 팀 공식 계정・사무소", "@hoshi_official", "hoshikuzu-parade",
                       "確認済", "2026-12-21"),
            # 한국어 '확인' 부분일치(확인중)·'確認済み' 같은 변형은 승인이 아니다.
            verify_row("確認중팀", "公式 / 팀 공식 계정・사무소", "@korean_check", "korean-check",
                       "확인중"),
            verify_row("確認済팀", "公式 / 팀 공식 계정・사무소", "@checked_almost", "checked-almost",
                       "確認済み"),
            verify_row("承認팀", "公式 / 팀 공식 계정・사무소", "@approved_team", "approved-team",
                       " 承認 ", "2026-12-21"),
        ]
        groupbuys = [
            GROUPBUY_HEADER,
            # 팀명만 인증팀과 똑같이 적은 위장 행(핸들·team_key 불일치) → 미인증
            gb_row("星屑パレード", "@attacker_x", "募集中", "1000", "attacker-key"),
            gb_row("確認중팀", "@korean_check", "募集中", "1000", "korean-check"),
            gb_row("確認済팀", "@checked_almost", "募集中", "1000", "checked-almost"),
            gb_row("承認팀", "@approved_team", "募集中", "1000", "approved-team"),
        ]
        _, gb_doc, _ = shop.build_documents(tabs(groupbuys=groupbuys, verifications=verifications), NOW)
        self.assertEqual([g["team"] for g in gb_doc["groupbuys"]], ["承認팀"])
        self.assertEqual(gb_doc["summary"]["hiddenUnverified"], 3)

    def test_expired_active_groupbuy_is_hidden_with_payment_note(self):
        verifications = [VERIFY_HEADER,
                         verify_row("星屑パレード", "公式 / 팀 공식 계정・사무소", "@hoshi_official",
                                    "hoshikuzu-parade", "確認済", "2026-12-21")]
        expired = gb_row("星屑パレード", "@hoshi_official", "募集中", "1000", "hoshikuzu-parade",
                         deadline="2026-12-21")  # 어제 마감 → 숨김
        expired[6] = "만료된 모금의 입금 계좌 안내"
        groupbuys = [
            GROUPBUY_HEADER,
            expired,
            gb_row("星屑パレード", "@hoshi_official", "募集中", "2000", "hoshikuzu-parade",
                   deadline="2026-12-22"),  # 오늘 마감 → 아직 표시
            gb_row("星屑パレード", "@hoshi_official", "完了", "3000", "hoshikuzu-parade",
                   deadline="2026-12-20"),  # 완료 정산 내역은 유지
        ]
        _, gb_doc, _ = shop.build_documents(tabs(groupbuys=groupbuys, verifications=verifications), NOW)
        self.assertEqual([g["deadline"] for g in gb_doc["groupbuys"]], ["2026-12-22"])
        self.assertEqual(gb_doc["summary"]["hiddenExpired"], 1)
        self.assertEqual(len(gb_doc["settled"]), 1)
        gb_text = json.dumps(gb_doc, ensure_ascii=False)
        self.assertNotIn("만료된 모금의 입금 계좌 안내", gb_text)

    def test_unknown_groupbuy_status_is_not_treated_as_active(self):
        verifications = [VERIFY_HEADER,
                         verify_row("星屑パレード", "公式 / 팀 공식 계정・사무소", "@hoshi_official",
                                    "hoshikuzu-parade", "確認済", "2026-12-21")]
        groupbuys = [GROUPBUY_HEADER,
                     gb_row("星屑パレード", "@hoshi_official", "募集終了", "1000", "hoshikuzu-parade")]
        _, gb_doc, _ = shop.build_documents(tabs(groupbuys=groupbuys, verifications=verifications), NOW)
        self.assertEqual(gb_doc["groupbuys"], [])
        self.assertEqual(gb_doc["summary"]["hidden"], 1)

    def test_public_free_text_pii_is_rejected(self):
        verifications = [VERIFY_HEADER,
                         verify_row("星屑パレード", "公式 / 팀 공식 계정・사무소", "@hoshi_official",
                                    "hoshikuzu-parade", "確認済", "2026-12-21")]
        bypasses = ["090-1234-5678", "０９０-１２３４-５６７８", "090.1234.5678", "(090)1234-5678",
                    "090ー1234ー5678", "090/1234/5678", "090 1234 5678", "+81 90-1234-5678",
                    "test＠example.com", "t.e.s.t @ gmail.com"]
        for value in bypasses:
            groupbuys = [GROUPBUY_HEADER,
                         gb_row("星屑パレード", "@hoshi_official", "募集中", "1000", "hoshikuzu-parade")]
            groupbuys[1][6] = "入金先: " + value
            _, gb_doc, _ = shop.build_documents(tabs(groupbuys=groupbuys, verifications=verifications), NOW)
            self.assertEqual(gb_doc["groupbuys"], [], value)
            self.assertEqual(gb_doc["summary"]["hiddenPII"], 1, value)
        # 주문·아이템 공개 자유 텍스트(team·venue·item·name)도 검사한다.
        data = tabs(
            orders=[ORDERS_HEADER, pickup_row(team="星屑 090-1234-5678")],
            orders_tomohan=[TOHOHAN_HEADER],
        )
        shop_doc, _, _ = shop.build_documents(data, NOW)
        self.assertEqual(shop_doc["orders"], [])
        data = tabs(
            orders=[ORDERS_HEADER, pickup_row()],
            orders_tomohan=[TOHOHAN_HEADER],
            order_items=[ITEMS_HEADER,
                         ["星屑パレード", "hoshikuzu-parade", "체키", "test＠example.com", "1000", "5", "ON",
                          "2027. 1. 15", "DROP", "", "2026-12-22"],
                         ["星屑パレード", "hoshikuzu-parade", "체키", "生チェキ 1枚", "1000", "5", "ON",
                          "2027. 1. 15", "DROP 090ー1234ー5678", "", "2026-12-22"]],
        )
        shop_doc, _, _ = shop.build_documents(data, NOW)
        self.assertEqual(shop_doc["items"], [])

    def test_no_verifications_tab_means_nothing_published(self):
        data = tabs(groupbuys=[GROUPBUY_HEADER,
                               gb_row("星屑パレード", "@hoshi_official", "募集中", "100", "hoshikuzu-parade")],
                    verifications=[])
        _, gb_doc, _ = shop.build_documents(data, NOW)
        self.assertEqual(gb_doc["summary"]["active"], 0)
        self.assertEqual(gb_doc["summary"]["hiddenUnverified"], 1)

    def test_empty_sheet_gives_empty_documents(self):
        shop_doc, gb_doc, _ = shop.build_documents(tabs(), NOW)
        self.assertEqual(shop_doc["items"], [])
        self.assertEqual(gb_doc["groupbuys"], [])
        self.assertEqual(gb_doc["settled"], [])


class MainGateTests(unittest.TestCase):
    def test_gate_defers_second_run_and_writes_files(self):
        data = tabs()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "source.json"
            src.write_text(json.dumps({"tabs": data}, ensure_ascii=False), encoding="utf-8")
            out_shop = Path(tmp) / "shop.json"
            out_gb = Path(tmp) / "groupbuys.json"
            env = {"SHOP_SOURCE_JSON": str(src), "SHOP_GATE_MINUTES": "25"}
            with mock.patch.dict(os.environ, env, clear=False), \
                    mock.patch.object(shop, "OUT_SHOP", str(out_shop)), \
                    mock.patch.object(shop, "OUT_GROUPBUYS", str(out_gb)):
                os.environ.pop("SHOP_FORCE", None)
                os.environ.pop("DRY_RUN", None)
                self.assertEqual(shop.main([]), 0)
                first = json.loads(out_shop.read_text(encoding="utf-8"))
                self.assertEqual(first["schema"], 1)
                self.assertEqual(first["summary"]["orders"], 2)
                # 방금 만든 파일(generatedAt=현재)은 게이트에 걸려 건너뛴다 → 파일 내용 그대로
                before = out_shop.read_text(encoding="utf-8")
                self.assertEqual(shop.main([]), 0)
                self.assertEqual(out_shop.read_text(encoding="utf-8"), before)
                # generatedAt을 30분 전으로 돌리면 게이트(25분)를 넘어 다시 생성한다
                first["generatedAt"] = (NOW - datetime.timedelta(minutes=30)).astimezone(JST).isoformat(timespec="seconds")
                out_shop.write_text(json.dumps(first, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
                self.assertEqual(shop.main([]), 0)
                rebuilt = json.loads(out_shop.read_text(encoding="utf-8"))
                self.assertNotEqual(rebuilt["generatedAt"], first["generatedAt"])
            self.assertTrue(out_gb.exists())

    def test_missing_source_fails_loudly(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"SHOP_SOURCE_JSON": str(Path(tmp) / "nope.json")}
            with mock.patch.dict(os.environ, env, clear=False), \
                    mock.patch.object(shop, "OUT_SHOP", str(Path(tmp) / "shop.json")):
                os.environ.pop("DRY_RUN", None)
                self.assertEqual(shop.main([]), 2)

    def test_dry_run_does_not_write(self):
        data = tabs()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "source.json"
            src.write_text(json.dumps({"tabs": data}, ensure_ascii=False), encoding="utf-8")
            out_shop = Path(tmp) / "shop.json"
            env = {"SHOP_SOURCE_JSON": str(src), "DRY_RUN": "1"}
            with mock.patch.dict(os.environ, env, clear=False), \
                    mock.patch.object(shop, "OUT_SHOP", str(out_shop)), \
                    mock.patch.object(shop, "OUT_GROUPBUYS", str(Path(tmp) / "gb.json")):
                self.assertEqual(shop.main([]), 0)
            self.assertFalse(out_shop.exists())


if __name__ == "__main__":
    unittest.main()
