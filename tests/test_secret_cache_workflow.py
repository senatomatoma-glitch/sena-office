"""Secret cached collection survives a publish-only failure (no network)."""
from pathlib import Path
import re
import unittest

WORKFLOW = (Path(__file__).resolve().parents[1] /
            ".github/workflows/secret-sync.yml")

class SecretCacheWorkflowTests(unittest.TestCase):
    def sections(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        restore = source.split("      - name: Restore encrypted collection cache\n",1)[1]
        restore = restore.split("      - name: Collect and compare secret data\n",1)[0]
        save = source.split("      - name: Save encrypted collection cache\n",1)[1]
        return restore, save

    def test_successful_collection_cache_not_lost_on_publish_failure(self):
        _, save = self.sections()
        self.assertIn("!cancelled()", save)
        self.assertIn("steps.collect.outcome == 'success'", save)
        self.assertIn("steps.collect.outputs.cache_saved == 'true'", save)
        self.assertIn("steps.cache-config.outputs.enabled == 'true'", save)
        self.assertNotIn("if: success()", save)
        self.assertIn("path: work/secret_sync_cache.enc.json", save)

    def test_same_unique_encrypted_cache_key_for_restore_and_save(self):
        restore, save = self.sections()
        def key(block):
            found = re.search(r"(?m)^          key: (.+)$", block)
            self.assertIsNotNone(found)
            return found.group(1)
        self.assertEqual(key(restore),key(save))
        self.assertIn("secret-sync-v2-",key(save))
        self.assertIn("${{ github.run_id }}",key(save))
        self.assertIn("${{ github.run_attempt }}",key(save))
        self.assertIn("actions/cache/save@v4",save)

    def test_invalid_or_cancelled_collection_does_not_save_cache(self):
        _, save = self.sections()
        self.assertIn("steps.collect.outcome == 'success'",save)
        self.assertIn("!cancelled()",save)
        self.assertIn("continue-on-error: true",save)

if __name__ == "__main__":
    unittest.main()
