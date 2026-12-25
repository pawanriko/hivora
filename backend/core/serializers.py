import re
from decimal import Decimal

from django.db import IntegrityError, transaction
from rest_framework import serializers

from .agents import AGENTS
from .budgets import estimated_cost_text
from .llm import GEMINI_MODELS, GROQ_MODELS, _openrouter_model_allowed, clean_text
from .models import (
    BUDGET_FIELDS,
    USAGE_FIELDS,
    Agent,
    ApprovalItem,
    Automation,
    Run,
    Task,
)
from .permissions import is_owner


class AgentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Agent
        fields = (
            "id",
            "name",
            "slug",
            "role",
            "description",
            "model",
            "icon",
            "color",
            "enabled",
            "sort_order",
        )


# Reject configured secrets and common pasted credentials before persistence.
# Management errors deliberately avoid echoing the submitted field values.
_CREDENTIAL = re.compile(
    r"\b(?:gsk_|AIza|sk-|gh[pousr]_|github_pat_)[A-Za-z0-9_-]{12,}"
    r"|-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----"
    r"|\b(?:https?|postgres(?:ql)?)://[^\s/:]+:[^\s/@]+@"
    r"|\b(?:api[_ -]?key|groq_api_key|gemini_api_key|openrouter_api_key|password|secret[_ -]?key)\s*[:=]\s*\S+"
    r"|\bbearer\s+[A-Za-z0-9._-]{16,}",
    re.IGNORECASE,
)
_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_RESERVED = {"manage", "goal", "final", "constructor"} | {a["slug"] for a in AGENTS}


class ManagedAgentSerializer(AgentSerializer):
    description = serializers.CharField(max_length=2000)
    system_prompt = serializers.CharField(max_length=8000)
    icon = serializers.CharField(max_length=60, default="bot")
    color = serializers.RegexField(r"\A#[0-9a-fA-F]{6}\Z", default="#5E9188")
    sort_order = serializers.IntegerField(min_value=0, max_value=9999, required=False)

    class Meta(AgentSerializer.Meta):
        fields = AgentSerializer.Meta.fields + ("system_prompt",)

    def to_internal_value(self, data):
        if not isinstance(data, dict) or not data:
            raise serializers.ValidationError(
                {"detail": "Send a nonempty JSON object."}
            )
        if self.instance is not None and "slug" in data:
            raise serializers.ValidationError({"slug": "The agent slug is immutable."})
        if set(data) - (set(self.fields) - {"id"}):
            raise serializers.ValidationError({"detail": "Unexpected agent field."})
        for key, value in data.items():
            required = {"enabled": bool, "sort_order": int}.get(key, str)
            if type(value) is not required:
                raise serializers.ValidationError({key: "Invalid field type."})
            if isinstance(value, str):
                if value != clean_text(value) or _CREDENTIAL.search(value):
                    raise serializers.ValidationError(
                        {key: "Remove credentials or invalid characters."}
                    )
                if not any(c.isprintable() and not c.isspace() for c in value):
                    raise serializers.ValidationError({key: "Enter visible text."})
        return super().to_internal_value(data)

    def validate_slug(self, value):
        if not _NAME.fullmatch(value) or value in _RESERVED:
            raise serializers.ValidationError(
                "Use a unique lowercase slug with letters, digits or hyphens."
            )
        return value

    def validate_icon(self, value):
        if not _NAME.fullmatch(value) or value == "constructor":
            raise serializers.ValidationError("Use a lowercase icon name.")
        return value

    def validate_model(self, value):
        if value not in {"groq", "gemini", "openrouter"} | GROQ_MODELS | GEMINI_MODELS and not _openrouter_model_allowed(value):
            raise serializers.ValidationError(
                "Choose an allowed free model or provider."
            )
        return value

    def create(self, validated_data):
        # Concurrent requests can both pass the uniqueness preflight.
        try:
            with transaction.atomic():
                return super().create(validated_data)
        except IntegrityError:
            if Agent.for_user(None).filter(slug=validated_data["slug"]).exists():
                raise serializers.ValidationError(
                    {"slug": "This slug is in use."}
                ) from None
            raise

    def update(self, instance, validated_data):
        # An enable/disable toggle must not overwrite a concurrent prompt edit.
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save(update_fields=validated_data.keys())
        instance.refresh_from_db()
        return instance

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Protect legacy prompts that may have been entered in Django admin.
        prompt = clean_text(data["system_prompt"])
        data["system_prompt"] = "[REDACTED]" if _CREDENTIAL.search(prompt) else prompt
        return data


class TaskSerializer(serializers.ModelSerializer):
    agent = serializers.SerializerMethodField()
    estimated_cost_usd = serializers.SerializerMethodField()
    # Kai Builder artifact: {"kind": "html", "html": "..."} or null.
    # The frontend must render it only in a sandboxed preview.
    artifact = serializers.SerializerMethodField()

    def get_artifact(self, task):
        if task.artifact_kind == "html" and task.artifact_text:
            return {"kind": "html", "html": task.artifact_text}
        return None

    def get_estimated_cost_usd(self, task):
        return estimated_cost_text(task, task.run.usd_per_million)

    def get_agent(self, task):
        agent = task.agent
        user = task.run.user
        if user and not is_owner(user) and agent.member_id != user.pk:
            # Pre-isolation tasks still reference the owner's editable catalog.
            if not hasattr(self, "_catalog"):
                self._catalog = {}
            if user.pk not in self._catalog:
                self._catalog[user.pk] = {a.slug: a for a in Agent.for_user(user)}
            agent = self._catalog[user.pk].get(agent.slug)
            if agent is None:
                agent = Agent(id=0, slug="legacy", name="Legacy agent", enabled=False)
        return AgentSerializer(agent).data

    class Meta:
        model = Task
        fields = (
            "id",
            "agent",
            "title",
            "instruction",
            "status",
            "output",
            "artifact",
            "retryable",
            "wave",
            "sort_order",
            "started_at",
            "finished_at",
            "estimated_cost_usd",
            *USAGE_FIELDS,
        )


class ApprovalSerializer(serializers.ModelSerializer):
    class Meta:
        model = ApprovalItem
        fields = ("id", "run", "task_id", "action", "status", "created_at")


class GoalField(serializers.CharField):
    def to_internal_value(self, data):
        # DRF normally coerces JSON numbers to strings.
        if not isinstance(data, str):
            self.fail("invalid")
        value = super().to_internal_value(data)
        if not any(char.isprintable() and not char.isspace() for char in value):
            self.fail("blank")
        return value


class ApprovalEditSerializer(serializers.Serializer):
    instruction = GoalField(max_length=2000)

    def to_internal_value(self, data):
        if not isinstance(data, dict) or set(data) != {"instruction"}:
            raise serializers.ValidationError({"detail": "Send only the edited instruction."})
        return super().to_internal_value(data)

    def validate_instruction(self, value):
        if value != clean_text(value) or _CREDENTIAL.search(value):
            raise serializers.ValidationError("Remove credentials or invalid characters.")
        return value


class BudgetInputSerializer(serializers.Serializer):
    token_limit = serializers.IntegerField(
        min_value=1, max_value=2**31 - 1, required=False, allow_null=True
    )
    cost_limit_usd = serializers.DecimalField(
        max_digits=12, decimal_places=6, min_value=Decimal("0.000001"),
        required=False, allow_null=True,
    )
    usd_per_million = serializers.DecimalField(
        max_digits=12, decimal_places=6, min_value=Decimal(0), required=False
    )

    def validate(self, attrs):
        # On PATCH, evaluate the resulting pair even when only one field changed.
        cap = attrs.get("cost_limit_usd", getattr(self.instance, "cost_limit_usd", None))
        rate = attrs.get("usd_per_million", getattr(self.instance, "usd_per_million", 0))
        if cap is not None and rate <= 0:
            raise serializers.ValidationError({
                "usd_per_million": "Enter a positive price per million tokens to use a cost limit."
            })
        return super().validate(attrs)


class RunInputSerializer(BudgetInputSerializer):
    goal = GoalField(max_length=Run._meta.get_field("goal").max_length)


class RunSummarySerializer(serializers.ModelSerializer):
    estimated_cost_usd = serializers.SerializerMethodField()

    def get_estimated_cost_usd(self, run):
        return estimated_cost_text(run, run.usd_per_million)

    class Meta:
        model = Run
        fields = (
            "id", "goal", "status", "created_at", "finished_at", "estimated_cost_usd",
            *USAGE_FIELDS, *BUDGET_FIELDS,
        )


class RunDetailSerializer(RunSummarySerializer):
    tasks = TaskSerializer(many=True, read_only=True)
    approvals = ApprovalSerializer(many=True, read_only=True)

    class Meta(RunSummarySerializer.Meta):
        fields = RunSummarySerializer.Meta.fields + (
            "final_result",
            "tasks",
            "approvals",
        )


class AutomationSerializer(BudgetInputSerializer, serializers.ModelSerializer):
    run_time = serializers.TimeField(
        format="%H:%M", input_formats=["%H:%M", "%H:%M:%S"], required=False,
        allow_null=True,
    )
    approval_steps = serializers.ListField(
        child=GoalField(max_length=50), max_length=7, required=False
    )
    steps = serializers.ListField(
        child=serializers.CharField(max_length=50), max_length=7, required=False
    )

    class Meta:
        model = Automation
        fields = (
            "id", "name", "goal", "steps", "approval_steps", "model", "trigger", "enabled", "run_time",
            "next_run_at", "last_run_at", "created_at", "updated_at", *BUDGET_FIELDS,
        )
        read_only_fields = ("id", "next_run_at", "last_run_at", "created_at", "updated_at")

    def to_internal_value(self, data):
        if not isinstance(data, dict) or not data:
            raise serializers.ValidationError({"detail": "Send a nonempty JSON object."})
        if set(data) - {"name", "goal", "steps", "approval_steps", "model", "trigger", "enabled", "run_time", *BUDGET_FIELDS}:
            raise serializers.ValidationError({"detail": "Unexpected automation field."})
        return super().to_internal_value(data)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        steps = attrs.get("steps", getattr(self.instance, "steps", []))
        gates = attrs.get("approval_steps", getattr(self.instance, "approval_steps", []))
        if len(gates) != len(set(gates)) or not set(gates).issubset(steps):
            raise serializers.ValidationError({
                "approval_steps": "Choose each approval once, from the selected steps."
            })
        return attrs

    def validate_name(self, value):
        value = value.strip()
        if not value or value != clean_text(value) or _CREDENTIAL.search(value):
            raise serializers.ValidationError("Enter a clean automation name.")
        return value

    def validate_goal(self, value):
        if not value.strip() or value != clean_text(value) or _CREDENTIAL.search(value):
            raise serializers.ValidationError("Remove credentials or invalid characters from the goal.")
        return value

    def validate_steps(self, value):
        slugs = [slug.strip() for slug in value]
        if any(not slug for slug in slugs) or len(slugs) != len(set(slugs)):
            raise serializers.ValidationError("Use each agent at most once.")
        if "orchestrator" in slugs:
            raise serializers.ValidationError("The Orchestrator always runs first; do not list it as a step.")
        user = getattr(self.context.get("request"), "user", None)
        known = set(Agent.for_user(user).values_list("slug", flat=True))
        if unknown := [slug for slug in slugs if slug not in known]:
            raise serializers.ValidationError("Unknown agents: " + ", ".join(unknown))
        return slugs

    def validate_model(self, value):
        value = value.strip()
        if value and value not in {"groq", "gemini", "openrouter"} | GROQ_MODELS | GEMINI_MODELS and not _openrouter_model_allowed(value):
            raise serializers.ValidationError("Choose an allowed free model or provider.")
        return value
