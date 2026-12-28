from datetime import date
from decimal import Decimal, InvalidOperation

from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .credit import _table_get
from .views import resolve_staff_profile


RECOVERY_ROLES = {
    "recovery_officer", "admin", "ceo", "credit_officer",
    "compliance_officer", "internal_auditor",
}
PAGE_SIZE = 1000
MAX_ROWS = 20000
CENT = Decimal("0.01")


def _decimal(value):
    try:
        amount = Decimal(str(value if value is not None else "0"))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")
    return amount if amount.is_finite() else Decimal("0")


def _money(value):
    return str(_decimal(value).quantize(CENT))


def _read_rows(token, table, filters, select, order):
    """Read bounded pages with the caller's JWT; Supabase RLS remains authoritative."""
    rows = []
    while len(rows) < MAX_ROWS:
        page = _table_get(token, table, {
            "select": select,
            **filters,
            "order": order,
            "limit": str(PAGE_SIZE),
            "offset": str(len(rows)),
        })
        rows.extend(page)
        if len(page) < PAGE_SIZE:
            return rows, False
    return rows, True


def build_recovery_summary(cases, interactions, loans, schedules, as_at):
    today = date.fromisoformat(str(as_at)[:10])
    loan_ids = {str(row.get("id")) for row in loans}
    overdue_by_loan = {}
    total_arrears = Decimal("0")
    overdue_installments = 0

    for row in schedules:
        loan_id = str(row.get("loan_id"))
        if loan_id not in loan_ids or row.get("status") == "paid":
            continue
        try:
            due_date = date.fromisoformat(str(row.get("due_date"))[:10])
        except (TypeError, ValueError):
            continue
        if due_date >= today:
            continue
        unpaid = max(
            Decimal("0"),
            _decimal(row.get("installment_amount"))
            - _decimal(row.get("principal_paid"))
            - _decimal(row.get("interest_paid")),
        )
        if unpaid <= 0:
            continue
        total_arrears += unpaid
        overdue_installments += 1
        overdue_by_loan[loan_id] = overdue_by_loan.get(loan_id, Decimal("0")) + unpaid

    active_cases = [case for case in cases if case.get("status") not in {"resolved", "closed"}]
    overdue_cases = [case for case in active_cases if str(case.get("loan_id")) in overdue_by_loan]
    due_followups = [
        case for case in active_cases
        if case.get("next_follow_up") and str(case["next_follow_up"])[:10] <= today.isoformat()
    ]
    promises = [item for item in interactions if item.get("outcome") == "promise_to_pay"]
    promise_due = [
        item for item in promises
        if item.get("promise_date") and str(item["promise_date"])[:10] <= today.isoformat()
    ]

    return {
        "as_at": today.isoformat(),
        "disbursed_loan_count": len(loans),
        "active_case_count": len(active_cases),
        "cases_with_current_arrears": len(overdue_cases),
        "overdue_installment_count": overdue_installments,
        "total_arrears": _money(total_arrears),
        "follow_ups_due": len(due_followups),
        "payment_promises_recorded": len(promises),
        "payment_promises_due": len(promise_due),
        "loans_in_arrears": len(overdue_by_loan),
        "data_scope": "Only rows visible to the authenticated staff member under existing Supabase RLS.",
    }


class RecoveryWorkspaceView(APIView):
    """Read-only Python data service for the existing Recovery case desk."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        profile = resolve_staff_profile(request.user.id, request.auth)
        role = profile["role"]
        if role not in RECOVERY_ROLES:
            raise PermissionDenied("Your staff role is not authorised to view Recovery records.")

        today = timezone.localdate().isoformat()
        cases, cases_truncated = _read_rows(
            request.auth, "recovery_cases", {},
            "id,loan_id,assigned_to,opened_by,status,risk_level,next_follow_up,case_notes,opened_at,updated_at,closed_at",
            "updated_at.desc,id.asc",
        )
        interactions, interactions_truncated = _read_rows(
            request.auth, "recovery_interactions", {},
            "id,case_id,channel,outcome,summary,promise_amount,promise_date,created_by,created_at",
            "created_at.desc,id.asc",
        )
        loans, loans_truncated = _read_rows(
            request.auth, "loans", {"status": "eq.disbursed"},
            "id,member_id,product_code,principal,outstanding,months,rate_pct,status,members(full_name,member_no,phone),loan_products(name)",
            "id.asc",
        )
        schedules, schedules_truncated = _read_rows(
            request.auth, "loan_repayment_schedule",
            {"due_date": "lt." + today, "status": "neq.paid"},
            "id,loan_id,due_date,installment_no,installment_amount,principal_paid,interest_paid,status",
            "due_date.asc,id.asc",
        )

        report = build_recovery_summary(cases, interactions, loans, schedules, today)
        complete = not any((cases_truncated, interactions_truncated, loans_truncated, schedules_truncated))
        report["data_quality"] = {
            "complete": complete,
            "cases_truncated": cases_truncated,
            "interactions_truncated": interactions_truncated,
            "loans_truncated": loans_truncated,
            "repayment_schedule_truncated": schedules_truncated,
        }
        return Response({
            "ok": True,
            "engine": "python_recovery_workspace_v1",
            "staff_role": role,
            "metrics": report,
            "datasets": {
                "recovery_cases": cases,
                "recovery_interactions": interactions,
                "loans": loans,
                "repayment_schedule": schedules,
            },
        })
