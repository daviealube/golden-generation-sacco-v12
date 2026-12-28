from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from rest_framework.test import APIClient


class RecoverySummaryTests(SimpleTestCase):
    def test_summary_counts_unpaid_overdue_instalments_and_due_followups(self):
        from core.recovery import build_recovery_summary

        cases = [
            {"id": "case-1", "loan_id": "loan-1", "status": "open", "next_follow_up": "2026-12-28"},
            {"id": "case-2", "loan_id": "loan-2", "status": "resolved", "next_follow_up": "2026-12-20"},
        ]
        interactions = [
            {"outcome": "promise_to_pay", "promise_date": "2026-12-28"},
            {"outcome": "contacted", "promise_date": None},
        ]
        loans = [
            {"id": "loan-1", "outstanding": "50000", "status": "disbursed"},
            {"id": "loan-2", "outstanding": "10000", "status": "disbursed"},
        ]
        schedules = [
            {"loan_id": "loan-1", "due_date": "2026-12-01", "installment_amount": "5000",
             "principal_paid": "2000", "interest_paid": "500", "status": "partial"},
            {"loan_id": "loan-1", "due_date": "2026-12-20", "installment_amount": "3000",
             "principal_paid": "0", "interest_paid": "0", "status": "pending"},
            {"loan_id": "loan-2", "due_date": "2026-12-01", "installment_amount": "1000",
             "principal_paid": "1000", "interest_paid": "0", "status": "paid"},
            {"loan_id": "loan-2", "due_date": "2026-12-29", "installment_amount": "2000",
             "principal_paid": "0", "interest_paid": "0", "status": "pending"},
        ]
        result = build_recovery_summary(cases, interactions, loans, schedules, "2026-12-28")
        self.assertEqual(result["active_case_count"], 1)
        self.assertEqual(result["cases_with_current_arrears"], 1)
        self.assertEqual(result["overdue_installment_count"], 2)
        self.assertEqual(result["total_arrears"], "5,500.00".replace(",", ""))
        self.assertEqual(result["follow_ups_due"], 1)
        self.assertEqual(result["payment_promises_due"], 1)

    def test_endpoint_returns_rls_scoped_data_using_callers_token(self):
        user_id = "00000000-0000-0000-0000-000000000051"
        user = SimpleNamespace(id=user_id, pk=user_id, is_authenticated=True)
        client = APIClient()
        client.force_authenticate(user=user, token="recovery-user-token")
        with patch("core.recovery.resolve_staff_profile", return_value={"role": "recovery_officer"}), patch(
            "core.recovery.timezone.localdate", return_value=__import__("datetime").date(2026, 12, 28)
        ), patch("core.recovery._table_get", side_effect=[[], [], [], []]) as table_get:
            response = client.get("/api/v1/recovery/workspace/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["engine"], "python_recovery_workspace_v1")
        self.assertEqual(response.json()["staff_role"], "recovery_officer")
        self.assertEqual(table_get.call_count, 4)
        self.assertTrue(all(call.args[0] == "recovery-user-token" for call in table_get.call_args_list))

    def test_unrelated_role_cannot_read_recovery_workspace(self):
        user_id = "00000000-0000-0000-0000-000000000052"
        user = SimpleNamespace(id=user_id, pk=user_id, is_authenticated=True)
        client = APIClient()
        client.force_authenticate(user=user, token="hr-user-token")
        with patch("core.recovery.resolve_staff_profile", return_value={"role": "hr_admin"}), patch(
            "core.recovery._table_get"
        ) as table_get:
            response = client.get("/api/v1/recovery/workspace/")
        self.assertEqual(response.status_code, 403)
        table_get.assert_not_called()
