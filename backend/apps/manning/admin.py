from django.contrib import admin

from .models import ManningAssignment, ManningPlan


class _ReadOnly(admin.ModelAdmin):
    """All edits go through the planner's locked validation path."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ManningPlan)
class ManningPlanAdmin(_ReadOnly):
    list_display = ("date", "site", "shift")
    list_filter = ("site", "shift", "date")


@admin.register(ManningAssignment)
class ManningAssignmentAdmin(_ReadOnly):
    list_display = ("plan", "workstation", "operator", "starts_at", "ends_at")
    list_filter = ("plan__site", "workstation", "operator")
    list_select_related = ("plan", "plan__site", "plan__shift", "workstation", "operator")
