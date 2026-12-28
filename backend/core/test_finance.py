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
class FinanceWorkspaceApiTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()
        self.user_id = "00000000-0000-0000-0000-000000000051"
        user = SimpleNamespace(id=self.user_id, pk=self.user_id, is_authenticated=True)
        self.client.force_authenticate(user=user, token="verified-finance-test-token")

    @patch("core.finance._finance_get")
    @patch("core.finance.resolve_staff_profile")
    def test_accountant_receives_read_only_finance_datasets_and_summary(self, resolve, finance_get):
        resolve.return_value = {"role": "accountant"}
        fixtures = {
            "accounting_trial_balance": [
                {"account_type": "asset", "normal_balance": "debit", "closing_debit": "1200", "closing_credit": "0"},
                {"account_type": "income", "normal_balance": "credit", "closing_debit": "0", "closing_credit": "500"},
                {"account_type": "expense", "normal_balance": "debit", "closing_debit": "200", "closing_credit": "0"},
            ],
            "accounting_posted_ledger": [
                {"journal_entry_id": "entry-1", "debit": "200", "credit": "200"}
            ],
            "chart_of_accounts": [{"is_active": True}],
            "accounting_periods": [{"status": "open"}],
            "journal_entries": [{"status": "posted"}],
            "cashbook_transactions": [],
            "bank_reconciliations": [{"status": "open"}],
            "accounting_audit_events": [],
        }
        finance_get.side_effect = lambda token, table, params: fixtures[table]

        response = self.client.get("/api/v1/finance/workspace/")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["read_only"])
        self.assertEqual(payload["access_scope"], "finance_workspace")
        self.assertEqual(payload["summary"]["assets"], "1200.00")
        self.assertEqual(payload["summary"]["income"], "500.00")
        self.assertEqual(payload["summary"]["expenses"], "200.00")
        self.assertEqual(payload["summary"]["net_surplus"], "300.00")
        self.assertEqual(payload["summary"]["posted_journals_returned"], 1)
        self.assertEqual(payload["summary"]["open_bank_reconciliations"], 1)

    @patch("core.finance._finance_get")
    @patch("core.finance.resolve_staff_profile")
    def test_non_finance_staff_are_denied_without_database_reads(self, resolve, finance_get):
        resolve.return_value = {"role": "credit_officer"}
        response = self.client.get("/api/v1/finance/workspace/")
        self.assertEqual(response.status_code, 403)
        finance_get.assert_not_called()

    @patch("core.finance._finance_get")
    @patch("core.finance.resolve_staff_profile")
    def test_supervisory_committee_receives_only_accounting_audit_events(self, resolve, finance_get):
        resolve.return_value = {"role": "supervisory_committee"}
        finance_get.return_value = [{"id": 1, "action": "posted"}]
        response = self.client.get("/api/v1/finance/workspace/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["access_scope"], "accounting_audit_oversight")
        finance_get.assert_called_once()
        self.assertEqual(finance_get.call_args.args[1], "accounting_audit_events")

    @patch("core.finance._finance_get")
    @patch("core.finance.resolve_staff_profile")
    def test_date_range_is_validated_before_any_database_reads(self, resolve, finance_get):
        resolve.return_value = {"role": "accountant"}
        response = self.client.get(
            "/api/v1/finance/workspace/?start_date=2026-12-31&end_date=2026-01-01"
        )
        self.assertEqual(response.status_code, 400)
        finance_get.assert_not_called()

    @patch("core.finance._finance_get")
    @patch("core.finance.resolve_staff_profile")
    def test_date_filters_are_passed_to_posted_ledger_journals_and_cashbook(self, resolve, finance_get):
        resolve.return_value = {"role": "accountant"}
        finance_get.return_value = []
        response = self.client.get(
            "/api/v1/finance/workspace/?start_date=2026-01-01&end_date=2026-12-31"
        )
        self.assertEqual(response.status_code, 200)
        params_by_table = {
            call.args[1]: call.args[2]
            for call in finance_get.call_args_list
        }
        self.assertEqual(
            params_by_table["accounting_posted_ledger"]["entry_date"],
            ["gte.2026-01-01", "lte.2026-12-31"],
        )
        self.assertEqual(
            params_by_table["journal_entries"]["entry_date"],
            ["gte.2026-01-01", "lte.2026-12-31"],
        )
        self.assertEqual(
            params_by_table["cashbook_transactions"]["transaction_date"],
            ["gte.2026-01-01", "lte.2026-12-31"],
        )

    @patch("core.finance._finance_get")
    @patch("core.finance.resolve_staff_profile")
    def test_api_has_no_transaction_posting_path(self, resolve, finance_get):
        resolve.return_value = {"role": "accountant"}
        response = self.client.post("/api/v1/finance/workspace/", {}, format="json")
        self.assertEqual(response.status_code, 405)
        finance_get.assert_not_called()
