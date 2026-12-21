from django.db import transaction
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from rest_framework import generics, serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Agent, ApprovalItem, Run, Task
from .queue import AgentsUnavailable, UnsafeGoal, enqueue_run, kick_worker
from .serializers import (
    AgentSerializer,
    ApprovalSerializer,
    RunDetailSerializer,
    RunInputSerializer,
    RunSummarySerializer,
)


class HealthView(APIView):
    permission_classes = (AllowAny,)
    authentication_classes = ()

    def get(self, request):
        return Response({"status": "ok"})


class AgentList(generics.ListAPIView):
    queryset = Agent.objects.filter(enabled=True)
    serializer_class = AgentSerializer


class AgentDetail(generics.RetrieveAPIView):
    queryset = Agent.objects.filter(enabled=True)
    serializer_class = AgentSerializer
    lookup_field = "slug"


def detailed_runs():
    return Run.objects.prefetch_related(
        Prefetch("tasks", queryset=Task.objects.select_related("agent")),
        "approvals",
    )


class RunDetail(generics.RetrieveAPIView):
    serializer_class = RunDetailSerializer
    queryset = detailed_runs()

    def retrieve(self, request, *args, **kwargs):
        response = super().retrieve(request, *args, **kwargs)
        if response.data["status"] in (Run.Status.QUEUED, Run.Status.RUNNING):
            kick_worker()
        return response


class RunPage(serializers.Serializer):
    limit = serializers.IntegerField(default=50, min_value=1, max_value=100)
    offset = serializers.IntegerField(default=0, min_value=0, max_value=2**31 - 1)


class RunList(APIView):
    def get(self, request):
        params = RunPage(data=request.query_params)
        params.is_valid(raise_exception=True)
        start = params.validated_data["offset"]
        end = start + params.validated_data["limit"]
        page = Run.objects.defer("final_result")[start:end]
        return Response(RunSummarySerializer(page, many=True).data)

    def post(self, request):
        payload = RunInputSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        try:
            # Capture the queued snapshot before the worker starts on commit.
            with transaction.atomic():
                run = enqueue_run(payload.validated_data["goal"])
                result = detailed_runs().get(pk=run.pk)
                data = RunDetailSerializer(result).data
        except UnsafeGoal as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except AgentsUnavailable as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE
            )
        return Response(data, status=status.HTTP_201_CREATED)


class DecideApproval(APIView):
    def post(self, request, pk, decision):
        if request.data != {}:
            return Response(
                {
                    "detail": "Send an empty body or {}. The URL determines the decision."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Only a pending row can change. Concurrent decisions compete in a
        # single SQL UPDATE, including on SQLite where row locks are absent.
        ApprovalItem.objects.filter(pk=pk, status=ApprovalItem.Status.PENDING).update(
            status=decision
        )
        item = get_object_or_404(ApprovalItem, pk=pk)
        if item.status != decision:
            return Response(
                {"detail": "This decision is final.", "status": item.status},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(ApprovalSerializer(item).data)
