"""Database-backed single-run queue with renewable, fenced worker ownership."""

import logging
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.db import (
    IntegrityError,
    OperationalError,
    close_old_connections,
    transaction,
)
from django.utils import timezone

from . import kai
from .audit import record_run_created, record_run_finished
from .budgets import BudgetExceeded, budget_problem
from .llm import (
    PROVIDER_KEY_REQUIRED_CODE,
    PROVIDER_KEY_REQUIRED_MESSAGE,
    clean_text,
)
from .models import Agent, ApprovalItem, Automation, Run, Task
from .provider_keys import any_provider_configured, owner_user
from .routing import approval_actions, route

log = logging.getLogger(__name__)
ACTIVE = "active"
LEASE_SECONDS = 120
HEARTBEAT_SECONDS = 20
POLL_SECONDS = 2
_worker_lock = threading.Lock()
_worker = None


class AgentsUnavailable(Exception):
    """A required agent is not enabled."""


class UnsafeGoal(Exception):
    """The goal contains configured credentials or invalid text."""


class ProviderKeyRequired(Exception):
    """The run's owner has no usable provider key; do not queue a doomed run.

    Saved in-app keys count for their owner; server env keys count only
    for the workspace owner (see core.provider_keys).
    """

    code = PROVIDER_KEY_REQUIRED_CODE

    def __init__(self, message=PROVIDER_KEY_REQUIRED_MESSAGE):
        super().__init__(message)


def has_usable_provider_key(user):
    """Mirror executor credential resolution, including legacy owner rows."""
    actor = user if user is not None else owner_user()
    return any_provider_configured(actor)


def require_provider_key(user):
    if not has_usable_provider_key(user):
        raise ProviderKeyRequired()


class LostLease(Exception):
    """This worker no longer owns the run."""


TRIGGER_INTERVALS = {
    Automation.Trigger.HOURLY: timedelta(hours=1),
    Automation.Trigger.DAILY: timedelta(days=1),
    Automation.Trigger.WEEKLY: timedelta(weeks=1),
}


SCHEDULE_TZ = ZoneInfo("Asia/Kolkata")


def next_run_time(automation, *, from_time=None):
    interval = TRIGGER_INTERVALS.get(automation.trigger)
    if interval is None or not automation.enabled:
        return None
    now = from_time or timezone.now()
    run_time = getattr(automation, "run_time", None)
    if run_time is not None and automation.trigger in (
        Automation.Trigger.DAILY, Automation.Trigger.WEEKLY
    ):
        local_now = now.astimezone(SCHEDULE_TZ)
        candidate = datetime.combine(local_now.date(), run_time, tzinfo=SCHEDULE_TZ)
        if candidate <= local_now:
            candidate += timedelta(
                days=1 if automation.trigger == Automation.Trigger.DAILY else 7
            )
        return candidate.astimezone(dt_timezone.utc)
    return now + interval


def enqueue_run(
    goal, *, automation=None, user=None, preserve_schedule=False, budget=None,
    source_run=None, steps=None, idempotency_key=None,
):
    if clean_text(goal) != goal:
        raise UnsafeGoal("Remove credentials or invalid characters from the goal.")
    required = {"orchestrator"}
    approvals, model = [], ""
    if automation is not None:
        steps, approvals, model = automation.steps, automation.approval_steps, automation.model
        budget = automation.budget
    elif source_run is not None:
        steps = source_run.steps_snapshot
        approvals = source_run.approval_snapshot
        model = source_run.provider_model
        budget = source_run.budget
    steps = list(steps or [])
    if steps:
        required.update(steps)
        if {"code-builder", "game-dev"}.intersection(steps):
            required.add("code-reviewer")
        routed = set()
    else:
        routed = {"code-builder", "game-dev"}.intersection(route(goal))
    required.update(routed)
    if routed:
        required.add("code-reviewer")
    user = user if user is not None else getattr(automation, "user", None)
    # A retried direct-build chat message returns its original run instead
    # of building (and spending Kai quota) twice.
    if idempotency_key and user is not None:
        existing = Run.objects.filter(user=user, idempotency_key=idempotency_key).first()
        if existing is not None:
            return existing
    # Kai Builder runs on the owner's Kai service keys, so a Kai-only run
    # needs no LLM provider key. Mixed runs still preflight as before.
    if not kai.is_kai_only(steps):
        require_provider_key(user)
    if kai.KAI_SLUG in steps:
        kai.check_quota(user)
    enabled = set(
        Agent.for_user(user).filter(enabled=True, slug__in=required).values_list(
            "slug", flat=True
        )
    )
    if missing := required - enabled:
        raise AgentsUnavailable("Unavailable agents: " + ", ".join(sorted(missing)))
    with transaction.atomic():
        run = Run.objects.create(
            user=user,
            goal=goal,
            status=Run.Status.QUEUED,
            automation=automation,
            steps_snapshot=list(steps),
            approval_snapshot=list(approvals),
            provider_model=model,
            idempotency_key=idempotency_key or None,
            **(budget or {}),
        )
        if automation is not None:
            now = timezone.now()
            updates = {"last_run_at": now}
            if not preserve_schedule:
                updates["next_run_at"] = next_run_time(automation, from_time=now)
            Automation.objects.filter(pk=automation.pk).update(**updates)
        record_run_created(run)
        transaction.on_commit(kick_worker)
    return run


def record_actions_once(run_id, actions):
    """Keep prior action decisions intact across failed and resumed attempts."""
    saved = set(ApprovalItem.objects.filter(
        run_id=run_id, task__isnull=True
    ).values_list("action", flat=True))
    ApprovalItem.objects.bulk_create([
        ApprovalItem(run_id=run_id, action=action) for action in actions if action not in saved
    ])


def reap_expired():
    """Fail abandoned runs. Never silently replay partially completed work."""
    now = timezone.now()
    with transaction.atomic():
        abandoned = list(
            Run.objects.select_for_update()
            .filter(active_key=ACTIVE, lease_expires_at__lte=now)
            .only("pk", "goal")
        )
        for run in abandoned:
            pk = run.pk
            changed = Run.objects.filter(
                pk=pk, active_key=ACTIVE, lease_expires_at__lte=now
            ).update(
                status=Run.Status.FAILED,
                active_key=None,
                worker_token=None,
                lease_expires_at=None,
                finished_at=now,
                # A crashed worker may have lost unreported provider usage.
                # Preserve the known subtotals but mark the full totals unknown.
                prompt_tokens=None,
                completion_tokens=None,
                final_result="Run stopped after its worker lease expired. Check usage before retrying.",
            )
            if changed:
                run.status = Run.Status.FAILED
                record_run_finished(run)
                record_actions_once(pk, approval_actions(run.goal)[1:])
                Task.objects.filter(run_id=pk, status=Task.Status.WORKING).update(
                    status=Task.Status.FAILED,
                    retryable=not run.capped,
                    finished_at=now,
                    prompt_tokens=None,
                    completion_tokens=None,
                    output="Worker lease expired before this task completed.",
                )
                Task.objects.filter(run_id=pk, status=Task.Status.PENDING).update(
                    status=Task.Status.SKIPPED,
                    finished_at=now,
                )


def claim_next():
    """Claim the oldest queued run, or return None when another worker owns it."""
    reap_expired()
    try:
        with transaction.atomic():
            if Run.objects.filter(active_key=ACTIVE).exists():
                return None
            pk = (
                Run.objects.filter(status=Run.Status.QUEUED, active_key__isnull=True)
                .order_by("created_at", "pk")
                .values_list("pk", flat=True)
                .first()
            )
            if pk is None:
                return None
            token = uuid.uuid4()
            changed = Run.objects.filter(
                pk=pk, status=Run.Status.QUEUED, active_key__isnull=True
            ).update(
                status=Run.Status.RUNNING,
                active_key=ACTIVE,
                worker_token=token,
                lease_expires_at=timezone.now() + timedelta(seconds=LEASE_SECONDS),
            )
            return (pk, token) if changed else None
    except IntegrityError:
        # The unique active_key lets only one concurrent claimant win.
        return None


@contextmanager
def owned_run(run_id, token):
    """Fence short database writes against expired or superseded workers."""
    with transaction.atomic():
        try:
            run = Run.objects.select_for_update().get(
                pk=run_id,
                status=Run.Status.RUNNING,
                active_key=ACTIVE,
                worker_token=token,
                lease_expires_at__gt=timezone.now(),
            )
        except Run.DoesNotExist:
            raise LostLease("Worker no longer owns the run.") from None
        yield run


def _heartbeat(run_id, token, stop):
    close_old_connections()
    try:
        while not stop.wait(HEARTBEAT_SECONDS):
            try:
                now = timezone.now()
                updated = Run.objects.filter(
                    pk=run_id,
                    status=Run.Status.RUNNING,
                    active_key=ACTIVE,
                    worker_token=token,
                    lease_expires_at__gt=now,
                ).update(lease_expires_at=now + timedelta(seconds=LEASE_SECONDS))
                if not updated:
                    return
            except OperationalError:
                log.warning("Could not renew run %s lease", run_id)
                close_old_connections()
    finally:
        close_old_connections()


def _fail_run(run_id, token, message):
    try:
        with owned_run(run_id, token) as run:
            now = timezone.now()
            run.status = Run.Status.FAILED
            run.final_result = message
            run.finished_at = now
            run.active_key = run.worker_token = run.lease_expires_at = None
            run.save(
                update_fields=[
                    "status",
                    "final_result",
                    "finished_at",
                    "active_key",
                    "worker_token",
                    "lease_expires_at",
                ]
            )
            record_run_finished(run)
            record_actions_once(run.pk, approval_actions(run.goal)[1:])
            run.tasks.filter(status=Task.Status.WORKING).update(
                status=Task.Status.FAILED,
                retryable=not budget_problem(run),
                finished_at=now,
            )
            run.tasks.filter(status=Task.Status.PENDING).update(
                status=Task.Status.SKIPPED,
                finished_at=now,
            )
    except LostLease:
        pass


def _work():
    from .executor import execute_run
    from .llm import LLMError
    from .planning import PlanningError

    global _worker
    failures = 0
    try:
        while True:
            close_old_connections()
            try:
                claim = claim_next()
                failures = 0
                if claim is None:
                    # Synchronize the final check with kick_worker to avoid a lost wake-up.
                    with _worker_lock:
                        if not Run.objects.filter(
                            status__in=(Run.Status.QUEUED, Run.Status.RUNNING)
                        ).exists():
                            _worker = None
                            return
                    time.sleep(POLL_SECONDS)
                    continue
                run_id, token = claim
                stop = threading.Event()
                heartbeat = threading.Thread(
                    target=_heartbeat,
                    args=(run_id, token, stop),
                    daemon=True,
                    name="hivora-lease",
                )
                heartbeat.start()
                try:
                    execute_run(run_id, token)
                except LostLease:
                    log.warning("Run %s lost its worker lease", run_id)
                except (LLMError, PlanningError, BudgetExceeded, kai.KaiError) as exc:
                    log.error("Run %s failed (%s)", run_id, type(exc).__name__)
                    message = str(exc)
                    if isinstance(exc, LLMError) and not (
                        getattr(exc, "code", None) == PROVIDER_KEY_REQUIRED_CODE
                        or message.startswith(
                            (
                                "All providers unavailable (",
                                "Prompt exceeds the configured size limit.",
                            )
                        )
                    ):
                        message = "Model request failed. Check provider configuration and rate limits."
                    _fail_run(run_id, token, clean_text(message)[:1000])
                except Exception as exc:
                    # Exception text can contain request data. Only log the type.
                    log.error("Run %s failed (%s)", run_id, type(exc).__name__)
                    _fail_run(
                        run_id,
                        token,
                        "Run failed. Check server configuration and try again.",
                    )
                finally:
                    stop.set()
                    heartbeat.join(timeout=2)
            except OperationalError:
                failures += 1
                log.warning("Run queue database unavailable")
                if failures >= 5:
                    return
                time.sleep(POLL_SECONDS)
    finally:
        close_old_connections()
        with _worker_lock:
            if _worker is threading.current_thread():
                _worker = None


def kick_worker():
    global _worker
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_work, name="hivora-worker", daemon=True)
            _worker.start()


def enqueue_due_automations(now=None):
    """Enqueue enabled automations whose trigger time has passed.

    Called opportunistically (automation list, management command, worker
    wake). On free hosting the service sleeps, so a due automation fires on
    the next wake rather than exactly on schedule. Returns runs created.
    """
    now = now or timezone.now()
    due = Automation.objects.filter(
        enabled=True, next_run_at__isnull=False, next_run_at__lte=now
    ).order_by("next_run_at", "pk")
    created = []
    for automation in due:
        # Claim this slot first so concurrent checks cannot double-enqueue.
        claimed = Automation.objects.filter(
            pk=automation.pk, enabled=True, next_run_at=automation.next_run_at
        ).update(next_run_at=next_run_time(automation, from_time=now))
        if not claimed:
            continue
        try:
            created.append(enqueue_run(automation.goal, automation=automation))
        except ProviderKeyRequired:
            # Skip this slot (the claim above already advanced the schedule)
            # instead of recording a run that can only fail. The automation
            # stays enabled and resumes once a key is connected.
            log.warning(
                "Due automation %s skipped: no provider key connected",
                automation.pk,
            )
        except kai.KaiQuotaExceeded:
            # Daily Kai quota spent: skip this slot, resume tomorrow.
            log.warning(
                "Due automation %s skipped: Kai daily quota reached",
                automation.pk,
            )
        except (AgentsUnavailable, UnsafeGoal):
            log.warning("Due automation %s could not start", automation.pk)
    return created
