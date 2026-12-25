"""Owner-managed webhook capabilities. Triggering never grants read access."""

import hashlib
import math
import re
import secrets
from datetime import timedelta
from uuid import uuid4

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from rest_framework.exceptions import NotFound, Throttled, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import kai
from .models import AuditEntry, Automation, AutomationWebhook
from .queue import AgentsUnavailable, ProviderKeyRequired, UnsafeGoal, enqueue_run
from .views import user_scope

WINDOW = timedelta(minutes=1)
LIMIT = 10


def _path(hook):
    return reverse("core:webhook-trigger", args=[hook.pk]) if hook else None


def _digest(token):
    # Tokens have 256 random bits and are never stored in plaintext.
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _empty_request(request):
    if request.query_params or request.data != {}:
        raise ValidationError({"detail": "Send an empty body or {} with no query parameters."})


def _record_change(automation, user, action):
    AuditEntry.objects.create(
        user=user,
        event=AuditEntry.Event.AUTOMATION_EDITED,
        details={"automation_id": automation.pk, "webhook": action},
    )


class WebhookSettings(APIView):
    """Session auth and CSRF apply to all changes, including token rotation."""

    def get(self, request, pk):
        automation = get_object_or_404(Automation, user_scope(request.user), pk=pk)
        hook = AutomationWebhook.objects.filter(
            automation=automation, issued_to=request.user
        ).first()
        return Response({"path": _path(hook)})

    @transaction.atomic
    def post(self, request, pk):
        _empty_request(request)
        automation = get_object_or_404(
            Automation.objects.select_for_update(), user_scope(request.user), pk=pk
        )
        hooks = AutomationWebhook.objects.filter(automation=automation)
        # If ownership changed, never reveal or reuse the previous owner's URL.
        hooks.exclude(issued_to=request.user).delete()
        token = secrets.token_urlsafe(32)
        hook, created = hooks.update_or_create(
            automation=automation,
            issued_to=request.user,
            defaults={"digest": _digest(token)},
            create_defaults={"id": uuid4(), "digest": _digest(token)},
        )
        _record_change(automation, request.user, "created" if created else "rotated")
        return Response({"path": _path(hook), "token": token}, status=201 if created else 200)

    @transaction.atomic
    def delete(self, request, pk):
        _empty_request(request)
        automation = get_object_or_404(
            Automation.objects.select_for_update(), user_scope(request.user), pk=pk
        )
        removed, _ = AutomationWebhook.objects.filter(
            automation=automation, issued_to=request.user
        ).delete()
        if removed:
            _record_change(automation, request.user, "revoked")
        return Response(status=204)


def _check_limit(hook):
    # All callers hold the automation lock. The limit spans workers, survives
    # restarts and only counts transactions that successfully enqueue a run.
    now = timezone.now()
    if hook.window_start is None or now >= hook.window_start + WINDOW:
        hook.window_start = now
        hook.window_count = 0
    if hook.window_count >= LIMIT:
        raise Throttled(wait=math.ceil((hook.window_start + WINDOW - now).total_seconds()))


class WebhookTrigger(APIView):
    # The capability alone authorizes a POST. Cookies must never change either
    # the actor or the workspace selected by a valid webhook token.
    authentication_classes = ()
    permission_classes = (AllowAny,)

    def post(self, request, pk):
        match = re.fullmatch(
            r"Bearer ([A-Za-z0-9_-]{43})", request.headers.get("Authorization", ""),
            re.IGNORECASE | re.ASCII,
        )
        if not match:
            raise NotFound()
        digest = _digest(match[1])
        candidate = AutomationWebhook.objects.filter(pk=pk).first()
        if not candidate or not secrets.compare_digest(candidate.digest, digest):
            raise NotFound()
        _empty_request(request)

        with transaction.atomic():
            # Serialize with rotate, revoke and concurrent deliveries. Recheck
            # the token *after* obtaining the lock to fence in-flight requests.
            automation = get_object_or_404(
                Automation.objects.select_for_update(), pk=candidate.automation_id
            )
            hook = AutomationWebhook.objects.select_related("issued_to").filter(
                pk=pk, automation=automation
            ).first()
            if not hook or not secrets.compare_digest(hook.digest, digest):
                raise NotFound()
            actor = hook.issued_to
            if not actor.is_active or not Automation.objects.filter(
                user_scope(actor), pk=automation.pk
            ).exists():
                raise NotFound()
            if not automation.enabled:
                return Response({"detail": "Webhook unavailable."}, status=409)

            _check_limit(hook)
            try:
                run = enqueue_run(
                    automation.goal, user=actor, automation=automation, preserve_schedule=True
                )
            except (AgentsUnavailable, ProviderKeyRequired, UnsafeGoal, kai.KaiQuotaExceeded):
                return Response({"detail": "Webhook unavailable."}, status=409)
            hook.window_count += 1
            hook.save(update_fields=["window_start", "window_count"])
            AuditEntry.objects.create(
                user=actor,
                event=AuditEntry.Event.AUTOMATION_RUN,
                details={"automation_id": automation.pk, "run_id": run.pk, "trigger": "webhook"},
            )
        return Response({"accepted": True}, status=202)
