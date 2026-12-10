from django.contrib import admin

from .models import CatalogueImport


@admin.register(CatalogueImport)
class CatalogueImportAdmin(admin.ModelAdmin):
    list_display = (
        "started_at", "file_name", "status", "imported_by",
        "created_count", "updated_count", "unchanged_count", "error_count",
    )
    list_filter = ("status", "site")
    search_fields = ("file_name", "checksum", "idempotency_key")
    readonly_fields = (
        "id", "site", "file_name", "checksum", "imported_by", "idempotency_key",
        "started_at", "finished_at", "status", "created_count", "updated_count",
        "unchanged_count", "families_created_count", "error_count", "warning_count",
        "summary",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
