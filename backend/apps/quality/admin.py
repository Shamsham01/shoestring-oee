from django.contrib import admin

from apps.quality.models import QualityPolicy


@admin.register(QualityPolicy)
class QualityPolicyAdmin(admin.ModelAdmin):
    """Read-only. A new version is inserted by the quality policy API."""

    list_display = ("code", "version", "effective_at", "created_at")
    ordering = ("-effective_at",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
