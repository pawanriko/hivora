"""Bounded, authenticated long polling and portable run exports."""

import hashlib
import json
import re
import threading
import time

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework.negotiation import DefaultContentNegotiation
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Run
from .queue import kick_worker
from .serializers import RunDetailSerializer
from .views import detailed_runs

EVENT_WAIT_SECONDS = 8
EVENT_INTERVAL_SECONDS = 0.8
# Leave at least two of the four production request threads free.
_wait_slots = threading.BoundedSemaphore(2)
_ACTIVE = (Run.Status.QUEUED, Run.Status.RUNNING)
_CURSOR = re.compile(r"[a-f0-9]{64}")


def _snapshot(pk, user):
    run = get_object_or_404(detailed_runs(user), pk=pk)
    data = RunDetailSerializer(run).data
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest(), data


class RunEvents(APIView):
    """Return a snapshot as soon as it changes, or null after a short wait."""

    def get(self, request, pk):
        cursor = request.query_params.get("cursor")
        if cursor is not None and not _CURSOR.fullmatch(cursor):
            return Response({"detail": "Invalid run event cursor."}, status=400)

        current, data = _snapshot(pk, request.user)
        if data["status"] in _ACTIVE:
            kick_worker()
        if cursor != current:
            return Response({"cursor": current, "run": data})
        if data["status"] not in _ACTIVE or not _wait_slots.acquire(blocking=False):
            return Response({"cursor": current, "run": None})

        deadline = time.monotonic() + EVENT_WAIT_SECONDS
        try:
            # Never hold a transaction or a row lock while awaiting changes.
            while (remaining := deadline - time.monotonic()) > 0:
                time.sleep(min(EVENT_INTERVAL_SECONDS, remaining))
                current, data = _snapshot(pk, request.user)
                if cursor != current:
                    return Response({"cursor": current, "run": data})
                if data["status"] not in _ACTIVE:
                    break
            return Response({"cursor": current, "run": None})
        finally:
            _wait_slots.release()


class _ExportNegotiation(DefaultContentNegotiation):
    def select_renderer(self, request, renderers, format_suffix=None):
        # DRF normally treats ?format= as its renderer override. The export
        # endpoint owns that parameter and returns a fixed attachment type.
        return renderers[0], renderers[0].media_type


def _code(value):
    # Normalize every Markdown line ending and use a fence longer than every
    # embedded backtick run. User/model content cannot exit the code block.
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    fence = "`" * max(
        3, 1 + max((len(m.group()) for m in re.finditer(r"`+", text)), default=0)
    )
    return f"{fence}\n{text}\n{fence}"


def _usage(data):
    def field(total, known):
        if data.get(total) is not None:
            return str(data[total])
        partial = data.get(known)
        return (
            "not reported"
            if partial is None
            else f"not reported (reported subtotal: {partial})"
        )

    return [
        f"- Prompt tokens: {field('prompt_tokens', 'known_prompt_tokens')}",
        f"- Completion tokens: {field('completion_tokens', 'known_completion_tokens')}",
        f"- Recorded logical provider calls: {data['usage_calls']}",
    ]


def _markdown(data):
    lines = [
        f"# Hivora run #{data['id']}",
        "",
        f"- Status: {data['status']}",
        f"- Created: {data['created_at']}",
        f"- Finished: {data['finished_at'] or 'not finished'}",
        *_usage(data),
        "",
        "## Goal",
        "",
        _code(data["goal"]),
        "",
        "## Final result",
        "",
        _code(data["final_result"] or "(no result yet)"),
        "",
        "## Tasks",
    ]
    for task in data["tasks"]:
        lines += [
            "",
            f"### Task #{task['id']} · Wave {task['wave']}",
            "",
            f"- Status: {task['status']}",
            f"- Started: {task['started_at'] or 'not started'}",
            f"- Finished: {task['finished_at'] or 'not finished'}",
            *_usage(task),
            "",
            "Agent:",
            "",
            _code(task["agent"]["name"]),
            "",
            "Title:",
            "",
            _code(task["title"]),
            "",
            "Instruction:",
            "",
            _code(task["instruction"]),
            "",
            "Output:",
            "",
            _code(task["output"] or "(no output yet)"),
        ]
        artifact = task.get("artifact")
        if artifact:
            # The HTML itself rides in the JSON export / run preview; the
            # markdown note keeps this file readable and safe to open.
            lines += [
                "",
                f"- Artifact: {artifact['kind']} "
                f"({len(artifact.get('html', ''))} chars, in the JSON export)",
            ]
    if not data["tasks"]:
        lines += ["", "No tasks recorded."]
    lines += ["", "## Approvals", "", "Step approvals control workflow progress. Other decisions record intent only."]
    for item in data["approvals"]:
        lines += [
            "",
            f"### Approval #{item['id']}",
            "",
            *([f"- Step: #{item['task_id']}"] if item.get("task_id") else []),
            f"- Status: {item['status']}",
            f"- Created: {item['created_at']}",
            "",
            _code(item["action"]),
        ]
    if not data["approvals"]:
        lines += ["", "No approvals recorded."]
    return "\n".join(lines) + "\n"


class RunExport(APIView):
    content_negotiation_class = _ExportNegotiation

    def get(self, request, pk):
        kind = request.query_params.get("format", "json")
        if kind not in ("json", "md"):
            return Response({"detail": "Choose format=json or format=md."}, status=400)
        run = get_object_or_404(detailed_runs(request.user), pk=pk)
        data = RunDetailSerializer(run).data
        if kind == "json":
            content = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
            media = "application/json"
        else:
            content = _markdown(data)
            media = "text/markdown"
        response = HttpResponse(content, content_type=media + "; charset=utf-8")
        response["Content-Disposition"] = (
            f'attachment; filename="hivora-run-{run.pk}.{kind}"'
        )
        return response
