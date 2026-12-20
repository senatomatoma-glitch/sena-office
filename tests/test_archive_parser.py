"""Regression tests use synthetic rows only and never call external services."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_office_sync as sync


HEADER = [
    "날짜", "영역", "구분", "지시 담당", "실행 담당", "상태",
    "실행 시작", "완료 시각", "검증 담당", "검증 시작", "최종 완료 담당",
    "최종 완료 시각", "우선순위", "제목·요청 요약", "원본·결과 링크 & 비고",
    "티켓 번호", "보관일",
]


def row(ticket="T-101", title="Synthetic completed task", memo="Synthetic evidence",
        stamp="2026-12-12 10:00", legacy=False, deadline="2026-12-12 09:00"):
    values = [""] * (18 if legacy else 17)
    values[1], values[4], values[5], values[11] = "test", "tester", "완료", stamp
    start = 14 if legacy else 13
    if legacy:
        values[13] = deadline
    values[start:start + 4] = [title, memo, ticket, "2026-12-12"]
    return values


def old_record(values):
    """Fixture for the data shape already stored by the old archive parser."""
    return {
        "ticket": values[16] if len(values) > 16 else "",
        "area": values[1], "owner": values[4], "title": values[14],
        "done_time": values[11] if values[11] else (values[17] if len(values) > 17 else ""),
        "archived_at": values[17] if len(values) > 17 else "",
    }


def parse(rows):
    with contextlib.redirect_stdout(io.StringIO()):
        return sync.build_completed_archive(rows)


def mixed_row(title="Synthetic mixed-layout task", stamp="2026-12-13 20:25"):
    values = row(ticket="", title=title,
                 memo="Evidence: https://example.invalid/synthetic", stamp=stamp,
                 legacy=True, deadline="2026-12-12 23:59")
    values[16], values[17] = "2026-12-13", ""
    return values


class ArchiveParserTests(unittest.TestCase):
    def test_payload_counts_only_explicit_completed_status(self):
        archive_done = mixed_row("Completed archive")
        archive_decision = row(title="Archived decision")
        archive_decision[5] = "결정 필요"
        archive_unconfirmed = row(title="Archived but not done")
        archive_unconfirmed[5] = ""
        queue_header = HEADER[:13] + ["마감", "제목·요청 요약", "비고", "티켓 번호"]
        queue_done = row(ticket="T-102", title="Completed in queue", legacy=True)
        queue_unfinished = row(ticket="T-103", title="Not yet completed", legacy=True)
        queue_unfinished[5] = "완료 예정"
        payload = sync.build_payload(
            [queue_header, queue_done, queue_unfinished], [],
            [HEADER, archive_done, archive_decision, archive_unconfirmed],
        )
        self.assertEqual(payload["done_total"], 2)
        self.assertEqual(payload["archive_decision_total"], 1)
        self.assertEqual({r["title"] for r in payload["done_recent"]},
                         {"Completed archive", "Completed in queue"})

    def test_mixed_ticketless_q_archive_date_keeps_title_and_date(self):
        rows = [mixed_row(f"Synthetic task {i}") for i in range(4)]
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            records, _ = sync.build_completed_archive([HEADER] + rows)
        self.assertEqual([r["title"] for r in records], [f"Synthetic task {i}" for i in range(4)])
        self.assertTrue(all(r["ticket"] == "" and r["archived_at"] == "2026-12-13"
                            and r["done_time"] == "2026-12-13 20:25" for r in records))
        self.assertIn("mixed=4", output.getvalue())
        self.assertIn("non_ticket_cells=0", output.getvalue())
        self.assertIn("date_titles=0", output.getvalue())

    def test_explicit_ticket_wins_and_missing_archive_date_is_not_invented(self):
        legacy = row(ticket="T-058", title="Synthetic with missing archive date", legacy=True)
        legacy[17] = ""
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            records, _ = sync.build_completed_archive([HEADER, legacy])
        self.assertEqual(records[0]["ticket"], "T-058")
        self.assertEqual(records[0]["archived_at"], "")
        self.assertEqual(records[0]["done_time"], "2026-12-12 10:00")
        self.assertIn("missing_archive_dates=1", output.getvalue())

    def test_current_date_title_or_decorated_ticket_is_not_guessed_as_hybrid(self):
        dated = row(title="2026-12-12 23:59", ticket="", memo="Actual memo")
        decorated = row(title="Synthetic topic", ticket="T-073 (owner)",
                        memo="https://example.invalid/memo")
        compact_id = row(title="2026-12-12 23:59", ticket="T-101", memo="Actual memo")
        records, _ = parse([HEADER, dated, decorated, compact_id])
        self.assertEqual([r["title"] for r in records],
                         ["2026-12-12 23:59", "Synthetic topic", "2026-12-12 23:59"])
        self.assertEqual([r["ticket"] for r in records], ["", "", "T-101"])

    def test_current_columns_and_blank_memo_are_preserved(self):
        records, _ = parse([HEADER, row(memo="")])
        self.assertEqual(records, [{
            "ticket": "T-101", "area": "test", "owner": "tester",
            "title": "Synthetic completed task", "done_time": "2026-12-12 10:00",
            "archived_at": "2026-12-12",
        }])

    def test_current_and_legacy_rows_can_coexist(self):
        current = row(ticket="T-101")
        legacy = row(ticket="T-102", title="Older task", legacy=True)
        records, _ = parse([HEADER, current, legacy])
        self.assertEqual([r["ticket"] for r in records], ["T-101", "T-102"])
        self.assertEqual(records[1]["title"], "Older task")
        self.assertEqual(records[1]["archived_at"], "2026-12-12")

    def test_ticketless_legacy_with_or_without_archive_date(self):
        dated = row(ticket="", title="Earlier recurring task", legacy=True)
        undated = row(ticket="", title="Undated recurring task", legacy=True)
        undated[17] = ""
        records, _ = parse([HEADER, dated, undated])
        self.assertEqual([r["title"] for r in records], ["Earlier recurring task", "Undated recurring task"])
        self.assertEqual([r["ticket"] for r in records], ["", ""])
        self.assertEqual(records[1]["done_time"], "2026-12-12 10:00")

    def test_legacy_with_blank_deadline_and_ticket_is_identified_by_archive_date(self):
        records, _ = parse([HEADER, row(ticket="", legacy=True, deadline="")])
        self.assertEqual(records[0]["title"], "Synthetic completed task")
        self.assertEqual(records[0]["ticket"], "")

    def test_ticketless_legacy_with_non_date_deadline_keeps_its_title(self):
        for deadline in ("상시", "미정"):
            with self.subTest(deadline=deadline):
                records, _ = parse([HEADER, row(ticket="", legacy=True, deadline=deadline)])
                self.assertEqual(records[0]["title"], "Synthetic completed task")
                self.assertEqual(records[0]["ticket"], "")
                self.assertEqual(records[0]["archived_at"], "2026-12-12")

    def test_ticketless_current_with_extra_r_date_still_uses_header(self):
        current = row(ticket="", title="Current title with no archive date")
        current[16] = ""
        current.append("2026-12-12 11:00")
        records, _ = parse([HEADER, current])
        self.assertEqual(records[0]["title"], "Current title with no archive date")
        self.assertEqual(records[0]["ticket"], "")
        self.assertEqual(records[0]["archived_at"], "")

    def test_current_id_wins_over_extra_date_in_r(self):
        current = row(ticket="T-103") + ["2026-12-12 11:00"]
        records, _ = parse([HEADER, current])
        self.assertEqual(records[0]["ticket"], "T-103")
        self.assertEqual(records[0]["title"], "Synthetic completed task")
        self.assertEqual(records[0]["archived_at"], "2026-12-12")

    def test_date_or_placeholder_never_becomes_ticket(self):
        records, _ = parse([HEADER, row(ticket="2026-12-12"), row(ticket="미발급")])
        self.assertEqual([r["ticket"] for r in records], ["", ""])
        self.assertTrue(all(r["title"] == "Synthetic completed task" for r in records))

    def test_missing_final_time_falls_back_to_correct_archive_cell(self):
        current = row(stamp=None)
        legacy = row(ticket="T-104", stamp="", legacy=True)
        records, _ = parse([HEADER, current, legacy])
        self.assertEqual([r["done_time"] for r in records], ["2026-12-12", "2026-12-12"])

    def test_actual_header_allows_reordered_columns_and_notice_rows(self):
        header = ["실행 담당", "티켓 번호", "보관일", "제목·요청 요약", "영역", "최종 완료 시각", "상태"]
        records, _ = parse([["Archive notes"], header, ["tester", "T-105", "2026-12-12", "Reordered task", "test", "", "완료"]])
        self.assertEqual(records[0]["ticket"], "T-105")
        self.assertEqual(records[0]["title"], "Reordered task")
        self.assertEqual(records[0]["done_time"], "2026-12-12")

    def test_legacy_header_can_also_contain_current_rows(self):
        legacy_header = HEADER[:13] + ["마감 기한"] + HEADER[13:]
        records, _ = parse([legacy_header, row(ticket="T-106"), row(ticket="T-107", legacy=True)])
        self.assertEqual([r["ticket"] for r in records], ["T-106", "T-107"])

    def test_empty_rows_are_empty_but_unknown_headers_fail_closed(self):
        self.assertEqual(parse([]), ([], {}))
        self.assertEqual(parse([[], [None, ""]]), ([], {}))
        with self.assertRaisesRegex(ValueError, "header"):
            parse([["Unexpected columns"], ["Some work"]])

    def test_payload_retains_total_and_recent_limit_with_correct_identities(self):
        rows = [row(ticket=f"T-{i:03d}", title=f"Task {i}", memo="") for i in range(20)]
        with contextlib.redirect_stdout(io.StringIO()):
            payload = sync.build_payload([], [], [HEADER] + rows)
        self.assertEqual(payload["done_total"], 20)
        self.assertEqual(len(payload["done_recent"]), 15)
        self.assertEqual(payload["done_recent"][0]["ticket"], "T-019")
        self.assertEqual(payload["done_recent"][-1]["ticket"], "T-005")
        self.assertEqual(payload["done_by_owner"], {"tester": 20})

    def test_done_by_owner_counts_full_archive_beyond_recent_window(self):
        rows = []
        for i in range(20):
            record = row(ticket=f"T-{i:03d}", title=f"Task {i}", memo="")
            record[4] = ["미유", "미카", "아카네", "미유"][i % 4]
            rows.append(record)
        with contextlib.redirect_stdout(io.StringIO()):
            payload = sync.build_payload([], [], [HEADER] + rows)
        self.assertEqual(len(payload["done_recent"]), 15)
        self.assertEqual(payload["done_by_owner"], {"미유": 10, "미카": 5, "아카네": 5})


class NotificationMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.index = Path(self.temp.name) / "index.html"
        self.enc_asset = Path(self.temp.name) / "assets" / "office-enc.js"
        self.state = Path(self.temp.name) / "state.json"
        self.pin = "synthetic-test-pin"
        for target, value in [("INDEX_HTML", str(self.index)), ("ENC_JS_FILE", str(self.enc_asset)), ("STATE_FILE", str(self.state))]:
            p = patch.object(sync, target, value)
            p.start()
            self.addCleanup(p.stop)
        no_network = patch("urllib.request.urlopen", side_effect=AssertionError("Network disabled in tests"))
        no_network.start()
        self.addCleanup(no_network.stop)

    def snapshot(self, records):
        enc = sync.encrypt_payload({"done_recent": records}, self.pin)
        self.index.write_text("const ENC = " + json.dumps(enc) + ";", encoding="utf-8")

    def run_notifications(self, source_rows, previous_state):
        records, aliases = parse([HEADER] + source_rows)
        self.state.write_text(json.dumps(previous_state), encoding="utf-8")
        payload = {"done_recent": records, "tickets": []}
        output = io.StringIO()
        with patch.dict(os.environ, {"NTFY_TOPIC": "synthetic-topic"}), patch.object(sync, "send_ntfy") as notify, contextlib.redirect_stdout(output):
            sync.check_and_notify(payload, aliases, self.pin)
        self.logs = output.getvalue()
        return notify, json.loads(self.state.read_text(encoding="utf-8"))

    def test_v2_mixed_layout_migrates_only_unique_exact_prior_record(self):
        existing = mixed_row("Synthetic corrected title")
        prior = dict(ticket="", area="test", owner="tester", title="2026-12-12 23:59",
                     done_time="2026-12-13 20:25", archived_at="2026-12-13")
        self.snapshot([prior])
        notify, state = self.run_notifications([existing], {
            "done": [prior["title"]], "dec": [], "done_identity_version": 2,
        })
        notify.assert_not_called()
        self.assertEqual(state["done"], ["Synthetic corrected title"])
        self.assertEqual(state["archive_layout_version"], 3)

    def test_v2_ambiguous_mixed_layout_does_not_hide_new_work(self):
        first, second = mixed_row("Synthetic corrected one"), mixed_row("Synthetic corrected two")
        prior = dict(ticket="", area="test", owner="tester", title="2026-12-12 23:59",
                     done_time="2026-12-13 20:25", archived_at="2026-12-13")
        self.snapshot([prior])
        notify, state = self.run_notifications([first, second], {
            "done": [prior["title"]], "dec": [], "done_identity_version": 2,
        })
        notify.assert_called_once()
        self.assertIn("Synthetic corrected one", notify.call_args.args[2])
        self.assertIn("Synthetic corrected two", notify.call_args.args[2])
        self.assertEqual(state["archive_layout_version"], 3)

    def test_only_exact_published_record_is_migrated_on_shared_date(self):
        existing = row(ticket="T-201", memo="Existing evidence")
        new = row(ticket="T-202", memo="New evidence")
        self.snapshot([old_record(existing)])
        notify, state = self.run_notifications([existing, new], {
            "done": ["2026-12-12"], "dec": [], "re3h": [{"test": True}],
        })
        notify.assert_called_once()
        message = notify.call_args.args[2]
        self.assertIn("T-202", message)
        self.assertNotIn("T-201", message)
        self.assertEqual(state["done"], ["T-201", "T-202"])
        self.assertEqual(state["done_identity_version"], 2)
        self.assertEqual(state["re3h"], [{"test": True}])

    def test_snapshot_without_seen_state_key_does_not_suppress_notification(self):
        existing = row(ticket="T-203")
        self.snapshot([old_record(existing)])
        notify, _ = self.run_notifications([existing], {"done": ["different-key"], "dec": []})
        notify.assert_called_once()
        self.assertIn("T-203", notify.call_args.args[2])

    def test_ticketless_record_migrates_by_corrected_title(self):
        existing = row(ticket="", title="Recurring task without ID")
        self.snapshot([old_record(existing)])
        notify, state = self.run_notifications([existing], {"done": ["2026-12-12"], "dec": []})
        notify.assert_not_called()
        self.assertEqual(state["done"], ["Recurring task without ID"])

    def test_ambiguous_old_fingerprint_does_not_hide_new_id(self):
        first = row(ticket="T-204")
        second = row(ticket="T-205")
        self.snapshot([old_record(first)])
        notify, _ = self.run_notifications([first, second], {"done": ["2026-12-12"], "dec": []})
        notify.assert_called_once()
        self.assertIn("T-204", notify.call_args.args[2])
        self.assertIn("T-205", notify.call_args.args[2])

    def test_migrated_state_uses_normal_id_dedup_without_decryption(self):
        existing = row(ticket="T-206")
        self.index.write_text("no readable snapshot", encoding="utf-8")
        notify, _ = self.run_notifications([existing], {
            "done": ["T-206"], "dec": [], "done_identity_version": 2,
        })
        notify.assert_not_called()

    def test_unreadable_snapshot_keeps_new_notification_and_logs_no_sensitive_text(self):
        existing = row(ticket="T-207")
        self.index.write_text("const ENC = {};", encoding="utf-8")
        notify, _ = self.run_notifications([existing], {"done": ["2026-12-12"], "dec": []})
        notify.assert_called_once()
        self.assertIn("T-207", notify.call_args.args[2])
        self.assertIn("DONE_IDENTITY_MIGRATION unavailable", self.logs)
        self.assertNotIn(self.pin, self.logs)
        self.assertNotIn("Synthetic evidence", self.logs)


if __name__ == "__main__":
    unittest.main()
