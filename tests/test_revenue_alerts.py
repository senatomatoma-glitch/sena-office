"""사업부별 매출 변동 알림: 정본 값 계산·상태 파일·조용한 규칙(오프라인)."""
import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_office_sync as sync


JST = timezone(timedelta(hours=9))
NOW = datetime(2026, 12, 16, 16, 0, tzinfo=JST)


def sample_payload():
    return {
        "updated": "2026-12-16 15:00 JST",
        "today": "2026-12-16",
        "real_estate": {
            "cur_block": {"month": "26/12", "rev_cases": 24, "revenue": 2431350},
        },
        "airbnb_board": {
            "ok": True,
            "months": [
                {"key": "2026-11", "role": "전달", "has_rev": True, "total": 1102134},
                {"key": "2026-12", "role": "당월", "has_rev": True, "total": 1113540},
            ],
        },
        "cleaning_revenue": {
            "ok": True,
            "days": [
                # 정산월(11/25~12/24) 밖 — 제외
                {"d": "2026-11-24", "s": 999999, "f": 0, "o": 0},
                # 확정·예상 모두 포함
                {"d": "2026-11-25", "s": 100000, "f": 0, "o": 0},
                {"d": "2026-12-10", "s": 50000.4, "f": 20000, "o": 0},
                # 오늘 이후(미래 배정) — 예상에는 포함, 확정에는 제외
                {"d": "2026-12-20", "s": 80000, "f": 0, "o": 5000},
                # 정산월 밖(12/25) — 제외
                {"d": "2026-12-25", "s": 777777, "f": 0, "o": 0},
            ],
        },
        "cleaning_pay": {
            "transport": [
                {"d": "2026-12-10", "a": 1200},
                {"d": "2026-12-20", "a": 800},
                {"d": "2026-12-30", "a": 4444},
            ],
        },
        "homecare_board": {
            "ok": True,
            "months": [
                {"key": "2026/11", "benefit": 1023116,
                 "deposit": {"date": "2027-02-14", "amount": None, "status": "입금 전"}, "count": 8},
                {"key": "2026/09", "benefit": 1363623,
                 "deposit": {"date": "2026-12-14", "amount": 1561442, "status": "입금 완료"}, "count": 10},
            ],
            "deposit_basis": {"month": "2026-12", "key": "2026/09", "source": "pay_due"},
        },
    }


class RevenueComputationTests(unittest.TestCase):
    def test_card_canonical_values(self):
        values = sync.compute_business_revenues(sample_payload(), NOW)
        self.assertEqual(values["부동산"]["value"], 2431350)
        self.assertEqual(values["부동산"]["period"], "26/12")
        self.assertEqual(values["숙박"]["value"], 1113540)
        self.assertEqual(values["숙박"]["period"], "2026-12")
        # 청소 확정 = 11/25~오늘까지 shiwa만: 100,000 + 50,000.4 + 교통 1,200 = 151,200.4 → 151,200
        # (safe f 20,000 과 미래 OOKINI o 5,000 은 합계 제외 — 2026-12-30)
        self.assertEqual(values["청소"]["value"], 151200)
        self.assertEqual(values["청소"]["period"], "2026-11-25~2026-12-24")
        self.assertEqual(values["개호"]["value"], 1561442)
        self.assertEqual(values["개호"]["period"], "2026/09")
        self.assertTrue(all(values[k]["ok"] for k in sync.REVENUE_BUSINESSES))

    def test_cleaning_expected_uses_future_scheduled_days_but_confirmed_does_not(self):
        payload = sample_payload()
        view = sync._clean_revenue_view(payload, NOW)
        # 예상 = 확정분(151,200.4) + 미래 12/20 shiwa 80,000 + 교통 800 = 232,000.4 → 232,000
        # (12/20 OOKINI o 5,000 은 합계 제외)
        self.assertEqual(round(view["exp_total"]), 232000)
        self.assertTrue(view["has"])

    def test_cleaning_view_counts_only_shiwa_not_safe_or_ookini(self):
        payload = sample_payload()
        # safe·OOKINI만 있고 shiwa 가 없는 날은 합계에 0으로 들어간다
        payload["cleaning_revenue"]["days"].append({"d": "2026-12-11", "s": 0, "f": 99999, "o": 88888})
        payload["cleaning_pay"]["transport"].append({"d": "2026-12-11", "a": 0})
        view = sync._clean_revenue_view(payload, NOW)
        self.assertEqual(round(view["conf_total"]), 151200)
        self.assertEqual(round(view["exp_total"]), 232000)
        # shiwa(s·교통비)만 있는 기간은 has=True
        only_shiwa = {"today": "2026-12-16", "cleaning_revenue": {"days": [{"d": "2026-12-10", "s": 1000, "f": 5000, "o": 7000}]}}
        self.assertTrue(sync._clean_revenue_view(only_shiwa, NOW)["has"])
        # safe·OOKINI 만 있는 기간은 has=False → 집계 전/기록 없음
        only_other = {"today": "2026-12-16", "cleaning_revenue": {"days": [{"d": "2026-12-10", "s": 0, "f": 5000, "o": 7000}]}}
        self.assertFalse(sync._clean_revenue_view(only_other, NOW)["has"])

    def test_failure_states_are_not_zero_values(self):
        payload = sample_payload()
        payload["real_estate"] = {}
        payload["airbnb_board"] = {"ok": False, "months": []}
        payload["cleaning_revenue"] = {"ok": False, "days": [], "error": "shiwa timeout"}
        payload["homecare_board"] = {"ok": False, "months": []}
        values = sync.compute_business_revenues(payload, NOW)
        for name in sync.REVENUE_BUSINESSES:
            self.assertFalse(values[name]["ok"], name)
            self.assertIsNone(values[name]["value"], name)

    def test_homecare_falls_back_when_deposit_basis_month_is_stale(self):
        payload = sample_payload()
        payload["homecare_board"]["deposit_basis"] = {"month": "2026-11", "key": "2026/09"}
        # 12월 입금 예정일인 달이 없고, fallback(2026/09)으로 잡힌다.
        values = sync.compute_business_revenues(payload, NOW)
        self.assertEqual(values["개호"]["period"], "2026/09")
        self.assertEqual(values["개호"]["value"], 1561442)


class RevenueAlertTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state_path = Path(self.temp.name) / "data" / "revenue_state.json"
        self.state_patch = patch.object(sync, "REVENUE_STATE_FILE", str(self.state_path))
        self.state_patch.start()
        self.addCleanup(self.state_patch.stop)
        self.env = patch.dict("os.environ", {"NTFY_TOPIC": "synthetic-topic"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.logs = []

    def run_check(self, payload, now=NOW, delivered=True):
        with patch.object(sync, "send_ntfy",
                          side_effect=lambda topic, title, msg, **kw: (
                              self.logs.append((topic, title, msg, kw)) or delivered)) as send:
            changed = sync.check_revenue_changes(payload, now)
        return changed

    def test_first_run_records_baseline_without_push(self):
        self.assertTrue(self.run_check(sample_payload()))
        self.assertEqual(self.logs, [])
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["version"], 1)
        self.assertEqual(state["businesses"]["부동산"]["value"], 2431350)
        self.assertEqual(state["businesses"]["청소"]["value"], 151200)
        # 같은 값 반복 → 파일 변경 없음·푸시 없음
        self.assertFalse(self.run_check(sample_payload()))
        self.assertEqual(self.logs, [])

    def test_only_changed_business_is_pushed_and_bundled_in_one_message(self):
        self.run_check(sample_payload())
        payload = sample_payload()
        payload["real_estate"]["cur_block"]["revenue"] = 2551350  # +120,000
        payload["airbnb_board"]["months"][1]["total"] = 1083540   # -30,000
        self.assertTrue(self.run_check(payload))
        self.assertEqual(len(self.logs), 1)
        topic, title, msg, kw = self.logs[0]
        self.assertEqual(topic, "synthetic-topic")
        self.assertEqual(title, "📊 사업부 매출 변동")
        self.assertEqual(msg.splitlines(), [
            "부동산 ▲ +¥120,000 → ¥2,551,350",
            "숙박 ▼ -¥30,000 → ¥1,083,540",
        ])
        self.assertEqual(kw.get("tags"), "bar_chart")
        # 같은 값으로 한 번 더 → 재발송 없음
        self.assertFalse(self.run_check(payload))
        self.assertEqual(len(self.logs), 1)
        # 누적값으로 갱신되어 다음 변동은 그 차이만 알린다
        payload["real_estate"]["cur_block"]["revenue"] = 2571350
        self.run_check(payload)
        self.assertEqual(self.logs[-1][1], "📈 사업부 매출 변동")
        self.assertEqual(self.logs[-1][2], "부동산 ▲ +¥20,000 → ¥2,571,350")

    def test_decrease_only_title_and_single_change_text(self):
        self.run_check(sample_payload())
        payload = sample_payload()
        payload["homecare_board"]["months"][1]["deposit"]["amount"] = 1501442
        self.run_check(payload)
        self.assertEqual(self.logs[-1][1], "📉 사업부 매출 변동")
        self.assertEqual(self.logs[-1][2], "개호 ▼ -¥60,000 → ¥1,501,442")

    def test_failure_keeps_baseline_and_never_pushes_drop(self):
        self.run_check(sample_payload())
        payload = sample_payload()
        payload["homecare_board"] = {"ok": False, "months": []}
        self.assertTrue(self.run_check(payload))  # ok 상태만 false 로 기록
        self.assertEqual(self.logs, [])
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertFalse(state["businesses"]["개호"]["ok"])
        self.assertEqual(state["businesses"]["개호"]["value"], 1561442)
        # 같은 실패 반복 → 파일 변경 없음
        self.assertFalse(self.run_check(payload))
        # 복구했는데 기준값과 같으면 푸시 없음
        self.assertTrue(self.run_check(sample_payload()))
        self.assertEqual(self.logs, [])
        # 기준값과 다르게 복구되면 실제 변동만 푸시
        recovered = sample_payload()
        recovered["homecare_board"]["months"][1]["deposit"]["amount"] = 1571442
        self.run_check(recovered)
        self.assertEqual(len(self.logs), 1)
        self.assertEqual(self.logs[0][2], "개호 ▲ +¥10,000 → ¥1,571,442")

    def test_period_change_resets_baseline_silently(self):
        self.run_check(sample_payload())
        payload = sample_payload()
        payload["airbnb_board"]["months"][1]["key"] = "2027-01"
        payload["airbnb_board"]["months"][1]["total"] = 120000
        payload["real_estate"]["cur_block"] = {"month": "26/01", "rev_cases": 1, "revenue": 100000}
        self.run_check(payload)
        self.assertEqual(self.logs, [])
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["businesses"]["숙박"]["period"], "2027-01")
        self.assertEqual(state["businesses"]["숙박"]["value"], 120000)
        self.assertEqual(state["businesses"]["부동산"]["period"], "26/01")

    def test_delivery_failure_does_not_advance_baseline_and_retries(self):
        self.run_check(sample_payload())
        payload = sample_payload()
        payload["real_estate"]["cur_block"]["revenue"] = 2481350
        self.run_check(payload, delivered=False)
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["businesses"]["부동산"]["value"], 2431350)
        self.assertEqual(len(self.logs), 1)
        # 다음 회차에는 같은 변동이 다시 전달된다
        self.run_check(payload, delivered=True)
        self.assertEqual(len(self.logs), 2)
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["businesses"]["부동산"]["value"], 2481350)

    def test_no_topic_never_sends_and_keeps_pending_baseline(self):
        self.run_check(sample_payload())
        payload = sample_payload()
        payload["real_estate"]["cur_block"]["revenue"] = 2481350
        with patch.dict("os.environ", {"NTFY_TOPIC": ""}):
            sync.check_revenue_changes(payload, NOW)
        self.assertEqual(self.logs, [])
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["businesses"]["부동산"]["value"], 2431350)


if __name__ == "__main__":
    unittest.main()
