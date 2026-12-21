from django.contrib import admin
from django.contrib.auth.models import Group, User

from .models import Agent, ApprovalItem, Run, Task

# No account-management or alternate agent-editing path. Mutations go
# through the same validation and review rules as the workspace.
admin.site.unregister([User, Group])


class HistoryAdmin(admin.ModelAdmin):
    """Inspect recorded work without bypassing run and decision logic."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Agent)
class AgentAdmin(HistoryAdmin):
    list_display = ("name", "slug", "model", "enabled", "sort_order")
    list_filter = ("enabled", "model")
    search_fields = ("name", "slug", "role")


@admin.register(Run)
class RunAdmin(HistoryAdmin):
    list_display = ("id", "goal", "status", "created_at", "finished_at")
    list_filter = ("status",)
    search_fields = ("goal",)


@admin.register(Task)
class TaskAdmin(HistoryAdmin):
    list_display = ("title", "run_id", "agent", "wave", "status", "finished_at")
    list_select_related = ("agent",)
    list_filter = ("status", "agent")
    search_fields = ("title", "instruction")


@admin.register(ApprovalItem)
class ApprovalItemAdmin(HistoryAdmin):
    list_display = ("id", "run_id", "action", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("action",)
