from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from urllib.error import HTTPError
from unittest.mock import patch

from django.test import SimpleTestCase
from rest_framework.test import APIRequestFactory, force_authenticate
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from core.credit import (
    CreditActionView, CreditRecoveryCaseView, CreditRecoveryInteractionView,
    _build_loan_credit_summaries, _build_member_credit_summaries,
    _build_overdue_loan_summaries, _build_recovery_candidates, _credit_metrics, _enrich_repayment_schedule,
    _table_get_all, _validate_rpc_payload,
)


class CreditWorkspaceMetricsTests(SimpleTestCase):
    def test_dashboard_metrics_cover_credit_operations(self):
        today = timezone.localdate()
        metrics = _credit_metrics({
            "loans": [
                {"id": "loan-1", "status": "disbursed", "outstanding": "12000"},
                {"id": "loan-2", "status": "under_review", "outstanding": "0"},
                {"id": "loan-3", "status": "board_review", "outstanding": "0"},
            ],
            "members": [{"status": "active"}, {"status": "pending"}],
            "assessments": [{"loan_id": "loan-1", "assessment_status": "submitted"}],
            "guarantors": [{"status": "invited"}, {"status": "declined"}, {"status": "accepted"}],
            "documents": [{"loan_id": "loan-1", "verification_status": "uploaded"}],
            "products": [{"code": "ORD"}],
            "recovery_candidates": [{"id": "loan-1", "outstanding": "12000"}],
            "recovery_cases": [
                {"status": "open", "next_follow_up": today.isoformat()},
                {"status": "closed", "next_follow_up": today.isoformat()},
            ],
            "recovery_interactions": [{"outcome": "contacted"}],
            "repayment_schedule": [
                {"due_date": (today - timedelta(days=5)).isoformat(),
                 "installment_amount": "1000", "principal_paid": "200",
                 "interest_paid": "100", "status": "partial"},
                {"due_date": (today + timedelta(days=10)).isoformat(),
                 "installment_amount": "500", "principal_paid": "0",
                 "interest_paid": "0", "status": "pending"},
                {"due_date": (today - timedelta(days=3)).isoformat(),
                 "installment_amount": "900", "principal_paid": "900",
                 "interest_paid": "0", "status": "pending"},
            ],
        })

        self.assertEqual(metrics["applications_needing_review"], 2)
        self.assertEqual(metrics["applications_to_assess"], 1)
        self.assertEqual(metrics["credit_officer_decision_queue"], 1)
        self.assertEqual(metrics["awaiting_assessment_handover"], 1)
        self.assertEqual(metrics["board_assessments_missing"], 1)
        self.assertEqual(metrics["completed_credit_decisions"], 0)
        self.assertEqual(metrics["board_review_queue"], 1)
        self.assertEqual(metrics["disbursed_loan_count"], 1)
        self.assertEqual(metrics["outstanding_disbursed_total"], "12000")
        self.assertEqual(metrics["guarantor_responses_pending"], 1)
        self.assertEqual(metrics["documents_pending_verification"], 1)
        self.assertEqual(metrics["loans_without_assessment"], 2)
        self.assertEqual(metrics["loans_without_documents"], 2)
        self.assertEqual(metrics["repayments_due_next_30_days"], 1)
        self.assertEqual(metrics["overdue_installment_count"], 1)
        self.assertEqual(metrics["overdue_installment_amount"], "700.00")
        self.assertEqual(metrics["recovery_eligible_loan_count"], 1)
        self.assertEqual(metrics["recovery_exposure_outstanding"], "12000.00")
        self.assertEqual(metrics["recovery_open_cases"], 1)
        self.assertEqual(metrics["recovery_followups_due"], 1)
        self.assertEqual(metrics["recovery_interactions_logged"], 1)
        self.assertEqual(metrics["loan_product_count"], 1)


    def test_python_enriches_repayment_rows_for_workspace_display(self):
        today = timezone.localdate()
        rows = _enrich_repayment_schedule([{
            "due_date": (today - timedelta(days=12)).isoformat(),
            "installment_amount": "1000",
            "principal_paid": "200",
            "interest_paid": "100",
            "status": "partial",
        }], today)
        self.assertEqual(rows[0]["unpaid_amount"], "700.00")
        self.assertEqual(rows[0]["days_late"], 12)


    def test_python_builds_only_overdue_disbursed_recovery_candidates(self):
        today = timezone.localdate()
        schedules = _enrich_repayment_schedule([{
            "loan_id": "loan-1",
            "due_date": (today - timedelta(days=8)).isoformat(),
            "installment_amount": "900",
            "principal_paid": "100",
            "interest_paid": "100",
            "status": "partial",
        }, {
            "loan_id": "loan-2",
            "due_date": (today + timedelta(days=8)).isoformat(),
            "installment_amount": "500",
            "principal_paid": "0",
            "interest_paid": "0",
            "status": "pending",
        }], today)
        candidates = _build_recovery_candidates([
            {"id": "loan-1", "status": "disbursed", "outstanding": "5000"},
            {"id": "loan-2", "status": "disbursed", "outstanding": "3000"},
            {"id": "loan-3", "status": "approved", "outstanding": "0"},
        ], schedules)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["id"], "loan-1")
        self.assertEqual(candidates[0]["arrears_amount"], "700.00")
        self.assertEqual(candidates[0]["overdue_installment_count"], 1)
        candidates_with_existing_case = _build_recovery_candidates(
            [{"id": "loan-1", "status": "disbursed", "outstanding": "5000"}],
            schedules,
            [{"loan_id": "loan-1", "status": "closed"}],
        )
        self.assertEqual(candidates_with_existing_case, [])


    @patch("core.credit._table_get")
    def test_workspace_reader_paginates_and_checks_exact_limit(self, table_get):
        table_get.side_effect = [
            [{"id": "one"}, {"id": "two"}],
            [],
        ]
        rows, truncated = _table_get_all(
            "caller-jwt", "loans", {"select": "id", "order": "id.asc"},
            page_size=2, max_rows=2,
        )
        self.assertEqual([row["id"] for row in rows], ["one", "two"])
        self.assertFalse(truncated)
        self.assertEqual(table_get.call_args_list[0].args[2]["offset"], "0")
        self.assertEqual(table_get.call_args_list[1].args[2]["offset"], "2")

    @patch("core.credit._table_get")
    def test_workspace_reader_reports_truncation_after_maximum(self, table_get):
        table_get.side_effect = [
            [{"id": "one"}, {"id": "two"}],
            [{"id": "three"}],
        ]
        rows, truncated = _table_get_all(
            "caller-jwt", "loans", {"select": "id", "order": "id.asc"},
            page_size=2, max_rows=2,
        )
        self.assertEqual(len(rows), 2)
        self.assertTrue(truncated)


    def test_repayment_rpc_payload_is_validated_before_database_call(self):
        payload = _validate_rpc_payload("record_repayment", {
            "p_loan": "2d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f22",
            "p_amount": "2500.00",
            "p_receipt": "QW123ABC",
        })
        self.assertEqual(payload["p_amount"], "2500.00")
        with self.assertRaises(ValidationError):
            _validate_rpc_payload("record_repayment", {
                "p_loan": "2d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f22",
                "p_amount": "0",
                "p_receipt": "QW123ABC",
            })


    def test_recovery_date_rejects_invalid_dates(self):
        from core.credit import _recovery_date
        with self.assertRaises(ValidationError):
            _recovery_date("not-a-date", "Next follow-up date")

    @patch("core.credit._table_get")
    def test_recovery_assignment_requires_active_recovery_officer(self, table_get):
        from core.credit import _recovery_assignee
        user_id = "2d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f22"
        table_get.return_value = []
        with self.assertRaises(ValidationError):
            _recovery_assignee("caller-jwt", user_id)
        table_get.return_value = [{"user_id": user_id}]
        self.assertEqual(_recovery_assignee("caller-jwt", user_id), user_id)
        self.assertEqual(table_get.call_args.args[1], "staff")
        self.assertEqual(table_get.call_args.args[2]["role"], "eq.recovery_officer")
        self.assertEqual(table_get.call_args.args[2]["employment_status"], "eq.active")

    def test_credit_write_allowlist_blocks_financial_and_unapproved_tables(self):
        from core.credit import _write_credit_record
        with self.assertRaises(ValueError):
            _write_credit_record("caller-jwt", "loans", "PATCH", {"status": "approved"})
        with self.assertRaises(ValueError):
            _write_credit_record("caller-jwt", "recovery_cases", "DELETE", {"status": "closed"})

    def test_duplicate_recovery_case_conflict_returns_http_409(self):
        import json
        from rest_framework.exceptions import APIException
        from core.credit import _write_credit_record
        body = json.dumps({
            "code": "23505",
            "message": "duplicate key value violates unique constraint",
        }).encode("utf-8")
        conflict = HTTPError("https://example.test", 409, "Conflict", {}, BytesIO(body))
        with patch("core.credit.urlopen", side_effect=conflict):
            with self.assertRaises(APIException) as raised:
                _write_credit_record(
                    "caller-jwt", "recovery_cases", "POST",
                    {"loan_id": "2d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f22"},
                )
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("already exists", str(raised.exception.detail))

    def test_sensitive_credit_actions_keep_separate_role_scopes(self):
        from core.credit import RPC_ACTIONS
        self.assertEqual(RPC_ACTIONS["decide_loan"]["roles"], {"credit_officer", "board_credit"})
        self.assertEqual(RPC_ACTIONS["disburse_loan"]["roles"], {"admin", "teller"})
        self.assertEqual(RPC_ACTIONS["record_repayment"]["roles"], {"admin", "teller"})
        self.assertNotIn("teller", RPC_ACTIONS["loan_limit"]["roles"])
        self.assertEqual(RPC_ACTIONS["verify_loan_document"]["roles"], {"loans_officer"})


    def test_recovery_officer_can_open_only_an_overdue_disbursed_case(self):
        today = timezone.localdate()
        loan_id = "2d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f22"
        user_id = "3d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f23"
        factory = APIRequestFactory()
        request = factory.post("/api/v1/credit/recovery/cases/", {
            "loan_id": loan_id,
            "risk_level": "high",
            "case_notes": "Follow up on missed instalment.",
        }, format="json")
        force_authenticate(request, user=SimpleNamespace(id=user_id, is_authenticated=True), token="caller-jwt")
        with patch("core.views.resolve_staff_profile", return_value={"role": "recovery_officer"}), \
             patch("core.credit._table_get") as table_get, \
             patch("core.credit._write_credit_record") as write_record:
            table_get.side_effect = [
                [{"id": loan_id, "status": "disbursed", "outstanding": "5000"}],
                [],
                [{
                    "due_date": (today - timedelta(days=5)).isoformat(),
                    "installment_amount": "900",
                    "principal_paid": "100",
                    "interest_paid": "100",
                    "status": "partial",
                }],
            ]
            write_record.return_value = {"id": "4d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f24"}
            response = CreditRecoveryCaseView.as_view()(request)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(write_record.call_args.args[3]["assigned_to"], user_id)
        self.assertEqual(write_record.call_args.args[3]["opened_by"], user_id)

    def test_recovery_case_cannot_open_without_overdue_unpaid_instalment(self):
        today = timezone.localdate()
        loan_id = "2d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f22"
        factory = APIRequestFactory()
        request = factory.post("/api/v1/credit/recovery/cases/", {
            "loan_id": loan_id,
        }, format="json")
        force_authenticate(
            request,
            user=SimpleNamespace(id="3d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f23", is_authenticated=True),
            token="caller-jwt",
        )
        with patch("core.views.resolve_staff_profile", return_value={"role": "recovery_officer"}), \
             patch("core.credit._table_get") as table_get, \
             patch("core.credit._write_credit_record") as write_record:
            table_get.side_effect = [
                [{"id": loan_id, "status": "disbursed", "outstanding": "5000"}],
                [],
                [{
                    "due_date": (today + timedelta(days=5)).isoformat(),
                    "installment_amount": "900",
                    "principal_paid": "0",
                    "interest_paid": "0",
                    "status": "pending",
                }],
            ]
            response = CreditRecoveryCaseView.as_view()(request)
        self.assertEqual(response.status_code, 400)
        write_record.assert_not_called()

    def test_recovery_interaction_requires_valid_promise_details(self):
        case_id = "4d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f24"
        factory = APIRequestFactory()
        request = factory.post(
            "/api/v1/credit/recovery/cases/" + case_id + "/interactions/",
            {"channel": "phone", "outcome": "promise_to_pay", "summary": "Member promises to pay."},
            format="json",
        )
        force_authenticate(
            request,
            user=SimpleNamespace(id="3d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f23", is_authenticated=True),
            token="caller-jwt",
        )
        with patch("core.views.resolve_staff_profile", return_value={"role": "recovery_officer"}), \
             patch("core.credit._table_get", return_value=[{"id": case_id}]), \
             patch("core.credit._write_credit_record") as write_record:
            response = CreditRecoveryInteractionView.as_view()(request, case_id=case_id)
        self.assertEqual(response.status_code, 400)
        write_record.assert_not_called()


    def test_recovery_officer_cannot_reopen_a_closed_case(self):
        case_id = "4d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f24"
        factory = APIRequestFactory()
        request = factory.patch(
            "/api/v1/credit/recovery/cases/" + case_id + "/",
            {"status": "open"},
            format="json",
        )
        force_authenticate(
            request,
            user=SimpleNamespace(id="3d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f23", is_authenticated=True),
            token="caller-jwt",
        )
        with patch("core.views.resolve_staff_profile", return_value={"role": "recovery_officer"}), \
             patch("core.credit._table_get", return_value=[{"id": case_id, "status": "closed"}]), \
             patch("core.credit._write_credit_record") as write_record:
            response = CreditRecoveryCaseView.as_view()(request, case_id=case_id)
        self.assertEqual(response.status_code, 403)
        write_record.assert_not_called()

    def test_closed_recovery_case_rejects_new_contact_history(self):
        case_id = "4d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f24"
        factory = APIRequestFactory()
        request = factory.post(
            "/api/v1/credit/recovery/cases/" + case_id + "/interactions/",
            {"channel": "phone", "outcome": "contacted", "summary": "Called member for follow up."},
            format="json",
        )
        force_authenticate(
            request,
            user=SimpleNamespace(id="3d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f23", is_authenticated=True),
            token="caller-jwt",
        )
        with patch("core.views.resolve_staff_profile", return_value={"role": "recovery_officer"}), \
             patch("core.credit._table_get", return_value=[{"id": case_id, "status": "closed"}]), \
             patch("core.credit._write_credit_record") as write_record:
            response = CreditRecoveryInteractionView.as_view()(request, case_id=case_id)
        self.assertEqual(response.status_code, 400)
        write_record.assert_not_called()


    def test_recovery_case_creation_rejects_duplicate_loan_case(self):
        loan_id = "2d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f22"
        case_id = "4d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f24"
        factory = APIRequestFactory()
        request = factory.post(
            "/api/v1/credit/recovery/cases/",
            {"loan_id": loan_id},
            format="json",
        )
        force_authenticate(
            request,
            user=SimpleNamespace(id="3d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f23", is_authenticated=True),
            token="caller-jwt",
        )
        with patch("core.views.resolve_staff_profile", return_value={"role": "recovery_officer"}), \
             patch("core.credit._table_get") as table_get, \
             patch("core.credit._write_credit_record") as write_record:
            table_get.side_effect = [
                [{"id": loan_id, "status": "disbursed", "outstanding": "5000"}],
                [{"id": case_id, "loan_id": loan_id, "status": "open"}],
            ]
            response = CreditRecoveryCaseView.as_view()(request)
        self.assertEqual(response.status_code, 400)
        write_record.assert_not_called()


    def test_credit_decisions_are_restricted_to_credit_decision_roles(self):
        loan_id = "2d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f22"
        factory = APIRequestFactory()
        request = factory.post(
            "/api/v1/credit/actions/decide_loan/",
            {"p_loan": loan_id, "p_approve": True},
            format="json",
        )
        force_authenticate(
            request,
            user=SimpleNamespace(id="3d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f23", is_authenticated=True),
            token="caller-jwt",
        )
        with patch("core.views.resolve_staff_profile", return_value={"role": "loans_officer"}), \
             patch("core.credit._call_rpc") as call_rpc:
            response = CreditActionView.as_view()(request, action="decide_loan")
        self.assertEqual(response.status_code, 403)
        call_rpc.assert_not_called()

    def test_credit_officer_decision_is_forwarded_to_existing_database_guardrails(self):
        loan_id = "2d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f22"
        factory = APIRequestFactory()
        request = factory.post(
            "/api/v1/credit/actions/decide_loan/",
            {"p_loan": loan_id, "p_approve": True, "p_note": "Assessment reviewed."},
            format="json",
        )
        force_authenticate(
            request,
            user=SimpleNamespace(id="3d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f23", is_authenticated=True),
            token="caller-jwt",
        )
        with patch("core.views.resolve_staff_profile", return_value={"role": "credit_officer"}), \
             patch("core.credit._call_rpc", return_value=None) as call_rpc:
            response = CreditActionView.as_view()(request, action="decide_loan")
        self.assertEqual(response.status_code, 200)
        call_rpc.assert_called_once_with("caller-jwt", "decide_loan", {
            "p_loan": loan_id,
            "p_approve": True,
            "p_note": "Assessment reviewed.",
        })

    def test_teller_cannot_use_python_loan_limit_for_another_member(self):
        loan_id = "2d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f22"
        factory = APIRequestFactory()
        request = factory.post(
            "/api/v1/credit/actions/loan_limit/",
            {"p_member": loan_id, "p_product": "ORD"},
            format="json",
        )
        force_authenticate(
            request,
            user=SimpleNamespace(id="3d7bb2f1-11ab-4a64-9a4c-2d1b6c3e1f23", is_authenticated=True),
            token="caller-jwt",
        )
        with patch("core.views.resolve_staff_profile", return_value={"role": "teller"}), \
             patch("core.credit._call_rpc") as call_rpc:
            response = CreditActionView.as_view()(request, action="loan_limit")
        self.assertEqual(response.status_code, 403)
        call_rpc.assert_not_called()


    def test_member_credit_summaries_are_aggregated_in_python(self):
        summaries = _build_member_credit_summaries(
            [
                {"member_id": "member-1", "deposits": "12500.25", "share_capital": "3000"},
                {"member_id": "member-2", "deposits": "500", "share_capital": "100"},
            ],
            [
                {"member_id": "member-1", "status": "disbursed", "outstanding": "2500.10"},
                {"member_id": "member-1", "status": "disbursed", "outstanding": "1000.20"},
                {"member_id": "member-1", "status": "approved", "outstanding": "0"},
            ],
        )
        member = next(row for row in summaries if row["member_id"] == "member-1")
        self.assertEqual(member["deposits"], "12500.25")
        self.assertEqual(member["share_capital"], "3000.00")
        self.assertEqual(member["outstanding_disbursed_total"], "3500.30")
        self.assertEqual(member["disbursed_loan_count"], 2)

    def test_loan_guarantor_coverage_is_aggregated_in_python(self):
        summaries = _build_loan_credit_summaries(
            [{"id": "loan-1"}],
            [
                {"loan_id": "loan-1", "status": "accepted", "pledged_amount": "1200.25"},
                {"loan_id": "loan-1", "status": "accepted", "pledged_amount": "800.00"},
                {"loan_id": "loan-1", "status": "invited", "pledged_amount": "500"},
            ],
        )
        self.assertEqual(summaries[0]["accepted_guarantor_count"], 2)
        self.assertEqual(summaries[0]["accepted_pledged_total"], "2000.25")
        self.assertEqual(summaries[0]["total_guarantor_count"], 3)


    def test_overdue_loan_summaries_use_actual_unpaid_instalments(self):
        today = timezone.localdate()
        schedules = _enrich_repayment_schedule([
            {
                "loan_id": "loan-1",
                "due_date": (today - timedelta(days=14)).isoformat(),
                "installment_amount": "1000",
                "principal_paid": "200",
                "interest_paid": "100",
                "status": "partial",
            },
            {
                "loan_id": "loan-1",
                "due_date": (today - timedelta(days=4)).isoformat(),
                "installment_amount": "500",
                "principal_paid": "0",
                "interest_paid": "0",
                "status": "pending",
            },
            {
                "loan_id": "loan-2",
                "due_date": (today + timedelta(days=2)).isoformat(),
                "installment_amount": "500",
                "principal_paid": "0",
                "interest_paid": "0",
                "status": "pending",
            },
        ], today)
        rows = _build_overdue_loan_summaries([
            {
                "id": "loan-1", "member_id": "member-1", "status": "disbursed",
                "outstanding": "4000", "members": {"full_name": "Member One", "member_no": "GGS001"},
                "loan_products": {"name": "Ordinary Loan"},
            },
            {"id": "loan-2", "status": "disbursed", "outstanding": "3000"},
            {"id": "loan-3", "status": "approved", "outstanding": "0"},
        ], schedules)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["loan_id"], "loan-1")
        self.assertEqual(rows[0]["arrears_amount"], "1200.00")
        self.assertEqual(rows[0]["overdue_installment_count"], 2)
        self.assertEqual(rows[0]["days_past_due"], 14)
        self.assertEqual(rows[0]["member_name"], "Member One")
