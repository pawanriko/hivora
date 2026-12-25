"""Explicit event writers. Never pass request bodies, prompts, outputs or errors."""

from django.db.models import Q
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import AuditEntry, Run
from .permissions import is_owner

Event = AuditEntry.Event


def record_login(user):
    AuditEntry.objects.create(
        user=user, event=Event.LOGIN, details={"user_id": user.pk}
    )


def record_agent(agent, *, created, user=None):
    AuditEntry.objects.create(
        user=user,
        event=Event.AGENT_CREATED if created else Event.AGENT_EDITED,
        details={"agent_id": agent.pk, "slug": agent.slug},
    )


def record_automation(automation, *, action, run=None):
    event = {
        "created": Event.AUTOMATION_CREATED,
        "edited": Event.AUTOMATION_EDITED,
        "deleted": Event.AUTOMATION_DELETED,
        "run": Event.AUTOMATION_RUN,
    }[action]
    details = {"automation_id": automation.pk, "name": automation.name[:120]}
    if run is not None:
        details["run_id"] = run.pk
    AuditEntry.objects.create(
        user=getattr(automation, "user", None), event=event, details=details
    )


def record_decision(item):
    AuditEntry.objects.create(
        user=item.run.user,
        event=Event.APPROVAL_DECIDED,
        details={"approval_id": item.pk, "run_id": item.run_id, "status": item.status},
    )


def record_run_created(run):
    AuditEntry.objects.create(
        user=run.user,
        event=Event.RUN_CREATED,
        details={"run_id": run.pk, "status": Run.Status.QUEUED},
    )


def record_retry(task):
    AuditEntry.objects.create(
        user=task.run.user,
        event=Event.TASK_RETRIED,
        details={"run_id": task.run_id, "task_id": task.pk},
    )


def record_run_finished(run):
    AuditEntry.objects.create(
        user=run.user,
        event=Event.RUN_FINISHED,
        details={"run_id": run.pk, "status": run.status},
    )


class _Page(serializers.Serializer):
    limit = serializers.IntegerField(default=50, min_value=1, max_value=100)
    offset = serializers.IntegerField(default=0, min_value=0, max_value=2**31 - 1)


class _Entry(serializers.ModelSerializer):
    class Meta:
        model = AuditEntry
        fields = ("id", "event", "created_at", "details")
        read_only_fields = fields


@method_decorator(never_cache, name="dispatch")
class AuditList(APIView):
    def get(self, request):
        page = _Page(data=request.query_params)
        page.is_valid(raise_exception=True)
        start = page.validated_data["offset"]
        stop = start + page.validated_data["limit"]
        scope = Q(user=request.user)
        if is_owner(request.user):
            # Pre-multi-user entries have no user; only the owner sees them.
            scope |= Q(user__isnull=True)
        entries = AuditEntry.objects.filter(scope)[start:stop]
        return Response(_Entry(entries, many=True).data)
