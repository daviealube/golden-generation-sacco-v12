import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.utils import timezone
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView


HR_ADMIN_ROLES = {"admin", "hr_admin"}
HR_TABLES = {
    "staff",
    "hr_employee_records",
    "hr_leave_requests",
    "hr_attendance_records",
    "hr_performance_reviews",
    "hr_service_requests",
    "hr_payroll_periods",
}
TABLE_COUNT_COLUMNS = {
    "staff": "user_id",
    "hr_employee_records": "user_id",
}


class HRDataUnavailable(APIException):
    status_code = 503
    default_detail = "Human resources data is temporarily unavailable."
    default_code = "hr_data_unavailable"


def _table_get(access_token, table, params):
    if table not in HR_TABLES:
        raise ValueError("Table is not available through the HR API.")
    query = urlencode(params, doseq=True)
    request = Request(
        settings.SUPABASE_URL + "/rest/v1/" + table + "?" + query,
        headers={
            "apikey": settings.SUPABASE_ANON_KEY,
            "Authorization": "Bearer " + access_token,
            "Accept": "application/json",
            "Prefer": "count=exact",
        },
        method="GET",
    )
    try:
        with urlopen(request, timeout=8) as response:
            payload = json.loads(response.read().decode("utf-8"))
            content_range = response.headers.get("Content-Range", "")
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise PermissionDenied("Your staff account cannot access this HR information.") from exc
        raise HRDataUnavailable() from exc
    except (URLError, TimeoutError, ValueError, OSError) as exc:
        raise HRDataUnavailable() from exc

    if not isinstance(payload, list):
        raise HRDataUnavailable()
    total = None
    if "/" in content_range:
        try:
            total = int(content_range.rsplit("/", 1)[1])
        except (TypeError, ValueError):
            total = None
    return payload, total


def _count(access_token, table, filters=None):
    params = {"select": TABLE_COUNT_COLUMNS.get(table, "id"), "limit": "1"}
    params.update(filters or {})
    _, total = _table_get(access_token, table, params)
    return total if total is not None else 0


class HRDashboardView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from .views import resolve_staff_profile

        profile = resolve_staff_profile(request.user.id, request.auth)
        if profile["role"] not in HR_ADMIN_ROLES:
            raise PermissionDenied("The HR management dashboard is restricted to authorised HR administrators.")

        today = timezone.localdate().isoformat()
        token = request.auth
        active_staff = _count(token, "staff", {"employment_status": "eq.active"})
        employee_profiles = _count(token, "hr_employee_records")
        pending_leave = _count(token, "hr_leave_requests", {"status": "eq.pending"})
        attendance_today = _count(token, "hr_attendance_records", {"work_date": "eq." + today})
        open_service_requests = _count(
            token,
            "hr_service_requests",
            {"status": "in.(submitted,assigned,in_progress)"},
        )
        recent_leave, _ = _table_get(token, "hr_leave_requests", {
            "select": "id,employee_user_id,leave_type,start_date,end_date,days_requested,status,created_at",
            "order": "created_at.desc",
            "limit": "5",
        })
        recent_service, _ = _table_get(token, "hr_service_requests", {
            "select": "id,request_reference,employee_user_id,request_type,subject,priority,status,created_at",
            "order": "created_at.desc",
            "limit": "5",
        })
        payroll_periods, _ = _table_get(token, "hr_payroll_periods", {
            "select": "id,period_code,period_start,period_end,pay_date,status,employee_count,gross_total,net_total",
            "order": "created_at.desc",
            "limit": "5",
        })
        return Response({
            "access_scope": "hr_administration",
            "as_at": today,
            "metrics": {
                "active_staff": active_staff,
                "employee_profiles": employee_profiles,
                "pending_leave_requests": pending_leave,
                "attendance_records_today": attendance_today,
                "open_hr_service_requests": open_service_requests,
            },
            "recent_leave_requests": recent_leave,
            "recent_service_requests": recent_service,
            "recent_payroll_periods": payroll_periods,
        })


class HRMyRecordsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from .views import resolve_staff_profile

        resolve_staff_profile(request.user.id, request.auth)
        user_id = str(request.user.id)
        own_filter = {"employee_user_id": "eq." + user_id}
        employee, _ = _table_get(request.auth, "hr_employee_records", {
            "select": "user_id,department,job_title,employment_type,work_location,supervisor_user_id,start_date,probation_end_date,contract_end_date",
            "user_id": "eq." + user_id,
            "limit": "1",
        })
        leave, _ = _table_get(request.auth, "hr_leave_requests", {
            "select": "id,leave_type,start_date,end_date,days_requested,reason,status,review_note,created_at",
            **own_filter,
            "order": "created_at.desc",
            "limit": "20",
        })
        attendance, _ = _table_get(request.auth, "hr_attendance_records", {
            "select": "id,work_date,clock_in,clock_out,break_minutes,attendance_status,supervisor_note",
            **own_filter,
            "order": "work_date.desc",
            "limit": "31",
        })
        performance, _ = _table_get(request.auth, "hr_performance_reviews", {
            "select": "id,review_period,review_date,overall_rating,strengths,improvement_areas,goals,status,published_at",
            **own_filter,
            "status": "in.(published,acknowledged)",
            "order": "review_date.desc",
            "limit": "10",
        })
        return Response({
            "access_scope": "own_staff_records",
            "employee_profile": employee[0] if employee else None,
            "leave_requests": leave,
            "attendance_records": attendance,
            "published_performance_reviews": performance,
        })
