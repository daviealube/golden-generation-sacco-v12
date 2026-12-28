import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

from django.conf import settings
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .views import resolve_staff_profile


ICT_READ_ALL_ROLES = {"admin", "ceo", "ict_officer", "internal_auditor"}
ICT_MANAGE_ROLES = {"admin", "ict_officer"}
STAFF_ROLES = {
    "accountant", "admin", "board_chair", "board_credit", "board_member",
    "board_secretary", "board_treasurer", "ceo", "compliance_officer",
    "credit_officer", "hr_admin", "ict_officer", "internal_auditor",
    "loans_officer", "member_services", "procurement_officer",
    "recovery_officer", "supervisory_committee", "teller",
}
TICKET_CATEGORIES = {"hardware", "software", "network", "access", "email", "security", "other"}
TICKET_PRIORITIES = {"low", "normal", "high", "critical"}
TICKET_STATUSES = {"open", "assigned", "in_progress", "waiting_user", "resolved", "closed"}
TICKET_SELECT = (
    "id,ticket_no,title,category,priority,description,requester_name,assigned_to,"
    "status,resolution_notes,created_by,updated_by,created_at,updated_at,resolved_at"
)


class ICTDataUnavailable(APIException):
    status_code = 503
    default_detail = "ICT service data is temporarily unavailable."
    default_code = "ict_data_unavailable"


def _ticket_request(token, method, params=None, payload=None):
    url = settings.SUPABASE_URL + "/rest/v1/ict_support_tickets"
    if params:
        url += "?" + urlencode(params, doseq=True)
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {
        "apikey": settings.SUPABASE_ANON_KEY,
        "Authorization": "Bearer " + token,
        "Accept": "application/json",
    }
    if body is not None:
        headers["Content-Type"] = "application/json"
        headers["Prefer"] = "return=representation"
    request = Request(url, data=body, headers=headers, method=method)
    try:
        with urlopen(request, timeout=12) as response:
            raw = response.read().decode("utf-8")
            data = json.loads(raw) if raw else []
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            detail = json.loads(raw)
            message = detail.get("message") or detail.get("details") or "ICT request was rejected."
        except (ValueError, AttributeError):
            message = "ICT request was rejected."
        if exc.code in (401, 403):
            raise PermissionDenied(message) from exc
        error = APIException(message)
        error.status_code = 400 if 400 <= exc.code < 500 else 502
        raise error from exc
    except (URLError, TimeoutError, ValueError, OSError) as exc:
        raise ICTDataUnavailable() from exc
    if not isinstance(data, list):
        raise ICTDataUnavailable()
    return data


def _text(value, field, maximum, minimum=1):
    if not isinstance(value, str):
        raise ValidationError({field: "Enter text for this field."})
    value = value.strip()
    if len(value) < minimum or len(value) > maximum:
        raise ValidationError({field: "This field must contain between %s and %s characters." % (minimum, maximum)})
    return value


class ICTTicketListCreateView(APIView):
    """Staff self-service ticket submission and role-scoped ICT queue."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        profile = resolve_staff_profile(request.user.id, request.auth)
        params = {
            "select": TICKET_SELECT,
            "order": "created_at.desc",
            "limit": "100",
        }
        if profile["role"] not in ICT_READ_ALL_ROLES:
            params["created_by"] = "eq." + str(request.user.id)
        tickets = _ticket_request(request.auth, "GET", params=params)
        counts = {status: 0 for status in TICKET_STATUSES}
        for ticket in tickets:
            if ticket.get("status") in counts:
                counts[ticket["status"]] += 1
        return Response({
            "ok": True,
            "access_scope": "ict_queue" if profile["role"] in ICT_READ_ALL_ROLES else "own_requests",
            "staff_role": profile["role"],
            "summary": {
                "tickets_returned": len(tickets),
                "open": counts["open"],
                "assigned": counts["assigned"],
                "in_progress": counts["in_progress"],
                "waiting_user": counts["waiting_user"],
                "resolved": counts["resolved"],
                "closed": counts["closed"],
            },
            "tickets": tickets,
        })

    def post(self, request):
        profile = resolve_staff_profile(request.user.id, request.auth)
        if profile["role"] not in STAFF_ROLES:
            raise PermissionDenied("Only active SACCO staff may submit ICT support requests.")
        data = request.data
        if not isinstance(data, dict):
            raise ValidationError("Submit the ICT request as a JSON object.")
        allowed = {"title", "category", "priority", "description"}
        unknown = set(data.keys()) - allowed
        if unknown:
            raise ValidationError({"fields": "Unsupported fields: " + ", ".join(sorted(unknown))})
        title = _text(data.get("title"), "title", 140)
        description = _text(data.get("description"), "description", 5000, minimum=10)
        category = data.get("category")
        priority = data.get("priority", "normal")
        if not isinstance(category, str) or category not in TICKET_CATEGORIES:
            raise ValidationError({"category": "Choose a valid ICT category."})
        if not isinstance(priority, str) or priority not in TICKET_PRIORITIES:
            raise ValidationError({"priority": "Choose low, normal, high or critical."})

        now = timezone.now()
        ticket_no = "GGS-ICT-" + now.strftime("%Y%m%d") + "-" + uuid4().hex[:6].upper()
        payload = {
            "ticket_no": ticket_no,
            "title": title,
            "category": category,
            "priority": priority,
            "description": description,
            "requester_name": profile.get("full_name") or profile.get("staff_no"),
            "status": "open",
            "created_by": str(request.user.id),
        }
        created = _ticket_request(request.auth, "POST", payload=payload)
        if len(created) != 1:
            raise ICTDataUnavailable("The ICT ticket could not be confirmed after submission.")
        return Response({"ok": True, "ticket": created[0]}, status=201)


class ICTTicketDetailView(APIView):
    """ICT/admin-only ticket assignment and status updates."""
    permission_classes = [IsAuthenticated]

    def patch(self, request, ticket_id):
        profile = resolve_staff_profile(request.user.id, request.auth)
        if profile["role"] not in ICT_MANAGE_ROLES:
            raise PermissionDenied("Only ICT Officers and administrators may update ICT tickets.")
        try:
            ticket_uuid = str(UUID(str(ticket_id)))
        except (TypeError, ValueError, AttributeError) as exc:
            raise NotFound("ICT ticket not found.") from exc

        data = request.data
        if not isinstance(data, dict):
            raise ValidationError("Submit ticket updates as a JSON object.")
        allowed = {"status", "assigned_to", "resolution_notes"}
        unknown = set(data.keys()) - allowed
        if unknown:
            raise ValidationError({"fields": "Unsupported fields: " + ", ".join(sorted(unknown))})
        if not data:
            raise ValidationError("Supply at least one ticket field to update.")

        payload = {"updated_by": str(request.user.id)}
        if "status" in data:
            if not isinstance(data["status"], str) or data["status"] not in TICKET_STATUSES:
                raise ValidationError({"status": "Choose a valid ICT ticket status."})
            payload["status"] = data["status"]
            if data["status"] == "resolved":
                payload["resolved_at"] = timezone.now().isoformat()
            elif data["status"] in {"open", "assigned", "in_progress", "waiting_user"}:
                payload["resolved_at"] = None
        if "assigned_to" in data:
            assigned = data["assigned_to"]
            if assigned is not None and (not isinstance(assigned, str) or len(assigned.strip()) > 120):
                raise ValidationError({"assigned_to": "Enter an ICT assignee name or staff number (maximum 120 characters)."})
            payload["assigned_to"] = assigned.strip() if isinstance(assigned, str) else None
        if "resolution_notes" in data:
            note = data["resolution_notes"]
            if note is not None and (not isinstance(note, str) or len(note.strip()) > 5000):
                raise ValidationError({"resolution_notes": "Resolution notes must be no more than 5,000 characters."})
            payload["resolution_notes"] = note.strip() if isinstance(note, str) else None

        updated = _ticket_request(
            request.auth, "PATCH",
            params={"id": "eq." + ticket_uuid, "select": TICKET_SELECT},
            payload=payload,
        )
        if not updated:
            raise NotFound("ICT ticket not found or not available for update.")
        return Response({"ok": True, "ticket": updated[0]})
