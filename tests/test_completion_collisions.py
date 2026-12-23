"""Repeated ticket numbers and notification migration, no external sends."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_office_sync as office


class CompletionCollisions(unittest.TestCase):
    first = dict(ticket="T-111", area="A", title="Sample audit", archived_at="2026-01-03")
    second = dict(ticket="T-111", area="B", title="Sample review", archived_at="2026-01-04")

    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name, "state.json")
        self.path.write_text('{"done": [], "dec": []}')
        self.enterContext(patch.object(office, "STATE_FILE", str(self.path)))
        self.enterContext(patch.dict(os.environ, {"NTFY_TOPIC": "fixture"}))
        self.send = self.enterContext(patch.object(office, "send_ntfy", return_value=True))

    def step(self, *rows):
        office.check_and_notify({"done_recent": list(rows)})
        return json.loads(self.path.read_text())

    def test_distinct_titles_same_ticket_and_same_day(self):
        other = dict(self.first, title="Sample review")
        self.step(self.first, other, dict(self.first, title="Sample  audit"))
        self.assertIn("2건", self.send.call_args.args[1])
        self.step(other, self.first)
        self.send.assert_called_once()
        self.assertNotIn("Sample", self.path.read_text())

    def test_old_ticket_no_replay_including_after_rotation(self):
        self.path.write_text('{"done": ["T-111"], "dec": []}')
        self.step(self.first)
        self.send.assert_not_called()
        self.step()
        self.step(self.second)
        self.send.assert_called_once()
        self.assertIn("Sample review", self.send.call_args.args[2])
        self.step(self.first)
        self.send.assert_called_once()

    def test_failed_delivery_remains_retryable(self):
        self.step(self.first)
        self.send.return_value = False
        state = self.step(self.first, self.second)
        self.assertTrue(state["notification_pending"])
        self.send.return_value = True
        self.assertFalse(self.step(self.second)["notification_pending"])
        self.step(self.second)
        self.assertEqual(self.send.call_count, 3)
