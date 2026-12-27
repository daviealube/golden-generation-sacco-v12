from django.urls import path
from .views import HealthView, SessionView

urlpatterns = [
    path("health/", HealthView.as_view(), name="health"),
    path("session/", SessionView.as_view(), name="session"),
]
