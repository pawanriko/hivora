from django.urls import path

from . import views
from .audit import AuditList
from .automation_chat import AutomationChat
from .live_views import RunEvents, RunExport
from .models import ApprovalItem
from .smoke_views import ProviderSmokeView

app_name = "core"
urlpatterns = [
    path("health/", views.HealthView.as_view(), name="health"),
    path("audit/", AuditList.as_view(), name="audit-list"),
    path("providers/smoke/", ProviderSmokeView.as_view(), name="provider-smoke"),
    path("automation-chat/", AutomationChat.as_view(), name="automation-chat"),
    path("automations/", views.AutomationList.as_view(), name="automation-list"),
    path("automations/<int:pk>/", views.AutomationDetail.as_view(), name="automation-detail"),
    path("automations/<int:pk>/run/", views.AutomationRun.as_view(), name="automation-run"),
    path("agents/", views.AgentList.as_view(), name="agent-list"),
    path("agents/manage/", views.ManageAgents.as_view(), name="manage-agents"),
    path(
        "agents/manage/<slug:slug>/", views.ManageAgent.as_view(), name="manage-agent"
    ),
    path("agents/<slug:slug>/", views.AgentDetail.as_view(), name="agent-detail"),
    path("runs/", views.RunList.as_view(), name="run-list"),
    path("runs/<int:pk>/", views.RunDetail.as_view(), name="run-detail"),
    path("runs/<int:pk>/events/", RunEvents.as_view(), name="run-events"),
    path("runs/<int:pk>/export/", RunExport.as_view(), name="run-export"),
    path("runs/<int:pk>/rerun/", views.Rerun.as_view(), name="run-rerun"),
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
