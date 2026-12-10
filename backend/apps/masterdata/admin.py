from django.contrib import admin

from . import models


class SiteScopedAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "site", "is_active")
    list_filter = ("site", "is_active")
    search_fields = ("code", "name")


@admin.register(models.Site)
class SiteAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "time_zone", "is_active")
    search_fields = ("code", "name")


for model in (models.Department, models.AssemblyCell, models.Station, models.ProductFamily,
              models.Product, models.Operation):
    admin.site.register(model, SiteScopedAdmin)


@admin.register(models.ReasonCode)
class ReasonCodeAdmin(SiteScopedAdmin):
    list_display = ("code", "name", "kind", "classification", "operator_selectable", "category",
                    "applies_to", "is_planned_stop", "site", "is_active")
    list_filter = ("site", "kind", "classification", "operator_selectable", "is_planned_stop",
                   "is_active")
    search_fields = ("code", "name", "description", "category")
