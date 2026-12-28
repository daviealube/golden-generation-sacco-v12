from django.urls import path
from .views import HealthView, SessionView
from .hr import HRDashboardView, HRMyRecordsView, HRWorkspaceView
from .credit import CreditActionView, CreditWorkspaceView, LoanDocumentSignedUrlView, LoanDocumentUploadView
from .credit_appraisal import CreditAppraisalView
from .credit_risk import CreditPortfolioRiskView
from .recovery import RecoveryWorkspaceView
from .ict import ICTTicketDetailView, ICTTicketListCreateView
from .finance import FinanceWorkspaceView

urlpatterns = [
    path("health/", HealthView.as_view(), name="health"),
    path("session/", SessionView.as_view(), name="session"),
    path("hr/dashboard/", HRDashboardView.as_view(), name="hr-dashboard"),
    path("hr/workspace/", HRWorkspaceView.as_view(), name="hr-workspace"),
    path("hr/me/", HRMyRecordsView.as_view(), name="hr-my-records"),
    path("credit/workspace/", CreditWorkspaceView.as_view(), name="credit-workspace"),
    path("credit/appraisal/", CreditAppraisalView.as_view(), name="credit-appraisal"),
    path("credit/portfolio-risk/", CreditPortfolioRiskView.as_view(), name="credit-portfolio-risk"),
    path("recovery/workspace/", RecoveryWorkspaceView.as_view(), name="recovery-workspace"),
    path("finance/workspace/", FinanceWorkspaceView.as_view(), name="finance-workspace"),
    path("ict/tickets/", ICTTicketListCreateView.as_view(), name="ict-ticket-list-create"),
    path("ict/tickets/<uuid:ticket_id>/", ICTTicketDetailView.as_view(), name="ict-ticket-detail"),
    path("credit/actions/<str:action>/", CreditActionView.as_view(), name="credit-action"),
    path("credit/documents/upload/", LoanDocumentUploadView.as_view(), name="credit-document-upload"),
    path("credit/documents/<uuid:document_id>/signed-url/", LoanDocumentSignedUrlView.as_view(), name="credit-document-signed-url"),
]
