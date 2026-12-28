import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .views import resolve_staff_profile


FINANCE_ROLES = {
    "accountant", "admin", "ceo", "internal_auditor",
    "board_chair", "board_treasurer",
}
FINANCE_TABLES = {
    "accounting_trial_balance",
    "accounting_posted_ledger",
    "chart_of_accounts",
    "accounting_periods",
    "journal_entries",
    "cashbook_transactions",
    "bank_reconciliations",
    "accounting_audit_events",
}


class FinanceDataUnavailable(APIException):
    status_code = 503
    default_detail = "Finance workspace data is temporarily unavailable."
    default_code = "finance_data_unavailable"


def _finance_get(access_token, table, params):
    if table not in FINANCE_TABLES:
        raise ValueError("Table is not available through the Finance API.")
    query = urlencode(params, doseq=True)
    request = Request(
        settings.SUPABASE_URL + "/rest/v1/" + table + "?" + query,
        headers={
            "apikey": settings.SUPABASE_ANON_KEY,
            "Authorization": "Bearer " + access_token,
            "Accept": "application/json",
        },
        method="GET",
    )
    try:
        with urlopen(request, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise PermissionDenied(
                "Your staff account cannot access this Finance information."
            ) from exc
        raise FinanceDataUnavailable() from exc
    except (URLError, TimeoutError, ValueError, OSError) as exc:
        raise FinanceDataUnavailable() from exc

    if not isinstance(payload, list):
        raise FinanceDataUnavailable()
    return payload


def _decimal(value):
    try:
        amount = Decimal(str(value if value is not None else "0"))
        return amount if amount.is_finite() else Decimal("0")
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")


def _money(value):
    return str(value.quantize(Decimal("0.01")))


def _date_filter(value, field):
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ValidationError({field: "Use a date in YYYY-MM-DD format."})
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise ValidationError({field: "Use a valid date in YYYY-MM-DD format."}) from exc


def _account_totals(rows):
    totals = {
        "assets": Decimal("0"),
        "liabilities": Decimal("0"),
        "equity": Decimal("0"),
        "income": Decimal("0"),
        "expenses": Decimal("0"),
    }
    for row in rows:
        account_type = str(row.get("account_type") or "").strip().lower()
        debit = _decimal(row.get("closing_debit"))
        credit = _decimal(row.get("closing_credit"))
        normal = str(row.get("normal_balance") or "").strip().lower()
        balance = debit - credit if normal == "debit" else credit - debit
        bucket = {"asset": "assets", "liability": "liabilities", "equity": "equity", "income": "income", "revenue": "income", "expense": "expenses"}.get(account_type, account_type)
        if bucket in totals:
            totals[bucket] += balance
    return {key: _money(value) for key, value in totals.items()} | {
        "net_surplus": _money(totals["income"] - totals["expenses"])
    }


class FinanceWorkspaceView(APIView):
    """Read-only Finance & Accounts dashboard; Supabase RLS remains authoritative."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        profile = resolve_staff_profile(request.user.id, request.auth)
        role = profile["role"]

        if role == "supervisory_committee":
            audit_events = _finance_get(request.auth, "accounting_audit_events", {
                "select": "id,entity_table,entity_id,action,actor_user_id,occurred_at",
                "order": "occurred_at.desc",
                "limit": "100",
            })
            return Response({
                "access_scope": "accounting_audit_oversight",
                "staff_role": role,
                "read_only": True,
                "audit_events": audit_events,
            })

        if role not in FINANCE_ROLES:
            raise PermissionDenied(
                "The Finance & Accounts workspace is not available to this staff role."
            )

        start_date = _date_filter(request.query_params.get("start_date"), "start_date")
        end_date = _date_filter(request.query_params.get("end_date"), "end_date")
        if start_date and end_date and start_date > end_date:
            raise ValidationError({
                "date_range": "start_date must be on or before end_date."
            })

        posted_params = {
            "select": (
                "journal_entry_id,entry_number,entry_date,journal_description,reference,"
                "line_number,line_description,account_id,account_code,account_name,"
                "account_type,normal_balance,debit,credit"
            ),
            "order": "entry_date.desc,entry_number.desc,line_number.asc",
            "limit": "2000",
        }
        journal_params = {
            "select": (
                "id,entry_number,entry_date,description,reference,status,created_by,"
                "created_at,submitted_at,reviewed_at,posted_at"
            ),
            "order": "entry_date.desc,entry_number.desc",
            "limit": "100",
        }
        cashbook_params = {
            "select": (
                "id,transaction_date,transaction_type,amount,reference,narration,"
                "journal_entry_id,created_at"
            ),
            "order": "transaction_date.desc,created_at.desc",
            "limit": "100",
        }
        if start_date:
            posted_params["entry_date"] = "gte." + start_date
            journal_params["entry_date"] = "gte." + start_date
            cashbook_params["transaction_date"] = "gte." + start_date
        if end_date:
            posted_params["entry_date"] = (
                posted_params.get("entry_date", "") +
                ("," if "entry_date" in posted_params else "") + "lte." + end_date
            )
            journal_params["entry_date"] = (
                journal_params.get("entry_date", "") +
                ("," if "entry_date" in journal_params else "") + "lte." + end_date
            )
            cashbook_params["transaction_date"] = (
                cashbook_params.get("transaction_date", "") +
                ("," if "transaction_date" in cashbook_params else "") + "lte." + end_date
            )

        jobs = {
            "trial_balance": ("accounting_trial_balance", {
                "select": (
                    "account_id,account_code,account_name,account_type,normal_balance,"
                    "total_debits,total_credits,closing_debit,closing_credit"
                ),
                "order": "account_code.asc",
                "limit": "1000",
            }),
            "posted_ledger": ("accounting_posted_ledger", posted_params),
            "accounts": ("chart_of_accounts", {
                "select": "id,account_code,account_name,account_type,normal_balance,is_active,is_control_account",
                "order": "account_code.asc",
                "limit": "1000",
            }),
            "periods": ("accounting_periods", {
                "select": "id,period_name,start_date,end_date,status,created_at,closed_at",
                "order": "start_date.desc",
                "limit": "50",
            }),
            "journals": ("journal_entries", journal_params),
            "cashbook": ("cashbook_transactions", cashbook_params),
            "bank_reconciliations": ("bank_reconciliations", {
                "select": (
                    "id,bank_account_id,statement_start,statement_end,opening_balance,"
                    "closing_balance,status,created_at,completed_at,reconciliation_difference"
                ),
                "order": "statement_end.desc",
                "limit": "50",
            }),
        }
        if role in {"accountant", "admin", "ceo", "internal_auditor", "board_chair", "board_treasurer"}:
            jobs["audit_events"] = ("accounting_audit_events", {
                "select": "id,entity_table,entity_id,action,actor_user_id,occurred_at",
                "order": "occurred_at.desc",
                "limit": "50",
            })

        datasets = {key: [] for key in jobs}
        with ThreadPoolExecutor(max_workers=min(8, len(jobs))) as executor:
            futures = {
                executor.submit(_finance_get, request.auth, table, params): key
                for key, (table, params) in jobs.items()
            }
            for future in as_completed(futures):
                datasets[futures[future]] = future.result()

        trial_balance = datasets.get("trial_balance", [])
        posted = datasets.get("posted_ledger", [])
        journals = datasets.get("journals", [])
        cashbook = datasets.get("cashbook", [])
        debit_total = sum((_decimal(row.get("debit")) for row in posted), Decimal("0"))
        credit_total = sum((_decimal(row.get("credit")) for row in posted), Decimal("0"))
        journal_statuses = {}
        for journal in journals:
            status = journal.get("status") or "unknown"
            journal_statuses[status] = journal_statuses.get(status, 0) + 1

        bank_reconciliations = datasets.get("bank_reconciliations", [])
        open_reconciliations = sum(
            row.get("status") not in {"completed", "reconciled", "closed"}
            for row in bank_reconciliations
        )

        return Response({
            "access_scope": "finance_workspace",
            "staff_role": role,
            "read_only": True,
            "date_range": {"start_date": start_date, "end_date": end_date},
            "summary": {
                **_account_totals(trial_balance),
                "posted_debits_in_range": _money(debit_total),
                "posted_credits_in_range": _money(credit_total),
                "posted_difference_in_range": _money(debit_total - credit_total),
                "posted_lines_returned": len(posted),
                "posted_journals_returned": len({row.get("journal_entry_id") for row in posted}),
                "journals_returned": len(journals),
                "journal_statuses": journal_statuses,
                "active_accounts": sum(row.get("is_active") is True for row in datasets.get("accounts", [])),
                "open_accounting_periods": sum(row.get("status") == "open" for row in datasets.get("periods", [])),
                "open_bank_reconciliations": open_reconciliations,
                "cashbook_transactions_returned": len(cashbook),
            },
            "datasets": datasets,
            "limits": {
                "posted_ledger_rows": 2000,
                "journal_rows": 100,
                "cashbook_rows": 100,
                "bank_reconciliation_rows": 50,
            },
        })
