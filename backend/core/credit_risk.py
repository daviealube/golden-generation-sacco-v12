from datetime import date
from decimal import Decimal, InvalidOperation

from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .credit import _table_get
from .views import resolve_staff_profile


RISK_ROLES = {
    "admin", "ceo", "credit_officer", "recovery_officer",
    "compliance_officer", "internal_auditor",
}
PAGE_SIZE = 1000
MAX_ROWS = 20000
CENT = Decimal("0.01")


def _decimal(value):
    try:
        number = Decimal(str(value if value is not None else "0"))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")
    return number if number.is_finite() else Decimal("0")


def _money(value):
    return str(_decimal(value).quantize(CENT))


def _read_all(access_token, table, filters, select):
    """Read a bounded, paginated dataset using the caller's RLS-scoped JWT."""
    rows = []
    while len(rows) < MAX_ROWS:
        params = {
            "select": select,
            **filters,
            "order": "id.asc" if table == "loans" else "due_date.asc,id.asc",
            "limit": str(PAGE_SIZE),
            "offset": str(len(rows)),
        }
        page = _table_get(access_token, table, params)
        rows.extend(page)
        if len(page) < PAGE_SIZE:
            return rows, False
    return rows, True


def build_portfolio_risk(loans, schedules, as_at):
    today = date.fromisoformat(str(as_at)[:10])
    loan_by_id = {str(row.get("id")): row for row in loans}
    overdue_by_loan = {}
    ageing = {
        "1_30_days": {"amount": Decimal("0"), "loan_ids": set(), "installments": 0},
        "31_60_days": {"amount": Decimal("0"), "loan_ids": set(), "installments": 0},
        "61_90_days": {"amount": Decimal("0"), "loan_ids": set(), "installments": 0},
        "over_90_days": {"amount": Decimal("0"), "loan_ids": set(), "installments": 0},
    }

    total_arrears = Decimal("0")
    for row in schedules:
        loan_id = str(row.get("loan_id"))
        if loan_id not in loan_by_id or row.get("status") == "paid":
            continue
        try:
            due = date.fromisoformat(str(row.get("due_date"))[:10])
        except (TypeError, ValueError):
            continue
        days_late = (today - due).days
        if days_late < 1:
            continue
        due_amount = _decimal(row.get("installment_amount"))
        paid_amount = _decimal(row.get("principal_paid")) + _decimal(row.get("interest_paid"))
        unpaid = max(Decimal("0"), due_amount - paid_amount)
        if unpaid <= 0:
            continue

        total_arrears += unpaid
        record = overdue_by_loan.setdefault(loan_id, {
            "oldest_days_late": 0,
            "arrears": Decimal("0"),
        })
        record["oldest_days_late"] = max(record["oldest_days_late"], days_late)
        record["arrears"] += unpaid

        if days_late <= 30:
            bucket = "1_30_days"
        elif days_late <= 60:
            bucket = "31_60_days"
        elif days_late <= 90:
            bucket = "61_90_days"
        else:
            bucket = "over_90_days"
        ageing[bucket]["amount"] += unpaid
        ageing[bucket]["loan_ids"].add(loan_id)
        ageing[bucket]["installments"] += 1

    portfolio_outstanding = sum(
        (_decimal(row.get("outstanding")) for row in loans),
        Decimal("0"),
    )
    par30_ids = {
        loan_id for loan_id, item in overdue_by_loan.items()
        if item["oldest_days_late"] >= 30
    }
    par90_ids = {
        loan_id for loan_id, item in overdue_by_loan.items()
        if item["oldest_days_late"] >= 90
    }
    par30_amount = sum(
        (_decimal(loan_by_id[loan_id].get("outstanding")) for loan_id in par30_ids),
        Decimal("0"),
    )
    par90_amount = sum(
        (_decimal(loan_by_id[loan_id].get("outstanding")) for loan_id in par90_ids),
        Decimal("0"),
    )

    product_totals = {}
    for row in loans:
        code = str(row.get("product_code") or "unclassified")
        item = product_totals.setdefault(code, {
            "loan_count": 0,
            "outstanding": Decimal("0"),
        })
        item["loan_count"] += 1
        item["outstanding"] += _decimal(row.get("outstanding"))

    def ratio(numerator, denominator):
        if denominator <= 0:
            return None
        return _money(numerator / denominator * Decimal("100"))

    ageing_result = {}
    for key, item in ageing.items():
        ageing_result[key] = {
            "overdue_amount": _money(item["amount"]),
            "loan_count": len(item["loan_ids"]),
            "installment_count": item["installments"],
        }

    product_result = [
        {
            "product_code": code,
            "loan_count": item["loan_count"],
            "outstanding": _money(item["outstanding"]),
        }
        for code, item in sorted(
            product_totals.items(),
            key=lambda pair: pair[1]["outstanding"],
            reverse=True,
        )
    ]

    return {
        "as_at": today.isoformat(),
        "portfolio": {
            "disbursed_loan_count": len(loans),
            "total_outstanding": _money(portfolio_outstanding),
            "loans_with_arrears": len(overdue_by_loan),
            "total_overdue_installments": _money(total_arrears),
        },
        "ageing": ageing_result,
        "portfolio_at_risk": {
            "par30_outstanding": _money(par30_amount),
            "par30_percent": ratio(par30_amount, portfolio_outstanding),
            "par30_loan_count": len(par30_ids),
            "par90_outstanding": _money(par90_amount),
            "par90_percent": ratio(par90_amount, portfolio_outstanding),
            "par90_loan_count": len(par90_ids),
        },
        "product_exposure": product_result,
        "calculation_notes": [
            "PAR30 and PAR90 use the full outstanding balance of a disbursed loan when at least one unpaid instalment is 30 or 90 days overdue.",
            "Ageing buckets show unpaid scheduled instalment amounts, not the full loan balance.",
            "This is portfolio monitoring information; it does not change loan status or initiate recovery action.",
        ],
    }


class CreditPortfolioRiskView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        profile = resolve_staff_profile(request.user.id, request.auth)
        if profile["role"] not in RISK_ROLES:
            raise PermissionDenied("Your staff role is not authorised to view Credit portfolio risk.")

        today = timezone.localdate().isoformat()
        loans, loans_truncated = _read_all(
            request.auth,
            "loans",
            {"status": "eq.disbursed"},
            "id,product_code,principal,outstanding,status",
        )
        schedules, schedules_truncated = _read_all(
            request.auth,
            "loan_repayment_schedule",
            {"due_date": "lt." + today, "status": "neq.paid"},
            "id,loan_id,due_date,installment_amount,principal_paid,interest_paid,status",
        )
        result = build_portfolio_risk(loans, schedules, today)
        result["data_quality"] = {
            "complete": not (loans_truncated or schedules_truncated),
            "loans_truncated_at": MAX_ROWS if loans_truncated else None,
            "schedule_rows_truncated_at": MAX_ROWS if schedules_truncated else None,
        }
        return Response({
            "ok": True,
            "engine": "python_credit_portfolio_risk_v1",
            "staff_role": profile["role"],
            "risk_report": result,
        })
