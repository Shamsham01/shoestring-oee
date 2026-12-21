import uuid

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.forms.models import BaseInlineFormSet

from . import models
from .cell_workstations import append_workstation, locked_cell
from .reason_forms import (
    LEGACY_TYPES,
    REASON_TYPES,
    TYPE_LABELS,
    ReasonCodeForm,
    reason_fields,
    reason_type,
)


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


class StationInlineFormSet(BaseInlineFormSet):
    def _construct_form(self, i, **kwargs):
        form = super()._construct_form(i, **kwargs)
        if form.instance._state.adding:
            form.instance.production_cell = self.instance
            form.instance._inherit_cell_location()
            if self.instance.flow_mode == models.ProductionCell.FlowMode.PULL:
                highest = max((row.step_sequence or 0 for row in self.get_queryset()), default=0)
                form.instance.step_sequence = highest + i + 1
                form.instance.is_output_station = False
        return form

    def clean(self):
        super().clean()
        if any(self.errors):
            return
        codes = set()
        for form in self.forms:
            data = form.cleaned_data
            if not data.get("code"):
                continue
            code = data["code"]
            if code in codes or models.Station.objects.filter(
                    site_id=self.instance.site_id, code=code).exclude(pk=form.instance.pk).exists():
                raise ValidationError(f"Workstation code {code!r} is already in use.")
            codes.add(code)


class StationInline(admin.TabularInline):
    model = models.Station
    formset = StationInlineFormSet
    fk_name = "production_cell"
    fields = ("code", "name", "step_sequence", "is_output_station")
    readonly_fields = ("step_sequence", "is_output_station")
    ordering = ("step_sequence", "code")
    extra = 1
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return (super().has_add_permission(request, obj)
                and (obj is None or (obj.is_active and not obj.orders.exists())))


@admin.register(models.ProductionCell)
class ProductionCellAdmin(SiteScopedAdmin):
    inlines = (StationInline,)
    list_display = ("code", "name", "site", "area", "flow_mode", "is_active")
    list_filter = ("site", "area", "flow_mode", "is_active")
    fieldsets = (
        ("Production cell", {"fields": ("site", "area", "code", "name", "is_active")}),
        ("Route behaviour", {
            "description": "A production cell groups workstations within one assembly area.",
            "fields": ("flow_mode",),
        }),
    )


    def save_formset(self, request, form, formset, change):
        if not isinstance(formset, StationInlineFormSet):
            return super().save_formset(request, form, formset, change)
        parent = locked_cell(form.instance.pk)
        for station in formset.save(commit=False):
            if station._state.adding:
                append_workstation(parent.pk, code=station.code, name=station.name)
            else:
                station.save(update_fields={"code", "name", "updated_at"})
        formset.save_m2m()


@admin.register(models.Station)
class StationAdmin(SiteScopedAdmin):
    list_display = (
        "code", "name", "cell", "production_cell", "step_sequence", "is_output_station",
        "standard_manning", "site", "is_active",
    )
    list_filter = ("site", "production_cell", "is_active")
    list_select_related = ("site", "cell", "production_cell")

    class Media:
        js = ("masterdata/station-location.js",)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "cell":
            kwargs["queryset"] = models.AssemblyCell.objects.select_related("department").order_by(
                "code")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def get_fieldsets(self, request, obj=None):
        collected = super().get_fieldsets(request, obj)
        inherited = obj is not None and obj.production_cell_id
        selected = request.POST.get("production_cell")
        if selected:
            try:
                parent_id = uuid.UUID(selected)
                inherited = models.ProductionCell.objects.filter(pk=parent_id).exists()
            except ValueError:
                pass
        if inherited:
            return [
                (title, {**options, "fields": tuple(
                    field for field in options["fields"] if field not in {"site", "cell"})})
                for title, options in collected
            ]
        return collected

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


class ReasonTypeFilter(admin.SimpleListFilter):
    title = "reason type"
    parameter_name = "reason_type"

    def lookups(self, request, model_admin):
        return REASON_TYPES + LEGACY_TYPES

    def queryset(self, request, queryset):
        if self.value() not in TYPE_LABELS:
            return queryset
        kind, classification, planned = reason_fields(self.value())
        return queryset.filter(kind=kind, classification=classification, is_planned_stop=planned)


@admin.register(models.ReasonCode)
class ReasonCodeAdmin(SiteScopedAdmin):
    form = ReasonCodeForm
    list_display = ("code", "name", "display_reason_type", "category",
                    "shown_to_operators", "site", "is_active")
    list_filter = ("site", ReasonTypeFilter, "operator_selectable", "is_active")
    search_fields = ("code", "name", "description", "category")
    fieldsets = (
        (None, {"fields": (
            "site", "reason_type", "code", "name", "category", "description",
            "operator_selectable", "is_active",
        )}),
        ("Advanced (optional)", {"classes": ("collapse",), "fields": ("applies_to", "parent")}),
    )

    @admin.display(description="Reason type")
    def display_reason_type(self, obj):
        return TYPE_LABELS.get(reason_type(obj), obj.get_kind_display())

    @admin.display(description="Show to operators", boolean=True, ordering="operator_selectable")
    def shown_to_operators(self, obj):
        return obj.operator_selectable
