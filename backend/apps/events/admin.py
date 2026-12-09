from django.contrib import admin

from .models import ProductionEvent


@admin.register(ProductionEvent)
class ProductionEventAdmin(admin.ModelAdmin):
    """Read-only view of the event store. Events are created only through services."""

    list_display = ("occurred_at", "event_type", "site", "cell", "job", "quantity",
                    "quantity_category", "source", "received_at")
    list_filter = ("event_type", "source", "site")
    search_fields = ("idempotency_key", "id")
    date_hierarchy = "occurred_at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
