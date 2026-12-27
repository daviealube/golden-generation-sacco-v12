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
        with patch("core.views.resolve_staff_profile", return_value={"role": "hr_admin"}), \
             patch("core.hr._count", side_effect=[19, 19, 2, 7, 1]), \
             patch("core.hr._table_get", side_effect=[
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
        with patch("core.views.resolve_staff_profile", return_value={"role": "credit_officer"}), \
             patch("core.hr._table_get", side_effect=[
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
