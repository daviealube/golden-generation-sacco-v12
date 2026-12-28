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
    guarantors = datasets.get("guarantors", [])
    documents = datasets.get("documents", [])
    schedules = datasets.get("repayment_schedule", [])
    pending = {"pending", "submitted", "under_review"}
    assessment_queue = {"guarantors_pending", "under_review", "board_review"}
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
        unpaid = max(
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
    documented_loan_ids = {str(row.get("loan_id")) for row in documents}
    loan_status_counts = {}
    for row in loans:
        status = str(row.get("status") or "unknown")
        loan_status_counts[status] = loan_status_counts.get(status, 0) + 1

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
        "loan_status_counts": loan_status_counts,
        "guarantor_responses_pending": sum(
            str(row.get("status") or "").lower() not in {"accepted", "confirmed", "approved"}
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
        "loan_product_count": len(datasets.get("products", [])),
        "repayment_schedule_rows": len(schedules),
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


RPC_ACTIONS = {
    "loan_limit": {"roles": {"admin", "ceo", "loans_officer", "credit_officer", "board_credit"}, "required": {"p_member", "p_product"}, "optional": {"p_asset"}},
    "create_staff_loan_application": {"roles": {"loans_officer"}, "required": {"p_member", "p_product", "p_principal", "p_months", "p_purpose"}, "optional": {"p_asset"}},
    "save_loan_assessment": {"roles": {"loans_officer"}, "required": {"p_loan", "p_recommendation", "p_notes", "p_checks", "p_submit"}, "optional": set()},
    "verify_loan_document": {"roles": {"loans_officer"}, "required": {"p_document", "p_status"}, "optional": {"p_note"}},
    "decide_loan": {"roles": {"credit_officer", "board_credit"}, "required": {"p_loan", "p_approve"}, "optional": {"p_note"}},
    "disburse_loan": {"roles": {"admin", "teller"}, "required": {"p_loan"}, "optional": set()},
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
        return Response({"signed_url": signed_url})
