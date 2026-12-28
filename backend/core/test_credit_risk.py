from django.test import SimpleTestCase
from rest_framework.test import APIClient
from types import SimpleNamespace
from unittest.mock import patch


class CreditPortfolioRiskCalculationTests(SimpleTestCase):
    def setUp(self):
        self.loans = [
            {"id": "loan-a", "product_code": "development", "outstanding": "80000"},
            {"id": "loan-b", "product_code": "emergency", "outstanding": "20000"},
            {"id": "loan-c", "product_code": "development", "outstanding": "50000"},
        ]

    def test_ageing_and_par_use_unpaid_installments_and_full_loan_exposure(self):
        from core.credit_risk import build_portfolio_risk
        schedules = [
            {"loan_id": "loan-a", "due_date": "2026-11-01", "installment_amount": "10000",
             "principal_paid": "4000", "interest_paid": "1000", "status": "partial"},
            {"loan_id": "loan-a", "due_date": "2026-12-10", "installment_amount": "5000",
             "principal_paid": "0", "interest_paid": "0", "status": "pending"},
            {"loan_id": "loan-b", "due_date": "2026-09-01", "installment_amount": "3000",
             "principal_paid": "0", "interest_paid": "0", "status": "overdue"},
            {"loan_id": "loan-c", "due_date": "2026-12-31", "installment_amount": "7000",
             "principal_paid": "0", "interest_paid": "0", "status": "pending"},
            {"loan_id": "loan-c", "due_date": "2026-10-01", "installment_amount": "1000",
             "principal_paid": "1000", "interest_paid": "0", "status": "partial"},
        ]
        report = build_portfolio_risk(self.loans, schedules, "2026-12-28")
        self.assertEqual(report["portfolio"]["disbursed_loan_count"], 3)
        self.assertEqual(report["portfolio"]["total_outstanding"], "150000.00")
        self.assertEqual(report["portfolio"]["total_overdue_installments"], "13000.00")
        self.assertEqual(report["ageing"]["31_60_days"]["overdue_amount"], "5000.00")
        self.assertEqual(report["ageing"]["over_90_days"]["overdue_amount"], "3000.00")
        self.assertEqual(report["portfolio_at_risk"]["par30_outstanding"], "100000.00")
        self.assertEqual(report["portfolio_at_risk"]["par30_percent"], "66.67")
        self.assertEqual(report["portfolio_at_risk"]["par90_outstanding"], "20000.00")
        self.assertEqual(report["portfolio_at_risk"]["par90_percent"], "13.33")

    def test_exactly_30_and_90_days_late_enter_the_correct_par_bands(self):
        from core.credit_risk import build_portfolio_risk
        loans = [
            {"id": "loan-30", "product_code": "development", "outstanding": "10000"},
            {"id": "loan-90", "product_code": "emergency", "outstanding": "20000"},
        ]
        schedules = [
            {"loan_id": "loan-30", "due_date": "2026-11-28", "installment_amount": "1000",
             "principal_paid": "0", "interest_paid": "0", "status": "overdue"},
            {"loan_id": "loan-90", "due_date": "2026-09-29", "installment_amount": "2000",
             "principal_paid": "0", "interest_paid": "0", "status": "overdue"},
        ]
        report = build_portfolio_risk(loans, schedules, "2026-12-28")
        self.assertEqual(report["portfolio_at_risk"]["par30_loan_count"], 2)
        self.assertEqual(report["portfolio_at_risk"]["par90_loan_count"], 1)
        self.assertEqual(report["ageing"]["1_30_days"]["overdue_amount"], "1000.00")
        self.assertEqual(report["ageing"]["61_90_days"]["overdue_amount"], "2000.00")

    def test_no_outstanding_portfolio_returns_null_par_percentages(self):
        from core.credit_risk import build_portfolio_risk
        report = build_portfolio_risk([], [], "2026-12-28")
        self.assertIsNone(report["portfolio_at_risk"]["par30_percent"])
        self.assertIsNone(report["portfolio_at_risk"]["par90_percent"])

    def test_endpoint_is_role_gated_and_reads_with_callers_token(self):
        user_id = "00000000-0000-0000-0000-000000000041"
        user = SimpleNamespace(id=user_id, pk=user_id, is_authenticated=True)
        client = APIClient()
        client.force_authenticate(user=user, token="verified-risk-token")
        with patch("core.credit_risk.resolve_staff_profile", return_value={"role": "recovery_officer"}), patch(
            "core.credit_risk._table_get", side_effect=[
                [{"id": "loan-a", "product_code": "development", "outstanding": "1000"}],
                [],
            ],
        ) as table_get:
            response = client.get("/api/v1/credit/portfolio-risk/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["engine"], "python_credit_portfolio_risk_v1")
        self.assertEqual(table_get.call_count, 2)
        self.assertTrue(all(call.args[0] == "verified-risk-token" for call in table_get.call_args_list))

    def test_unrelated_role_cannot_view_portfolio_risk(self):
        user_id = "00000000-0000-0000-0000-000000000042"
        user = SimpleNamespace(id=user_id, pk=user_id, is_authenticated=True)
        client = APIClient()
        client.force_authenticate(user=user, token="verified-hr-token")
        with patch("core.credit_risk.resolve_staff_profile", return_value={"role": "hr_admin"}), patch(
            "core.credit_risk._table_get"
        ) as table_get:
            response = client.get("/api/v1/credit/portfolio-risk/")
        self.assertEqual(response.status_code, 403)
        table_get.assert_not_called()
