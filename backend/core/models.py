from django.db import models


class Agent(models.Model):
    name = models.CharField(max_length=100)
    slug = models.SlugField(unique=True)
    role = models.CharField(max_length=120)
    description = models.TextField()
    system_prompt = models.TextField()
    model = models.CharField(max_length=80, default="groq")
    icon = models.CharField(max_length=60)
    color = models.CharField(max_length=32)
    enabled = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("sort_order", "pk")

    def __str__(self):
        return self.name


USAGE_FIELDS = (
    "usage_calls",
    "prompt_tokens",
    "completion_tokens",
    "known_prompt_tokens",
    "known_completion_tokens",
)


class TokenUsage(models.Model):
    """Per-direction totals are nullable. Keep the reported subtotal separately."""

    usage_calls = models.PositiveIntegerField(default=0, editable=False)
    prompt_tokens = models.PositiveBigIntegerField(null=True, editable=False)
    completion_tokens = models.PositiveBigIntegerField(null=True, editable=False)
    known_prompt_tokens = models.PositiveBigIntegerField(null=True, editable=False)
    known_completion_tokens = models.PositiveBigIntegerField(null=True, editable=False)

    class Meta:
        abstract = True

    def add_usage(self, receipts):
        """Account for one logical call, possibly spanning multiple providers."""
        for column, field in enumerate(("prompt_tokens", "completion_tokens")):
            known_field = f"known_{field}"
            known = getattr(self, known_field)
            complete = self.usage_calls == 0 or getattr(self, field) is not None
            for receipt in receipts:
                count = receipt[column]
                if type(count) is not int or not 0 <= count <= 2**31 - 1:
                    complete = False
                else:
                    known = (known or 0) + count
            setattr(self, known_field, known)
            setattr(self, field, known if complete else None)
        self.usage_calls += 1


class Automation(models.Model):
    """A saved, reusable workflow: goal + ordered agent steps + trigger."""

    class Trigger(models.TextChoices):
        MANUAL = "manual", "Manual only"
        HOURLY = "hourly", "Every hour"
        DAILY = "daily", "Every day"
        WEEKLY = "weekly", "Every week"

    name = models.CharField(max_length=120)
    goal = models.TextField(max_length=4000)
    # Ordered specialist agent slugs. Empty = let the Orchestrator plan.
    steps = models.JSONField(default=list, blank=True)
    # Provider/model hint: groq, gemini, openrouter, an allowlisted model
    # ID, or blank for each agent's own model.
    model = models.CharField(max_length=80, blank=True, default="")
    trigger = models.CharField(
        max_length=10, choices=Trigger, default=Trigger.MANUAL
    )
    enabled = models.BooleanField(default=True)
    next_run_at = models.DateTimeField(null=True, blank=True)
    last_run_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-updated_at", "-pk")

    def __str__(self):
        return self.name


class Run(TokenUsage):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    goal = models.TextField(max_length=4000)
    automation = models.ForeignKey(
        Automation, related_name="runs", null=True, blank=True,
        on_delete=models.SET_NULL,
    )
    # Snapshots so editing/deleting an automation cannot change a queued run.
    steps_snapshot = models.JSONField(default=list, blank=True, editable=False)
    provider_model = models.CharField(max_length=80, blank=True, default="", editable=False)
    status = models.CharField(max_length=10, choices=Status, default=Status.QUEUED)
    final_result = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    # A unique non-null value serializes claims across database connections.
    active_key = models.CharField(
        max_length=16, unique=True, null=True, blank=True, editable=False
    )
    worker_token = models.UUIDField(null=True, blank=True, editable=False)
    lease_expires_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ("-created_at", "-pk")

    def __str__(self):
        return f"Run {self.pk} · {self.goal[:60]}"


class Task(TokenUsage):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        WORKING = "working", "Working"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"
        SKIPPED = "skipped", "Skipped"

    run = models.ForeignKey(Run, related_name="tasks", on_delete=models.CASCADE)
    agent = models.ForeignKey(Agent, related_name="tasks", on_delete=models.PROTECT)
    title = models.CharField(max_length=200)
    instruction = models.TextField()
    status = models.CharField(max_length=10, choices=Status, default=Status.PENDING)
    output = models.TextField(blank=True)
    wave = models.PositiveIntegerField(default=1)
    sort_order = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("wave", "sort_order", "pk")

    def __str__(self):
        return self.title


class ApprovalItem(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    run = models.ForeignKey(Run, related_name="approvals", on_delete=models.CASCADE)
    action = models.TextField()
    status = models.CharField(max_length=10, choices=Status, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("created_at", "pk")

    def __str__(self):
        return f"{self.action[:80]} ({self.status})"


class _AuditQuerySet(models.QuerySet):
    def _immutable(self, *args, **kwargs):
        raise ValueError("Audit entries are append-only. Insert one record at a time.")

    update = delete = bulk_update = bulk_create = _immutable


class AuditEntry(models.Model):
    """Small, append-only records. IDs survive deletion of the original data."""

    class Event(models.TextChoices):
        LOGIN = "login", "Login"
        RUN_CREATED = "run_created", "Run created"
        RUN_FINISHED = "run_finished", "Run finished"
        APPROVAL_DECIDED = "approval_decided", "Approval decided"
        AGENT_CREATED = "agent_created", "Agent created"
        AGENT_EDITED = "agent_edited", "Agent edited"
        AUTOMATION_CREATED = "automation_created", "Automation created"
        AUTOMATION_EDITED = "automation_edited", "Automation edited"
        AUTOMATION_DELETED = "automation_deleted", "Automation deleted"
        AUTOMATION_RUN = "automation_run", "Automation run"

    objects = _AuditQuerySet.as_manager()
    event = models.CharField(max_length=24, choices=Event, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    details = models.JSONField(editable=False)

    class Meta:
        base_manager_name = "objects"
        ordering = ("-created_at", "-pk")
        indexes = [models.Index(fields=["-created_at", "-id"], name="audit_newest")]

    def save(self, *args, **kwargs):
        if not self._state.adding or self.pk is not None:
            raise ValueError("Audit entries are append-only.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Audit entries are append-only.")
