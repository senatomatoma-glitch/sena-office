"""Synthetic, offline checks for shared reads and unchanged Office outputs."""
import contextlib
import copy
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.parse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_office_sync as sync


class FrozenDateTime(datetime):
    clock = datetime(2026, 12, 13, 10, 5, tzinfo=timezone(timedelta(hours=9)))

    @classmethod
    def now(cls, tz=None):
        value = cls.clock.astimezone(tz) if tz else cls.clock.replace(tzinfo=None)
        return cls.fromisoformat(value.isoformat())


CLEANING = {"days": [
    {"date": "2026-12-13", "total": 2, "staff": [{"name": "Synthetic staff", "count": 2}]},
    {"date": "2026-12-14", "total": 1, "staff": [{"name": "Synthetic staff", "count": 1}]},
]}
CORE_ROWS = [
    [["접수 시각", "영역", "구분", "지시 담당", "실행 담당", "상태",
      "실행 시작", "실행 완료", "검증 담당", "검증 시작", "최종 완료 담당",
      "최종 완료 시각", "우선순위", "마감 기한", "제목·요청 요약",
      "원본·결과 링크 & 비고", "티켓 번호"]],
    [["날짜", "주제", "담당", "의견1", "의견2", "의견3", "결론"]],
    [["날짜", "영역", "구분", "지시 담당", "실행 담당", "상태",
      "시작", "완료", "검증", "검증 시작", "최종 담당", "최종 완료",
      "우선순위", "제목·요청 요약", "원본·결과 링크 & 비고", "티켓 번호", "보관일"]],
    [["시각", "이름", "구분", "내용"]],
]


def airbnb_rows():
    rows = [[] for _ in range(601)]
    rows[0] = ["갱신 2026-12-13 09:59"]
    for i, key in enumerate(("2026-11", "2026-12", "2027-01", "2027-02"), 1):
        rows[i] = [key, "100", "20", "120", "3 / 155", "1.9%", "98.1%", "2"]
    # Distinct sentinels guard the 40/60-row summary boundaries; the ledger is open-ended.
    rows[39] = ["2026-12", "140", "0", "140", "4 / 155", "2.6%", "97.4%", "2"]
    rows[40] = ["2026-12", "410", "0", "410", "4 / 155", "2.6%", "97.4%", "2"]
    rows[59] = ["2026-12", "590", "0", "590", "5 / 155", "3.2%", "96.8%", "2"]
    rows[60] = ["2026-12", "9999", "0", "9999", "9 / 155", "5.8%", "94.2%", "9"]
    rows[61] = ["예약코드", "호실", "체크인", "체크아웃", "", "게스트", "금액", "지급일", "상태"]
    rows[62] = ["HM001", "702", "2026-12-13", "2026-12-15", "", "Cancelled duplicate", "100", "2026-12-14", "취소"]
    rows[63] = ["HM001", "702", "2026-12-13", "2026-12-15", "", "Synthetic guest", "100", "2026-12-14", "확정"]
    rows[64] = ["HM002", "805(2)", "2026-12-13", "2026-12-14", "", "Second guest", "200", "2026-12-14", "확정"]
    rows[65] = ["HM003", "802", "2026-12-14", "2026-12-16", "", "Tomorrow guest", "300", "2026-12-15", "확정"]
    rows[66] = ["HM004", "705", "2026-12-13", "2026-12-14", "", "Cancelled guest", "400", "2026-12-14", "취소"]
    # Today ops intentionally retains this row; the revenue ledger rejects it.
    rows[67] = ["HM005", "803", "2026-12-13", "2026-12-13", "", "Same day guest", "500", "2026-12-14", "확정"]
    rows[600] = ["HM_OUTSIDE", "705", "2026-12-13", "2026-12-14", "", "Outside range", "900", "2026-12-14", "확정"]
    return rows


def cards(rows=None, error=None):
    return (
        sync.build_airbnb_monthly("synthetic-token", rows, error),
        sync.build_airbnb_board("synthetic-token", rows, error),
        sync.build_today_ops("synthetic-token", copy.deepcopy(CLEANING), "2026-12-13", rows, error),
    )


def payload_for(card_values, opinions=None):
    monthly, board, ops = card_values
    return sync.build_payload(
        CORE_ROWS[0], opinions or CORE_ROWS[1], CORE_ROWS[2], cleaning=copy.deepcopy(CLEANING),
        airbnb_rows=monthly, airbnb_board=board, today_ops=ops,
    )


class OfficeEfficiencyTests(unittest.TestCase):
    def setUp(self):
        FrozenDateTime.clock = datetime(2026, 12, 13, 10, 5, tzinfo=sync.JST)
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(sync, "datetime", FrozenDateTime))
        self.stack.enter_context(patch.object(sync.urllib.request, "urlopen", side_effect=AssertionError("Live network forbidden")))
        self.output = io.StringIO()
        self.stack.enter_context(contextlib.redirect_stdout(self.output))

    def test_shared_airbnb_snapshot_preserves_full_payload_and_boundaries(self):
        source = airbnb_rows()

        def read_range(_token, rng):
            match = re.search(r"I(\d+)$", rng)
            return copy.deepcopy(source[:int(match.group(1))] if match else source)

        with patch.object(sync, "fetch_range", side_effect=read_range) as fetch:
            original = cards()
            self.assertEqual(fetch.call_count, 4)
        with patch.object(sync, "fetch_range", side_effect=read_range) as fetch:
            rows, error = sync.fetch_airbnb_snapshot("synthetic-token")
            shared = cards(rows, error)
            self.assertEqual(fetch.call_count, 1)
            self.assertTrue(fetch.call_args.args[1].endswith("!A1:I"))

        self.assertEqual(payload_for(shared), payload_for(original))
        monthly, board, ops = shared
        self.assertIn("¥140", next(x["detail"] for x in monthly if x["month"] == "12월"))
        dec = next(x for x in board["months"] if x["key"] == "2026-12")
        # The repeated month sentinels must not be silently accepted as revenue.
        # Its occupancy summary still proves the 60-row boundary (5, not 9).
        self.assertEqual(dec["summary_nights"], 5)
        self.assertFalse(dec["has_rev"])
        self.assertIsNone(dec["total"])
        self.assertEqual(dec["revenue_source"], "정산 월 요약 확인 대기")
        checkins = {x["code"]: x for x in ops["airbnb"]["checkin_rows"]}
        self.assertEqual(set(checkins), {"HM001", "HM002", "HM005", "HM_OUTSIDE"})
        self.assertEqual(checkins["HM001"]["who"], "Synthetic guest")
        self.assertEqual(checkins["HM002"]["room"], "805")
        self.assertEqual(ops["airbnb"]["tomorrow"]["checkin_rooms"], ["802"])
        self.assertEqual(len(sync._nook_reservations("synthetic-token", source)), 4)
        self.assertEqual(cards(source), shared)

    def test_source_failure_is_shared_and_existing_fallbacks_remain(self):
        with patch.object(sync, "fetch_range", side_effect=OSError("Synthetic unavailable")) as fetch:
            rows, error = sync.fetch_airbnb_snapshot("synthetic-token")
            monthly, board, ops = cards(rows, error)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(monthly, [])
        self.assertFalse(board["ok"])
        self.assertEqual(board["error"], "OSError: Synthetic unavailable")
        self.assertFalse(ops["airbnb"]["ok"])
        self.assertEqual(ops["airbnb"]["error"], board["error"])
        self.assertTrue(ops["cleaning"]["ok"])
        self.assertTrue(ops["tomorrow"]["ok"])
        opinions = CORE_ROWS[1] + [["2026-12-13", "[에어비앤비 월별 실적]", "Synthetic", "", "", "", "12월: Synthetic fallback"]]
        payload = payload_for((monthly, board, ops), opinions)
        self.assertEqual(payload["airbnb_monthly"], [{"month": "12월", "detail": "Synthetic fallback"}])

    def test_transient_shared_read_recovers_once_for_all_cards(self):
        source = airbnb_rows()
        with patch.object(sync, "fetch_range", side_effect=[TimeoutError(), source]) as fetch, \
                patch.object(sync.time, "sleep") as sleep:
            rows, error = sync.fetch_airbnb_snapshot("synthetic-token")
            shared = cards(rows, error)
        self.assertIsNone(error)
        self.assertEqual(fetch.call_count, 2)
        sleep.assert_called_once_with(1)
        self.assertEqual(shared, cards(source))

    def test_retry_is_bounded_and_final_failure_is_shared(self):
        error = sync.urllib.error.URLError(TimeoutError())
        with patch.object(sync, "fetch_range", side_effect=error) as fetch, \
                patch.object(sync.time, "sleep") as sleep:
            rows, final_error = sync.fetch_airbnb_snapshot("synthetic-token")
            monthly, board, ops = cards(rows, final_error)
        self.assertEqual(fetch.call_count, 2)
        sleep.assert_called_once_with(1)
        self.assertIs(final_error, error)
        self.assertEqual(monthly, [])
        self.assertFalse(board["ok"])
        self.assertFalse(ops["airbnb"]["ok"])
        self.assertTrue(ops["cleaning"]["ok"])

    def test_shared_read_honors_short_retry_after(self):
        source = airbnb_rows()
        error = sync.urllib.error.HTTPError("https://example.invalid", 429, "Synthetic", {"Retry-After": "2"}, None)
        with patch.object(sync, "fetch_range", side_effect=[error, source]) as fetch, \
                patch.object(sync.time, "sleep") as sleep:
            rows, final_error = sync.fetch_airbnb_snapshot("synthetic-token")
        self.assertIsNone(final_error)
        self.assertEqual(rows, source)
        self.assertEqual(fetch.call_count, 2)
        sleep.assert_called_once_with(2)

    def test_permanent_errors_or_long_rate_limit_are_not_retried(self):
        for code, headers in [(403, {}), (404, {}), (429, {"Retry-After": "120"}),
                              (503, {"Retry-After": "Sun, 13 Dec 2026 12:00:00 GMT"})]:
            with self.subTest(code=code, headers=headers):
                error = sync.urllib.error.HTTPError("https://example.invalid", code, "Synthetic", headers, None)
                with patch.object(sync, "fetch_range", side_effect=error) as fetch, \
                        patch.object(sync.time, "sleep") as sleep:
                    rows, final_error = sync.fetch_airbnb_snapshot("synthetic-token")
                self.assertIs(final_error, error)
                self.assertEqual(rows, [])
                fetch.assert_called_once()
                sleep.assert_not_called()

    def test_empty_and_headerless_snapshots_are_not_refetched(self):
        for rows in ([], [["2026-12", "10", "0", "10", "1 / 155", "1%", "99%"]]):
            with self.subTest(rows=bool(rows)), patch.object(sync, "fetch_range", side_effect=AssertionError("Unexpected second fetch")) as fetch:
                monthly, board, ops = cards(rows)
                fetch.assert_not_called()
                self.assertEqual(ops["airbnb"]["error"], "원장 헤더(예약코드) 없음")
                self.assertTrue(ops["cleaning"]["ok"])
                self.assertIsNone(board["months"][0]["ledger_nights"])
                if rows:
                    self.assertTrue(monthly)
                    self.assertEqual(next(x["total"] for x in board["months"] if x["key"] == "2026-12"), 10)

    def test_batch_get_preserves_order_empty_tabs_and_render_option(self):
        ranges = ["접수 큐!A5:Q500", "의견 정리!A1:G500", "완료 보관!A1:R1000"]
        body = {"valueRanges": [{"values": [["queue"]]}, {}, {"values": [["archive"]]}]}
        with patch.object(sync.urllib.request, "urlopen", return_value=io.BytesIO(json.dumps(body).encode())) as request:
            result = sync.fetch_ranges("synthetic-token", ranges, "synthetic-sheet", render="UNFORMATTED_VALUE")
        self.assertEqual(result, [[["queue"]], [], [["archive"]]])
        request.assert_called_once()
        req = request.call_args.args[0]
        parsed = urllib.parse.urlparse(req.full_url)
        self.assertEqual(parsed.path, "/v4/spreadsheets/synthetic-sheet/values:batchGet")
        params = urllib.parse.parse_qs(parsed.query)
        self.assertEqual(params["ranges"], ranges)
        self.assertEqual(params["valueRenderOption"], ["UNFORMATTED_VALUE"])
        self.assertEqual(req.get_header("Authorization"), "Bearer synthetic-token")

    def test_unassigned_rooms_count_in_calendar_but_not_in_pay(self):
        """담당(D열)이 빈 호실은 '미배정'으로 방 수에 들어가고 급여·리더에서는 빠진다."""
        dates = {
            "shiwa": ["2026. 12. 17", "2026. 12. 17", "2026. 12. 17", "2026. 12. 18"],
            "safe": ["2026. 12. 17"],
            "OOKINI": [],
        }
        blocks = {
            "shiwa": [
                ["", "2026. 12. 17", "208", "", "", "¥1,838"],
                ["", "2026. 12. 17", "705", "", "", "¥1,838"],
                ["", "2026. 12. 17", "805", "", "", "¥1,838"],
                ["", "2026. 12. 18", "1201(Two room)", "", "", "¥3,675"],
            ],
            "safe": [["", "2026. 12. 17", "208", "mari", "", ""]],
            "OOKINI": [],
        }

        def read(_token, rng, *args, **kwargs):
            tab = rng.split("!")[0]
            return [[d] for d in dates[tab]] if "!B" in rng else copy.deepcopy(blocks[tab])

        # Explicit batch fixture: these tests must not try the real API and
        # depend on a transport error triggering the individual-read fallback.
        with patch.object(sync, "fetch_range", side_effect=read), \
                patch.object(sync, "fetch_ranges",
                             side_effect=lambda token, ranges, **kw: [read(token, rng, **kw) for rng in ranges]), \
                patch.object(sync, "_mint_grid", return_value=[]):
            data = sync.build_cleaning("synthetic-token", "2026-12-17", 7)

        days = {d["date"]: d for d in data["days"]}
        # 같은 호실(208)이 safe 탭에서 담당과 함께 잡혔으므로 두 번 세지 않는다.
        self.assertEqual(days["2026-12-17"]["total"], 3)
        self.assertEqual(
            [(s["name"], s["count"]) for s in days["2026-12-17"]["staff"]],
            [("mari", 1), (sync.UNASSIGNED, 2)],
        )
        self.assertEqual(days["2026-12-18"]["total"], 1)
        un = days["2026-12-18"]["staff"][-1]
        self.assertEqual(un["name"], sync.UNASSIGNED)
        self.assertEqual(un["rooms"], ["1201(Two room)"])
        self.assertEqual((un["units"], un["charged"], un["status"], un["warn"]), (0, 0, "", False))
        self.assertEqual(data["leader"], [])
        self.assertEqual([(x["tab"], x["rooms"]) for x in days["2026-12-17"]["sources"]], [("safe", 1), ("shiwa", 2)])

    def test_incomplete_required_batch_is_rejected(self):
        with patch.object(sync.urllib.request, "urlopen", return_value=io.BytesIO(b'{"valueRanges": [{}]}')):
            with self.assertRaisesRegex(RuntimeError, "Incomplete Sheets batch response"):
                sync.fetch_ranges("synthetic-token", ["A!A1", "B!A1"])

    @contextlib.contextmanager
    def main_fixture(self, real_estate=None, state=None, source_error=None):
        with tempfile.TemporaryDirectory() as directory, contextlib.ExitStack() as stack:
            root = Path(directory)
            index = root / "index.html"
            enc_asset = root / "assets" / "office-enc.js"
            hash_file = root / "hash"
            state_file = root / "state.json"
            revenue_file = root / "revenue_state.json"
            summary = root / "summary.md"
            index.write_text('const ENC = {"old": true};\nconst LAST_CHECKED = "old";\n', encoding="utf-8")
            hash_file.write_text("", encoding="utf-8")
            state_file.write_text(json.dumps(state or {"done": [], "dec": [], "done_identity_version": 2, "re3h": []}, indent=2) + "\n", encoding="utf-8")
            for attr, path in (("INDEX_HTML", index), ("ENC_JS_FILE", enc_asset), ("HASH_FILE", hash_file), ("STATE_FILE", state_file), ("REVENUE_STATE_FILE", revenue_file)):
                stack.enter_context(patch.object(sync, attr, str(path)))
            stack.enter_context(patch.dict(os.environ, {
                "GOOGLE_SA_JSON": "{}", "OFFICE_PIN": "synthetic-pin", "NTFY_TOPIC": "",
                "GITHUB_STEP_SUMMARY": str(summary),
            }))
            stack.enter_context(patch.object(sync, "get_google_token", return_value="synthetic-token"))
            source = airbnb_rows()[:600]

            def fetch(_token, rng, *args, **kwargs):
                if sync.AIRBNB_TAB in rng:
                    if source_error is not None:
                        raise source_error
                    return copy.deepcopy(source)
                if "라운지" in rng or sync.MANAGED_TAB in rng:
                    return []
                raise AssertionError("Unexpected source request: " + rng)

            fetch_mock = stack.enter_context(patch.object(sync, "fetch_range", side_effect=fetch))
            batch_mock = stack.enter_context(patch.object(sync, "fetch_ranges", side_effect=lambda *_a, **_kw: copy.deepcopy(CORE_ROWS)))
            stack.enter_context(patch.object(sync, "build_cleaning", side_effect=lambda *_a: copy.deepcopy(CLEANING)))
            stack.enter_context(patch.object(sync, "build_real_estate", side_effect=lambda *_a: copy.deepcopy(real_estate or {})))
            for name in ("build_cleaning_pay", "build_cleaning_revenue", "build_form_inquiries", "build_airbnb_insights", "build_homecare_board"):
                stack.enter_context(patch.object(sync, name, side_effect=lambda *_a: {}))
            notify = stack.enter_context(patch.object(sync, "check_and_notify"))
            encrypt = stack.enter_context(patch.object(sync, "encrypt_payload", wraps=sync.encrypt_payload))
            yield {
                "paths": (index, hash_file, state_file), "enc_asset": enc_asset, "summary": summary,
                "fetch": fetch_mock, "batch": batch_mock, "notify": notify, "encrypt": encrypt,
                "source": source,
            }

    def test_main_unchanged_outputs_are_byte_identical_and_check_is_recorded(self):
        with self.main_fixture() as fixture:
            sync.main()
            before = [p.read_bytes() for p in fixture["paths"]]
            self.assertTrue(fixture["enc_asset"].is_file())
            self.assertIn("window.MINT_OFFICE_ENC", fixture["enc_asset"].read_text())
            self.assertIn("const ENC = window.MINT_OFFICE_ENC;", fixture["paths"][0].read_text())
            self.assertNotIn('const ENC = {"', fixture["paths"][0].read_text())
            fixture["notify"].reset_mock()
            fixture["encrypt"].reset_mock()
            FrozenDateTime.clock += timedelta(minutes=5)
            sync.main()
            self.assertEqual([p.read_bytes() for p in fixture["paths"]], before)
            fixture["notify"].assert_not_called()
            fixture["encrypt"].assert_not_called()
            self.assertEqual(fixture["batch"].call_count, 2)
            airbnb_calls = [c for c in fixture["fetch"].call_args_list if sync.AIRBNB_TAB in c.args[1]]
            self.assertEqual(len(airbnb_calls), 2)  # One source request in each main invocation.
            checks = [json.loads(line.partition(" ")[2]) for line in self.output.getvalue().splitlines() if line.startswith("OFFICE_CHECK ")]
            self.assertEqual([c["status"] for c in checks], ["UPDATED", "NO_CHANGES"])
            self.assertEqual(checks[-1]["checked_at"], "2026-12-13T10:10:00+09:00")
            self.assertEqual(checks[-1]["payload_sha256"], before[1].decode())
            self.assertIn("NO_CHANGES", fixture["summary"].read_text(encoding="utf-8"))

    def test_main_shared_airbnb_failure_still_renders_other_cards(self):
        with self.main_fixture(source_error=OSError("Synthetic unavailable")) as fixture:
            sync.main()
            payload = fixture["encrypt"].call_args.args[0]
            self.assertFalse(payload["airbnb_board"]["ok"])
            self.assertFalse(payload["today_ops"]["airbnb"]["ok"])
            self.assertTrue(payload["today_ops"]["cleaning"]["ok"])
            self.assertEqual(len([c for c in fixture["fetch"].call_args_list if sync.AIRBNB_TAB in c.args[1]]), 1)

    def test_next_day_still_recomputes_with_unchanged_source(self):
        with self.main_fixture() as fixture:
            sync.main()
            before_hash = fixture["paths"][1].read_bytes()
            FrozenDateTime.clock += timedelta(days=1)
            sync.main()
            self.assertNotEqual(fixture["paths"][1].read_bytes(), before_hash)
            self.assertEqual(fixture["encrypt"].call_count, 2)
            self.assertEqual(fixture["encrypt"].call_args.args[0]["today_ops"]["date"], "2026-12-14")

    def test_state_only_snapshot_is_retained_without_rewriting_html_or_hash(self):
        snapshots = [
            {"ts": "2026-12-13T07:00", "month": "2026-12", "total": 100, "staff": {"Synthetic": 100}},
            {"ts": "2026-12-13T09:00", "month": "2026-12", "total": 100, "staff": {"Synthetic": 100}},
        ]
        state = {"done": ["T-101"], "dec": [], "done_identity_version": 2, "re3h": snapshots}
        real_estate = {"cur_month": "2026-12", "cur_staff": [{"name": "Synthetic", "revenue": 100}]}
        with self.main_fixture(real_estate=real_estate, state=state) as fixture:
            FrozenDateTime.clock = datetime(2026, 12, 13, 9, 10, tzinfo=sync.JST)
            sync.main()
            before = [p.read_bytes() for p in fixture["paths"]]
            fixture["notify"].reset_mock()
            fixture["encrypt"].reset_mock()
            FrozenDateTime.clock = datetime(2026, 12, 13, 10, 5, tzinfo=sync.JST)
            sync.main()
            after = [p.read_bytes() for p in fixture["paths"]]
            self.assertEqual(after[:2], before[:2])
            self.assertNotEqual(after[2], before[2])
            persisted = json.loads(after[2])
            self.assertEqual(persisted["done"], ["T-101"])
            self.assertEqual(len(persisted["re3h"]), 3)
            self.assertEqual(persisted["re3h"][-1]["ts"], "2026-12-13T10:05")
            fixture["notify"].assert_not_called()
            fixture["encrypt"].assert_not_called()
            self.assertIn('"status": "STATE_UPDATED"', self.output.getvalue())
            FrozenDateTime.clock += timedelta(minutes=5)
            sync.main()
            self.assertEqual([p.read_bytes() for p in fixture["paths"]], after)
            self.assertIn('"status": "NO_CHANGES"', self.output.getvalue())

    def test_identical_snapshot_state_preserves_existing_json_format(self):
        with self.main_fixture() as fixture:
            state_file = fixture["paths"][2]
            before = state_file.read_bytes()
            self.assertFalse(sync._write_snapshot_state(json.loads(before)))
            self.assertEqual(state_file.read_bytes(), before)

    def test_changed_payload_notification_state_keeps_new_periodic_snapshot(self):
        notify = sync.check_and_notify
        state = {"done": [], "dec": [], "done_identity_version": 2, "re3h": [
            {"ts": "2026-12-13T07:00", "month": "2026-12", "total": 100, "staff": {"Synthetic": 100}},
        ]}
        real_estate = {"cur_month": "2026-12", "cur_staff": [{"name": "Synthetic", "revenue": 150}]}
        with self.main_fixture(real_estate=real_estate, state=state) as fixture:
            fixture["notify"].side_effect = notify
            with patch.object(sync, "send_ntfy", side_effect=AssertionError("Notifications forbidden")):
                sync.main()
            persisted = json.loads(fixture["paths"][2].read_bytes())
            self.assertEqual(persisted["done_identity_version"], 2)
            self.assertEqual(persisted["re3h"][0], state["re3h"][0])
            self.assertEqual(persisted["re3h"][-1]["ts"], "2026-12-13T10:05")
            self.assertEqual(persisted["re3h"][-1]["total"], 150)

    def test_required_batch_failure_does_not_retry_individual_sources(self):
        with self.main_fixture() as fixture:
            before = [p.read_bytes() for p in fixture["paths"]]
            fixture["batch"].side_effect = OSError("Synthetic core failure")
            with self.assertRaisesRegex(OSError, "Synthetic core failure"):
                sync.main()
            fixture["fetch"].assert_not_called()
            fixture["encrypt"].assert_not_called()
            self.assertEqual([p.read_bytes() for p in fixture["paths"]], before)


class BatchSheetReadTests(unittest.TestCase):
    """같은 파일·같은 표시형식의 범위를 batchGet 한 번으로 묶는다(시트 읽기 한도·속도)."""

    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.output = io.StringIO()
        self.stack.enter_context(contextlib.redirect_stdout(self.output))

    def read(self, body):
        return self.stack.enter_context(
            patch.object(sync.urllib.request, "urlopen",
                         return_value=io.BytesIO(json.dumps(body).encode())))

    def test_grouped_batch_reads_every_range_in_one_request(self):
        request = self.read({"valueRanges": [{"values": [["a"]]}, {}, {"values": [["c"]]}]})
        result = sync.fetch_ranges_grouped(
            "synthetic-token", ["shiwa!B99:Z", "safe!A3:W", "OOKINI!A3:W"],
            sync.CLEAN_SHEET_ID, render="UNFORMATTED_VALUE")
        self.assertEqual([rows for rows, error in result], [[["a"]], [], [["c"]]])
        self.assertEqual([error for _, error in result], [None, None, None])
        request.assert_called_once()
        params = urllib.parse.parse_qs(urllib.parse.urlparse(request.call_args.args[0].full_url).query)
        self.assertEqual(params["ranges"], ["shiwa!B99:Z", "safe!A3:W", "OOKINI!A3:W"])

    def test_grouped_batch_splits_errors_when_a_tab_is_gone(self):
        missing = sync.urllib.error.HTTPError("https://example.invalid", 400, "Synthetic", {}, None)
        with patch.object(sync, "fetch_ranges", side_effect=missing) as batch, \
                patch.object(sync, "fetch_range", side_effect=[[["a"]], OSError("missing tab")]) as single:
            result = sync.fetch_ranges_grouped("synthetic-token", ["shiwa!A1", "gone!A1"], sync.CLEAN_SHEET_ID)
        self.assertEqual(result[0], ([["a"]], None))
        self.assertEqual(result[1][0], [])
        self.assertIsInstance(result[1][1], OSError)
        self.assertEqual(batch.call_count, 1)
        self.assertEqual([call.args[1] for call in single.call_args_list], ["shiwa!A1", "gone!A1"])

    def test_grouped_batch_rate_limit_does_not_fan_out(self):
        limited = sync.urllib.error.HTTPError("https://example.invalid", 429, "Synthetic", {}, None)
        with patch.object(sync, "fetch_ranges", side_effect=limited), \
                patch.object(sync, "fetch_range", side_effect=AssertionError("must not fan out")):
            result = sync.fetch_ranges_grouped("synthetic-token", ["a!A1", "b!A1"])
        self.assertEqual([rows for rows, _ in result], [[], []])
        self.assertTrue(all(error is limited for _, error in result))

    def test_single_range_read_retries_a_rate_limit_once(self):
        limited = sync.urllib.error.HTTPError("https://example.invalid", 429, "Synthetic", {}, None)
        with patch.object(sync.urllib.request, "urlopen",
                          side_effect=[limited, io.BytesIO(b'{"values": [["ok"]]}')]) as request, \
                patch.object(sync.time, "sleep") as sleep:
            self.assertEqual(sync.fetch_range("synthetic-token", "접수 큐!A5:Q500"), [["ok"]])
        self.assertEqual(request.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_single_range_read_does_not_retry_permanent_errors(self):
        denied = sync.urllib.error.HTTPError("https://example.invalid", 403, "Synthetic", {}, None)
        with patch.object(sync.urllib.request, "urlopen", side_effect=denied) as request, \
                patch.object(sync.time, "sleep") as sleep:
            with self.assertRaises(sync.urllib.error.HTTPError):
                sync.fetch_range("synthetic-token", "접수 큐!A5:Q500")
        self.assertEqual(request.call_count, 1)
        sleep.assert_not_called()

    def test_room_rows_keep_sheet_order_and_daily_leader(self):
        """카톡 복사용 방 줄: 시트 행 순서 그대로, N열 리더 표시·미배정 표기가 들어간다."""
        dates = {"shiwa": ["2026. 12. 17"] * 5, "safe": [], "OOKINI": ["2026. 12. 17"]}

        def shiwa_row(room, staff, leader="", allow=""):
            row = ["", "2026. 12. 17", room, staff, "", "¥1,838"] + [""] * 7
            return row + [leader, "", allow] if (leader or allow) else row + [""] * 3

        blocks = {
            "shiwa": [
                shiwa_row("103", "ジェフリー"),
                shiwa_row("1201(Two room)", "ジャン", "Daily leader", "¥2,000"),
                shiwa_row("205", ""),
                shiwa_row("206", ""),
                shiwa_row("龍ビル6D1", "mari"),
            ],
            # 같은 방이 다른 탭에 다른 담당으로 적힌 날 — shiwa 쪽 담당만 남긴다.
            "safe": [],
            "OOKINI": [["", "2026. 12. 17", "龍ビル6D1", "IZZIE", "¥5,250"]],
        }

        def read(_token, rng, *args, **kwargs):
            tab = rng.split("!")[0]
            return [[d] for d in dates[tab]] if "!B" in rng else copy.deepcopy(blocks[tab])

        # Explicit batch fixture: these tests must not try the real API and
        # depend on a transport error triggering the individual-read fallback.
        with patch.object(sync, "fetch_range", side_effect=read), \
                patch.object(sync, "fetch_ranges",
                             side_effect=lambda token, ranges, **kw: [read(token, rng, **kw) for rng in ranges]), \
                patch.object(sync, "_mint_grid", return_value=[]):
            data = sync.build_cleaning("synthetic-token", "2026-12-17", 7)

        day = {d["date"]: d for d in data["days"]}["2026-12-17"]
        self.assertEqual(
            day["rooms"],
            [
                {"room": "103", "name": "ジェフリー", "leader": False},
                {"room": "1201(Two room)", "name": "ジャン", "leader": True},
                {"room": "205", "name": "", "leader": False},
                {"room": "206", "name": "", "leader": False},
                {"room": "龍ビル6D1", "name": "mari", "leader": False},
            ],
        )
        self.assertEqual(day["total"], 5)
        self.assertEqual(data["leader"], [{"n": "ジャン", "d": "2026-12-17", "a": 2000}])

    def test_leader_without_room_keeps_a_named_line(self):
        """호실 없이 리더 수당만 받는 사람은 이름만 있는 줄로 남겨 누가 리더인지 보이게 한다."""
        dates = {"shiwa": ["2026. 12. 17"] * 2, "safe": [], "OOKINI": []}
        blocks = {
            "shiwa": [
                ["", "2026. 12. 17", "201", "IZZIE", "", "¥1,838"],
                ["", "2026. 12. 17", "", "mari"] + [""] * 9 + ["Daily leader", "17", "¥2,000"],
            ],
            "safe": [],
            "OOKINI": [],
        }

        def read(_token, rng, *args, **kwargs):
            tab = rng.split("!")[0]
            return [[d] for d in dates[tab]] if "!B" in rng else copy.deepcopy(blocks[tab])

        # Explicit batch fixture: these tests must not try the real API and
        # depend on a transport error triggering the individual-read fallback.
        with patch.object(sync, "fetch_range", side_effect=read), \
                patch.object(sync, "fetch_ranges",
                             side_effect=lambda token, ranges, **kw: [read(token, rng, **kw) for rng in ranges]), \
                patch.object(sync, "_mint_grid", return_value=[]):
            data = sync.build_cleaning("synthetic-token", "2026-12-17", 7)

        day = {d["date"]: d for d in data["days"]}["2026-12-17"]
        self.assertEqual(day["rooms"][-1], {"room": "", "name": "mari", "leader": True})
        self.assertEqual(day["total"], 1)   # 방 수에는 리더 전용 줄을 넣지 않는다

    def test_cleaning_card_leader_follows_the_sheet_daily_leader(self):
        """카드의 리더는 방이 가장 많은 사람이 아니라 시트 Daily Leader(rooms[].leader)를 따른다."""
        day = {
            "date": "2026-12-17",
            "total": 17,
            "staff": [{"name": "Albert", "count": 4}, {"name": "ジャン", "count": 1}],
            "rooms": [
                {"room": "1102", "name": "Albert", "leader": False},
                {"room": "1201(Two room)", "name": "ジャン", "leader": True},
            ],
            "off": [],
        }
        picked = sync._clean_day_leader(day, day["staff"], day["total"])
        self.assertEqual((picked["name"], picked["count"]), ("ジャン", 1))
        # 리더 표시가 없는 날은 방이 가장 많은 담당으로 대신한다.
        day["rooms"] = [{"room": "1102", "name": "Albert", "leader": False}]
        self.assertEqual(sync._clean_day_leader(day, day["staff"], day["total"])["name"], "Albert")

    def test_cleaning_reads_dates_and_blocks_in_two_batches(self):
        dates = {"shiwa": ["2026. 12. 17", "2026. 12. 18"], "safe": ["2026. 12. 17"], "OOKINI": ["2026. 12. 19"]}
        blocks = {
            "shiwa": [["", "2026. 12. 17", "702", "mari", "", "¥1,838"],
                      ["", "2026. 12. 18", "705", "mari", "", "¥1,838"]],
            "safe": [["", "2026. 12. 17", "208", "safe staff", "", ""]],
            "OOKINI": [["", "2026. 12. 19", "802", "OOKINI staff", "", ""]],
        }
        calls = []

        def batch(_token, ranges, *args, **kwargs):
            calls.append(list(ranges))
            out = []
            for rng in ranges:
                tab = rng.split("!")[0]
                out.append([[d] for d in dates[tab]] if "!B" in rng else copy.deepcopy(blocks[tab]))
            return out

        with patch.object(sync, "fetch_ranges", side_effect=batch), \
                patch.object(sync, "fetch_range", side_effect=AssertionError("individual read")), \
                patch.object(sync, "_mint_grid", return_value=[]):
            data = sync.build_cleaning("synthetic-token", "2026-12-17", 7)

        self.assertEqual(calls[0], ["shiwa!B98:B", "safe!B2:B", "OOKINI!B2:B"])
        self.assertEqual(len(calls[1]), 3)
        days = {d["date"]: d for d in data["days"]}
        self.assertEqual(sorted(days), ["2026-12-17", "2026-12-18", "2026-12-19"])
        self.assertEqual({x["date"]: x["total"] for x in data["days"]},
                         {"2026-12-17": 2, "2026-12-18": 1, "2026-12-19": 1})

    def test_cleaning_pay_reads_pay_sheet_in_one_batch(self):
        pay_body = {"valueRanges": [
            {"values": [["", "2026. 12. 10", "702", "mari", "", "", "", "500", "", "", "300"]]},
            {"values": [["", "2026. 12. 10", "702", "safe staff", "", "", 100, "", "", 200, 50, "", 3000, "", 400, "", 3750]]},
            {"values": [["", "2026. 12. 11", "802", "OOKINI staff", "", "", 0, "", "", 0, 0, "", 2000, "", 0, "", 2000]]},
        ]}
        request = self.read(pay_body)
        with patch.object(sync, "fetch_range", side_effect=AssertionError("individual read")):
            out = sync.build_cleaning_pay("synthetic-token")
        request.assert_called_once()
        params = urllib.parse.parse_qs(urllib.parse.urlparse(request.call_args.args[0].full_url).query)
        self.assertEqual(params["ranges"], ["Shiwa!A27:K", "safe!A3:R", "OOKINI!A3:R"])
        self.assertTrue(out["ok"])
        self.assertEqual(out["transport"], [{"n": "mari", "d": "2026-12-10", "a": 800}])
        self.assertEqual(out["cost_ok"], {"safe": True, "OOKINI": True})
        self.assertEqual([(c["c"], c["d"], c["tot"], c["n"]) for c in out["costs"]],
                         [("safe", "2026-12-10", 3750.0, 1), ("OOKINI", "2026-12-11", 2000.0, 1)])

    def test_cleaning_revenue_reads_three_tabs_in_one_batch(self):
        shiwa = [""] * 25
        shiwa[0], shiwa[1], shiwa[2] = "2026. 12. 10", "901", "hanna"   # 7·8층이 아닌 호실
        shiwa[11], shiwa[20], shiwa[24] = 3000, 500, 3750
        safe = [""] * 23
        safe[1], safe[2] = "2026. 12. 10", "208"
        safe[14], safe[7], safe[10], safe[11] = 2000, 100, 200, 100
        ookini = [""] * 23
        ookini[1], ookini[2] = "2026. 12. 10", "龍ビル6D1"
        ookini[19], ookini[7], ookini[10], ookini[11] = 2500, 50, 50, 100
        request = self.read({"valueRanges": [{"values": [shiwa]}, {"values": [safe]}, {"values": [ookini]}]})
        with patch.object(sync, "fetch_range", side_effect=AssertionError("individual read")):
            out = sync.build_cleaning_revenue("synthetic-token")
        request.assert_called_once()
        params = urllib.parse.parse_qs(urllib.parse.urlparse(request.call_args.args[0].full_url).query)
        self.assertEqual(params["ranges"], ["shiwa!B99:Z", "safe!A3:W", "OOKINI!A3:W"])
        self.assertEqual(params["valueRenderOption"], ["UNFORMATTED_VALUE"])
        self.assertTrue(out["ok"])
        day = out["days"][0]
        self.assertEqual((day["d"], day["sr"], day["sv"], day["s"], day["sl"], day["sn"]),
                         ("2026-12-10", 3000.0, 500.0, 3750.0, 250.0, 1))
        self.assertEqual((day["f"], day["fe"], day["fl"], day["fn"]), (2000.0, 300.0, 100.0, 1))
        self.assertEqual((day["o"], day["oe"], day["ol"], day["on"]), (2500.0, 100.0, 100.0, 1))
        self.assertEqual((day["x78"], day["n78"]), (0.0, 0))

    def test_homecare_aggregation_tabs_are_read_in_one_batch(self):
        calls = []

        def batch(_token, ranges, *args, **kwargs):
            calls.append((sync.HOMECARE_SHEET_ID, list(ranges)))
            return [[] for _ in ranges]

        with patch.object(sync, "fetch_ranges", side_effect=batch), \
                patch.object(sync, "fetch_range", return_value=[]):
            board = sync.build_homecare_board("synthetic-token")
        self.assertEqual(calls, [(sync.HOMECARE_SHEET_ID,
                                  ["統計照合!A1:F", "請求データ!A1:K", "月別集計!A1:L"])])
        self.assertEqual({k: v["ok"] for k, v in board["tabs"].items()},
                         {"統計照合": True, "請求データ": True, "月別集計": True})


if __name__ == "__main__":
    unittest.main()