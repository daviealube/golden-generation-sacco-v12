import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIClient


@override_settings(
    SUPABASE_URL="https://example.supabase.co",
    SUPABASE_ANON_KEY="test-anon-key",
    REST_FRAMEWORK={
        "DEFAULT_AUTHENTICATION_CLASSES": ["core.authentication.SupabaseTokenAuthentication"],
        "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
        "DEFAULT_THROTTLE_CLASSES": [],
        "DEFAULT_THROTTLE_RATES": {},
        "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    },
)
class ApiFoundationTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()

    def test_health_is_public_and_does_not_need_supabase_session(self):
        response = self.client.get("/api/v1/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

    def test_session_requires_bearer_token(self):
        response = self.client.get("/api/v1/session/")
        self.assertEqual(response.status_code, 401)

    @patch("core.authentication.urlopen")
    @patch("core.views.urlopen")
    def test_session_resolves_role_from_the_callers_rls_protected_staff_row(self, staff_open, auth_open):
        class FakeResponse:
            def __init__(self, payload):
                self.payload = payload
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return json.dumps(self.payload).encode()

        user_id = "00000000-0000-0000-0000-000000000001"
        auth_open.return_value = FakeResponse({
            "id": user_id,
            "email": "staff@example.invalid",
            "aud": "authenticated",
            "app_metadata": {"provider": "email"},
        })
        staff_open.return_value = FakeResponse([{
            "user_id": user_id,
            "staff_no": "GGS-TST001",
            "full_name": "Test Staff",
            "role": "credit_officer",
            "department": "Credit",
            "employment_status": "active",
        }])
        self.client.credentials(HTTP_AUTHORIZATION="Bearer valid-test-token")
        response = self.client.get("/api/v1/session/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["staff"]["role"], "credit_officer")
        self.assertEqual(response.json()["staff"]["department"], "Credit")
        self.assertNotIn("access_token", response.json())
        self.assertNotIn("refresh_token", response.json())

    @patch("core.authentication.urlopen")
    @patch("core.views.urlopen")
    def test_inactive_staff_account_is_denied(self, staff_open, auth_open):
        class FakeResponse:
            def __init__(self, payload):
                self.payload = payload
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return json.dumps(self.payload).encode()

        user_id = "00000000-0000-0000-0000-000000000001"
        auth_open.return_value = FakeResponse({"id": user_id, "aud": "authenticated"})
        staff_open.return_value = FakeResponse([{
            "user_id": user_id,
            "staff_no": "GGS-TST001",
            "full_name": "Test Staff",
            "role": "credit_officer",
            "department": "Credit",
            "employment_status": "suspended",
        }])
        self.client.credentials(HTTP_AUTHORIZATION="Bearer valid-test-token")
        response = self.client.get("/api/v1/session/")
        self.assertEqual(response.status_code, 403)

    def test_hr_workspace_returns_existing_datasets_only_for_hr_administrators(self):
        user_id = "00000000-0000-0000-0000-000000000013"
        user = SimpleNamespace(id=user_id, pk=user_id, is_authenticated=True)
        self.client.force_authenticate(user=user, token="verified-hr-token")

        def fake_table_get(token, table, params):
            self.assertEqual(token, "verified-hr-token")
            self.assertEqual(params.get("select"), "*" if table != "staff" else "user_id,staff_no,full_name,role,department,employment_status,hired_at")
            return ([{"source_table": table}], 1)

        with patch("core.views.resolve_staff_profile", return_value={"role": "hr_admin"}), patch("core.hr._table_get", side_effect=fake_table_get) as table_get:
            response = self.client.get("/api/v1/hr/workspace/")

        self.assertEqual(response.status_code, 200)
        self.assertGreaterEqual(response.json()["dataset_count"], 25)
        self.assertIn("hrPayrollEntries", response.json()["datasets"])
        self.assertIn("hrEmployeeDocumentIndex", response.json()["datasets"])
        for dataset in (
            "hrJobRequisitions", "hrCandidates", "hrOnboardingTasks",
            "hrTrainingCourses", "hrTrainingRecords", "hrEmploymentActions",
            "hrEmployeeClaims", "hrGrievanceCases", "hrExitCases",
            "hrPolicyDocuments", "hrPolicyAcknowledgements",
        ):
            self.assertIn(dataset, response.json()["datasets"])

        self.assertEqual(table_get.call_count, response.json()["dataset_count"])

    def test_hr_workspace_is_denied_to_non_hr_staff(self):
        user_id = "00000000-0000-0000-0000-000000000014"
        user = SimpleNamespace(id=user_id, pk=user_id, is_authenticated=True)
        self.client.force_authenticate(user=user, token="verified-user-token")
        with patch("core.views.resolve_staff_profile", return_value={"role": "credit_officer"}), patch("core.hr._table_get") as table_get:
            response = self.client.get("/api/v1/hr/workspace/")
        self.assertEqual(response.status_code, 403)
        table_get.assert_not_called()

    def test_hr_dashboard_is_restricted_to_hr_administrators(self):
        user = SimpleNamespace(id="00000000-0000-0000-0000-000000000010", pk="00000000-0000-0000-0000-000000000010", is_authenticated=True)
        self.client.force_authenticate(user=user, token="verified-user-token")
        with patch("core.views.resolve_staff_profile", return_value={"role": "teller"}), patch("core.hr._count") as count:
            response = self.client.get("/api/v1/hr/dashboard/")
        self.assertEqual(response.status_code, 403)
        count.assert_not_called()

    def test_hr_dashboard_uses_only_the_callers_rls_protected_supabase_token(self):
        user = SimpleNamespace(id="00000000-0000-0000-0000-000000000011", pk="00000000-0000-0000-0000-000000000011", is_authenticated=True)
        self.client.force_authenticate(user=user, token="verified-hr-token")
        with patch("core.views.resolve_staff_profile", return_value={"role": "hr_admin"}), patch("core.hr._count", side_effect=[19, 19, 2, 7, 1]), patch("core.hr._table_get", side_effect=[
                 ([{"id": "leave-1"}], 1),
                 ([{"id": "request-1"}], 1),
                 ([{"id": "period-1"}], 1),
             ]):
            response = self.client.get("/api/v1/hr/dashboard/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["metrics"]["active_staff"], 19)
        self.assertEqual(response.json()["metrics"]["pending_leave_requests"], 2)
        self.assertEqual(response.json()["access_scope"], "hr_administration")

    def test_my_hr_records_are_filtered_to_the_signed_in_staff_user(self):
        user_id = "00000000-0000-0000-0000-000000000012"
        user = SimpleNamespace(id=user_id, pk=user_id, is_authenticated=True)
        self.client.force_authenticate(user=user, token="verified-user-token")
        with patch("core.views.resolve_staff_profile", return_value={"role": "credit_officer"}), patch("core.hr._table_get", side_effect=[
                 ([{"user_id": user_id}], 1),
                 ([], 0),
                 ([], 0),
                 ([], 0),
             ]) as table_get:
            response = self.client.get("/api/v1/hr/me/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["access_scope"], "own_staff_records")
        self.assertEqual(table_get.call_count, 4)
        for call_args in table_get.call_args_list:
            params = call_args.args[2]
            self.assertTrue(
                params.get("user_id") == "eq." + user_id
                or params.get("employee_user_id") == "eq." + user_id
            )

    def test_credit_workspace_reads_authorised_datasets_through_callers_token(self):
        user_id = "00000000-0000-0000-0000-000000000021"
        user = SimpleNamespace(id=user_id, pk=user_id, is_authenticated=True)
        self.client.force_authenticate(user=user, token="verified-credit-token")

        def fake_table_get(token, table, params):
            self.assertEqual(token, "verified-credit-token")
            self.assertIn(table, {
                "members", "member_balances", "loans", "loan_guarantors",
                "ledger", "loan_products", "loan_assessments", "loan_documents",
                "loan_repayment_schedule", "recovery_cases", "recovery_interactions",
            })
            return []

        with patch("core.views.resolve_staff_profile", return_value={"role": "credit_officer"}), patch("core.credit._table_get", side_effect=fake_table_get) as table_get:
            response = self.client.get("/api/v1/credit/workspace/")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["access_scope"], "credit_workspace")
        self.assertEqual(payload["staff_role"], "credit_officer")
        self.assertEqual(payload["dataset_count"], 10)
        self.assertTrue(payload["data_access"]["members"])
        self.assertTrue(payload["data_access"]["balances"])
        self.assertTrue(payload["data_access"]["loans"])
        self.assertTrue(payload["data_access"]["repayment_schedule"])
        self.assertTrue(payload["data_access"]["recovery_cases"])
        self.assertEqual(table_get.call_count, 10)
        self.assertTrue(payload["data_quality"]["complete"])
        self.assertEqual(payload["datasets"]["recovery_cases"], [])
        self.assertEqual(payload["datasets"]["recovery_interactions"], [])
        self.assertEqual(payload["metrics"]["applications_needing_review"], 0)

    def test_credit_workspace_is_denied_to_unrelated_staff_roles(self):
        user_id = "00000000-0000-0000-0000-000000000022"
        user = SimpleNamespace(id=user_id, pk=user_id, is_authenticated=True)
        self.client.force_authenticate(user=user, token="verified-teller-token")
        with patch("core.views.resolve_staff_profile", return_value={"role": "hr_admin"}), patch("core.credit._table_get") as table_get:
            response = self.client.get("/api/v1/credit/workspace/")
        self.assertEqual(response.status_code, 403)
        table_get.assert_not_called()

    def test_credit_metrics_are_computed_with_exact_decimal_totals(self):
        from core.credit import _credit_metrics
        metrics = _credit_metrics({
            "loans": [
                {"status": "disbursed", "outstanding": "1250.10"},
                {"status": "disbursed", "outstanding": "0.20"},
                {"status": "approved", "outstanding": "999.99"},
                {"status": "under_review", "outstanding": "0"},
                {"status": "board_review", "outstanding": "0"},
            ],
            "assessments": [
                {"assessment_status": "draft"},
                {"assessment_status": "submitted"},
            ],
            "members": [{"status": "active"}, {"status": "pending"}],
        })
        self.assertEqual(metrics["outstanding_disbursed_total"], "1250.30")
        self.assertEqual(metrics["applications_needing_review"], 2)
        self.assertEqual(metrics["applications_to_assess"], 1)
        self.assertEqual(metrics["approved_for_disbursement"], 1)
        self.assertEqual(metrics["board_review_queue"], 1)
        self.assertEqual(metrics["draft_assessments"], 1)
        self.assertEqual(metrics["submitted_assessments"], 1)
        self.assertEqual(metrics["active_members"], 1)

    def test_credit_decision_is_forwarded_by_python_with_role_checked_and_caller_token(self):
        user_id = "00000000-0000-0000-0000-000000000023"
        user = SimpleNamespace(id=user_id, pk=user_id, is_authenticated=True)
        self.client.force_authenticate(user=user, token="verified-credit-token")
        with patch("core.views.resolve_staff_profile", return_value={"role": "credit_officer"}), patch("core.credit._call_rpc", return_value=None) as call_rpc:
            response = self.client.post(
                "/api/v1/credit/actions/decide_loan/",
                {"p_loan": "00000000-0000-0000-0000-000000000099", "p_approve": True},
                format="json",
            )
        self.assertEqual(response.status_code, 200)
        call_rpc.assert_called_once_with(
            "verified-credit-token", "decide_loan",
            {"p_loan": "00000000-0000-0000-0000-000000000099", "p_approve": True, "p_note": None},
        )

    def test_loans_officer_cannot_use_credit_decision_action(self):
        user_id = "00000000-0000-0000-0000-000000000024"
        user = SimpleNamespace(id=user_id, pk=user_id, is_authenticated=True)
        self.client.force_authenticate(user=user, token="verified-loans-token")
        with patch("core.views.resolve_staff_profile", return_value={"role": "loans_officer"}), patch("core.credit._call_rpc") as call_rpc:
            response = self.client.post(
                "/api/v1/credit/actions/decide_loan/",
                {"p_loan": "00000000-0000-0000-0000-000000000099", "p_approve": True},
                format="json",
            )
        self.assertEqual(response.status_code, 403)
        call_rpc.assert_not_called()

    def test_credit_action_rejects_unknown_rpc_fields_before_database_call(self):
        user_id = "00000000-0000-0000-0000-000000000025"
        user = SimpleNamespace(id=user_id, pk=user_id, is_authenticated=True)
        self.client.force_authenticate(user=user, token="verified-credit-token")
        with patch("core.views.resolve_staff_profile", return_value={"role": "credit_officer"}), patch("core.credit._call_rpc") as call_rpc:
            response = self.client.post(
                "/api/v1/credit/actions/decide_loan/",
                {"p_loan": "00000000-0000-0000-0000-000000000099", "p_approve": True, "is_admin": True},
                format="json",
            )
        self.assertEqual(response.status_code, 400)
        call_rpc.assert_not_called()

    def test_credit_document_upload_is_denied_to_credit_decision_officers(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        user_id = "00000000-0000-0000-0000-000000000026"
        user = SimpleNamespace(id=user_id, pk=user_id, is_authenticated=True)
        self.client.force_authenticate(user=user, token="verified-credit-token")
        file = SimpleUploadedFile("identity.pdf", b"%PDF-test", content_type="application/pdf")
        with patch("core.views.resolve_staff_profile", return_value={"role": "credit_officer"}), patch("core.credit._storage_call") as storage_call:
            response = self.client.post(
                "/api/v1/credit/documents/upload/",
                {"loan_id": "00000000-0000-0000-0000-000000000099", "document_type": "national_id", "file": file},
                format="multipart",
            )
        self.assertEqual(response.status_code, 403)
        storage_call.assert_not_called()
