from django.contrib import admin

from .models import ProductionOrder, ProductionOrderRevision


@admin.register(ProductionOrder)
class ProductionOrderAdmin(admin.ModelAdmin):
    list_display = ("order_number", "product", "planned_quantity", "current_planned_quantity",
                    "status", "source", "site")
    readonly_fields = ("id", "site", "order_number", "product", "planned_quantity",
                       "current_planned_quantity", "status", "source", "external_reference",
                       "due_date", "priority", "created_by", "created_at", "creation_key",
                       "creation_fingerprint")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ProductionOrderRevision)
class ProductionOrderRevisionAdmin(admin.ModelAdmin):
    list_display = ("order", "previous_quantity", "quantity", "revised_at", "revised_by")
    readonly_fields = ("id", "order", "previous_quantity", "quantity", "reason", "revised_at",
                       "revised_by", "idempotency_key", "request_fingerprint", "sequence")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
