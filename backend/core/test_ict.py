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
class ICTTicketApiTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()
        self.user_id = "00000000-0000-0000-0000-000000000031"
        user = SimpleNamespace(id=self.user_id, pk=self.user_id, is_authenticated=True)
        self.client.force_authenticate(user=user, token="verified-ict-test-token")

    @patch("core.ict._ticket_request")
    @patch("core.ict.resolve_staff_profile")
    def test_any_active_staff_role_can_submit_a_ticket_and_python_sets_owner(self, resolve, ticket_request):
        resolve.return_value = {
            "role": "credit_officer",
            "full_name": "Test Credit Officer",
            "staff_no": "GGS-C001",
        }
        ticket_request.return_value = [{
            "id": "00000000-0000-0000-0000-000000000041",
            "ticket_no": "GGS-ICT-20261228-A1B2C3",
            "status": "open",
        }]

        response = self.client.post("/api/v1/ict/tickets/", {
            "title": "Unable to access the loan workspace",
            "category": "access",
            "priority": "high",
            "description": "The loan workspace returns an access error after staff login.",
        }, format="json")

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["ticket"]["status"], "open")
        payload = ticket_request.call_args.kwargs["payload"]
        self.assertEqual(payload["created_by"], self.user_id)
        self.assertEqual(payload["requester_name"], "Test Credit Officer")
        self.assertTrue(payload["ticket_no"].startswith("GGS-ICT-"))
        self.assertNotIn("created_by", self.client.post if False else {})

    @patch("core.ict._ticket_request")
    @patch("core.ict.resolve_staff_profile")
    def test_regular_staff_can_only_query_their_own_tickets(self, resolve, ticket_request):
        resolve.return_value = {"role": "teller"}
        ticket_request.return_value = []
        response = self.client.get("/api/v1/ict/tickets/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["access_scope"], "own_requests")
        params = ticket_request.call_args.kwargs["params"]
        self.assertEqual(params["created_by"], "eq." + self.user_id)

    @patch("core.ict._ticket_request")
    @patch("core.ict.resolve_staff_profile")
    def test_ict_officer_can_read_the_queue_without_owner_filter(self, resolve, ticket_request):
        resolve.return_value = {"role": "ict_officer"}
        ticket_request.return_value = []
        response = self.client.get("/api/v1/ict/tickets/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["access_scope"], "ict_queue")
        self.assertNotIn("created_by", ticket_request.call_args.kwargs["params"])

    @patch("core.ict._ticket_request")
    @patch("core.ict.resolve_staff_profile")
    def test_only_ict_officer_or_admin_can_update_tickets(self, resolve, ticket_request):
        resolve.return_value = {"role": "ceo"}
        response = self.client.patch(
            "/api/v1/ict/tickets/00000000-0000-0000-0000-000000000041/",
            {"status": "resolved"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)
        ticket_request.assert_not_called()

    @patch("core.ict._ticket_request")
    @patch("core.ict.resolve_staff_profile")
    def test_ict_ticket_update_is_attributed_to_the_authenticated_staff_user(self, resolve, ticket_request):
        resolve.return_value = {"role": "ict_officer"}
        ticket_request.return_value = [{"id": "00000000-0000-0000-0000-000000000041", "status": "resolved"}]
        response = self.client.patch(
            "/api/v1/ict/tickets/00000000-0000-0000-0000-000000000041/",
            {"status": "resolved", "resolution_notes": "Access restored and verified."},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        payload = ticket_request.call_args.kwargs["payload"]
        self.assertEqual(payload["updated_by"], self.user_id)
        self.assertEqual(payload["status"], "resolved")
        self.assertIn("resolved_at", payload)

    @patch("core.ict._ticket_request")
    @patch("core.ict.resolve_staff_profile")
    def test_ticket_submission_rejects_browser_supplied_owner_or_status(self, resolve, ticket_request):
        resolve.return_value = {"role": "teller", "full_name": "Test Teller"}
        response = self.client.post("/api/v1/ict/tickets/", {
            "title": "Request system access",
            "category": "access",
            "priority": "normal",
            "description": "Please enable access to the monthly reconciliation workspace.",
            "created_by": "00000000-0000-0000-0000-000000000099",
            "status": "resolved",
        }, format="json")
        self.assertEqual(response.status_code, 400)
        ticket_request.assert_not_called()
