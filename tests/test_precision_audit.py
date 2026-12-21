"""Precision audits and deployment identity checks; synthetic data only."""
from datetime import datetime
from pathlib import Path
import copy
import io
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import office_airbnb_core as air
import office_homecare_core as care
import office_source_health as health
import run_office_sync as office
import validate_workflows as lint
import verify_deployed_office as deploy
from test_homecare_reconciliation_trace import fake_read, board

HEADER = ["예약코드","호실","체크인","체크아웃","박","게스트","수령액","지급일","상태/원천"]

def row(code, room, ci, co, status="확정됨"):
    return [code,room,ci,co,"","PRIVATE_TEST_GUEST",0,"",status]

def audit(rows):
    return air.audit_reservation_ledger(rows, office.norm_date)

def month(result, key):
    return next(m for m in result["months"] if m["month"] == key)


class LodgingPrecision(unittest.TestCase):
    def test_overlap_explains_summary_without_claiming_double_booking(self):
        result = audit([["2026-12",0,0,0,"4/155"], HEADER,
                        row("HM1","702","2026-12-06","2026-12-09","확정됨/메일"),
                        row("HM2","702","2026-12-07","2026-12-08","이전 게스트")])
        m = month(result,"2026-12")
        self.assertEqual((m["summary_nights"],m["reservation_nights"],m["physical_nights"]), (4,4,3))
        self.assertEqual(m["result"],"difference_explained_by_overlapping_reservation_nights")
        self.assertEqual(m["overlaps"][0]["source_rows"],[3,4])
        self.assertTrue(m["overlaps"][0]["mail_derived"])
        self.assertNotIn("HM1",str(result))
        self.assertNotIn("PRIVATE_TEST_GUEST",str(result))

    def test_alias_same_booking_is_not_double_booking(self):
        result = audit([HEADER,row("HM1","805","2026-12-01","2026-12-03"),
                       row("HM1","805(2)","2026-12-01","2026-12-03")])
        m = month(result,"2026-12")
        self.assertEqual((m["raw_row_nights"],m["reservation_nights"],m["physical_nights"]), (4,2,2))
        self.assertEqual(m["overlap_days"],0)
        self.assertEqual(result["duplicate_group_count"],1)

    def test_distinct_alias_bookings_are_a_real_overlap_in_ledger(self):
        result=audit([HEADER,row("HM1","805","2026-12-01","2026-12-03"),
                      row("HM2","805(2)","2026-12-02","2026-12-04")])
        self.assertTrue(month(result,"2026-12")["overlaps"][0]["listing_alias_present"])
        self.assertEqual(month(result,"2026-12")["physical_nights"],3)

    def test_cancelled_stays_do_not_count_and_checkout_is_excluded(self):
        result=audit([HEADER,row("HM1","702","2026-11-30","2026-12-02"),
                      row("HM2","702","2026-12-02","2026-12-03"),
                      row("HM3","702","2026-12-01","2026-12-10","취소됨/메일")])
        self.assertEqual(month(result,"2026-12")["physical_nights"],2)
        self.assertEqual(month(result,"2026-12")["overlap_days"],0)
        self.assertEqual(result["cancelled_groups"],1)

    def test_mixed_status_and_changed_dates_are_not_resolved_silently(self):
        result=audit([HEADER,row("HM1","702","2026-12-01","2026-12-02"),
                      row("HM1","702","2026-12-01","2026-12-02","취소됨"),
                      row("HM1","702","2026-12-02","2026-12-04")])
        self.assertFalse(result["complete"])
        self.assertEqual(result["mixed_status_group_count"],1)
        self.assertEqual(result["multi_interval_code_count"],1)

    def test_malformed_header_and_unknown_status_are_unverified(self):
        wrong=list(HEADER);wrong[2],wrong[3]=wrong[3],wrong[2]
        self.assertFalse(audit([wrong])["ok"])
        result=audit([HEADER,row("HM1","1702","2026-12-01","2026-12-02"),
                      row("HM2","702","2026-12-02","2026-12-03","unknown")])
        self.assertFalse(result["complete"])
        self.assertEqual(result["invalid_count"],1)
        self.assertEqual(result["unknown_status_count"],1)

    def test_zero_day_and_reversed_dates_are_flagged(self):
        result=audit([HEADER,row("HM1","702","2026-12-01","2026-12-01"),
                      row("HM2","702","2026-12-02","2026-12-01")])
        self.assertEqual(result["zero_night_count"],1)
        self.assertEqual(result["invalid_count"],1)
        self.assertFalse(result["complete"])

    def test_duplicate_summary_is_not_chosen_as_evidence(self):
        result=audit([["2026-12",0,0,0,"1/155"],["2026-12",0,0,0,"2/155"],HEADER,
                      row("HM1","702","2026-12-01","2026-12-02")])
        m=month(result,"2026-12")
        self.assertIsNone(m["summary_nights"])
        self.assertEqual(m["summary_rows"],[1,2])
        self.assertEqual(m["result"],"ambiguous_summary")

    def test_capacity_mismatch_is_independent_of_night_difference(self):
        result=audit([["2026-12",0,0,0,"1/186"],HEADER,row("HM1","702","2026-12-01","2026-12-02")])
        self.assertEqual(month(result,"2026-12")["capacity_difference"],31)
        self.assertEqual(result["capacity_difference_months"],1)

    def test_summary_unknown_is_not_zero(self):
        result=audit([["2026-12",0,0,0,"not a count"],HEADER])
        self.assertIsNone(month(result,"2026-12")["summary_nights"])
        self.assertIsNone(month(result,"2026-12")["difference"])


class CarePrecision(unittest.TestCase):
    def test_observed_split_category_layout_and_cells(self):
        categories, dup=care.parse_stat_categories(["2025/12 売上",100,"障害者総合支援",90,"地域生活支援事業",10],128)
        self.assertFalse(dup)
        self.assertEqual(categories["障害者総合支援"]["amount_cell"],"統計照合!D128")
        self.assertEqual(categories["地域生活支援事業"]["amount"],10)
        self.assertEqual(categories["地域生活支援事業"]["amount_cell"],"統計照合!F128")

    def test_inline_and_duplicate_category_formats(self):
        result, dup=care.parse_stat_categories(["2025/12 売上",100,"障害者総合支援 90","地域生活支援事業:10","障害者総合支援",90],10)
        self.assertEqual(result["障害者総合支援"]["amount"],90)
        self.assertEqual(dup,["障害者総合支援"])

    def test_category_gap_reconciles_both_independent_totals(self):
        stats,_=care.parse_stat_categories(["2025/12 売上",100,"障害者総合支援",80,"地域生活支援事業",20],1)
        bills=[{"jigyo":"障害者総合支援","total":110,"source_row":20},
               {"jigyo":"地域生活支援事業","total":20,"source_row":21}]
        result=care.category_reconciliation(stats,bills,100,130)
        self.assertTrue(result["complete"])
        self.assertEqual(result["difference_categories"],["障害者総合支援"])
        by_category = {item["category"]: item for item in result["items"]}
        self.assertEqual(by_category["障害者総合支援"]["difference"], -30)
        self.assertEqual(by_category["障害者総合支援"]["billing_rows"], [20])
        self.assertEqual(by_category["地域生活支援事業"]["difference"], 0)

    def test_category_missing_amount_is_not_zero(self):
        stats,_=care.parse_stat_categories(["2025/12 売上",100,"障害者総合支援",None],1)
        result=care.category_reconciliation(stats,[{"jigyo":"障害者総合支援","total":100,"source_row":2}],100,100)
        self.assertFalse(result["complete"])
        self.assertIsNone(result["items"][0]["difference"])

    def test_monthly_formula_column_and_month_reference(self):
        formula="=SUMIF('請求データ'!$B:$B,$B7,'請求データ'!$H:$H)"
        self.assertEqual(care.formula_matches_monthly(formula,7,"E"),"verified")
        self.assertEqual(care.formula_matches_monthly(formula,8,"E"),"different_formula")
        self.assertEqual(care.formula_matches_monthly(formula,7,"F"),"different_formula")
        self.assertEqual(care.formula_matches_monthly(100,7,"E"),"literal_or_missing")

    def test_unknown_financial_total_marks_aggregate_incomplete(self):
        data=fake_read()
        data[1][1][7]="#N/A"
        result=board(data)
        self.assertFalse(result["reconcile"]["aggregate_quality"]["complete"])
        self.assertFalse(result["reconcile"]["ok"])


class HistoryPrecision(unittest.TestCase):
    def make(self, stamp, valid):
        return {"today":stamp,"updated":stamp+" 10:00 JST",
                "airbnb_board":{"ok":valid,"quality":{"summary":valid,"ledger":valid},"months":[{"nights":2}]},
                "today_ops":{"date":stamp,"airbnb":{"ok":valid}},"source_health":{}}

    def test_cross_day_encrypted_archive_does_not_replace_live_card(self):
        old,new=self.make("2026-12-13",True),self.make("2026-12-14",False)
        live=copy.deepcopy(new["airbnb_board"])
        health.retain_business_snapshots(new,old)
        self.assertEqual(new["airbnb_board"],live)
        saved=new["historical_sources"]["airbnb_board"]
        self.assertEqual(saved["as_of"],old["updated"])
        self.assertEqual(saved["snapshot"],old["airbnb_board"])
        cipher=office.encrypt_payload(new,"synthetic-pin")
        self.assertEqual(office.decrypt_office_payload(cipher,"synthetic-pin"),new)

    def test_repeated_failure_keeps_original_day_and_expiry(self):
        old=self.make("2026-12-13",True)
        first=self.make("2026-12-14",False)
        health.retain_business_snapshots(first,old)
        later=self.make("2026-12-20",False)
        health.retain_business_snapshots(later,first)
        self.assertEqual(later["historical_sources"]["airbnb_board"]["as_of"],old["updated"])
        expired=self.make("2026-12-21",False)
        health.retain_business_snapshots(expired,later)
        self.assertNotIn("historical_sources",expired)

    def test_live_recovery_removes_old_archive(self):
        old,new=self.make("2026-12-13",True),self.make("2026-12-14",False)
        health.retain_business_snapshots(new,old)
        recovered=self.make("2026-12-15",True)
        health.retain_business_snapshots(recovered,new)
        self.assertNotIn("historical_sources",recovered)
        self.assertNotIn("retained_sources",recovered)

    def test_future_or_invalid_timestamp_is_not_retained(self):
        old,new=self.make("2026-12-15",True),self.make("2026-12-14",False)
        health.retain_business_snapshots(new,old)
        self.assertNotIn("historical_sources",new)
        old["updated"]="invalid"
        health.retain_business_snapshots(new,old)
        self.assertNotIn("retained_sources",new)


class DeploymentPrecision(unittest.TestCase):
    def test_push_never_certifies_older_deployment(self):
        old,new="a"*40,"b"*40
        with patch.object(deploy,"main_head",return_value=new), \
             patch.object(deploy,"latest_pages",side_effect=[{"id":1,"head_sha":old},{"id":2,"head_sha":new}]), \
             patch.object(deploy,"contains_revision",side_effect=lambda a,b:a==b), \
             patch.object(deploy,"oldest_unpublished_age",return_value=20), \
             patch.object(deploy.time,"sleep"):
            self.assertEqual(deploy.plan_deployment(new)["id"],2)

    def test_superseded_target_cannot_certify_latest(self):
        with patch.object(deploy,"latest_pages",return_value={"id":2,"head_sha":"b"*40}):
            with self.assertRaises(deploy.DeploymentSuperseded):
                deploy.require_current_target("a"*40,1)

    def test_same_target_asset_mismatch_is_failure_not_superseded(self):
        target="a"*40
        with patch.object(deploy,"latest_pages",return_value={"id":1,"head_sha":target}), \
             patch.object(deploy,"successful_pages",return_value=[]), \
             patch.object(deploy,"live_asset",return_value=b"wrong"):
            with self.assertRaisesRegex(RuntimeError,"FINAL_DEPLOY_ASSET_MISMATCH"):
                deploy.verify_final_anchor(target,1,{"index.html":b"right"})

    def test_unrelated_commit_is_not_descendant(self):
        with patch.object(deploy,"api_json",return_value={"status":"diverged","merge_base_commit":{"sha":"c"*40}}):
            self.assertFalse(deploy.contains_revision("a"*40,"b"*40))

    def test_workflow_lint_normalizes_only_known_valid_queue(self):
        source="name: Test\nconcurrency:\n  group: sena-office-main-publish\n  cancel-in-progress: false\n  queue: max\njobs:\n  sync:\n    runs-on: ubuntu-latest\n"
        normalized=lint.normalize_known_queue_extension(source,"office-sync.yml")
        self.assertIn("# queue: max",normalized)
        self.assertIn("runs-on: ubuntu-latest",normalized)
        with self.assertRaises(ValueError):
            lint.normalize_known_queue_extension(source,"other.yml")
        with self.assertRaises(ValueError):
            lint.normalize_known_queue_extension(source.replace("false","true"),"office-sync.yml")

    def test_workflow_lint_is_required_before_regression_marker(self):
        workflow=(Path(__file__).resolve().parents[1]/".github/workflows/sync-tests.yml").read_text()
        self.assertIn("needs: workflow-lint",workflow)
        self.assertIn("validate_workflows.py --actionlint",workflow)
        self.assertIn("'.github/workflows/**'",workflow)


if __name__ == "__main__":
    unittest.main()
