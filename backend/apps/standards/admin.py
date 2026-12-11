from django.contrib import admin

from .models import (
    CycleTimeObservation,
    ObservationReview,
    ProposedStandard,
    ReworkInterval,
    StandardVersion,
)


@admin.register(ReworkInterval)
class ReworkIntervalAdmin(admin.ModelAdmin):
    list_display = ("job", "started_at", "ended_at", "session_id")
    raw_id_fields = ("start_event", "end_event", "job", "station", "recorded_by")


@admin.register(CycleTimeObservation)
class CycleTimeObservationAdmin(admin.ModelAdmin):
    list_display = (
        "occurred_at", "product", "operation", "completed_quantity", "productive_seconds",
        "engine_valid",
    )
    raw_id_fields = ("closing_event", "job", "product", "family", "operation", "station", "cell")


@admin.register(ObservationReview)
class ObservationReviewAdmin(admin.ModelAdmin):
    list_display = ("observation_id", "flag", "decision", "reviewer", "created_at")
    raw_id_fields = ("reviewer",)


@admin.register(ProposedStandard)
class ProposedStandardAdmin(admin.ModelAdmin):
    list_display = ("product", "operation", "staffing_arrangement", "status", "opened_at")
    raw_id_fields = ("product", "operation", "cell")


@admin.register(StandardVersion)
class StandardVersionAdmin(admin.ModelAdmin):
    list_display = (
        "product", "operation", "version_number", "cycle_milliseconds", "effective_from")
    raw_id_fields = ("product", "operation", "cell", "approved_by", "proposal")
