from django.contrib import admin

from .models import PLAN_FIELDS, ProductionJob


@admin.register(ProductionJob)
class ProductionJobAdmin(admin.ModelAdmin):
    list_display = ("job_number", "product", "operation", "station", "cell", "quantity_mode",
                    "planned_quantity", "site")
    list_filter = ("site", "quantity_mode", "station")
    search_fields = ("job_number", "external_reference", "product__code")
    readonly_fields = ("order", "scan_identity")

    def get_readonly_fields(self, request, obj=None):
        readonly = super().get_readonly_fields(request, obj)
        if obj is not None and obj.plan_locked:
            return (*readonly, *PLAN_FIELDS)
        return readonly
