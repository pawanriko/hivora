from django.urls import path

from . import views
from .audit import AuditList
from .automation_chat import AutomationChat
from .crews import CloneCrew, CrewList
from .live_views import RunEvents, RunExport
from .models import ApprovalItem
from .onboarding_views import (
    ConnectorDetail,
    ConnectorList,
    ConnectorTest,
    ProfileView,
    ProviderConnectionDetail,
    ProviderConnectionList,
    ProviderConnectionTest,
)
from .smoke_views import ProviderSmokeView
from .webhooks import WebhookSettings, WebhookTrigger

app_name = "core"
urlpatterns = [
    path("health/", views.HealthView.as_view(), name="health"),
    path("profile/", ProfileView.as_view(), name="profile"),
    path("provider-connections/", ProviderConnectionList.as_view(), name="provider-connection-list"),
    path("provider-connections/<int:pk>/", ProviderConnectionDetail.as_view(), name="provider-connection-detail"),
    path("provider-connections/<int:pk>/test/", ProviderConnectionTest.as_view(), name="provider-connection-test"),
    path("connectors/", ConnectorList.as_view(), name="connector-list"),
    path("connectors/<int:pk>/", ConnectorDetail.as_view(), name="connector-detail"),
    path("connectors/<int:pk>/test/", ConnectorTest.as_view(), name="connector-test"),
    path("audit/", AuditList.as_view(), name="audit-list"),
    path("providers/smoke/", ProviderSmokeView.as_view(), name="provider-smoke"),
    path("automation-chat/", AutomationChat.as_view(), name="automation-chat"),
    path("templates/", CrewList.as_view(), name="template-list"),
    path("templates/<slug:slug>/clone/", CloneCrew.as_view(), name="template-clone"),
    path("automations/", views.AutomationList.as_view(), name="automation-list"),
    path("automations/<int:pk>/", views.AutomationDetail.as_view(), name="automation-detail"),
    path("automations/<int:pk>/run/", views.AutomationRun.as_view(), name="automation-run"),
    path("automations/<int:pk>/webhook/", WebhookSettings.as_view(), name="webhook-settings"),
    path("webhooks/<uuid:pk>/", WebhookTrigger.as_view(), name="webhook-trigger"),
    path("agents/", views.AgentList.as_view(), name="agent-list"),
    path("agents/manage/", views.ManageAgents.as_view(), name="manage-agents"),
    path(
        "agents/manage/<slug:slug>/", views.ManageAgent.as_view(), name="manage-agent"
    ),
    path("agents/<slug:slug>/", views.AgentDetail.as_view(), name="agent-detail"),
    path("runs/", views.RunList.as_view(), name="run-list"),
    path("runs/<int:pk>/", views.RunDetail.as_view(), name="run-detail"),
    path(
        "runs/<int:pk>/tasks/<int:task_id>/retry/",
        views.RetryTask.as_view(), name="retry-task",
    ),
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
