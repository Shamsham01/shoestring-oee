from django.contrib import admin

from .models import ParticipationInterval


@admin.register(ParticipationInterval)
class ParticipationIntervalAdmin(admin.ModelAdmin):
    list_display = ("operator", "scheduled_shift", "workstation", "job", "started_at",
                    "ended_at", "data_quality")
    list_filter = ("data_quality",)
    readonly_fields = ("id", "operator", "scheduled_shift", "started_at", "recorded_at",
                       "workstation", "job", "ended_at", "data_quality")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
