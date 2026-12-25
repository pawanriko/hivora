from django.db import models


class OAuthIdentity(models.Model):
    provider = models.CharField(max_length=16)
    subject = models.CharField(max_length=255)
    user = models.ForeignKey("auth.User", on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["provider", "subject"], name="oauth_subject"),
            models.UniqueConstraint(fields=["provider", "user"], name="oauth_user"),
        ]


class Agent(models.Model):
    # Existing rows belong to the legacy owner workspace.
    member = models.ForeignKey("auth.User", null=True, blank=True, on_delete=models.CASCADE)

    @classmethod
    def for_user(cls, user):
        from .agents import AGENTS, STANDING_RULES
        from .permissions import is_owner

        if user is None or is_owner(user):
            return cls.objects.filter(member=None)
        catalog = cls.objects.filter(member=user)
        # Seed a new member's catalogue, and backfill built-in agents added
        # after an existing member's catalogue was created (e.g. Kai
        # Builder). Rows that already exist — including disabled ones —
        # are never touched.
        existing = set(catalog.values_list("slug", flat=True))
        copies = []
        for position, definition in enumerate(AGENTS, 1):
            if definition["slug"] in existing:
                continue
            agent = cls(member=user, sort_order=position, **definition)
            agent.system_prompt += "\n\n" + STANDING_RULES
            copies.append(agent)
        if copies:
            cls.objects.bulk_create(copies, ignore_conflicts=True)
        return catalog

    name = models.CharField(max_length=100)
    slug = models.SlugField()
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
        constraints = [
            models.UniqueConstraint(fields=["slug"], condition=models.Q(member=None), name="owner_slug"),
            models.UniqueConstraint(fields=["member", "slug"], name="member_slug"),
        ]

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


BUDGET_FIELDS = ("token_limit", "cost_limit_usd", "usd_per_million")


class RunBudget(models.Model):
    """Optional limits and a blended estimate, copied onto each new run."""

    token_limit = models.PositiveIntegerField(null=True, blank=True)
    cost_limit_usd = models.DecimalField(max_digits=12, decimal_places=6, null=True, blank=True)
    usd_per_million = models.DecimalField(max_digits=12, decimal_places=6, default=0)

    class Meta:
        abstract = True

    @property
    def budget(self):
        return {key: getattr(self, key) for key in BUDGET_FIELDS}

    @property
    def capped(self):
        return self.token_limit is not None or self.cost_limit_usd is not None


class Automation(RunBudget):
    """A saved, reusable workflow: goal + ordered agent steps + trigger."""

    class Trigger(models.TextChoices):
        MANUAL = "manual", "Manual only"
        HOURLY = "hourly", "Every hour"
        DAILY = "daily", "Every day"
        WEEKLY = "weekly", "Every week"

    user = models.ForeignKey(
        "auth.User", related_name="automations", null=True, blank=True,
        on_delete=models.CASCADE,
    )
    name = models.CharField(max_length=120)
    goal = models.TextField(max_length=4000)
    # Ordered specialist agent slugs. Empty = let the Orchestrator plan.
    steps = models.JSONField(default=list, blank=True)
    approval_steps = models.JSONField(default=list, blank=True)
    # Provider/model hint: groq, gemini, openrouter, an allowlisted model
    # ID, or blank for each agent's own model.
    model = models.CharField(max_length=80, blank=True, default="")
    trigger = models.CharField(
        max_length=10, choices=Trigger, default=Trigger.MANUAL
    )
    enabled = models.BooleanField(default=True)
    # Time of day (Asia/Kolkata) for daily/weekly triggers; null = interval
    # from creation/last run, as before.
    run_time = models.TimeField(null=True, blank=True)
    # Chat-create idempotency: a retried request returns the same automation.
    idempotency_key = models.CharField(
        max_length=64, null=True, blank=True, editable=False
    )
    next_run_at = models.DateTimeField(null=True, blank=True)
    last_run_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-updated_at", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=["user", "idempotency_key"],
                condition=models.Q(idempotency_key__isnull=False),
                name="unique_automation_idempotency_per_user",
            )
        ]

    def __str__(self):
        return self.name


class Run(TokenUsage, RunBudget):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        PAUSED = "paused", "Awaiting approval"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    user = models.ForeignKey(
        "auth.User", related_name="runs", null=True, blank=True,
        on_delete=models.CASCADE,
    )
    goal = models.TextField(max_length=4000)
    automation = models.ForeignKey(
        Automation, related_name="runs", null=True, blank=True,
        on_delete=models.SET_NULL,
    )
    # Snapshots so editing/deleting an automation cannot change a queued run.
    steps_snapshot = models.JSONField(default=list, blank=True, editable=False)
    approval_snapshot = models.JSONField(default=list, blank=True, editable=False)
    # Chat direct-build idempotency: a retried message returns the same run
    # instead of building (and billing Kai) twice.
    idempotency_key = models.CharField(
        max_length=80, null=True, blank=True, editable=False
    )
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
        constraints = [
            models.UniqueConstraint(
                fields=["user", "idempotency_key"],
                condition=models.Q(idempotency_key__isnull=False),
                name="unique_run_idempotency_per_user",
            )
        ]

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
    # Generated artifact (Kai Builder single-file HTML). Stored verbatim,
    # size-capped in core.kai, and only rendered by the frontend inside a
    # sandboxed preview — the backend never executes it.
    artifact_kind = models.CharField(max_length=20, blank=True, default="")
    artifact_text = models.TextField(blank=True, default="")
    # Only worker failures with a durable checkpoint can be resumed.
    retryable = models.BooleanField(default=False, editable=False)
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
    # Null for final-result review records, which never drive execution.
    task = models.OneToOneField(
        Task, related_name="gate", null=True, blank=True, on_delete=models.CASCADE
    )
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
        TASK_RETRIED = "task_retried", "Task retried"
        APPROVAL_DECIDED = "approval_decided", "Approval decided"
        AGENT_CREATED = "agent_created", "Agent created"
        AGENT_EDITED = "agent_edited", "Agent edited"
        AUTOMATION_CREATED = "automation_created", "Automation created"
        AUTOMATION_EDITED = "automation_edited", "Automation edited"
        AUTOMATION_DELETED = "automation_deleted", "Automation deleted"
        AUTOMATION_RUN = "automation_run", "Automation run"

    objects = _AuditQuerySet.as_manager()
    user = models.ForeignKey(
        "auth.User", related_name="audit_entries", null=True, blank=True,
        on_delete=models.SET_NULL,
    )
    event = models.CharField(max_length=24, choices=Event, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    details = models.JSONField(editable=False)

    class Meta:
        base_manager_name = "objects"
        ordering = ("-created_at", "-pk")
        indexes = [
            models.Index(fields=["-created_at", "-id"], name="audit_newest"),
            models.Index(fields=["user", "-created_at"], name="audit_user_newest"),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding or self.pk is not None:
            raise ValueError("Audit entries are append-only.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Audit entries are append-only.")


class UserProfile(models.Model):
    """Onboarding state + personalization answers for one user."""

    user = models.OneToOneField(
        "auth.User", related_name="hivora_profile", on_delete=models.CASCADE
    )
    display_name = models.CharField(max_length=80, blank=True, default="")
    # Short onboarding answers, e.g. {"use_case": "coding", "work_type": "student"}.
    answers = models.JSONField(default=dict, blank=True)
    onboarding_completed = models.BooleanField(default=False)
    tour_completed = models.BooleanField(default=False)
    # The address itself lives on auth.User.email. Existing users default
    # to unverified and are NOT locked out; enforcement is a product call.
    email_verified = models.BooleanField(default=False)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Profile of {self.user_id}"


class ProviderConnection(models.Model):
    """A user-connected AI provider / coding tool. API key encrypted at rest."""

    class Kind(models.TextChoices):
        OPENROUTER = "openrouter", "OpenRouter"
        GEMINI = "gemini", "Gemini"
        GROQ = "groq", "Groq"
        CUSTOM = "custom", "Custom provider"
        CODEX = "codex", "Codex"
        CHATGPT = "chatgpt", "ChatGPT"
        CURSOR = "cursor", "Cursor"
        CLAUDE = "claude", "Claude"

    user = models.ForeignKey(
        "auth.User", related_name="provider_connections", on_delete=models.CASCADE
    )
    kind = models.CharField(max_length=20, choices=Kind)
    name = models.CharField(max_length=80, blank=True, default="")
    base_url = models.URLField(max_length=500, blank=True, default="")
    model = models.CharField(max_length=120, blank=True, default="")
    # Fernet ciphertext (see core.secrets_box). Never exposed via the API.
    api_key_encrypted = models.TextField(blank=True, default="", editable=False)
    enabled = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("created_at", "pk")
        constraints = [
            models.UniqueConstraint(
                fields=["user", "kind"],
                condition=~models.Q(kind="custom"),
                name="one_connection_per_predefined_kind",
            )
        ]

    def __str__(self):
        return f"{self.kind} connection for {self.user_id}"


class Connector(models.Model):
    """A plugin / MCP server the user configured.

    Configuration is stored and validated; MCP servers over HTTP can be
    pinged (initialize + tools/list). Stdio servers are stored only —
    Hivora does not spawn local processes on the server.
    """

    class Kind(models.TextChoices):
        MCP = "mcp", "MCP server"
        PLUGIN = "plugin", "Plugin"

    class Transport(models.TextChoices):
        HTTP = "http", "HTTP"
        STDIO = "stdio", "Stdio (local command)"

    class Status(models.TextChoices):
        UNTESTED = "untested", "Not tested"
        OK = "ok", "Reachable"
        ERROR = "error", "Error"
        STORED = "stored", "Stored only"

    user = models.ForeignKey(
        "auth.User", related_name="connectors", on_delete=models.CASCADE
    )
    kind = models.CharField(max_length=10, choices=Kind, default=Kind.MCP)
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=300, blank=True, default="")
    transport = models.CharField(
        max_length=10, choices=Transport, default=Transport.HTTP
    )
    url = models.URLField(max_length=500, blank=True, default="")
    command = models.CharField(max_length=500, blank=True, default="")
    args = models.JSONField(default=list, blank=True)
    enabled = models.BooleanField(default=True)
    status = models.CharField(max_length=10, choices=Status, default=Status.UNTESTED)
    tools_count = models.PositiveIntegerField(null=True, blank=True)
    last_error = models.CharField(max_length=300, blank=True, default="")
    last_checked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("created_at", "pk")

    def __str__(self):
        return f"{self.kind}: {self.name}"


class RecoveryCode(models.Model):
    user = models.OneToOneField("auth.User", on_delete=models.CASCADE)
    digest = models.CharField(max_length=64)


class AutomationWebhook(models.Model):
    """One optional trigger per workflow, bound to its issuing workspace."""

    id = models.UUIDField(primary_key=True, editable=False)
    automation = models.OneToOneField(
        Automation, related_name="webhook", on_delete=models.CASCADE
    )
    # Legacy automations have a null user. A subsequent owner must issue
    # a new token before any requests can use their workspace.
    issued_to = models.ForeignKey("auth.User", on_delete=models.CASCADE)
    digest = models.CharField(max_length=64, editable=False)
    window_start = models.DateTimeField(null=True, editable=False)
    window_count = models.PositiveSmallIntegerField(default=0, editable=False)
