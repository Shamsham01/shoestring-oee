from django.contrib import admin

from .models import ProductionJob


@admin.register(ProductionJob)
class ProductionJobAdmin(admin.ModelAdmin):
    list_display = ("job_number", "product", "operation", "cell", "quantity_mode",
                    "planned_quantity", "site")
    list_filter = ("site", "quantity_mode")
    search_fields = ("job_number", "external_reference", "product__code")
