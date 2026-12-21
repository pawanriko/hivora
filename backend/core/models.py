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


class Run(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    goal = models.TextField(max_length=4000)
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


class Task(models.Model):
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
