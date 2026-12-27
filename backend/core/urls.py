from django.urls import path
from .views import HealthView, SessionView
from .hr import HRDashboardView, HRMyRecordsView, HRWorkspaceView
from .credit import CreditActionView, CreditWorkspaceView

urlpatterns = [
    path("health/", HealthView.as_view(), name="health"),
    path("session/", SessionView.as_view(), name="session"),
    path("hr/dashboard/", HRDashboardView.as_view(), name="hr-dashboard"),
    path("hr/workspace/", HRWorkspaceView.as_view(), name="hr-workspace"),
    path("hr/me/", HRMyRecordsView.as_view(), name="hr-my-records"),
    path("credit/workspace/", CreditWorkspaceView.as_view(), name="credit-workspace"),
    path("credit/actions/<str:action>/", CreditActionView.as_view(), name="credit-action"),
]
