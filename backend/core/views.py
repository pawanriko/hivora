
from django.db import DatabaseError, connection, transaction
from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import __version__
from .audit import record_agent, record_automation, record_decision, record_run_finished, record_retry
from .budgets import budget_problem
from .models import Agent, ApprovalItem, Automation, Run, Task
from .permissions import IsOwner, is_owner
from .provider_keys import owner_user, provider_configured
from .queue import (
    AgentsUnavailable,
    UnsafeGoal,
    enqueue_due_automations,
    enqueue_run,
    kick_worker,
    next_run_time,
)
from .serializers import (
    AgentSerializer,
    ApprovalSerializer,
    ApprovalEditSerializer,
    AutomationSerializer,
    ManagedAgentSerializer,
    RunDetailSerializer,
    RunInputSerializer,
    RunSummarySerializer,
)


class HealthView(APIView):
    permission_classes = (AllowAny,)
    authentication_classes = ()

    def get(self, request):
        db = True
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except DatabaseError:
            db = False
        configured = provider_configured(owner_user()) if db else {}
        return Response(
            {
                "status": "ok" if db else "degraded",
                "version": __version__,
                "db": db,
                "groq_configured": bool(configured.get("groq")),
                "gemini_configured": bool(configured.get("gemini")),
                "openrouter_configured": bool(configured.get("openrouter")),
            },
            status=status.HTTP_200_OK if db else status.HTTP_503_SERVICE_UNAVAILABLE,
        )


class AgentList(generics.ListAPIView):
    def get_queryset(self):
        return Agent.for_user(self.request.user).filter(enabled=True)

    serializer_class = AgentSerializer


class AgentDetail(generics.RetrieveAPIView):
    def get_queryset(self):
        return Agent.for_user(self.request.user).filter(enabled=True)

    serializer_class = AgentSerializer
    lookup_field = "slug"


class ManageAgents(generics.ListCreateAPIView):
    permission_classes = (IsOwner,)
    queryset = Agent.for_user(None)
    serializer_class = ManagedAgentSerializer

    @transaction.atomic
    def perform_create(self, serializer):
        record_agent(serializer.save(), created=True, user=self.request.user)


class ManageAgent(generics.UpdateAPIView):
    permission_classes = (IsOwner,)
    queryset = Agent.for_user(None)
    lookup_field = "slug"
    serializer_class = ManagedAgentSerializer
    http_method_names = ["patch", "options"]

    @transaction.atomic
    def perform_update(self, serializer):
        record_agent(serializer.save(), created=False, user=self.request.user)


def user_scope(user):
    """Own rows; the owner also sees pre-multi-user rows (user is null)."""
    scope = Q(user=user)
    if is_owner(user):
        scope |= Q(user__isnull=True)
    return scope


def detailed_runs(user=None):
    runs = Run.objects.all()
    if user is not None:
        runs = runs.filter(user_scope(user))
    return runs.prefetch_related(
        Prefetch("tasks", queryset=Task.objects.select_related("agent")),
        "approvals",
    )


class RunDetail(generics.RetrieveDestroyAPIView):
    serializer_class = RunDetailSerializer

    def get_queryset(self):
        return detailed_runs(self.request.user)

    def retrieve(self, request, *args, **kwargs):
        response = super().retrieve(request, *args, **kwargs)
        if response.data["status"] in (Run.Status.QUEUED, Run.Status.RUNNING):
            kick_worker()
        return response

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        run = get_object_or_404(
            Run.objects.select_for_update().filter(user_scope(request.user)),
            pk=kwargs["pk"],
        )
        self.check_object_permissions(request, run)
        if run.status not in (Run.Status.DONE, Run.Status.FAILED):
            return Response(
                {"detail": "Wait for the run to finish before deleting it."},
                status=status.HTTP_409_CONFLICT,
            )
        run.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class RunPage(serializers.Serializer):
    limit = serializers.IntegerField(default=50, min_value=1, max_value=100)
    offset = serializers.IntegerField(default=0, min_value=0, max_value=2**31 - 1)
    search = serializers.CharField(max_length=200, allow_blank=True, default="")
    status = serializers.ChoiceField(
        choices=Run.Status.choices, allow_blank=True, default=""
    )


def queue_response(goal, user=None, automation=None, *, budget=None, source_run=None):
    try:
        # Capture the queued snapshot before the worker starts on commit.
        with transaction.atomic():
            run = enqueue_run(
                goal, automation=automation, user=user, budget=budget, source_run=source_run
            )
            result = detailed_runs().get(pk=run.pk)
            data = RunDetailSerializer(result).data
    except UnsafeGoal as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    except AgentsUnavailable as exc:
        return Response(
            {"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE
        )
    return Response(data, status=status.HTTP_201_CREATED)


class RunList(APIView):
    def get(self, request):
        params = RunPage(data=request.query_params)
        params.is_valid(raise_exception=True)
        start = params.validated_data["offset"]
        end = start + params.validated_data["limit"]
        runs = Run.objects.filter(user_scope(request.user)).defer("final_result")
        if search := params.validated_data["search"]:
            runs = runs.filter(goal__icontains=search)
        if state := params.validated_data["status"]:
            runs = runs.filter(status=state)
        page = runs[start:end]
        return Response(RunSummarySerializer(page, many=True).data)

    def post(self, request):
        payload = RunInputSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        options = dict(payload.validated_data)
        goal = options.pop("goal")
        return queue_response(goal, user=request.user, budget=options)


class Rerun(APIView):
    def post(self, request, pk):
        if request.data != {}:
            return Response(
                {"detail": "Send an empty body or {} to reuse the original goal."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        original = get_object_or_404(
            Run.objects.filter(user_scope(request.user)), pk=pk
        )
        self.check_object_permissions(request, original)
        # The fresh run cannot inherit task outputs, approvals, or worker ownership.
        return queue_response(original.goal, user=request.user, source_run=original)


def _queue_checkpoint(run):
    run.status = Run.Status.QUEUED
    run.finished_at = None
    run.final_result = ""
    run.save(update_fields=["status", "finished_at", "final_result"])
    transaction.on_commit(kick_worker)


def _finish_gate(item, instruction):
    run = Run.objects.select_for_update().get(pk=item.run_id)
    task = get_object_or_404(run.tasks, pk=item.task_id)
    if run.status != Run.Status.PAUSED or task.status != Task.Status.PENDING:
        raise serializers.ValidationError({"detail": "This step is no longer waiting."})
    if item.status == ApprovalItem.Status.REJECTED:
        run.status = Run.Status.FAILED
        run.finished_at = timezone.now()
        run.final_result = f"Stopped because you rejected the step “{task.title}”."
        run.tasks.filter(status=Task.Status.PENDING).update(
            status=Task.Status.SKIPPED, finished_at=run.finished_at
        )
        run.save(update_fields=["status", "finished_at", "final_result"])
        record_run_finished(run)
        return
    if instruction is not None:
        task.instruction = instruction
        task.save(update_fields=["instruction"])
    _queue_checkpoint(run)


class DecideApproval(APIView):
    @transaction.atomic
    def post(self, request, pk, decision):
        instruction = None
        if request.data != {}:
            if decision != ApprovalItem.Status.APPROVED:
                return Response({"detail": "Send {} to reject."}, status=400)
            edit = ApprovalEditSerializer(data=request.data)
            edit.is_valid(raise_exception=True)
            instruction = edit.validated_data["instruction"]

        # Claim first, including on SQLite where select_for_update is a no-op.
        # Failed validation rolls back both the decision and all run changes.
        choices = ApprovalItem.objects.filter(
            run__in=Run.objects.filter(user_scope(request.user)), pk=pk
        )
        pending = choices.filter(status=ApprovalItem.Status.PENDING)
        if instruction is not None:
            pending = pending.filter(task_id__isnull=False)
        changed = pending.update(status=decision)
        item = get_object_or_404(choices)
        if instruction is not None and item.task_id is None:
            return Response({"detail": "Only step instructions can be edited."}, status=400)
        if changed:
            if item.task_id is not None:
                _finish_gate(item, instruction)
            record_decision(item)
        elif item.status != decision or (
            instruction is not None and not item.run.tasks.filter(
                pk=item.task_id, instruction=instruction
            ).exists()
        ):
            return Response(
                {"detail": "This decision is final.", "status": item.status},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(ApprovalSerializer(item).data)


class RetryTask(APIView):
    @transaction.atomic
    def post(self, request, pk, task_id):
        if request.data != {}:
            return Response({"detail": "Send {} to retry this step."}, status=400)
        run = get_object_or_404(
            Run.objects.select_for_update().filter(user_scope(request.user)), pk=pk
        )
        task = get_object_or_404(run.tasks, pk=task_id)
        if (run.status != Run.Status.FAILED or not task.retryable
                or task.status != Task.Status.FAILED or budget_problem(run)):
            return Response({"detail": "This step cannot be retried."}, status=409)

        # Do not run historical or out-of-scope agent bindings with the
        # current user's provider credentials.
        enabled = Agent.for_user(run.user).filter(enabled=True)
        if run.tasks.exclude(agent__in=enabled).exists():
            return Response({"detail": "A required agent is unavailable."}, status=409)
        # Keep all completed tasks, approval decisions, outputs and receipts.
        # Another failed sibling remains failed until explicitly retried.
        run.tasks.filter(Q(pk=task.pk) | Q(status=Task.Status.SKIPPED)).update(
            status=Task.Status.PENDING, retryable=False, started_at=None, finished_at=None
        )
        _queue_checkpoint(run)
        record_retry(task)
        return Response(
            RunDetailSerializer(detailed_runs(request.user).get(pk=pk)).data,
            status=status.HTTP_202_ACCEPTED,
        )


class AutomationList(generics.ListCreateAPIView):
    serializer_class = AutomationSerializer

    def get_queryset(self):
        return Automation.objects.filter(user_scope(self.request.user))

    def get(self, request, *args, **kwargs):
        # Opportunistic schedule check; free hosting sleeps between visits.
        enqueue_due_automations()
        return super().get(request, *args, **kwargs)

    @transaction.atomic
    def perform_create(self, serializer):
        automation = serializer.save(user=self.request.user)
        automation.next_run_at = next_run_time(automation)
        automation.save(update_fields=["next_run_at"])
        record_automation(automation, action="created")


class AutomationDetail(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = AutomationSerializer

    def get_queryset(self):
        return Automation.objects.filter(user_scope(self.request.user))
    http_method_names = ["get", "patch", "delete", "options"]

    @transaction.atomic
    def perform_update(self, serializer):
        automation = serializer.save()
        automation.next_run_at = next_run_time(automation)
        automation.save(update_fields=["next_run_at"])
        record_automation(automation, action="edited")

    @transaction.atomic
    def perform_destroy(self, instance):
        record_automation(instance, action="deleted")
        instance.delete()


class AutomationRun(APIView):
    def post(self, request, pk):
        if request.data != {}:
            return Response(
                {"detail": "Send an empty body or {} to run this automation."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        automation = get_object_or_404(
            Automation.objects.filter(user_scope(request.user)), pk=pk
        )
        try:
            with transaction.atomic():
                run = enqueue_run(
                    automation.goal, automation=automation, user=request.user
                )
                record_automation(automation, action="run", run=run)
                data = RunDetailSerializer(detailed_runs().get(pk=run.pk)).data
        except UnsafeGoal as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except AgentsUnavailable as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(data, status=status.HTTP_201_CREATED)
