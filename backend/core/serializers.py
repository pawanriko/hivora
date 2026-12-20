from rest_framework import serializers

from .models import Agent, ApprovalItem, Run, Task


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


class TaskSerializer(serializers.ModelSerializer):
    agent = AgentSerializer(read_only=True)

    class Meta:
        model = Task
        fields = (
            "id",
            "agent",
            "title",
            "instruction",
            "status",
            "output",
            "wave",
            "sort_order",
            "started_at",
            "finished_at",
        )


class ApprovalSerializer(serializers.ModelSerializer):
    class Meta:
        model = ApprovalItem
        fields = ("id", "run", "action", "status", "created_at")


class GoalField(serializers.CharField):
    def to_internal_value(self, data):
        # DRF normally coerces JSON numbers to strings.
        if not isinstance(data, str):
            self.fail("invalid")
        value = super().to_internal_value(data)
        if not any(char.isprintable() and not char.isspace() for char in value):
            self.fail("blank")
        return value


class RunInputSerializer(serializers.Serializer):
    goal = GoalField(max_length=Run._meta.get_field("goal").max_length)


class RunSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Run
        fields = ("id", "goal", "status", "created_at", "finished_at")


class RunDetailSerializer(RunSummarySerializer):
    tasks = TaskSerializer(many=True, read_only=True)
    approvals = ApprovalSerializer(many=True, read_only=True)

    class Meta(RunSummarySerializer.Meta):
        fields = RunSummarySerializer.Meta.fields + (
            "final_result",
            "tasks",
            "approvals",
        )
