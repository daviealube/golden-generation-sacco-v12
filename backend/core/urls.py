from django.urls import path
from .views import HealthView, SessionView
from .hr import HRDashboardView, HRMyRecordsView, HRWorkspaceView
from .credit import CreditActionView, CreditWorkspaceView, CreditRecoveryCaseView, CreditRecoveryInteractionView, LoanDocumentSignedUrlView, LoanDocumentUploadView
from .credit_appraisal import CreditAppraisalView
from .credit_risk import CreditPortfolioRiskView

urlpatterns = [
    path("health/", HealthView.as_view(), name="health"),
    path("session/", SessionView.as_view(), name="session"),
    path("hr/dashboard/", HRDashboardView.as_view(), name="hr-dashboard"),
    path("hr/workspace/", HRWorkspaceView.as_view(), name="hr-workspace"),
    path("hr/me/", HRMyRecordsView.as_view(), name="hr-my-records"),
    path("credit/workspace/", CreditWorkspaceView.as_view(), name="credit-workspace"),
    path("credit/appraisal/", CreditAppraisalView.as_view(), name="credit-appraisal"),
    path("credit/portfolio-risk/", CreditPortfolioRiskView.as_view(), name="credit-portfolio-risk"),
    path("credit/actions/<str:action>/", CreditActionView.as_view(), name="credit-action"),
    path("credit/recovery/cases/", CreditRecoveryCaseView.as_view(), name="credit-recovery-cases"),
    path("credit/recovery/cases/<uuid:case_id>/", CreditRecoveryCaseView.as_view(), name="credit-recovery-case"),
    path("credit/recovery/cases/<uuid:case_id>/interactions/", CreditRecoveryInteractionView.as_view(), name="credit-recovery-interactions"),
    path("credit/documents/upload/", LoanDocumentUploadView.as_view(), name="credit-document-upload"),
    path("credit/documents/<uuid:document_id>/signed-url/", LoanDocumentSignedUrlView.as_view(), name="credit-document-signed-url"),
]
