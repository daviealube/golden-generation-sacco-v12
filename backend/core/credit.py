import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView


# These role groups mirror the existing Credit-related Supabase read scopes.
# Supabase RLS remains authoritative for every row returned by PostgREST.
MEMBER_READERS = {"admin", "ceo", "teller", "loans_officer", "credit_officer",
                  "board_credit", "member_services", "compliance_officer",
                  "internal_auditor", "board_chair"}
BALANCE_READERS = {"admin", "ceo", "teller", "loans_officer", "credit_officer",
                   "board_credit", "compliance_officer", "internal_auditor",
                   "board_chair"}
LOAN_READERS = {"admin", "ceo", "teller", "loans_officer", "credit_officer",
                "board_credit", "accountant", "recovery_officer",
                "compliance_officer", "internal_auditor", "board_chair"}
GUARANTOR_READERS = {"admin", "ceo", "loans_officer", "credit_officer",
                     "board_credit", "recovery_officer", "compliance_officer",
                     "internal_auditor", "board_chair"}
LEDGER_READERS = {"admin", "ceo", "teller", "accountant", "compliance_officer",
                  "internal_auditor", "board_chair", "board_treasurer"}
PRODUCT_READERS = {"admin", "ceo", "teller", "loans_officer", "credit_officer",
                   "board_credit"}
ASSESSMENT_READERS = {"admin", "loans_officer", "credit_officer", "board_credit",
                      "ceo", "compliance_officer", "internal_auditor"}
SCHEDULE_READERS = {"recovery_officer", "admin", "ceo", "credit_officer",
                    "compliance_officer", "internal_auditor"}

CREDIT_API_ROLES = (MEMBER_READERS | BALANCE_READERS | LOAN_READERS |
                    GUARANTOR_READERS | LEDGER_READERS | PRODUCT_READERS |
                    ASSESSMENT_READERS | SCHEDULE_READERS)

CREDIT_TABLES = {
    "members", "member_balances", "loans", "loan_guarantors", "ledger",
    "loan_products", "loan_assessments", "loan_documents",
    "loan_repayment_schedule",
}


class CreditDataUnavailable(APIException):
    status_code = 503
    default_detail = "Credit workspace data is temporarily unavailable."
    default_code = "credit_data_unavailable"


def _table_get(access_token, table, params):
    if table not in CREDIT_TABLES:
        raise ValueError("Table is not available through the Credit API.")
    query = urlencode(params, doseq=True)
    req = Request(
        settings.SUPABASE_URL + "/rest/v1/" + table + "?" + query,
        headers={
            "apikey": settings.SUPABASE_ANON_KEY,
            "Authorization": "Bearer " + access_token,
            "Accept": "application/json",
        },
        method="GET",
    )
    try:
        with urlopen(req, timeout=8) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise PermissionDenied("Your staff account cannot access this Credit information.") from exc
        raise CreditDataUnavailable() from exc
    except (URLError, TimeoutError, ValueError, OSError) as exc:
        raise CreditDataUnavailable() from exc

    if not isinstance(payload, list):
        raise CreditDataUnavailable()
    return payload


def _money(value):
    try:
        return Decimal(str(value or 0))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")


def _credit_metrics(datasets):
    loans = datasets.get("loans", [])
    assessments = datasets.get("assessments", [])
    members = datasets.get("members", [])
    pending = {"pending", "submitted", "under_review"}
    assessment_queue = {"guarantors_pending", "under_review", "board_review"}
    disbursed = [row for row in loans if row.get("status") == "disbursed"]
    return {
        "applications_needing_review": sum(row.get("status") in pending for row in loans),
        "applications_to_assess": sum(row.get("status") in assessment_queue for row in loans),
        "approved_for_disbursement": sum(row.get("status") == "approved" for row in loans),
        "board_review_queue": sum(row.get("status") == "board_review" for row in loans),
        "disbursed_loan_count": len(disbursed),
        "outstanding_disbursed_total": str(sum((_money(row.get("outstanding")) for row in disbursed), Decimal("0"))),
        "active_members": sum(row.get("status") == "active" for row in members),
        "draft_assessments": sum(row.get("assessment_status") == "draft" for row in assessments),
        "submitted_assessments": sum(row.get("assessment_status") == "submitted" for row in assessments),
    }


class CreditWorkspaceView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from .views import resolve_staff_profile

        profile = resolve_staff_profile(request.user.id, request.auth)
        role = profile["role"]
        if role not in CREDIT_API_ROLES:
            raise PermissionDenied("The Credit data API is not available to this staff role.")

        jobs = {}
        if role in MEMBER_READERS:
            jobs["members"] = ("members", {
                "select": "id,member_no,full_name,phone,national_id,status,auth_user_id",
                "order": "member_no",
            })
        if role in BALANCE_READERS:
            jobs["balances"] = ("member_balances", {"select": "*"})
        if role in LOAN_READERS:
            jobs["loans"] = ("loans", {
                "select": "*,members(full_name,member_no),loan_products(name,needs_guarantors,rate_pct,rate_type,limit_basis,max_months)",
                "order": "requested_at.desc",
            })
        if role in GUARANTOR_READERS:
            jobs["guarantors"] = ("loan_guarantors", {
                "select": "loan_id,pledged_amount,status,members(full_name)",
            })
        if role in LEDGER_READERS:
            jobs["ledger"] = ("ledger", {
                "select": "amount,account,kind,mpesa_receipt,posted_at,members(full_name)",
                "order": "posted_at.desc", "limit": "15",
            })
        if role in PRODUCT_READERS:
            jobs["products"] = ("loan_products", {
                "select": "code,name,needs_guarantors,rate_pct,rate_type,limit_basis,max_months",
                "order": "name",
            })
        if role in ASSESSMENT_READERS:
            jobs["assessments"] = ("loan_assessments", {"select": "*"})
            jobs["documents"] = ("loan_documents", {
                "select": "*", "order": "uploaded_at.desc",
            })
        if role in SCHEDULE_READERS:
            jobs["repayment_schedule"] = ("loan_repayment_schedule", {
                "select": "loan_id,due_date,installment_amount,principal_due,interest_due,principal_paid,interest_paid,status",
                "status": "neq.paid", "order": "due_date.asc", "limit": "2000",
            })

        datasets = {
            "members": [], "balances": [], "loans": [], "guarantors": [],
            "ledger": [], "products": [], "assessments": [], "documents": [],
            "repayment_schedule": [],
        }
        with ThreadPoolExecutor(max_workers=8) as executor:
            futures = {
                executor.submit(_table_get, request.auth, table, params): key
                for key, (table, params) in jobs.items()
            }
            for future in as_completed(futures):
                datasets[futures[future]] = future.result()

        return Response({
            "access_scope": "credit_workspace",
            "staff_role": role,
            "dataset_count": len(jobs),
            "datasets": datasets,
            "metrics": _credit_metrics(datasets),
        })
