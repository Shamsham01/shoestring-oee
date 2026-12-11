from django.contrib import admin

from . import models


class CalendarAdmin(admin.ModelAdmin):
    list_filter = ("site",)
    search_fields = ("name",)


@admin.register(models.Shift)
class ShiftAdmin(CalendarAdmin):
    list_display = ("name", "local_start", "local_end", "effective_from", "effective_to", "site")


@admin.register(models.CalendarAssignment)
class AssignmentAdmin(CalendarAdmin):
    list_display = ("name", "shift", "department", "assembly_area", "workstation",
                    "effective_from", "effective_to", "site")


@admin.register(models.Break)
class BreakAdmin(CalendarAdmin):
    list_display = ("name", "shift", "local_start", "local_end", "effective_from", "site")


@admin.register(models.Holiday)
class HolidayAdmin(CalendarAdmin):
    list_display = ("name", "effective_from", "effective_to", "department", "assembly_area",
                    "workstation", "site")


@admin.register(models.Overtime)
class OvertimeAdmin(CalendarAdmin):
    list_display = ("name", "local_start", "local_end", "effective_from", "effective_to", "site")


@admin.register(models.PlannedNonProduction)
class NonProductionAdmin(CalendarAdmin):
    list_display = ("name", "local_start", "local_end", "effective_from", "effective_to", "site")


@admin.register(models.CalendarException)
class ExceptionAdmin(CalendarAdmin):
    list_display = ("name", "kind", "shift", "effective_from", "effective_to", "site")
