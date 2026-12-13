"""Offline safety checks for source recovery, verification and deployment pacing."""
import copy
import io
import json
import os
from pathlib import Path
import ssl
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import urllib.error

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fetch_weather as weather
import office_homecare_core as hc
import publish_sync as publisher
import run_office_sync as sync
from test_homecare_reconciliation_trace import board, fake_read


class SourceRecoveryTests(unittest.TestCase):
    def test_batch_system_failure_does_not_amplify_requests(self):
        for error in [urllib.error.HTTPError("https://example.invalid", 503, "unavailable", {}, None),
                      urllib.error.HTTPError("https://example.invalid", 403, "denied", {}, None),
                      urllib.error.URLError(TimeoutError()), TimeoutError(), ssl.SSLError()]:
            with self.subTest(error=type(error).__name__), \
                 patch.object(sync, "fetch_ranges", side_effect=error), \
                 patch.object(sync, "fetch_range", side_effect=AssertionError("must not fan out")) as single:
                result = sync.fetch_ranges_grouped("synthetic", ["A!A1", "B!A1"], "synthetic")
                self.assertEqual(result, [([], error), ([], error)])
                single.assert_not_called()

    def test_transient_tls_read_is_retryable(self):
        self.assertEqual(sync._shared_read_retry_delay(ssl.SSLError()), 1)
        self.assertEqual(sync._shared_read_retry_delay(urllib.error.URLError(ssl.SSLError())), 1)

    def test_malformed_billing_values_are_unknown_not_zero(self):
        for value in ("#N/A", "#REF!", "#DIV/0!", "unknown", "", float("nan"), float("inf"), False):
            self.assertIsNone(hc._hc_num(value))
        self.assertEqual(hc._hc_num("¥1,200"), 1200)
        self.assertEqual(hc._hc_num("-1,200"), -1200)
        self.assertEqual(hc._hc_num(0), 0)

    def test_third_source_trace_contains_independent_sum_and_rows(self):
        out = board(fake_read())
        item = next(x for x in out["reconcile"]["items"] if x["month"] == "2025/12"
                    and x["what"] == "매출(売上 vs 総費用額)")
        self.assertEqual(item["billing_range"], "請求データ!B2:H2")
        self.assertEqual(item["billing_rows"], [2])
        self.assertEqual(item["billing_total"], 120)
        self.assertEqual(item["billing_comparison"], "matches_monthly")

    def test_incomplete_billing_total_cannot_confirm_monthly_sum(self):
        rows = fake_read()
        rows[1].append(["2026/01/10", "2025/12", "2026/03/14", "synthetic",
                        "synthetic", "city", "Synthetic missing", "#N/A", 0, 0, ""])
        item = next(x for x in board(rows)["reconcile"]["items"]
                    if x["month"] == "2025/12" and x["what"] == "매출(売上 vs 総費用額)")
        self.assertIsNone(item["billing_total"])
        self.assertEqual(item["billing_comparison"], "unknown")
        self.assertNotIn("請求データ 총액은 일치", item["review_note"])


class WeatherRecoveryTests(unittest.TestCase):
    def good(self):
        return {"current": {"temp_raw": 11, "code": 0, "time": "2026-12-14T02:00"},
                "source": {}, "updated_at_unix": time.time() - 60}

    def test_recent_valid_observation_skips_external_read(self):
        with patch.object(weather, "read_json", return_value=self.good()), \
             patch.object(weather, "fetch_payload", side_effect=AssertionError("network forbidden")) as fetch:
            self.assertEqual(weather.main([]), 0)
            fetch.assert_not_called()

    def test_invalid_and_future_observations_do_not_skip(self):
        now = time.time()
        good = self.good()
        good["updated_at_unix"] = now + 60
        self.assertFalse(weather.recently_fetched(good, now, 20))
        good["current"]["code"] = None
        good["updated_at_unix"] = now - 10
        self.assertFalse(weather.recently_fetched(good, now, 20))

    def test_alternate_model_recovers_primary_failure(self):
        with patch.object(weather, "fetch_json", side_effect=[TimeoutError(), {}]) as fetch, \
             patch.object(weather, "build_payload", return_value=self.good()):
            result = weather.fetch_payload()
            self.assertEqual(result["source"]["model"], "best_match")
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(fetch.call_args.kwargs["attempts"], 1)

    def test_invalid_fallback_keeps_existing_weather_file(self):
        with patch.object(weather, "fetch_json", return_value={}), \
             patch.object(weather, "build_payload", return_value={"current": {}}):
            with self.assertRaises(ValueError):
                weather.fetch_payload()
        old = self.good()
        old["updated_at_unix"] = time.time() - 3600
        with patch.object(weather, "read_json", return_value=old), \
             patch.object(weather, "fetch_payload", side_effect=ValueError("unavailable")), \
             patch.object(weather, "write_json") as write:
            self.assertEqual(weather.main([]), 0)
            write.assert_not_called()


class DeploymentPacingTests(unittest.TestCase):
    def test_active_pages_waits_until_clear(self):
        with patch.dict(os.environ, {"SYNC_PAGES_TOKEN": "test", "GITHUB_REPOSITORY": "test/repo"}), \
             patch.object(publisher, "_pages_active", side_effect=[True, False]) as active, \
             patch.object(publisher.time, "sleep") as sleep:
            publisher.wait_for_pages()
            self.assertEqual(active.call_count, 2)
            sleep.assert_called_once()

    def test_timeout_and_api_failure_are_fail_open(self):
        with patch.dict(os.environ, {"SYNC_PAGES_TOKEN": "test", "GITHUB_REPOSITORY": "test/repo"}), \
             patch.object(publisher, "_pages_active", return_value=True), \
             patch.object(publisher.time, "sleep") as sleep:
            publisher.wait_for_pages(max_wait=0)
            sleep.assert_not_called()
        with patch.dict(os.environ, {"SYNC_PAGES_TOKEN": "test", "GITHUB_REPOSITORY": "test/repo"}), \
             patch.object(publisher, "_pages_active", side_effect=TimeoutError()):
            publisher.wait_for_pages()

    def test_only_actual_active_pages_count(self):
        def response(runs):
            return io.BytesIO(json.dumps({"workflow_runs": runs}).encode())
        runs = [{"name": "Office Sheet Sync", "status": "in_progress"},
                {"name": "pages build and deployment", "status": "completed"}]
        with patch.object(publisher.urllib.request, "urlopen", return_value=response(runs)):
            self.assertFalse(publisher._pages_active("test/repo", "test"))
        runs.append({"name": "pages build and deployment", "status": "queued"})
        with patch.object(publisher.urllib.request, "urlopen", return_value=response(runs)):
            self.assertTrue(publisher._pages_active("test/repo", "test"))


class ProjectionTests(unittest.TestCase):
    def source(self):
        queue = [["접수 시각", "영역", "구분", "지시 담당", "실행 담당", "상태",
                  "실행 시작", "실행 완료", "검증 담당", "검증 시작", "최종 완료 담당",
                  "최종 완료 시각", "우선순위", "마감 기한", "제목·요청 요약",
                  "원본·결과 링크 & 비고", "티켓 번호"],
                 ["", "Test", "", "", "Synthetic", "완료", "", "2026-12-14",
                  "", "", "", "", "", "", "Synthetic task", "", "T-001"]]
        opinions = [["날짜", "안건", "작성자", "", "", "", "결론"],
                    ["2026-12-14", "Synthetic opinion", "Synthetic", "", "", "", "test"]]
        archive = [["날짜", "영역", "구분", "지시 담당", "실행 담당", "상태",
                    "실행 시작", "완료 시각", "검증 담당", "검증 시작", "최종 완료 담당",
                    "최종 완료 시각", "우선순위", "제목·요청 요약", "원본·결과 링크 & 비고",
                    "티켓 번호", "보관일"]]
        lounge = [["시각", "이름", "구분", "내용"],
                  ["2026-12-14", "Synthetic", "test", "Synthetic lounge"]]
        return queue, opinions, archive, lounge

    def test_projection_accepts_same_source_and_rejects_changed_fields(self):
        rows = self.source()
        payload = sync.build_payload(*rows)
        sync.validate_core_projection(*rows, payload)
        for key, field, value in (("tickets", "owner", "wrong"), ("opinions", "topic", "wrong"),
                                  ("lounge", "text", "wrong"), ("done_recent", "ticket", "wrong")):
            bad = copy.deepcopy(payload)
            bad[key][0][field] = value
            with self.subTest(key=key), self.assertRaisesRegex(RuntimeError, "OFFICE_PROJECTION_MISMATCH"):
                sync.validate_core_projection(*rows, bad)

    def test_missing_or_shifted_core_header_cannot_publish_empty_projection(self):
        rows = self.source()
        payload = sync.build_payload(*rows)
        with self.assertRaisesRegex(RuntimeError, "lounge_header"):
            sync.validate_core_projection(*rows[:3], [], payload)
        rows[0][0][4], rows[0][0][5] = rows[0][0][5], rows[0][0][4]
        with self.assertRaisesRegex(RuntimeError, "queue_header_mapping"):
            sync.validate_core_projection(*rows, payload)

    def test_hash_includes_decisions_and_mood_but_not_generation_time(self):
        payload = {"updated": "old", "archive_decision_total": 1, "mood_stress": {"x": 1},
                   "cleaning": {"generated": "old", "days": []}}
        before = sync.office_core_hash(payload)
        payload["updated"] = "new"
        payload["cleaning"]["generated"] = "new"
        self.assertEqual(sync.office_core_hash(payload), before)
        payload["archive_decision_total"] = 2
        self.assertNotEqual(sync.office_core_hash(payload), before)
        payload["archive_decision_total"] = 1
        payload["mood_stress"]["x"] = 2
        self.assertNotEqual(sync.office_core_hash(payload), before)

    def test_saved_envelope_and_version_are_verified_even_when_hash_is_unchanged(self):
        payload = sync.build_payload(*self.source())
        hash_value = sync.office_core_hash(payload)
        with tempfile.TemporaryDirectory() as temp:
            index = Path(temp) / "index.html"
            cipher = Path(temp) / "office-enc.js"
            html = sync.bundle_html('const ENC = {"old":true};\nconst LAST_CHECKED = "old";',
                                    hash_value[:20], "test")
            index.write_text(html, encoding="utf-8")
            cipher.write_text(sync.render_ciphertext(sync.encrypt_payload(payload, "test-pin")), encoding="utf-8")
            with patch.object(sync, "INDEX_HTML", str(index)), patch.object(sync, "ENC_JS_FILE", str(cipher)):
                self.assertTrue(sync.published_payload_matches("test-pin", hash_value))
                index.write_text(html.replace(hash_value[:20], "00000000000000000000"), encoding="utf-8")
                self.assertFalse(sync.published_payload_matches("test-pin", hash_value))
                index.write_text(html, encoding="utf-8")
                cipher.write_text("window.MINT_OFFICE_ENC = {};", encoding="utf-8")
                self.assertFalse(sync.published_payload_matches("test-pin", hash_value))


if __name__ == "__main__":
    unittest.main()
