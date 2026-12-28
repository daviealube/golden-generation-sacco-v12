from datetime import timedelta
from decimal import Decimal

from django.test import SimpleTestCase
from django.utils import timezone

from core.credit import _credit_metrics


class CreditWorkspaceMetricsTests(SimpleTestCase):
    def test_dashboard_metrics_cover_credit_operations(self):
        today = timezone.localdate()
        metrics = _credit_metrics({
            "loans": [
                {"id": "loan-1", "status": "disbursed", "outstanding": "12000"},
                {"id": "loan-2", "status": "submitted", "outstanding": "0"},
                {"id": "loan-3", "status": "board_review", "outstanding": "0"},
            ],
            "members": [{"status": "active"}, {"status": "pending"}],
            "assessments": [{"loan_id": "loan-1", "assessment_status": "submitted"}],
            "guarantors": [{"status": "pending"}, {"status": "accepted"}],
            "documents": [{"loan_id": "loan-1", "verification_status": "uploaded"}],
            "products": [{"code": "ORD"}],
            "repayment_schedule": [
                {"due_date": (today - timedelta(days=5)).isoformat(),
                 "installment_amount": "1000", "principal_paid": "200",
                 "interest_paid": "100", "status": "partial"},
                {"due_date": (today + timedelta(days=10)).isoformat(),
                 "installment_amount": "500", "principal_paid": "0",
                 "interest_paid": "0", "status": "pending"},
                {"due_date": (today - timedelta(days=3)).isoformat(),
                 "installment_amount": "900", "principal_paid": "900",
                 "interest_paid": "0", "status": "pending"},
            ],
        })

        self.assertEqual(metrics["applications_needing_review"], 1)
        self.assertEqual(metrics["applications_to_assess"], 1)
        self.assertEqual(metrics["board_review_queue"], 1)
        self.assertEqual(metrics["disbursed_loan_count"], 1)
        self.assertEqual(metrics["outstanding_disbursed_total"], "12000")
        self.assertEqual(metrics["guarantor_responses_pending"], 1)
        self.assertEqual(metrics["documents_pending_verification"], 1)
        self.assertEqual(metrics["loans_without_assessment"], 2)
        self.assertEqual(metrics["loans_without_documents"], 2)
        self.assertEqual(metrics["repayments_due_next_30_days"], 1)
        self.assertEqual(metrics["overdue_installment_count"], 1)
        self.assertEqual(metrics["overdue_installment_amount"], "700.00")
        self.assertEqual(metrics["loan_product_count"], 1)
