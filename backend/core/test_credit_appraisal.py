from decimal import Decimal

from django.test import SimpleTestCase
from rest_framework.test import APIClient
from types import SimpleNamespace
from unittest.mock import patch


class CreditAppraisalCalculationTests(SimpleTestCase):
    def setUp(self):
        self.loan = {
            "id": "00000000-0000-0000-0000-000000000099",
            "principal": "100000", "months": 12, "rate_pct": "12",
            "asset_value": "0", "status": "under_review",
        }
        self.member = {
            "member_no": "GGS-TEST001", "full_name": "Test Member",
            "status": "active", "gross_salary": "60000",
        }
        self.balance = {
            "deposits": "50000", "free_deposits": "30000",
            "loan_outstanding": "0",
        }
        self.product = {
            "code": "development", "name": "Development Loan",
            "rate_pct": "12", "rate_period": "year", "rate_type": "reducing",
            "limit_basis": "deposits_multiple", "limit_factor": "3",
            "cap_amount": None, "max_months": 60, "needs_guarantors": True,
        }

    def test_reducing_balance_appraisal_uses_product_rules_and_decimal_values(self):
        from core.credit_appraisal import build_appraisal
        result = build_appraisal(self.loan, self.member, self.balance, self.product, [
            {"pledged_amount": "60000", "status": "accepted"},
            {"pledged_amount": "90000", "status": "pending"},
        ])
        self.assertEqual(result["capacity"]["product_limit"], "150000.00")
        self.assertEqual(result["capacity"]["accepted_guarantor_cover"], "60000.00")
        self.assertEqual(result["capacity"]["combined_security_cover"], "90000.00")
        self.assertEqual(result["capacity"]["security_coverage_percent"], "90.00")
        self.assertEqual(result["repayment"]["estimated_monthly_installment"], "8884.88")
        self.assertEqual(result["affordability"]["instalment_to_gross_salary_percent"], "14.81")
        self.assertIn("Available member deposits and accepted guarantor cover are below the requested principal.", result["risk_flags"])
        self.assertEqual(result["decision"], "human_review_required")
        self.assertEqual(result["risk_level"], "moderate")

    def test_deposit_multiple_limit_deducts_existing_loan_exposure_and_fee_is_disclosed(self):
        from core.credit_appraisal import build_appraisal
        loan = dict(self.loan, fee_amount="1000")
        balance = dict(self.balance, loan_outstanding="20000")
        result = build_appraisal(loan, self.member, balance, self.product, [
            {"pledged_amount": "60000", "status": "accepted"},
        ])
        self.assertEqual(result["capacity"]["product_limit"], "130000.00")
        self.assertEqual(result["requested"]["fee_amount"], "1000.00")
        self.assertEqual(result["repayment"]["estimated_total_cost_including_fee"], "107618.55")

    def test_flat_monthly_rate_is_not_mistaken_for_annual_rate(self):
        from core.credit_appraisal import _repayment
        payment, interest = _repayment(Decimal("10000"), Decimal("5"), "month", "flat", 3)
        self.assertEqual(payment.quantize(Decimal("0.01")), Decimal("3833.33"))
        self.assertEqual(interest.quantize(Decimal("0.01")), Decimal("1500.00"))

    def test_missing_salary_is_flagged_for_manual_affordability_review(self):
        from core.credit_appraisal import build_appraisal
        member = dict(self.member, gross_salary=None)
        result = build_appraisal(self.loan, member, self.balance, self.product, [
            {"pledged_amount": "100000", "status": "accepted"},
        ])
        self.assertFalse(result["affordability"]["salary_data_available"])
        self.assertIn("Gross salary is unavailable; affordability requires manual verification.", result["risk_flags"])

    def test_appraisal_endpoint_is_role_gated_and_uses_callers_token(self):
        user_id = "00000000-0000-0000-0000-000000000031"
        user = SimpleNamespace(id=user_id, pk=user_id, is_authenticated=True)
        client = APIClient()
        client.force_authenticate(user=user, token="verified-credit-token")
        loan_id = "00000000-0000-0000-0000-000000000099"
        loan = dict(self.loan, member_id="00000000-0000-0000-0000-000000000001", product_code="development")
        member = dict(self.member, id=loan["member_id"])
        with patch("core.credit_appraisal.resolve_staff_profile", return_value={"role": "credit_officer"}), patch(
            "core.credit_appraisal._table_get", side_effect=[
                [loan], [member], [self.product], [self.balance], []
            ]
        ) as table_get:
            response = client.post("/api/v1/credit/appraisal/", {"loan_id": loan_id}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["engine"], "python_credit_appraisal_v1")
        self.assertEqual(table_get.call_count, 5)
        self.assertTrue(all(call.args[0] == "verified-credit-token" for call in table_get.call_args_list))

    def test_unrelated_role_cannot_run_appraisal(self):
        user_id = "00000000-0000-0000-0000-000000000032"
        user = SimpleNamespace(id=user_id, pk=user_id, is_authenticated=True)
        client = APIClient()
        client.force_authenticate(user=user, token="verified-hr-token")
        with patch("core.credit_appraisal.resolve_staff_profile", return_value={"role": "hr_admin"}), patch(
            "core.credit_appraisal._table_get"
        ) as table_get:
            response = client.post(
                "/api/v1/credit/appraisal/",
                {"loan_id": "00000000-0000-0000-0000-000000000099"},
                format="json",
            )
        self.assertEqual(response.status_code, 403)
        table_get.assert_not_called()
