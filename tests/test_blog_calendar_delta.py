"""Offline checks for Nook calendar no-op/delta writes; no real Sheets or iCal."""
import sys
from pathlib import Path
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sync_blog_calendar import plan_sheet_update, parse_ics, empty_source_unblocks, verify_calendar_write

class CalendarDeltaTests(unittest.TestCase):
    def test_unchanged_rows_do_not_write_data(self):
        desired = [["room", "date", "blocked"], ["702", "2026-12-14", 0],
                   ["805", "2026-12-14", 1], ["", "", ""]]
        current = [["room", "date", "blocked"], ["702", "2026-12-14", "0"],
                   ["805", "2026-12-14", 1]]
        self.assertEqual(plan_sheet_update(desired, current), ("unchanged", [], 0))

    def test_only_changed_contiguous_rows_are_written(self):
        desired = [["room", "date", "blocked"], ["702", "2026-12-14", 1],
                   ["702", "2026-12-15", 1], ["805", "2026-12-14", 0], ["", "", ""]]
        current = [["room", "date", "blocked"], ["702", "2026-12-14", 0],
                   ["702", "2026-12-15", 0], ["805", "2026-12-14", 0]]
        self.assertEqual(plan_sheet_update(desired, current), ("delta", [(1, 3)], 2))

    def test_clearing_stale_cells_is_a_real_change(self):
        self.assertEqual(plan_sheet_update([["", "", ""]], [["805", "old-date", 1]]),
                         ("delta", [(0, 1)], 1))

    def test_large_change_is_one_full_replacement(self):
        wanted = [["702", f"2026-12-{i:02d}", 0] for i in range(1, 10)]
        self.assertEqual(plan_sheet_update(wanted, [], full_threshold=3),
                         ("full", [(0, 9)], 9))

    def test_fragmented_change_falls_back_to_full(self):
        wanted = [[str(i), "2026-12-14", 0] for i in range(8)]
        current = [r if i % 2 else ["old", "2026-12-14", 1]
                   for i, r in enumerate(wanted)]
        self.assertEqual(plan_sheet_update(wanted, current, span_threshold=2),
                         ("full", [(0, 8)], 4))

class ICalQualityTests(unittest.TestCase):
    def test_unparsable_event_is_not_mistaken_for_an_available_day(self):
        raw = "BEGIN:VEVENT\nSUMMARY:blocked\nEND:VEVENT"
        with self.assertRaisesRegex(ValueError, "parsable start"):
            parse_ics(raw)

    def test_incomplete_event_is_not_mistaken_for_available(self):
        with self.assertRaisesRegex(ValueError, "unfinished"):
            parse_ics("BEGIN:VEVENT\nDTSTART;VALUE=DATE:20261216")

    def test_valid_event_keeps_checkout_exclusive(self):
        raw = "BEGIN:VEVENT\nDTSTART;VALUE=DATE:20261216\nDTEND;VALUE=DATE:20261218\nEND:VEVENT"
        self.assertEqual([(start.isoformat(), end.isoformat())
                          for start, end in parse_ics(raw)],
                         [("2026-12-16", "2026-12-18")])

    def test_unsafe_empty_source_cannot_open_old_booked_rooms(self):
        import datetime
        old = [["room", "date", "blocked"], ["terrace", "2026-12-16", 1],
               ["paper", "2026-12-16", 1], ["terrace", "2026-12-17", 2]]
        new = [["room", "date", "blocked"], ["terrace", "2026-12-16", 0],
               ["paper", "2026-12-16", 0], ["terrace", "2026-12-17", 0]]
        self.assertEqual(empty_source_unblocks(new, old, {"terrace"},
                                               datetime.date(2026, 12, 14)), 2)
        self.assertEqual(empty_source_unblocks(new, old, {"other"},
                                               datetime.date(2026, 12, 14)), 0)

    def test_malformed_explicit_end_cannot_create_false_vacancy(self):
        raw = "BEGIN:VEVENT\nDTSTART;VALUE=DATE:20261214\nDTEND;VALUE=DATE:corrupt\nEND:VEVENT"
        with self.assertRaisesRegex(ValueError, "malformed end"):
            parse_ics(raw)

    def test_reverse_booking_interval_is_rejected(self):
        raw = "BEGIN:VEVENT\nDTSTART;VALUE=DATE:20261220\nDTEND;VALUE=DATE:20261219\nEND:VEVENT"
        with self.assertRaisesRegex(ValueError, "ends before"):
            parse_ics(raw)

    def test_zero_length_date_only_booking_is_rejected(self):
        raw = "BEGIN:VEVENT\nDTSTART;VALUE=DATE:20261220\nDTEND;VALUE=DATE:20261220\nEND:VEVENT"
        with self.assertRaisesRegex(ValueError, "zero or negative"):
            parse_ics(raw)

    def test_same_day_timed_block_remains_one_day(self):
        raw = "BEGIN:VEVENT\nDTSTART;TZID=Asia/Tokyo:20261220T100000\nDTEND;TZID=Asia/Tokyo:20261220T180000\nEND:VEVENT"
        spans = parse_ics(raw)
        self.assertEqual([(a.isoformat(),b.isoformat()) for a,b in spans],
                         [("2026-12-20","2026-12-21")])

    def test_date_only_event_without_end_remains_one_day(self):
        raw = "BEGIN:VEVENT\nDTSTART;VALUE=DATE:20261220\nEND:VEVENT"
        self.assertEqual(parse_ics(raw)[0][1].isoformat(), "2026-12-21")

    def test_description_cannot_substitute_for_missing_start(self):
        raw = "BEGIN:VEVENT\nDESCRIPTION:label DTSTART;VALUE=DATE:20261220\nEND:VEVENT"
        with self.assertRaisesRegex(ValueError, "parsable start"):
            parse_ics(raw)

    def test_past_days_do_not_raise_false_alarm(self):
        import datetime
        old = [["terrace", "2026-12-12", 1]]
        new = [["terrace", "2026-12-12", 0]]
        self.assertEqual(empty_source_unblocks(new, old, {"terrace"},
                                               datetime.date(2026, 12, 14)), 0)

class CalendarReadbackTests(unittest.TestCase):
    def test_matching_readback_is_confirmed(self):
        from unittest.mock import patch
        wanted = [["room", "date", "blocked"], ["702", "2026-12-15", 1]]
        with patch("sync_blog_calendar.sheets_get", return_value=wanted) as read:
            self.assertTrue(verify_calendar_write("token", "sheet", "시트1", wanted))
        read.assert_called_once_with("token", "sheet", "시트1!A1:C2")

    def test_partial_readback_must_retry_instead_of_claiming_success(self):
        from unittest.mock import patch
        wanted = [["room", "date", "blocked"], ["702", "2026-12-15", 1]]
        actual = [["room", "date", "blocked"], ["702", "2026-12-15", 0]]
        with patch("sync_blog_calendar.sheets_get", return_value=actual):
            with self.assertRaisesRegex(RuntimeError, "differs in 1 rows"):
                verify_calendar_write("token", "sheet", "시트1", wanted)

    def test_missing_readback_is_not_success(self):
        from unittest.mock import patch
        with patch("sync_blog_calendar.sheets_get", side_effect=OSError("offline")):
            with self.assertRaises(OSError):
                verify_calendar_write("token", "sheet", "시트1", [["", "", ""]])


class CalendarRunHealthTests(unittest.TestCase):
    def test_no_credentials_never_claims_verified(self):
        from unittest.mock import patch
        import sync_blog_calendar as cal
        with patch.dict("os.environ", {"GOOGLE_SA_JSON": ""}, clear=True):
            rc = cal.main()
        self.assertEqual(rc, 2)
        self.assertEqual(cal.LAST_RESULT["status"], "failed")
        self.assertFalse(cal.LAST_RESULT["verified"])

    def test_gate_skip_is_not_freshly_verified(self):
        import json
        import tempfile
        import datetime
        from pathlib import Path
        from unittest.mock import patch
        import sync_blog_calendar as cal
        now = datetime.datetime.now(cal.JST)
        gate = (now.astimezone(datetime.timezone.utc) -
                datetime.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with patch.dict("os.environ",
                        {"GOOGLE_SA_JSON": '{"client_email":"test"}', "GATE_MINUTES":"25"}), \
             patch.object(cal, "get_token", return_value="fake"), \
             patch.object(cal, "read_last_write", return_value=gate):
            rc = cal.main()
        self.assertEqual(rc, 0)
        self.assertEqual(cal.LAST_RESULT["status"], "deferred")
        self.assertFalse(cal.LAST_RESULT["verified"])
        self.assertGreater(cal.LAST_RESULT["age_minutes"], 0)

if __name__ == "__main__":
    unittest.main()
