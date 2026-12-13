"""Offline regression tests for inline-to-external encrypted Office migration."""
import json
import sys
from pathlib import Path
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from office_bundle import (bundle_html, extract_published_envelope,
                           is_split_ready, render_ciphertext)

SAMPLE = '<html>\n<script>\nconst ENC = {"s":"salt","i":"iv","c":"encrypted"};\n' \
         'const LAST_CHECKED = "old";\nfunction open() { return ENC.c; }\n</script>\n</html>'

class BundleTests(unittest.TestCase):
    def test_initial_migration_moves_cipher_out_and_keeps_script_order(self):
        html = bundle_html(SAMPLE, "abcd1234", "2026-12-14 01:00 JST")
        self.assertNotIn('"encrypted"', html)
        self.assertNotIn('const ENC = {"', html)
        self.assertIn('<script src="assets/office-enc.js?v=abcd1234"></script>\n<script>\nconst ENC = window.MINT_OFFICE_ENC;', html)
        self.assertIn('const LAST_CHECKED = "2026-12-14 01:00 JST"', html)

    def test_subsequent_data_version_changes_only_one_reference(self):
        old = bundle_html(SAMPLE, "aa11", "old")
        new = bundle_html(old, "bb22", "new")
        self.assertEqual(new.count("assets/office-enc.js"), 1)
        self.assertNotIn("v=aa11", new)
        self.assertIn("v=bb22", new)
        self.assertIn("function open()", new)

    def test_migration_fallback_and_new_file_round_trip(self):
        with tempfile.TemporaryDirectory() as root:
            html_path = Path(root) / "index.html"
            asset_path = Path(root) / "assets/office-enc.js"
            html_path.write_text(SAMPLE)
            self.assertFalse(is_split_ready(asset_path, html_path))
            self.assertEqual(extract_published_envelope(asset_path, html_path)["c"], "encrypted")
            asset_path.parent.mkdir()
            asset_path.write_text(render_ciphertext({"s": "next", "i": "iv", "c": "replacement"}))
            html_path.write_text(bundle_html(SAMPLE, "aabb", "2026-12-14 01:00 JST"))
            self.assertTrue(is_split_ready(asset_path, html_path))
            self.assertEqual(extract_published_envelope(asset_path, html_path)["c"], "replacement")

    def test_missing_markers_fail_before_publishing(self):
        for page in ["unrelated", '<script>const ENC = {};</script>']:
            with self.assertRaises(ValueError):
                bundle_html(page, "aa11", "now")
