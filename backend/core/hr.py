import json
from concurrent.futures import ThreadPoolExecutor, as_completed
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
HR_WORKSPACE_DATASETS = {
    "hrStaff": ("staff", "user_id,staff_no,full_name,role,department,employment_status,hired_at", "staff_no", 1000),
    "hrEmployees": ("hr_employee_records", "*", "department", 1000),
    "hrLeaves": ("hr_leave_requests", "*", "created_at.desc", 1000),
    "hrAttendance": ("hr_attendance_records", "*", "work_date.desc", 1000),
    "hrReviews": ("hr_performance_reviews", "*", "review_date.desc", 1000),
    "hrCases": ("hr_disciplinary_cases", "*", "incident_date.desc", 500),
    "hrDocuments": ("hr_staff_documents", "*", "created_at.desc", 500),
    "hrAudit": ("hr_audit_events", "*", "changed_at.desc", 500),
    "hrPayrollPeriods": ("hr_payroll_periods", "*", "pay_date.desc", 500),
    "hrPayrollEntries": ("hr_payroll_entries", "*", "created_at.desc", 1000),
    "hrSalaryComponents": ("hr_salary_components", "*", "effective_from.desc", 500),
    "hrShiftTemplates": ("hr_shift_templates", "*", "shift_name", 500),
    "hrShiftAssignments": ("hr_shift_assignments", "*", "shift_date.desc", 1000),
    "hrOvertimeRequests": ("hr_overtime_requests", "*", "work_date.desc", 1000),
    "hrBenefitPlans": ("hr_benefit_plans", "*", "plan_name", 500),
    "hrEmployeeBenefits": ("hr_employee_benefits", "*", "created_at.desc", 1000),
    "hrSafetyIncidents": ("hr_safety_incidents", "*", "incident_date.desc", 1000),
    "hrSafetyInspections": ("hr_safety_inspections", "*", "inspection_date.desc", 500),
    "hrCompetencyCatalog": ("hr_competency_catalog", "*", "competency_name", 500),
    "hrEmployeeCompetencies": ("hr_employee_competencies", "*", "created_at.desc", 1000),
    "hrCareerPlans": ("hr_career_development_plans", "*", "created_at.desc", 1000),
    "hrSuccessionPlans": ("hr_succession_plans", "*", "created_at.desc", 500),
    "hrSuccessionCandidates": ("hr_succession_candidates", "*", "created_at.desc", 1000),
    "hrComplianceObligations": ("hr_compliance_obligations", "*", "due_date.asc.nullslast", 1000),
    "hrLeaveEntitlements": ("hr_leave_entitlements", "*", "leave_year.desc", 1000),
    "hrWorkforcePlans": ("hr_workforce_plans", "*", "created_at.desc", 500),
    "hrEngagementSurveys": ("hr_engagement_surveys", "*", "created_at.desc", 500),
    "hrServiceRequests": ("hr_service_requests", "*", "created_at.desc", 1000),
    "hrAssetAssignments": ("hr_asset_assignments", "*", "created_at.desc", 1000),
    "hrTravelRequests": ("hr_travel_requests", "*", "created_at.desc", 500),
    "hrRecognitionAwards": ("hr_recognition_awards", "*", "award_date.desc", 500),
    "hrEmployeeDocumentIndex": ("hr_employee_document_index", "*", "created_at.desc", 1000),
    "hrJobRequisitions": ("hr_job_requisitions", "*", "created_at.desc", 300),
    "hrCandidates": ("hr_candidates", "*", "created_at.desc", 500),
    "hrOnboardingTasks": ("hr_onboarding_tasks", "*", "due_date.asc.nullslast", 500),
    "hrTrainingCourses": ("hr_training_courses", "*", "start_date.desc", 300),
    "hrTrainingRecords": ("hr_training_records", "*", "created_at.desc", 500),
    "hrEmploymentActions": ("hr_employment_actions", "*", "created_at.desc", 300),
    "hrEmployeeClaims": ("hr_employee_claims", "*", "created_at.desc", 300),
    "hrGrievanceCases": ("hr_grievance_cases", "*", "created_at.desc", 300),
    "hrExitCases": ("hr_exit_cases", "*", "created_at.desc", 300),
    "hrPolicyDocuments": ("hr_policy_documents", "*", "created_at.desc", 300),
    "hrPolicyAcknowledgements": ("hr_policy_acknowledgements", "*", "created_at.desc", 500),
}
HR_TABLES = {"hr_employee_records", "hr_leave_requests", "hr_attendance_records",
             "hr_performance_reviews", "hr_service_requests", "hr_payroll_periods"}
HR_TABLES.update(item[0] for item in HR_WORKSPACE_DATASETS.values())
TABLE_COUNT_COLUMNS = {"staff": "user_id", "hr_employee_records": "user_id"}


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


def _resolve_staff(request):
    from .views import resolve_staff_profile
    return resolve_staff_profile(request.user.id, request.auth)


class HRWorkspaceView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        profile = _resolve_staff(request)
        if profile["role"] not in HR_ADMIN_ROLES:
            raise PermissionDenied("The HR management workspace is restricted to authorised HR administrators.")

        datasets = {}
        with ThreadPoolExecutor(max_workers=8) as executor:
            futures = {}
            for key, (table, select, order, limit) in HR_WORKSPACE_DATASETS.items():
                params = {"select": select, "order": order, "limit": str(limit)}
                futures[executor.submit(_table_get, request.auth, table, params)] = key
            for future in as_completed(futures):
                rows, _ = future.result()
                datasets[futures[future]] = rows

        return Response({
            "access_scope": "hr_administration",
            "dataset_count": len(datasets),
            "datasets": datasets,
        })


class HRDashboardView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        profile = _resolve_staff(request)
        if profile["role"] not in HR_ADMIN_ROLES:
            raise PermissionDenied("The HR management dashboard is restricted to authorised HR administrators.")

        today = timezone.localdate().isoformat()
        token = request.auth
        active_staff = _count(token, "staff", {"employment_status": "eq.active"})
        employee_profiles = _count(token, "hr_employee_records")
        pending_leave = _count(token, "hr_leave_requests", {"status": "eq.pending"})
        attendance_today = _count(token, "hr_attendance_records", {"work_date": "eq." + today})
        open_service_requests = _count(
            token, "hr_service_requests",
            {"status": "in.(submitted,assigned,in_progress)"},
        )
        recent_leave, _ = _table_get(token, "hr_leave_requests", {
            "select": "id,employee_user_id,leave_type,start_date,end_date,days_requested,status,created_at",
            "order": "created_at.desc", "limit": "5",
        })
        recent_service, _ = _table_get(token, "hr_service_requests", {
            "select": "id,request_reference,employee_user_id,request_type,subject,priority,status,created_at",
            "order": "created_at.desc", "limit": "5",
        })
        payroll_periods, _ = _table_get(token, "hr_payroll_periods", {
            "select": "id,period_code,period_start,period_end,pay_date,status,employee_count,gross_total,net_total",
            "order": "created_at.desc", "limit": "5",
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
        _resolve_staff(request)
        user_id = str(request.user.id)
        own_filter = {"employee_user_id": "eq." + user_id}
        employee, _ = _table_get(request.auth, "hr_employee_records", {
            "select": "user_id,department,job_title,employment_type,work_location,supervisor_user_id,start_date,probation_end_date,contract_end_date",
            "user_id": "eq." + user_id, "limit": "1",
        })
        leave, _ = _table_get(request.auth, "hr_leave_requests", {
            "select": "id,leave_type,start_date,end_date,days_requested,reason,status,review_note,created_at",
            **own_filter, "order": "created_at.desc", "limit": "20",
        })
        attendance, _ = _table_get(request.auth, "hr_attendance_records", {
            "select": "id,work_date,clock_in,clock_out,break_minutes,attendance_status,supervisor_note",
            **own_filter, "order": "work_date.desc", "limit": "31",
        })
        performance, _ = _table_get(request.auth, "hr_performance_reviews", {
            "select": "id,review_period,review_date,overall_rating,strengths,improvement_areas,goals,status,published_at",
            **own_filter, "status": "in.(published,acknowledged)",
            "order": "review_date.desc", "limit": "10",
        })
        return Response({
            "access_scope": "own_staff_records",
            "employee_profile": employee[0] if employee else None,
            "leave_requests": leave,
            "attendance_records": attendance,
            "published_performance_reviews": performance,
        })
