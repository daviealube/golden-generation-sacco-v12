import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.http import JsonResponse
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView


# Explicit allowlist: an unknown database role must never gain a workspace by default.
KNOWN_STAFF_ROLES = {
    "accountant", "admin", "board_chair", "board_credit", "board_member",
    "board_secretary", "board_treasurer", "ceo", "compliance_officer",
    "credit_officer", "hr_admin", "ict_officer", "internal_auditor",
    "loans_officer", "member_services", "procurement_officer",
    "recovery_officer", "supervisory_committee", "teller",
}


class StaffDirectoryUnavailable(APIException):
    status_code = 503
    default_detail = "Staff identity service is temporarily unavailable."
    default_code = "staff_directory_unavailable"


def resolve_staff_profile(user_id, access_token):
    # The caller's own Supabase JWT is used. Existing staff-table RLS must
    # restrict this query to the authenticated user's own staff record.
    query = urlencode({
        "select": "user_id,staff_no,full_name,role,department,employment_status",
        "user_id": "eq." + str(user_id),
        "limit": "2",
    })
    req = Request(
        settings.SUPABASE_URL + "/rest/v1/staff?" + query,
        headers={
            "apikey": settings.SUPABASE_ANON_KEY,
            "Authorization": "Bearer " + access_token,
            "Accept": "application/json",
        },
        method="GET",
    )
    try:
        with urlopen(req, timeout=8) as response:
            rows = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise PermissionDenied("Your staff profile is not authorised for this workspace.") from exc
        raise StaffDirectoryUnavailable() from exc
    except (URLError, TimeoutError, ValueError, OSError) as exc:
        raise StaffDirectoryUnavailable() from exc

    if not isinstance(rows, list) or len(rows) != 1:
        raise PermissionDenied("No unique staff profile is linked to this sign-in.")
    staff = rows[0]
    if str(staff.get("user_id")) != str(user_id):
        raise PermissionDenied("Staff identity verification failed.")
    if staff.get("employment_status") != "active":
        raise PermissionDenied("This staff account is not active.")
    role = staff.get("role")
    if role not in KNOWN_STAFF_ROLES:
        raise PermissionDenied("This staff role has not been authorised for a workspace.")
    return {
        "staff_no": staff.get("staff_no"),
        "full_name": staff.get("full_name"),
        "role": role,
        "department": staff.get("department"),
    }


class HealthView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = []

    def get(self, request):
        return JsonResponse({"status": "ok", "service": "golden-generation-sacco-api", "version": "v1"})


class SessionView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # No browser-supplied role is trusted. Resolve it from the existing
        # staff row under Supabase RLS using the verified user's own JWT.
        profile = resolve_staff_profile(request.user.id, request.auth)
        return Response({
            "authenticated": True,
            "user_id": str(request.user.id),
            "staff": profile,
        })
