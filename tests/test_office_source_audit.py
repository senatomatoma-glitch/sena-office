"""Offline source and recovery checks. Nothing here needs real credentials."""
from copy import deepcopy
from contextlib import redirect_stdout
from io import StringIO
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from test_office_efficiency import CORE_ROWS
from test_archive_parser import HEADER, mixed_row, row
import run_office_sync as sync
from office_source_audit import (archive_projection, core_row_counts, read_core_batch,
                                 CORE_RANGES, IncompleteBatch)


class ArchiveAuditTests(unittest.TestCase):
    def test_formats_and_full_history_independent_of_publisher(self):
        rows = deepcopy(CORE_ROWS)
        decision = row(ticket="T-901")
        decision[5] = "결정 필요"
        rows[2] = [HEADER, mixed_row(), row(legacy=True), decision] + [
            row(ticket=f"T-{n}", title=f"Example {n}") for n in range(20)]
        records = []
        payload = sync.build_payload(*rows, archive_records=records)
        self.assertEqual(len(records), 22)
        self.assertEqual(payload["archive_decision_total"], 1)
        with patch.object(sync, "build_completed_archive", side_effect=AssertionError("shared parser")):
            sync.validate_core_projection(*rows, payload, archive_records=records)
            records[0]["title"] = "Corrupted outside visible 15"
            with self.assertRaisesRegex(RuntimeError, "archive_records"):
                sync.validate_core_projection(*rows, payload, archive_records=records)

    def test_compact_legacy_and_mixed_without_tickets(self):
        archive = [HEADER, row(ticket=""), row(ticket="", legacy=True, deadline="미정"),
                   row(legacy=True, deadline=""), mixed_row(), row(ticket="decorated ID")]
        archive[-1].append("2026-12-20")
        records, decisions = archive_projection(archive)
        self.assertEqual([x["ticket"] for x in records], ["", "", "T-101", "", ""])
        self.assertEqual(records[3]["title"], "Synthetic mixed-layout task")
        self.assertEqual(decisions, 0)
        self.assertEqual(records, sync.build_completed_archive(archive)[0])

    def test_ambiguous_cells_and_missing_title_are_not_silently_lost(self):
        ambiguous = row()
        ambiguous[16] = "T-11"
        for invalid in (ambiguous, row(title="")):
            with self.assertRaisesRegex(RuntimeError, "OFFICE_PROJECTION_MISMATCH"):
                archive_projection([HEADER, invalid])
        source = deepcopy(CORE_ROWS)
        source[0].append(row(legacy=True, title="")[:17])
        with self.assertRaisesRegex(RuntimeError, "queue_missing_title"):
            sync.validate_core_projection(*source, sync.build_payload(*source))

    def test_briefing_body_and_first_duplicate_outside_latest_opinions(self):
        source = deepcopy(CORE_ROWS)
        source[1] += [["2026. 12. 17", "[CEO 브리핑] sample", "", "longer example", "", "", "abc"],
                      ["2026-12-17", "[CEO 브리핑] sample", "", "", "", "", "second"]]
        source[1] += [["", "ordinary"] for _ in range(20)]
        p = sync.build_payload(*source)
        sync.validate_core_projection(*source, p)
        self.assertEqual(p["ceo_briefings"][0]["body"], "longer example")
        p["ceo_briefings"][0]["body"] = "wrong"
        with self.assertRaisesRegex(RuntimeError, "briefings"):
            sync.validate_core_projection(*source, p)


class CoreReadTests(unittest.TestCase):
    def test_malformed_then_valid_recovers_consistent_batch_once(self):
        valid = {"valueRanges": [{"values": rows} for rows in CORE_ROWS]}
        for first in (None, {}, {"valueRanges": [None] * 4}, {"valueRanges": [{}, {}]},
                      {"valueRanges": [{"values": [None]}] * 4}, {"valueRanges": [{}] * 4}):
            with patch.object(sync, "_sheets_get", side_effect=[first, valid]) as fetch:
                self.assertEqual(read_core_batch("synthetic", sync.fetch_ranges, {}), CORE_ROWS)
                self.assertEqual(fetch.call_count, 2)

    def test_header_only_history_never_replaces_previous(self):
        fetch = Mock(return_value=CORE_ROWS)
        previous = {"done_total": 19}
        with self.assertRaisesRegex(IncompleteBatch, "EMPTY_HISTORY"):
            read_core_batch("synthetic", fetch, previous)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(previous, {"done_total": 19})

    def test_confirmed_removal_and_recovered_missing_row(self):
        full = deepcopy(CORE_ROWS)
        full[0] += [row(legacy=True)[:17], row(legacy=True)[:17]]
        shorter = deepcopy(full)
        shorter[0][1] = []
        prev = {"_core_row_counts": core_row_counts(full)}
        for second in (full, shorter):
            fetch = Mock(side_effect=[shorter, second])
            self.assertIs(read_core_batch("s", fetch, prev), second)
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(fetch.call_args.args[1], list(CORE_RANGES))
        with self.assertRaisesRegex(IncompleteBatch, "UNCONFIRMED_REDUCTION"):
            read_core_batch("s", Mock(side_effect=[shorter, CORE_ROWS]), prev)

    def test_transport_failures_do_not_multiply_or_disclose_values(self):
        for status in (403, 429, 503):
            fetch = Mock(side_effect=HTTPError("https://example.invalid", status, "private", {}, None))
            with redirect_stdout(StringIO()) as log, self.assertRaises(HTTPError):
                read_core_batch("s", fetch, {})
            self.assertEqual(fetch.call_count, 1)
            self.assertNotIn("private", log.getvalue())


if __name__ == "__main__":
    unittest.main()
