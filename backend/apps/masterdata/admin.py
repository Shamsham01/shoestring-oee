from django.contrib import admin

from . import models


class SiteScopedAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "site", "is_active")
    list_filter = ("site", "is_active")
    search_fields = ("code", "name")


_COST_HELP = (
    "Optional. Leave a box blank when the cost is not known. Do not enter 0. "
    "A blank cost is shown as \"No cost set\" and is never treated as zero."
)


@admin.register(models.Site)
class SiteAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "time_zone", "is_active")
    search_fields = ("code", "name")
    fieldsets = (
        (None, {"fields": ("code", "name", "time_zone", "is_active")}),
        ("Idle gaps", {"fields": ("idle_gap_threshold_minutes",)}),
        ("Labour cost", {"description": _COST_HELP, "fields": ("labour_cost_per_hour",)}),
    )


def _eligible():
    from apps.notifications.scope import eligible_users

    return eligible_users()


@admin.register(models.Department)
class DepartmentAdmin(SiteScopedAdmin):
    list_display = ("code", "name", "manager", "site", "is_active")

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "manager":
            kwargs["queryset"] = _eligible()
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(models.AssemblyCell)
class AssemblyCellAdmin(SiteScopedAdmin):
    list_display = ("code", "name", "department", "site", "is_active")
    filter_horizontal = ("supervisors",)

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        if db_field.name == "supervisors":
            kwargs["queryset"] = _eligible()
        return super().formfield_for_manytomany(db_field, request, **kwargs)


for model in (models.ProductFamily, models.Operation):
    admin.site.register(model, SiteScopedAdmin)


@admin.register(models.ProductionCell)
class ProductionCellAdmin(SiteScopedAdmin):
    list_display = ("code", "name", "site", "area", "flow_mode", "is_active")
    list_filter = ("site", "area", "flow_mode", "is_active")
    fieldsets = (
        ("Production cell", {"fields": ("site", "area", "code", "name", "is_active")}),
        ("Route behaviour", {
            "description": "A production cell groups workstations within one assembly area.",
            "fields": ("flow_mode",),
        }),
    )


@admin.register(models.Station)
class StationAdmin(SiteScopedAdmin):
    list_display = (
        "code", "name", "cell", "production_cell", "step_sequence", "is_output_station",
        "standard_manning", "site", "is_active",
    )
    list_filter = ("site", "production_cell", "is_active")
    list_select_related = ("site", "cell", "production_cell")

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "cell":
            kwargs["queryset"] = models.AssemblyCell.objects.select_related("department").order_by(
                "code")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    fieldsets = (
        (None, {"fields": ("site", "code", "name", "cell", "is_active")}),
        ("Production cell and route", {
            "description": "Optional. For a pull cell, number workstations from 1 in flow order. "
            "Mark only the final workstation as output.",
            "fields": ("production_cell", "step_sequence", "is_output_station"),
        }),
        ("Labour cost", {
            "description": _COST_HELP + " When this is blank, the site labour cost is used "
            "if one is set.",
            "fields": ("labour_cost_per_hour",),
        }),
        ("Standard manning", {
            "description": "Optional crew size for labour efficiency. Leave blank when it "
            "is not known. Do not enter 0. Use 0.5 when one person tends more than one "
            "machine.",
            "fields": ("standard_manning",),
        }),
        ("Idle gaps", {
            "description": "Blank uses the site threshold (5 minutes by default).",
            "fields": ("idle_gap_threshold_minutes",),
        }),
    )


@admin.register(models.Product)
class ProductAdmin(SiteScopedAdmin):
    list_display = (
        "code", "name", "unit_of_measure", "quantity_mode", "barcode", "site", "is_active",
    )
    search_fields = ("code", "name", "barcode", "description")
    fieldsets = (
        (None, {"fields": (
            "site", "code", "name", "family", "description", "barcode",
            "unit_of_measure", "quantity_mode", "is_active",
        )}),
        ("Costs", {"description": _COST_HELP, "fields": ("unit_cost", "selling_price")}),
    )


@admin.register(models.ReasonCode)
class ReasonCodeAdmin(SiteScopedAdmin):
    list_display = ("code", "name", "kind", "classification", "operator_selectable", "category",
                    "applies_to", "is_planned_stop", "site", "is_active")
    list_filter = ("site", "kind", "classification", "operator_selectable", "is_planned_stop",
                   "is_active")
    search_fields = ("code", "name", "description", "category")
