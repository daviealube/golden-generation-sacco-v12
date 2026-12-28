import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

from django.conf import settings
from django.utils import timezone
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView


# These role groups mirror the existing Credit-related Supabase read scopes.
# Supabase RLS remains authoritative for every row returned by PostgREST.
MEMBER_READERS = {"admin", "ceo", "teller", "loans_officer", "credit_officer",
                  "board_credit", "member_services", "recovery_officer", "compliance_officer",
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
RECOVERY_READERS = {"recovery_officer", "admin", "ceo", "credit_officer",
                    "compliance_officer", "internal_auditor"}

CREDIT_API_ROLES = (MEMBER_READERS | BALANCE_READERS | LOAN_READERS |
                    GUARANTOR_READERS | LEDGER_READERS | PRODUCT_READERS |
                    ASSESSMENT_READERS | SCHEDULE_READERS | RECOVERY_READERS)

CREDIT_TABLES = {
    "members", "member_balances", "loans", "loan_guarantors", "ledger",
    "loan_products", "loan_assessments", "loan_documents",
    "loan_repayment_schedule", "recovery_cases", "recovery_interactions", "staff",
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


def _table_get_all(access_token, table, params, page_size=1000, max_rows=20000):
    """Read a bounded, deterministically ordered dataset through caller-scoped RLS."""
    rows = []
    while len(rows) < max_rows:
        page_params = dict(params)
        requested = min(page_size, max_rows - len(rows))
        page_params["limit"] = str(requested)
        page_params["offset"] = str(len(rows))
        page = _table_get(access_token, table, page_params)
        rows.extend(page)
        if len(page) < requested:
            return rows, False
    probe_params = dict(params)
    probe_params["limit"] = "1"
    probe_params["offset"] = str(max_rows)
    return rows, bool(_table_get(access_token, table, probe_params))


def _enrich_repayment_schedule(rows, as_at=None):
    """Attach authoritative Python-calculated repayment values for presentation."""
    today = as_at or timezone.localdate()
    enriched = []
    for source in rows:
        row = dict(source)
        try:
            due_date = date.fromisoformat(str(row.get("due_date"))[:10])
            days_late = (today - due_date).days
        except (TypeError, ValueError):
            days_late = None
        unpaid = max(
            Decimal("0"),
            _money(row.get("installment_amount"))
            - _money(row.get("principal_paid"))
            - _money(row.get("interest_paid")),
        )
        row["unpaid_amount"] = str(unpaid.quantize(Decimal("0.01")))
        row["days_late"] = max(0, days_late) if days_late is not None else None
        enriched.append(row)
    return enriched


def _build_recovery_candidates(loans, schedules, recovery_cases=None):
    """Build arrears-eligible loans that do not already have a recovery case."""
    existing_case_loan_ids = {
        str(row.get("loan_id")) for row in (recovery_cases or [])
        if row.get("loan_id")
    }
    arrears_by_loan = {}
    for row in schedules:
        loan_id = str(row.get("loan_id") or "")
        days_late = row.get("days_late")
        unpaid = _money(row.get("unpaid_amount"))
        if not loan_id or days_late is None or int(days_late) <= 0 or unpaid <= 0:
            continue
        item = arrears_by_loan.setdefault(loan_id, {
            "arrears_amount": Decimal("0"),
            "overdue_installment_count": 0,
        })
        item["arrears_amount"] += unpaid
        item["overdue_installment_count"] += 1

    candidates = []
    for loan in loans:
        loan_id = str(loan.get("id") or "")
        arrears = arrears_by_loan.get(loan_id)
        outstanding = _money(loan.get("outstanding"))
        if (
            loan_id in existing_case_loan_ids
            or loan.get("status") != "disbursed"
            or not outstanding.is_finite()
            or outstanding <= 0
            or not arrears
        ):
            continue
        candidate = dict(loan)
        candidate["arrears_amount"] = str(arrears["arrears_amount"].quantize(Decimal("0.01")))
        candidate["overdue_installment_count"] = arrears["overdue_installment_count"]
        candidates.append(candidate)
    return candidates


def _build_member_credit_summaries(balances, loans):
    """Aggregate member-level Credit totals with Decimal arithmetic in Python."""
    summaries = {}
    for row in balances:
        member_id = str(row.get("member_id") or "")
        if not member_id:
            continue
        summaries[member_id] = {
            "member_id": member_id,
            "deposits": str(_money(row.get("deposits")).quantize(Decimal("0.01"))),
            "share_capital": str(_money(row.get("share_capital")).quantize(Decimal("0.01"))),
            "outstanding_disbursed_total": "0.00",
            "disbursed_loan_count": 0,
        }
    for loan in loans:
        member_id = str(loan.get("member_id") or "")
        if not member_id:
            continue
        summary = summaries.setdefault(member_id, {
            "member_id": member_id,
            "deposits": "0.00",
            "share_capital": "0.00",
            "outstanding_disbursed_total": "0.00",
            "disbursed_loan_count": 0,
        })
        if loan.get("status") == "disbursed":
            total = _money(summary["outstanding_disbursed_total"]) + _money(loan.get("outstanding"))
            summary["outstanding_disbursed_total"] = str(total.quantize(Decimal("0.01")))
            summary["disbursed_loan_count"] += 1
    return list(summaries.values())


def _build_loan_credit_summaries(loans, guarantors):
    """Aggregate guarantor coverage for each loan in Python."""
    by_loan = {}
    for row in guarantors:
        loan_id = str(row.get("loan_id") or "")
        if not loan_id:
            continue
        summary = by_loan.setdefault(loan_id, {
            "loan_id": loan_id,
            "accepted_guarantor_count": 0,
            "accepted_pledged_total": Decimal("0"),
            "total_guarantor_count": 0,
        })
        summary["total_guarantor_count"] += 1
        if str(row.get("status") or "").lower() == "accepted":
            summary["accepted_guarantor_count"] += 1
            summary["accepted_pledged_total"] += _money(row.get("pledged_amount"))
    return [{
        "loan_id": loan_id,
        "accepted_guarantor_count": summary["accepted_guarantor_count"],
        "accepted_pledged_total": str(summary["accepted_pledged_total"].quantize(Decimal("0.01"))),
        "total_guarantor_count": summary["total_guarantor_count"],
    } for loan_id, summary in by_loan.items()]


def _build_overdue_loan_summaries(loans, schedules):
    """Aggregate real instalment arrears by loan; never infer arrears from loan maturity."""
    by_loan = {}
    for row in schedules:
        loan_id = str(row.get("loan_id") or "")
        days_late = row.get("days_late")
        unpaid = _money(row.get("unpaid_amount"))
        if not loan_id or days_late is None or int(days_late) <= 0 or unpaid <= 0:
            continue
        item = by_loan.setdefault(loan_id, {
            "arrears_amount": Decimal("0"),
            "overdue_installment_count": 0,
            "days_past_due": 0,
            "earliest_overdue_date": str(row.get("due_date") or ""),
        })
        item["arrears_amount"] += unpaid
        item["overdue_installment_count"] += 1
        item["days_past_due"] = max(item["days_past_due"], int(days_late))
        due_date = str(row.get("due_date") or "")
        if due_date and (not item["earliest_overdue_date"] or due_date < item["earliest_overdue_date"]):
            item["earliest_overdue_date"] = due_date

    summaries = []
    for loan in loans:
        loan_id = str(loan.get("id") or "")
        arrears = by_loan.get(loan_id)
        outstanding = _money(loan.get("outstanding"))
        if loan.get("status") != "disbursed" or outstanding <= 0 or not arrears:
            continue
        member = loan.get("members") or {}
        product = loan.get("loan_products") or {}
        summaries.append({
            "loan_id": loan_id,
            "member_id": str(loan.get("member_id") or ""),
            "member_name": member.get("full_name") or "",
            "member_no": member.get("member_no") or "",
            "product_name": product.get("name") or "",
            "outstanding": str(outstanding.quantize(Decimal("0.01"))),
            "arrears_amount": str(arrears["arrears_amount"].quantize(Decimal("0.01"))),
            "overdue_installment_count": arrears["overdue_installment_count"],
            "days_past_due": arrears["days_past_due"],
            "earliest_overdue_date": arrears["earliest_overdue_date"],
        })
    return sorted(summaries, key=lambda row: (-row["days_past_due"], row["earliest_overdue_date"]))


def _credit_metrics(datasets):
    loans = datasets.get("loans", [])
    assessments = datasets.get("assessments", [])
    members = datasets.get("members", [])
    guarantors = datasets.get("guarantors", [])
    documents = datasets.get("documents", [])
    schedules = datasets.get("repayment_schedule", [])
    pending = {"draft", "guarantors_pending", "under_review", "board_review"}
    assessment_queue = {"guarantors_pending", "under_review"}
    disbursed = [row for row in loans if row.get("status") == "disbursed"]
    today = timezone.localdate()
    due_soon = 0
    overdue_count = 0
    overdue_amount = Decimal("0")
    for row in schedules:
        if row.get("status") == "paid":
            continue
        try:
            due_date = date.fromisoformat(str(row.get("due_date"))[:10])
        except (TypeError, ValueError):
            continue
        unpaid = _money(row.get("unpaid_amount")) if "unpaid_amount" in row else max(
            Decimal("0"),
            _money(row.get("installment_amount"))
            - _money(row.get("principal_paid"))
            - _money(row.get("interest_paid")),
        )
        if unpaid <= 0:
            continue
        if today <= due_date <= today + timedelta(days=30):
            due_soon += 1
        elif due_date < today:
            overdue_count += 1
            overdue_amount += unpaid

    assessment_loan_ids = {str(row.get("loan_id")) for row in assessments}
    submitted_assessment_loan_ids = {
        str(row.get("loan_id")) for row in assessments
        if row.get("assessment_status") == "submitted"
    }
    documented_loan_ids = {str(row.get("loan_id")) for row in documents}
    loan_status_counts = {}
    for row in loans:
        status = str(row.get("status") or "unknown")
        loan_status_counts[status] = loan_status_counts.get(status, 0) + 1

    recovery_candidates = datasets.get("recovery_candidates", [])
    recovery_exposure = sum(
        (_money(row.get("outstanding")) for row in recovery_candidates),
        Decimal("0"),
    )
    return {
        "applications_needing_review": sum(row.get("status") in pending for row in loans),
        "applications_to_assess": sum(row.get("status") in assessment_queue for row in loans),
        "awaiting_credit_decision": sum(row.get("status") in {"under_review", "board_review"} for row in loans),
        "credit_officer_decision_queue": sum(row.get("status") == "under_review" for row in loans),
        "awaiting_assessment_handover": sum(
            row.get("status") in assessment_queue and str(row.get("id")) not in submitted_assessment_loan_ids
            for row in loans
        ),
        "board_assessments_missing": sum(
            row.get("status") == "board_review" and str(row.get("id")) not in submitted_assessment_loan_ids
            for row in loans
        ),
        "completed_credit_decisions": sum(row.get("status") in {"approved", "rejected"} for row in loans),
        "approved_for_disbursement": sum(row.get("status") == "approved" for row in loans),
        "board_review_queue": sum(row.get("status") == "board_review" for row in loans),
        "disbursed_loan_count": len(disbursed),
        "outstanding_disbursed_total": str(sum((_money(row.get("outstanding")) for row in disbursed), Decimal("0"))),
        "total_member_deposits": str(sum((_money(row.get("deposits")) for row in datasets.get("balances", [])), Decimal("0")).quantize(Decimal("0.01"))),
        "total_share_capital": str(sum((_money(row.get("share_capital")) for row in datasets.get("balances", [])), Decimal("0")).quantize(Decimal("0.01"))),
        "active_members": sum(row.get("status") == "active" for row in members),
        "draft_assessments": sum(row.get("assessment_status") == "draft" for row in assessments),
        "submitted_assessments": sum(row.get("assessment_status") == "submitted" for row in assessments),
        "loan_status_counts": loan_status_counts,
        "guarantor_responses_pending": sum(
            str(row.get("status") or "").lower() not in {"accepted", "declined", "released"}
            for row in guarantors
        ),
        "documents_pending_verification": sum(
            str(row.get("verification_status") or "").lower() not in {"verified", "rejected"}
            for row in documents
        ),
        "loans_without_assessment": sum(str(row.get("id")) not in assessment_loan_ids for row in loans),
        "loans_without_documents": sum(str(row.get("id")) not in documented_loan_ids for row in loans),
        "repayments_due_next_30_days": due_soon,
        "overdue_installment_count": overdue_count,
        "overdue_installment_amount": str(overdue_amount.quantize(Decimal("0.01"))),
        "overdue_loan_count": len(datasets.get("overdue_loan_summaries", [])),
        "overdue_loan_outstanding_total": str(sum(
            (_money(row.get("outstanding")) for row in datasets.get("overdue_loan_summaries", [])),
            Decimal("0"),
        ).quantize(Decimal("0.01"))),
        "loan_product_count": len(datasets.get("products", [])),
        "repayment_schedule_rows": len(schedules),
        "recovery_eligible_loan_count": len(recovery_candidates),
        "recovery_exposure_outstanding": str(recovery_exposure.quantize(Decimal("0.01"))),
        "recovery_open_cases": sum(
            str(row.get("status") or "").lower() not in {"resolved", "closed"}
            for row in datasets.get("recovery_cases", [])
        ),
        "recovery_followups_due": sum(
            1 for row in datasets.get("recovery_cases", [])
            if row.get("status") not in {"resolved", "closed"}
            and row.get("next_follow_up")
            and str(row.get("next_follow_up"))[:10] <= today.isoformat()
        ),
        "recovery_interactions_logged": len(datasets.get("recovery_interactions", [])),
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
                "order": "member_no.asc",
            })
        if role in BALANCE_READERS:
            jobs["balances"] = ("member_balances", {"select": "*", "order": "member_id.asc"})
        if role in LOAN_READERS:
            jobs["loans"] = ("loans", {
                "select": "*,members(full_name,member_no),loan_products(name,needs_guarantors,rate_pct,rate_type,limit_basis,max_months)",
                "order": "requested_at.desc,id.asc",
            })
        if role in GUARANTOR_READERS:
            jobs["guarantors"] = ("loan_guarantors", {
                "select": "loan_id,guarantor_id,pledged_amount,status,members(full_name)",
                "order": "loan_id.asc,guarantor_id.asc",
            })
        if role in LEDGER_READERS:
            jobs["ledger"] = ("ledger", {
                "select": "amount,account,kind,mpesa_receipt,posted_at,members(full_name)",
                "order": "posted_at.desc", "limit": "15",
            })
        if role in PRODUCT_READERS:
            jobs["products"] = ("loan_products", {
                "select": "code,name,rate_pct,rate_period,rate_type,limit_basis,limit_factor,cap_amount,max_months,fee_pct,needs_guarantors,auto_approve,rules",
                "order": "name",
            })
        if role in ASSESSMENT_READERS:
            jobs["assessments"] = ("loan_assessments", {"select": "*", "order": "updated_at.desc,loan_id.asc"})
            jobs["documents"] = ("loan_documents", {
                "select": "*", "order": "uploaded_at.desc,id.asc",
            })
        if role in SCHEDULE_READERS:
            jobs["repayment_schedule"] = ("loan_repayment_schedule", {
                "select": "loan_id,installment_no,due_date,installment_amount,principal_due,interest_due,principal_paid,interest_paid,status",
                "status": "neq.paid", "order": "due_date.asc,loan_id.asc,installment_no.asc",
            })
        if role in RECOVERY_READERS:
            jobs["recovery_cases"] = ("recovery_cases", {
                "select": "id,loan_id,assigned_to,status,risk_level,next_follow_up,case_notes,opened_at,updated_at,closed_at",
                "order": "updated_at.desc,id.asc",
            })
            jobs["recovery_interactions"] = ("recovery_interactions", {
                "select": "id,case_id,channel,outcome,summary,promise_amount,promise_date,created_by,created_at",
                "order": "created_at.desc,id.asc",
            })
        if role == "admin":
            jobs["recovery_assignees"] = ("staff", {
                "select": "user_id,staff_no,full_name,role",
                "role": "eq.recovery_officer",
                "employment_status": "eq.active",
                "order": "staff_no",
            })

        datasets = {
            "members": [], "balances": [], "loans": [], "guarantors": [],
            "ledger": [], "products": [], "assessments": [], "documents": [],
            "repayment_schedule": [], "recovery_cases": [], "recovery_interactions": [],
            "recovery_assignees": [], "recovery_candidates": [],
        }
        paged_datasets = {
            "members", "balances", "loans", "guarantors", "assessments",
            "documents", "repayment_schedule", "recovery_cases", "recovery_interactions",
        }
        truncated_datasets = []
        with ThreadPoolExecutor(max_workers=8) as executor:
            futures = {
                executor.submit(
                    _table_get_all if key in paged_datasets else _table_get,
                    request.auth, table, params,
                ): key
                for key, (table, params) in jobs.items()
            }
            for future in as_completed(futures):
                key = futures[future]
                result = future.result()
                if key in paged_datasets:
                    datasets[key], truncated = result
                    if truncated:
                        truncated_datasets.append(key)
                else:
                    datasets[key] = result

        datasets["repayment_schedule"] = _enrich_repayment_schedule(
            datasets["repayment_schedule"]
        )
        datasets["recovery_candidates"] = _build_recovery_candidates(
            datasets["loans"], datasets["repayment_schedule"], datasets["recovery_cases"]
        )
        datasets["member_credit_summaries"] = _build_member_credit_summaries(
            datasets["balances"], datasets["loans"]
        )
        datasets["loan_credit_summaries"] = _build_loan_credit_summaries(
            datasets["loans"], datasets["guarantors"]
        )
        datasets["overdue_loan_summaries"] = _build_overdue_loan_summaries(
            datasets["loans"], datasets["repayment_schedule"]
        )
        return Response({
            "access_scope": "credit_workspace",
            "staff_role": role,
            "dataset_count": len(jobs),
            "data_access": {
                "members": "members" in jobs,
                "balances": "balances" in jobs,
                "loans": "loans" in jobs,
                "guarantors": "guarantors" in jobs,
                "ledger": "ledger" in jobs,
                "products": "products" in jobs,
                "assessments": "assessments" in jobs,
                "documents": "documents" in jobs,
                "repayment_schedule": "repayment_schedule" in jobs,
                "recovery_cases": "recovery_cases" in jobs,
            },
            "data_quality": {
                "complete": not truncated_datasets,
                "truncated_datasets": sorted(truncated_datasets),
                "maximum_rows_per_dataset": 20000,
            },
            "datasets": datasets,
            "metrics": _credit_metrics(datasets),
        })


RPC_ACTIONS = {
    "loan_limit": {"roles": {"admin", "ceo", "loans_officer", "credit_officer", "board_credit"}, "required": {"p_member", "p_product"}, "optional": {"p_asset"}},
    "create_staff_loan_application": {"roles": {"loans_officer"}, "required": {"p_member", "p_product", "p_principal", "p_months", "p_purpose"}, "optional": {"p_asset"}},
    "save_loan_assessment": {"roles": {"loans_officer"}, "required": {"p_loan", "p_recommendation", "p_notes", "p_checks", "p_submit"}, "optional": set()},
    "verify_loan_document": {"roles": {"loans_officer"}, "required": {"p_document", "p_status"}, "optional": {"p_note"}},
    "decide_loan": {"roles": {"credit_officer", "board_credit"}, "required": {"p_loan", "p_approve"}, "optional": {"p_note"}},
    "disburse_loan": {"roles": {"admin", "teller"}, "required": {"p_loan"}, "optional": set()},
    "record_repayment": {"roles": {"admin", "teller"}, "required": {"p_loan", "p_amount", "p_receipt"}, "optional": set()},
}


def _validate_rpc_payload(action, payload):
    from rest_framework.exceptions import ValidationError

    if not isinstance(payload, dict):
        raise ValidationError("A JSON object is required.")
    spec = RPC_ACTIONS[action]
    supplied = set(payload)
    unknown = supplied - spec["required"] - spec["optional"]
    missing = spec["required"] - supplied
    if unknown:
        raise ValidationError("Unsupported action fields: " + ", ".join(sorted(unknown)))
    if missing:
        raise ValidationError("Missing required action fields: " + ", ".join(sorted(missing)))
    for key in ("p_loan", "p_document", "p_member"):
        if key in payload:
            try:
                UUID(str(payload[key]))
            except (TypeError, ValueError, AttributeError) as exc:
                raise ValidationError(key + " must be a valid record ID.") from exc
    if "p_product" in payload and (not isinstance(payload["p_product"], str) or not payload["p_product"].strip()):
        raise ValidationError("Choose a valid loan product.")
    if "p_amount" in payload:
        try:
            amount = Decimal(str(payload["p_amount"]))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValidationError("Repayment amount must be a valid number.") from exc
        if not amount.is_finite() or amount <= 0:
            raise ValidationError("Repayment amount must be greater than zero.")
    if "p_receipt" in payload and (
        not isinstance(payload["p_receipt"], str)
        or not payload["p_receipt"].strip()
        or len(payload["p_receipt"].strip()) > 120
    ):
        raise ValidationError("A valid M-Pesa receipt reference is required.")
    if "p_principal" in payload:
        try:
            amount = Decimal(str(payload["p_principal"]))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValidationError("Loan principal must be a valid amount.") from exc
        if not amount.is_finite() or amount <= 0:
            raise ValidationError("Loan principal must be greater than zero.")
    if "p_asset" in payload:
        try:
            asset = Decimal(str(payload["p_asset"] or 0))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValidationError("Asset value must be a valid amount.") from exc
        if not asset.is_finite() or asset < 0:
            raise ValidationError("Asset value cannot be negative.")
    if "p_months" in payload and (isinstance(payload["p_months"], bool) or not isinstance(payload["p_months"], int) or payload["p_months"] < 1):
        raise ValidationError("Loan term must be a positive whole number of months.")
    if "p_purpose" in payload and (not isinstance(payload["p_purpose"], str) or len(payload["p_purpose"].strip()) < 10):
        raise ValidationError("Enter a loan purpose of at least 10 characters.")
    if "p_recommendation" in payload and payload["p_recommendation"] not in {"recommend", "decline", "refer_board"}:
        raise ValidationError("Choose a valid assessment recommendation.")
    if "p_notes" in payload and not isinstance(payload["p_notes"], str):
        raise ValidationError("Assessment notes must be text.")
    if "p_checks" in payload:
        checks = payload["p_checks"]
        expected = {"identity", "income", "savings", "purpose", "guarantors", "affordability"}
        if not isinstance(checks, dict) or set(checks) != expected or any(not isinstance(v, bool) for v in checks.values()):
            raise ValidationError("All six assessment checks must be supplied as true or false values.")
    if "p_submit" in payload and not isinstance(payload["p_submit"], bool):
        raise ValidationError("Assessment submission flag must be true or false.")
    if "p_status" in payload and payload["p_status"] not in {"verified", "rejected"}:
        raise ValidationError("Document status must be verified or rejected.")
    if "p_approve" in payload and not isinstance(payload["p_approve"], bool):
        raise ValidationError("Loan decision must be true or false.")
    if "p_note" in payload and payload["p_note"] is not None and not isinstance(payload["p_note"], str):
        raise ValidationError("Decision note must be text.")
    if action == "loan_limit":
        payload.setdefault("p_asset", 0)
    if action in {"decide_loan", "verify_loan_document"}:
        payload.setdefault("p_note", None)
    return payload


def _call_rpc(access_token, function_name, payload):
    if function_name not in RPC_ACTIONS:
        raise ValueError("This Credit action is not available.")
    req = Request(
        settings.SUPABASE_URL + "/rest/v1/rpc/" + function_name,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "apikey": settings.SUPABASE_ANON_KEY,
            "Authorization": "Bearer " + access_token,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=12) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw else None
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            detail = json.loads(raw)
            message = detail.get("message") or detail.get("details") or "Credit action was rejected."
        except (ValueError, AttributeError):
            message = "Credit action was rejected."
        if exc.code in (401, 403):
            raise PermissionDenied(message) from exc
        from rest_framework.exceptions import APIException
        error = APIException(message)
        error.status_code = 400 if 400 <= exc.code < 500 else 502
        raise error from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise CreditDataUnavailable() from exc


class CreditActionView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, action):
        from .views import resolve_staff_profile

        spec = RPC_ACTIONS.get(action)
        if not spec:
            from rest_framework.exceptions import NotFound
            raise NotFound("Unknown Credit action.")
        profile = resolve_staff_profile(request.user.id, request.auth)
        if profile["role"] not in spec["roles"]:
            raise PermissionDenied("Your staff role is not authorised to perform this Credit action.")
        payload = _validate_rpc_payload(action, request.data.copy())
        result = _call_rpc(request.auth, action, payload)
        return Response({"ok": True, "action": action, "result": result})


LOAN_DOCUMENT_TYPES = {
    "national_id", "payslip", "bank_statement", "business_evidence",
    "guarantor_consent", "asset_valuation", "other",
}
DOCUMENT_READER_ROLES = {
    "admin", "loans_officer", "credit_officer", "ceo",
    "compliance_officer", "internal_auditor", "board_credit",
}


def _storage_call(access_token, method, object_path, payload=None, content_type="application/json"):
    encoded_path = "/".join(quote(part, safe="") for part in object_path.split("/"))
    req = Request(
        settings.SUPABASE_URL + "/storage/v1/object/" + encoded_path,
        data=payload,
        headers={
            "apikey": settings.SUPABASE_ANON_KEY,
            "Authorization": "Bearer " + access_token,
            "Content-Type": content_type,
            "Accept": "application/json",
            "x-upsert": "false",
        },
        method=method,
    )
    try:
        with urlopen(req, timeout=20) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            detail = json.loads(raw)
            message = detail.get("message") or detail.get("error") or "Document storage request failed."
        except (ValueError, AttributeError):
            message = "Document storage request failed."
        from rest_framework.exceptions import APIException
        error = APIException(message)
        error.status_code = 400 if 400 <= exc.code < 500 else 502
        raise error from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise CreditDataUnavailable() from exc


def _insert_document_record(access_token, payload):
    req = Request(
        settings.SUPABASE_URL + "/rest/v1/loan_documents",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "apikey": settings.SUPABASE_ANON_KEY,
            "Authorization": "Bearer " + access_token,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Prefer": "return=representation",
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=12) as response:
            raw = response.read().decode("utf-8")
            rows = json.loads(raw) if raw else []
            return rows[0] if isinstance(rows, list) and rows else payload
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            detail = json.loads(raw)
            message = detail.get("message") or detail.get("details") or "Document record could not be saved."
        except (ValueError, AttributeError):
            message = "Document record could not be saved."
        from rest_framework.exceptions import APIException
        error = APIException(message)
        error.status_code = 400 if 400 <= exc.code < 500 else 502
        raise error from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise CreditDataUnavailable() from exc


class LoanDocumentUploadView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        from .views import resolve_staff_profile
        from rest_framework.exceptions import ValidationError

        profile = resolve_staff_profile(request.user.id, request.auth)
        if profile["role"] != "loans_officer":
            raise PermissionDenied("Only a Loans Officer can upload loan supporting documents.")

        loan_id = request.data.get("loan_id")
        document_type = request.data.get("document_type")
        uploaded_file = request.FILES.get("file")
        try:
            UUID(str(loan_id))
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValidationError("A valid loan application is required.") from exc
        if document_type not in LOAN_DOCUMENT_TYPES:
            raise ValidationError("Choose a valid loan document type.")
        if uploaded_file is None:
            raise ValidationError("Choose a document to upload.")
        if uploaded_file.content_type not in {"application/pdf", "image/jpeg", "image/png"}:
            raise ValidationError("Only PDF, JPG and PNG documents are allowed.")
        if uploaded_file.size <= 0 or uploaded_file.size > 10 * 1024 * 1024:
            raise ValidationError("The document must be between 1 byte and 10 MB.")

        safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", uploaded_file.name or "supporting-document")
        storage_path = str(loan_id) + "/" + uuid4().hex + "-" + safe_name
        content = uploaded_file.read()
        _storage_call(
            request.auth, "POST", "loan-documents/" + storage_path,
            payload=content, content_type=uploaded_file.content_type,
        )
        record = {
            "loan_id": str(loan_id),
            "document_type": document_type,
            "storage_path": storage_path,
            "file_name": uploaded_file.name,
            "mime_type": uploaded_file.content_type,
            "file_size": uploaded_file.size,
            "uploaded_by": str(request.user.id),
        }
        try:
            saved = _insert_document_record(request.auth, record)
        except Exception:
            try:
                _storage_call(request.auth, "DELETE", "loan-documents/" + storage_path)
            except Exception:
                pass
            raise
        return Response({"ok": True, "document": saved}, status=201)


class LoanDocumentSignedUrlView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, document_id):
        from .views import resolve_staff_profile
        from rest_framework.exceptions import NotFound

        profile = resolve_staff_profile(request.user.id, request.auth)
        if profile["role"] not in DOCUMENT_READER_ROLES:
            raise PermissionDenied("Your staff role cannot open loan supporting documents.")
        rows = _table_get(request.auth, "loan_documents", {
            "select": "id,storage_path",
            "id": "eq." + str(document_id),
            "limit": "1",
        })
        if not rows:
            raise NotFound("Loan document not found or not available to your role.")
        signed = _storage_call(
            request.auth, "POST",
            "sign/loan-documents/" + rows[0]["storage_path"],
            payload=json.dumps({"expiresIn": 180}).encode("utf-8"),
        )
        signed_url = signed.get("signedURL") or signed.get("signedUrl")
        if not signed_url:
            raise CreditDataUnavailable("A secure document link could not be created.")
        if not signed_url.startswith(("http://", "https://")):
            base_url = settings.SUPABASE_URL.rstrip("/")
            if signed_url.startswith("/storage/v1/"):
                signed_url = base_url + signed_url
            elif signed_url.startswith("/"):
                signed_url = base_url + "/storage/v1" + signed_url
            else:
                signed_url = base_url + "/storage/v1/" + signed_url.lstrip("/")
        return Response({"signed_url": signed_url})


CREDIT_WRITE_TABLES = {"recovery_cases", "recovery_interactions"}
RECOVERY_ACTION_ROLES = {"recovery_officer", "admin"}
RECOVERY_CASE_STATUSES = {"open", "contacted", "promise_to_pay", "escalated", "resolved", "closed"}
RECOVERY_RISK_LEVELS = {"low", "medium", "high", "critical"}
RECOVERY_CHANNELS = {"phone", "sms", "whatsapp", "visit", "email", "other"}
RECOVERY_OUTCOMES = {
    "no_answer", "contacted", "promise_to_pay", "dispute", "hardship",
    "refused", "wrong_contact", "other",
}


def _recovery_date(value, field_name, required=False):
    from rest_framework.exceptions import ValidationError

    if value in (None, ""):
        if required:
            raise ValidationError(field_name + " is required.")
        return None
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except (TypeError, ValueError) as exc:
        raise ValidationError(field_name + " must be a valid ISO date.") from exc


def _recovery_assignee(access_token, user_id):
    from rest_framework.exceptions import ValidationError

    try:
        UUID(str(user_id))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValidationError("Choose a valid Recovery Officer.") from exc
    rows = _table_get(access_token, "staff", {
        "select": "user_id,role,employment_status",
        "user_id": "eq." + str(user_id),
        "role": "eq.recovery_officer",
        "employment_status": "eq.active",
        "limit": "1",
    })
    if not rows:
        raise ValidationError("The assigned user must be an active Recovery Officer.")
    return str(user_id)


def _write_credit_record(access_token, table, method, payload, filters=None):
    from rest_framework.exceptions import APIException

    if table not in CREDIT_WRITE_TABLES or method not in {"POST", "PATCH"}:
        raise ValueError("Unsupported Credit record write.")
    query = "?" + urlencode(filters or {}, doseq=True) if filters else ""
    req = Request(
        settings.SUPABASE_URL + "/rest/v1/" + table + query,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "apikey": settings.SUPABASE_ANON_KEY,
            "Authorization": "Bearer " + access_token,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Prefer": "return=representation",
        },
        method=method,
    )
    try:
        with urlopen(req, timeout=12) as response:
            raw = response.read().decode("utf-8")
            rows = json.loads(raw) if raw else []
            return rows[0] if isinstance(rows, list) and rows else None
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            detail = json.loads(raw)
            message = detail.get("message") or detail.get("details") or "Credit recovery action was rejected."
            database_code = detail.get("code")
        except (ValueError, AttributeError):
            message = "Credit recovery action was rejected."
            database_code = None
        if exc.code in (401, 403):
            raise PermissionDenied(message) from exc
        if database_code == "23505":
            message = "A recovery case already exists for this loan. Ask an administrator to review its assignment."
            status_code = 409
        else:
            status_code = 400 if 400 <= exc.code < 500 else 502
        error = APIException(message)
        error.status_code = status_code
        raise error from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise CreditDataUnavailable() from exc


class CreditRecoveryCaseView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        from .views import resolve_staff_profile
        from rest_framework.exceptions import NotFound, ValidationError

        profile = resolve_staff_profile(request.user.id, request.auth)
        role = profile["role"]
        if role not in RECOVERY_ACTION_ROLES:
            raise PermissionDenied("Only a Recovery Officer or administrator can open a recovery case.")

        supplied = request.data.copy()
        allowed = {"loan_id", "risk_level", "next_follow_up", "case_notes", "assigned_to"}
        unknown = set(supplied) - allowed
        if unknown:
            raise ValidationError("Unsupported recovery case fields: " + ", ".join(sorted(unknown)))

        try:
            loan_id = str(UUID(str(supplied.get("loan_id", ""))))
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValidationError("A valid loan_id is required.") from exc
        loans = _table_get(request.auth, "loans", {
            "select": "id,status,outstanding",
            "id": "eq." + loan_id,
            "limit": "1",
        })
        if not loans:
            raise NotFound("The loan was not found or is outside your recovery access scope.")
        outstanding = _money(loans[0].get("outstanding"))
        if loans[0].get("status") != "disbursed" or not outstanding.is_finite() or outstanding <= 0:
            raise ValidationError("Only a disbursed loan with an outstanding balance can enter recovery.")
        existing_cases = _table_get(request.auth, "recovery_cases", {
            "select": "id,loan_id,status",
            "loan_id": "eq." + loan_id,
            "limit": "1",
        })
        if existing_cases:
            raise ValidationError("A recovery case already exists for this loan. Update its follow-up or ask an administrator to reopen it if required.")

        today = timezone.localdate()
        overdue_rows = _enrich_repayment_schedule(_table_get(request.auth, "loan_repayment_schedule", {
            "select": "due_date,installment_amount,principal_paid,interest_paid,status",
            "loan_id": "eq." + loan_id,
            "due_date": "lt." + today.isoformat(),
            "status": "neq.paid",
            "order": "due_date.asc",
            "limit": "500",
        }), today)
        if not any(
            int(row.get("days_late") or 0) > 0 and _money(row.get("unpaid_amount")) > 0
            for row in overdue_rows
        ):
            raise ValidationError("A recovery case requires at least one overdue unpaid instalment.")

        risk_level = supplied.get("risk_level") or "medium"
        if risk_level not in RECOVERY_RISK_LEVELS:
            raise ValidationError("Choose a valid recovery risk level.")
        notes = supplied.get("case_notes")
        if notes is not None and (not isinstance(notes, str) or len(notes) > 5000):
            raise ValidationError("Recovery notes must be text of no more than 5,000 characters.")
        if role == "recovery_officer":
            assigned_to = str(request.user.id)
            if supplied.get("assigned_to") not in (None, "", assigned_to):
                raise PermissionDenied("Recovery Officers can only assign cases to themselves.")
        else:
            if not supplied.get("assigned_to"):
                raise ValidationError("An administrator must select an active Recovery Officer.")
            assigned_to = _recovery_assignee(request.auth, supplied["assigned_to"])

        payload = {
            "loan_id": loan_id,
            "assigned_to": assigned_to,
            "opened_by": str(request.user.id),
            "risk_level": risk_level,
            "next_follow_up": _recovery_date(supplied.get("next_follow_up"), "Next follow-up date"),
            "case_notes": notes,
        }
        saved = _write_credit_record(request.auth, "recovery_cases", "POST", payload)
        if not saved:
            raise CreditDataUnavailable("The recovery case was not returned after saving.")
        return Response({"ok": True, "case": saved}, status=201)

    def patch(self, request, case_id=None):
        from .views import resolve_staff_profile
        from rest_framework.exceptions import NotFound, ValidationError

        profile = resolve_staff_profile(request.user.id, request.auth)
        role = profile["role"]
        if role not in RECOVERY_ACTION_ROLES:
            raise PermissionDenied("Only a Recovery Officer or administrator can update a recovery case.")
        if case_id is None:
            raise ValidationError("A recovery case ID is required for updates.")
        existing = _table_get(request.auth, "recovery_cases", {
            "select": "id,assigned_to,status,loan_id",
            "id": "eq." + str(case_id),
            "limit": "1",
        })
        if not existing:
            raise NotFound("Recovery case not found or not assigned to your account.")

        supplied = request.data.copy()
        allowed = {"status", "risk_level", "next_follow_up", "case_notes", "assigned_to"}
        unknown = set(supplied) - allowed
        if unknown:
            raise ValidationError("Unsupported recovery case fields: " + ", ".join(sorted(unknown)))
        changes = {}
        if "status" in supplied:
            if supplied["status"] not in RECOVERY_CASE_STATUSES:
                raise ValidationError("Choose a valid recovery case status.")
            if existing[0].get("status") in {"resolved", "closed"} and supplied["status"] not in {"resolved", "closed"} and role != "admin":
                raise PermissionDenied("Only an administrator can reopen a resolved or closed recovery case.")
            changes["status"] = supplied["status"]
            changes["closed_at"] = timezone.now().isoformat() if supplied["status"] in {"resolved", "closed"} else None
        if "risk_level" in supplied:
            if supplied["risk_level"] not in RECOVERY_RISK_LEVELS:
                raise ValidationError("Choose a valid recovery risk level.")
            changes["risk_level"] = supplied["risk_level"]
        if "next_follow_up" in supplied:
            changes["next_follow_up"] = _recovery_date(supplied["next_follow_up"], "Next follow-up date")
        if "case_notes" in supplied:
            if supplied["case_notes"] is not None and (not isinstance(supplied["case_notes"], str) or len(supplied["case_notes"]) > 5000):
                raise ValidationError("Recovery notes must be text of no more than 5,000 characters.")
            changes["case_notes"] = supplied["case_notes"]
        if "assigned_to" in supplied:
            if role != "admin":
                raise PermissionDenied("Only an administrator can reassign a recovery case.")
            changes["assigned_to"] = _recovery_assignee(request.auth, supplied["assigned_to"])
        if not changes:
            raise ValidationError("Provide at least one recovery case field to update.")
        changes["updated_at"] = timezone.now().isoformat()
        saved = _write_credit_record(
            request.auth, "recovery_cases", "PATCH", changes,
            {"id": "eq." + str(case_id)},
        )
        if not saved:
            raise NotFound("The recovery case could not be updated in your access scope.")
        return Response({"ok": True, "case": saved})


class CreditRecoveryInteractionView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, case_id):
        from .views import resolve_staff_profile
        from rest_framework.exceptions import NotFound, ValidationError

        profile = resolve_staff_profile(request.user.id, request.auth)
        if profile["role"] not in RECOVERY_ACTION_ROLES:
            raise PermissionDenied("Only a Recovery Officer or administrator can log recovery interactions.")
        cases = _table_get(request.auth, "recovery_cases", {
            "select": "id,status",
            "id": "eq." + str(case_id),
            "limit": "1",
        })
        if not cases:
            raise NotFound("Recovery case not found or not assigned to your account.")
        if cases[0].get("status") in {"resolved", "closed"}:
            raise ValidationError("A resolved or closed recovery case cannot receive new contact records.")

        supplied = request.data.copy()
        allowed = {"channel", "outcome", "summary", "promise_amount", "promise_date"}
        unknown = set(supplied) - allowed
        if unknown:
            raise ValidationError("Unsupported recovery interaction fields: " + ", ".join(sorted(unknown)))
        channel = supplied.get("channel")
        outcome = supplied.get("outcome")
        summary = supplied.get("summary")
        if channel not in RECOVERY_CHANNELS:
            raise ValidationError("Choose a valid contact channel.")
        if outcome not in RECOVERY_OUTCOMES:
            raise ValidationError("Choose a valid contact outcome.")
        if not isinstance(summary, str) or len(summary.strip()) < 5 or len(summary) > 3000:
            raise ValidationError("Enter an interaction summary of 5 to 3,000 characters.")

        promise_amount = supplied.get("promise_amount")
        if promise_amount in (None, ""):
            promise_amount = None
        else:
            promise_amount = _money(promise_amount)
            if not promise_amount.is_finite() or promise_amount <= 0:
                raise ValidationError("A promised payment amount must be a valid amount greater than zero.")
            promise_amount = str(promise_amount)
        promise_date = _recovery_date(supplied.get("promise_date"), "Promise date")
        if promise_date and date.fromisoformat(promise_date) < timezone.localdate():
            raise ValidationError("A payment promise date cannot be in the past.")
        if outcome == "promise_to_pay" and (promise_amount is None or promise_date is None):
            raise ValidationError("A promise-to-pay outcome requires both an amount and a promise date.")

        payload = {
            "case_id": str(case_id),
            "channel": channel,
            "outcome": outcome,
            "summary": summary.strip(),
            "promise_amount": promise_amount,
            "promise_date": promise_date,
            "created_by": str(request.user.id),
        }
        saved = _write_credit_record(request.auth, "recovery_interactions", "POST", payload)
        if not saved:
            raise CreditDataUnavailable("The recovery interaction was not returned after saving.")
        return Response({"ok": True, "interaction": saved}, status=201)
