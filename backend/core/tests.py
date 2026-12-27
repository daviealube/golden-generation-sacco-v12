import json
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
