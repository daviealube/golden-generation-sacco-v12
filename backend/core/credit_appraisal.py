from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from uuid import UUID

from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .credit import _table_get
from .views import resolve_staff_profile


APPRAISAL_ROLES = {"admin", "ceo", "loans_officer", "credit_officer", "board_credit",
                   "compliance_officer", "internal_auditor"}
CENT = Decimal("0.01")


def _d(value):
    try:
        result = Decimal(str(value if value is not None else "0"))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")
    return result if result.is_finite() else Decimal("0")


def _money(value):
    return str(_d(value).quantize(CENT, rounding=ROUND_HALF_UP))


def _repayment(principal, rate_pct, rate_period, rate_type, months):
    principal = _d(principal)
    rate = _d(rate_pct) / Decimal("100")
    monthly_rate = rate if rate_period == "month" else rate / Decimal("12")
    if rate_type == "flat":
        total_interest = principal * monthly_rate * months
        return (principal + total_interest) / months, total_interest
    if rate_type != "reducing":
        raise ValidationError("This loan product has an unsupported interest method.")
    if monthly_rate == 0:
        return principal / months, Decimal("0")
    factor = (Decimal("1") + monthly_rate) ** months
    payment = principal * monthly_rate * factor / (factor - Decimal("1"))
    total_interest = payment * months - principal
    return payment, total_interest


def build_appraisal(loan, member, balance, product, guarantors):
    principal = _d(loan.get("principal"))
    months = int(loan.get("months") or 0)
    if principal <= 0 or months <= 0:
        raise ValidationError("The loan principal and term must be valid positive values.")
    if months > int(product.get("max_months") or 0):
        term_valid = False
    else:
        term_valid = True

    rate_pct = _d(loan.get("rate_pct") if loan.get("rate_pct") is not None else product.get("rate_pct"))
    rate_period = product.get("rate_period") or "year"
    rate_type = product.get("rate_type") or "reducing"
    monthly_payment, estimated_interest = _repayment(principal, rate_pct, rate_period, rate_type, months)

    deposits = _d(balance.get("deposits"))
    free_deposits = _d(balance.get("free_deposits"))
    outstanding = _d(balance.get("loan_outstanding"))
    asset_value = _d(loan.get("asset_value"))
    basis = product.get("limit_basis")
    factor = _d(product.get("limit_factor"))
    if basis == "deposits_multiple":
        # Match public.loan_limit(): multiply deposits, then deduct existing
        # disbursed loan exposure before applying any product cap.
        product_limit = deposits * factor - outstanding
    elif basis == "free_deposits_pct":
        product_limit = free_deposits * factor
    elif basis == "asset_value_pct":
        product_limit = asset_value * factor
    else:
        product_limit = Decimal("0")
    product_limit = max(Decimal("0"), product_limit)
    cap = product.get("cap_amount")
    if cap is not None:
        product_limit = min(product_limit, _d(cap))
    fee_amount = _d(loan.get("fee_amount"))

    accepted = [g for g in guarantors if g.get("status") in {"accepted", "approved", "verified"}]
    guarantor_cover = sum((_d(g.get("pledged_amount")) for g in accepted), Decimal("0"))
    # member_balances.free_deposits is deposits minus accepted guarantor pledges.
    # Do not subtract the member's loan_outstanding again: that is a separate
    # exposure measure and is not the pledged-deposit calculation.
    own_cover = max(Decimal("0"), free_deposits)
    total_cover = own_cover + guarantor_cover
    needs_guarantors = bool(product.get("needs_guarantors"))
    coverage_required = needs_guarantors
    coverage_ratio = (total_cover / principal * Decimal("100")) if principal else Decimal("0")

    gross_salary = _d(member.get("gross_salary"))
    repayment_ratio = (monthly_payment / gross_salary * Decimal("100")) if gross_salary > 0 else None
    flags = []
    if member.get("status") != "active":
        flags.append("Member is not marked active.")
    if not term_valid:
        flags.append("Requested term exceeds the product maximum.")
    if principal > product_limit:
        flags.append("Requested amount exceeds the calculated product limit.")
    if needs_guarantors and total_cover < principal:
        flags.append("Available member deposits and accepted guarantor cover are below the requested principal.")
    if gross_salary <= 0:
        flags.append("Gross salary is unavailable; affordability requires manual verification.")
    elif repayment_ratio > Decimal("33.333333"):
        flags.append("Estimated instalment exceeds one-third of recorded gross salary; verify affordability and applicable SACCO policy.")
    if outstanding > 0:
        flags.append("Member has existing loan exposure; review current obligations.")
    if rate_type == "flat":
        flags.append("Flat-rate interest applies; confirm the member has received the total-cost disclosure.")

    risk_level = "high" if len(flags) >= 3 else "moderate" if flags else "low"
    return {
        "loan_id": loan.get("id"),
        "member": {"member_no": member.get("member_no"), "full_name": member.get("full_name"),
                   "status": member.get("status")},
        "product": {"code": product.get("code"), "name": product.get("name"),
                    "rate_type": rate_type, "rate_pct": str(rate_pct), "rate_period": rate_period},
        "requested": {"principal": _money(principal), "months": months,
                      "fee_amount": _money(fee_amount)},
        "repayment": {"estimated_monthly_installment": _money(monthly_payment),
                      "estimated_total_interest": _money(estimated_interest),
                      "estimated_total_repayment": _money(principal + estimated_interest),
                      "estimated_total_cost_including_fee": _money(principal + estimated_interest + fee_amount)},
        "capacity": {"product_limit": _money(product_limit), "deposits": _money(deposits),
                     "free_deposits": _money(free_deposits), "existing_loan_outstanding": _money(outstanding),
                     "accepted_guarantor_cover": _money(guarantor_cover),
                     "combined_security_cover": _money(total_cover),
                     "security_coverage_percent": _money(coverage_ratio)},
        "affordability": {"gross_monthly_salary": _money(gross_salary),
                          "instalment_to_gross_salary_percent": _money(repayment_ratio) if repayment_ratio is not None else None,
                          "salary_data_available": gross_salary > 0},
        "checks": {"member_active": member.get("status") == "active",
                   "term_within_product_limit": term_valid,
                   "amount_within_product_limit": principal <= product_limit,
                   "required_security_covered": (not coverage_required) or total_cover >= principal,
                   "salary_record_available": gross_salary > 0},
        "risk_level": risk_level,
        "risk_flags": flags,
        "decision": "human_review_required",
        "disclaimer": "This is an indicative decision-support calculation, not an approval, rejection, credit bureau check or disbursement instruction."
    }


class CreditAppraisalView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        profile = resolve_staff_profile(request.user.id, request.auth)
        if profile["role"] not in APPRAISAL_ROLES:
            raise PermissionDenied("Your staff role is not authorised to run Credit appraisals.")
        try:
            loan_id = str(UUID(str(request.data.get("loan_id", ""))))
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValidationError("A valid loan_id is required.") from exc

        loans = _table_get(request.auth, "loans", {
            "select": "id,member_id,product_code,principal,months,rate_pct,purpose,asset_value,fee_amount,status",
            "id": "eq." + loan_id, "limit": "1"
        })
        if not loans:
            raise NotFound("The loan was not found or is outside your access scope.")
        loan = loans[0]
        if loan.get("status") in {"rejected", "cancelled"}:
            raise ValidationError("Closed or rejected applications cannot be appraised.")
        members = _table_get(request.auth, "members", {
            "select": "id,member_no,full_name,status,gross_salary",
            "id": "eq." + str(loan["member_id"]), "limit": "1"
        })
        if not members:
            raise NotFound("The member record is not available in your access scope.")
        products = _table_get(request.auth, "loan_products", {
            "select": "code,name,rate_pct,rate_period,rate_type,limit_basis,limit_factor,cap_amount,max_months,needs_guarantors",
            "code": "eq." + str(loan["product_code"]), "limit": "1"
        })
        if not products:
            raise NotFound("The loan product configuration is unavailable.")
        balances = _table_get(request.auth, "member_balances", {
            "select": "member_id,deposits,free_deposits,loan_outstanding",
            "member_id": "eq." + str(loan["member_id"]), "limit": "1"
        })
        guarantors = _table_get(request.auth, "loan_guarantors", {
            "select": "pledged_amount,status", "loan_id": "eq." + loan_id
        })
        result = build_appraisal(loan, members[0], balances[0] if balances else {}, products[0], guarantors)
        return Response({"ok": True, "engine": "python_credit_appraisal_v1", "appraisal": result})
