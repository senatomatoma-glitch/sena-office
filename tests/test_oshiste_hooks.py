"""오시스테 훅(sync_board / sync_idol_stay / sync_shop) 실패 가시화 테스트.

실제 시트나 네트워크는 쓰지 않는다. 훅이 rc≠0 을 반환할 때 조용히 삼키지 않고
OSHISTE_HOOK_FAILURE / OSHISTE_SYNC_FAILED 로그·워크플로 요약·경고 주석으로
남기는지, 정상 동기화는 막지 않는지 확인한다.
"""
import contextlib
import io
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import run_office_sync as ros  # noqa: E402


class OshisteHookVisibilityTests(unittest.TestCase):
    def setUp(self):
        ros.OSHISTE_HOOK_FAILURES.clear()
        self.addCleanup(ros.OSHISTE_HOOK_FAILURES.clear)

    def _run_with_rc(self, hook_name, module_name, rc):
        fake = types.SimpleNamespace(main=lambda argv=None: rc)
        buf = io.StringIO()
        with mock.patch.dict(sys.modules, {module_name: fake}), contextlib.redirect_stdout(buf):
            result = getattr(ros, hook_name)()
        return result, buf.getvalue()

    def test_failed_hooks_are_recorded_per_hook(self):
        for hook, module, rc in (
            ("_run_board_sync", "sync_board", 2),
            ("_run_idol_stay_sync", "sync_idol_stay", 2),
            ("_run_shop_sync", "sync_shop", 3),
        ):
            result, out = self._run_with_rc(hook, module, rc)
            self.assertEqual(result, rc)
            self.assertIn("OSHISTE_HOOK_FAILURE", out)
        self.assertEqual([f["hook"] for f in ros.OSHISTE_HOOK_FAILURES],
                         ["board", "idol_stay", "shop"])
        self.assertEqual([f["rc"] for f in ros.OSHISTE_HOOK_FAILURES], [2, 2, 3])

    def test_success_is_not_a_failure(self):
        result, out = self._run_with_rc("_run_board_sync", "sync_board", 0)
        self.assertEqual(result, 0)
        self.assertEqual(ros.OSHISTE_HOOK_FAILURES, [])
        self.assertNotIn("OSHISTE_HOOK_FAILURE", out)

    def test_report_writes_warning_and_step_summary_without_stopping_publish(self):
        ros._record_oshiste_hook("board", 2)
        ros._record_oshiste_hook("shop", 3, "boom")
        with tempfile.TemporaryDirectory() as tmp:
            summary = Path(tmp) / "summary.md"
            buf = io.StringIO()
            with mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(summary)}), \
                    contextlib.redirect_stdout(buf):
                ros._report_oshiste_hook_failures()  # 기본은 예외 없이 계속
            out = buf.getvalue()
            self.assertIn("OSHISTE_SYNC_FAILED", out)
            self.assertIn("::warning", out)
            text = summary.read_text(encoding="utf-8")
            self.assertIn("board", text)
            self.assertIn("shop", text)
            self.assertIn("boom", text)

    def test_ok_report_says_all_ok(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            ros._report_oshiste_hook_failures()
        self.assertIn("OSHISTE_HOOKS all_ok", buf.getvalue())

    def test_strict_mode_exits_nonzero_when_requested(self):
        ros._record_oshiste_hook("board", 2)
        with mock.patch.dict(os.environ, {"OSHISTE_HOOKS_STRICT": "1"}):
            with self.assertRaises(SystemExit) as ctx, contextlib.redirect_stdout(io.StringIO()):
                ros._report_oshiste_hook_failures()
        self.assertEqual(ctx.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
