from django.urls import path

from . import views
from .models import ApprovalItem

app_name = "core"
urlpatterns = [
    path("health/", views.HealthView.as_view(), name="health"),
    path("agents/", views.AgentList.as_view(), name="agent-list"),
    path("agents/<slug:slug>/", views.AgentDetail.as_view(), name="agent-detail"),
    path("runs/", views.RunList.as_view(), name="run-list"),
    path("runs/<int:pk>/", views.RunDetail.as_view(), name="run-detail"),
    path(
        "approvals/<int:pk>/approve/",
        views.DecideApproval.as_view(),
        {"decision": ApprovalItem.Status.APPROVED},
        name="approve",
    ),
    path(
        "approvals/<int:pk>/reject/",
        views.DecideApproval.as_view(),
        {"decision": ApprovalItem.Status.REJECTED},
        name="reject",
    ),
]
