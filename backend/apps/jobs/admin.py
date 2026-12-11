from django.contrib import admin

from .models import PLAN_FIELDS, ManualSchedule, ManualScheduleEntry, ProductionJob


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


class ManualScheduleEntryInline(admin.TabularInline):
    model = ManualScheduleEntry
    extra = 0
    can_delete = False
    readonly_fields = ("job", "position", "added_by", "added_at")

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(ManualSchedule)
class ManualScheduleAdmin(admin.ModelAdmin):
    list_display = ("workstation", "local_date", "created_by", "updated_at")
    list_filter = ("local_date",)
    readonly_fields = ("workstation", "local_date", "created_by", "created_at", "updated_at")
    inlines = [ManualScheduleEntryInline]

    def has_add_permission(self, request):
        return False
