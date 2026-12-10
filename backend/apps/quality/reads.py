"""Quality status, history and summaries. Reads do not invent a disposition."""

from __future__ import annotations

import uuid
from datetime import datetime

from django.db.models import Sum
from django.utils.dateparse import parse_datetime

from apps.core.errors import ApiError
from apps.events.models import EventType, ProductionEvent, QuantityCategory
from apps.jobs.actor import SESSION_LOGIN
from apps.jobs.models import JobState
from apps.quality.models import JobQuality
from apps.quality.projector import QUALITY_EVENTS, counts_of
from engines.quality import Counts, account

_FILTERS = ("workstation", "job", "product", "operation", "reason", "from", "to")


def job_account(job_id) -> dict:
    state = JobState.objects.filter(job_id=job_id).first()
    if state is None:
        raise ApiError("Unknown job.", code="not_found", status_code=404, details={"field": "job"})
    row = JobQuality.objects.filter(job_id=job_id).first()
    recorded = ProductionEvent.objects.filter(job_id=job_id, event_type__in=QUALITY_EVENTS)
    if row is None:
        if recorded.exists():
            raise ApiError("Quality events have no projection row.",
                           code="projection_inconsistent", status_code=500)
        counts = Counts(processed=state.processed_total)
    else:
        if row.processed_total != state.processed_total:
            raise ApiError(
                "Quality processed total does not match the job.",
                code="projection_inconsistent", status_code=500)
        counts = counts_of(row)
    body = account(counts)
    body["job"] = job_id
    return body


def history(job_id):
    if not JobState.objects.filter(job_id=job_id).exists():
        raise ApiError("Unknown job.", code="not_found", status_code=404, details={"field": "job"})
    return (ProductionEvent.objects.filter(job_id=job_id, event_type__in=QUALITY_EVENTS)
            .select_related("station", "recorded_by", "reason")
            .order_by("-sequence"))


def reasons(actor_is_operator_only, disposition=None):
    from apps.masterdata.models import ReasonCode

    rows = ReasonCode.objects.filter(
        kind__in=[ReasonCode.Kind.SCRAP, ReasonCode.Kind.REWORK], is_active=True)
    if disposition:
        if disposition not in {
                QuantityCategory.FIRST_PASS_GOOD, QuantityCategory.REWORK_REQUIRED,
                QuantityCategory.FIRST_PASS_SCRAP, QuantityCategory.REWORK_ACCEPTED,
                QuantityCategory.REWORK_SCRAP}:
            raise ApiError("Unknown disposition.", code="validation_error", status_code=400,
                           details={"field": "disposition"})
        rows = rows.filter(applies_to__contains=[disposition])
    if actor_is_operator_only:
        rows = rows.filter(operator_selectable=True)
    return rows.order_by("kind", "code")


def summary(params) -> dict:
    unknown = set(params) - set(_FILTERS)
    if unknown:
        raise ApiError("Unknown filter.", code="validation_error", status_code=400,
                       details={"fields": sorted(unknown)})
    workstation = _uuid_param(params, "workstation")
    job = _uuid_param(params, "job")
    product = _uuid_param(params, "product")
    operation = _uuid_param(params, "operation")
    reason = _uuid_param(params, "reason")
    start = _time_param(params, "from")
    end = _time_param(params, "to")
    if start and end and end < start:
        raise ApiError("to is before from.", code="validation_error", status_code=400,
                       details={"field": "to"})

    def scoped(events):
        if workstation is not None:
            events = events.filter(station_id=workstation)
        if job is not None:
            events = events.filter(job_id=job)
        if product is not None:
            events = events.filter(product_id=product)
        if operation is not None:
            events = events.filter(operation_id=operation)
        if start is not None:
            events = events.filter(occurred_at__gte=start)
        if end is not None:
            events = events.filter(occurred_at__lte=end)
        return events

    processed_events = scoped(ProductionEvent.objects.filter(
        event_type=EventType.QUANTITY_RECORDED,
        quantity_category=QuantityCategory.PROCESSED,
        session_id__isnull=False,
        payload__actor_method=SESSION_LOGIN))
    quality_events = scoped(ProductionEvent.objects.filter(event_type__in=QUALITY_EVENTS))
    if reason is not None:
        quality_events = quality_events.filter(reason_id=reason)
    processed = processed_events.aggregate(total=Sum("quantity"))["total"] or 0
    totals = {
        row["quantity_category"]: row["total"]
        for row in quality_events.values("quantity_category").annotate(total=Sum("quantity"))
    }
    counts = Counts(
        processed=processed,
        first_pass_good=totals.get(QuantityCategory.FIRST_PASS_GOOD, 0),
        rework_required=totals.get(QuantityCategory.REWORK_REQUIRED, 0),
        first_pass_scrap=totals.get(QuantityCategory.FIRST_PASS_SCRAP, 0),
        rework_accepted=totals.get(QuantityCategory.REWORK_ACCEPTED, 0),
        rework_scrap=totals.get(QuantityCategory.REWORK_SCRAP, 0),
    )
    body = account(counts)
    body["by_reason"] = _by_reason(quality_events)
    return body


def _by_reason(events):
    rows = events.values(
        "reason_id", "reason__code", "reason__name", "reason__category", "quantity_category",
    ).annotate(total=Sum("quantity")).order_by("reason__code", "quantity_category")
    return [{
        "reason": row["reason_id"],
        "code": row["reason__code"],
        "name": row["reason__name"],
        "category": row["reason__category"],
        "disposition": row["quantity_category"],
        "quantity": row["total"],
    } for row in rows]


def _uuid_param(params, name):
    raw = params.get(name, "")
    if raw in ("", None):
        return None
    try:
        return uuid.UUID(str(raw))
    except (ValueError, TypeError) as exc:
        raise ApiError(f"{name} must be an id.", code="validation_error", status_code=400,
                       details={"field": name}) from exc


def _time_param(params, name):
    raw = params.get(name, "")
    if raw in ("", None):
        return None
    parsed = parse_datetime(raw) if isinstance(raw, str) else None
    if not isinstance(parsed, datetime) or parsed.tzinfo is None:
        raise ApiError(f"{name} must be a timezone-aware time.", code="validation_error",
                       status_code=400, details={"field": name})
    return parsed
