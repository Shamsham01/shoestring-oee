"""Load recorded rows and call the pure OEE engine.

Planned time comes only from the calendar read model. This module does not
store a period cache and it has no command that sets an OEE figure.
"""

from __future__ import annotations

from datetime import timedelta

from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.calendar.services import KIND_OVERTIME, KIND_PRODUCTION, CalendarError, planned_time
from apps.core.errors import ApiError
from apps.events.models import EventType, ProductionEvent, QuantityCategory
from apps.jobs.interruptions import counts_as_immediate_availability_loss
from apps.jobs.models import JobState, PauseInterval, ProductionJob, ProductionSession
from apps.jobs.projector import SERVICE_ACTOR
from apps.masterdata.models import Station
from apps.oee.idle import idle_loss_pauses
from apps.participation.models import ParticipationInterval
from apps.quality.models import JobQuality
from apps.quality.projector import QUALITY_EVENTS
from apps.standards.models import StandardVersion
from engines.oee import (
    QUALITY_DEFINITION,
    Output,
    Pause,
    Remaining,
    Scope,
    Span,
    Standard,
    evaluate,
    to_public_dict,
)
from engines.quality import Counts as QualityCounts
from engines.quality import order_fulfillment_quantity

_HORIZON = timedelta(days=14)
_PLANNED_KINDS = {KIND_PRODUCTION, KIND_OVERTIME}
_ONE = "ONE"
_TWO = "TWO_OR_MORE"
_NONE = "UNSTAFFED"


def workstation_period(station_id, start, end) -> dict:
    return workstation_parts(station_id, start, end)["public"]


def workstation_parts(station_id, start, end, scope=None) -> dict:
    """The public OEE read plus the inputs a dashboard rollup needs.

    ``recorded_downtime_seconds`` is the recorded pause time inside the window.
    It is not the verified Availability loss. ``scope`` keeps only the jobs,
    sessions, and events for the selected product, family, or operation.
    """

    station = _station(station_id)
    as_of = timezone.now()
    calendar = _calendar(station, start, end)
    sessions = [
        session for session in ProductionSession.objects.filter(station=station)
        .filter(started_at__lt=end)
        .filter(Q(ended_at__isnull=True) | Q(ended_at__gt=start))
        .select_related("job", "job__quality_policy")
    ]
    if scope is not None and scope.active:
        sessions = [session for session in sessions if scope.matches_job(session.job)]
    spans = tuple(
        span for session in sessions
        if (span := _session_span(session, as_of, start, end)) is not None)
    pauses = _pauses(PauseInterval.objects.filter(session__in=sessions).select_related("reason"),
                     as_of)
    outputs = _outputs(
        _processed(station_id=station.id, start=start, end=end, scope=scope),
        _presence(sessions))
    quality = _quality_in_window(
        station.id, start, end, sum(row.quantity for row in outputs), scope=scope)
    standards = _standards(outputs, sessions)
    remaining = _remaining_jobs(sessions, as_of)
    done = sum(row.quantity for row in outputs)
    planned_qty = _planned_quantity(sessions)
    future = _future(station, as_of)
    # Idle gaps belong to the workstation, not to a product or operation, so a
    # scoped read (product, family, operation) leaves them out.
    idle = () if (scope is not None and scope.active) else idle_loss_pauses(
        station, start, end, as_of)
    result = evaluate(Scope(
        calendar_status=calendar["status"],
        planned_production=calendar["spans"],
        bounds=Span(start, end),
        pauses=pauses + idle,
        outputs=outputs,
        standards=standards,
        quality=quality,
        session_spans=spans,
        done=done,
        planned_quantity=planned_qty,
        remaining=remaining,
        as_of=as_of,
        future_planned=future,
        quality_definition=_quality_definition_for_sessions(sessions),
    ))
    return {
        "public": _envelope("workstation_period", station, None, Span(start, end), as_of, result),
        "result": result,
        "quality": quality,
        "outputs": outputs,
        "recorded_downtime_seconds": _recorded_seconds(pauses, start, end),
        "idle_loss_seconds": _recorded_seconds(idle, start, end),
        "station": station,
    }


def _recorded_seconds(pauses, start, end) -> int:
    total = 0
    for pause in pauses:
        begin = max(pause.start, start)
        finish = min(pause.end, end)
        if finish <= begin:
            continue
        delta = finish - begin
        total += delta.days * 86400 + delta.seconds
    return total


def job_run(job_id) -> dict:
    return job_parts(job_id)["public"]


def job_parts(job_id) -> dict:
    job = (ProductionJob.objects.select_related("state", "quality_policy", "product")
           .filter(pk=job_id).first())
    if job is None:
        raise ApiError("Unknown job.", code="not_found", status_code=404, details={"field": "job"})
    as_of = timezone.now()
    state = job.state
    sessions = list(
        ProductionSession.objects.filter(job=job).select_related("station").order_by("started_at"))
    spans = tuple(
        span for session in sessions if (span := _session_span(session, as_of)) is not None)
    if spans:
        bounds = Span(min(span.start for span in spans), max(span.end for span in spans))
    else:
        bounds = Span(as_of, as_of)
    return _job_parts_for_window(job, state, sessions, bounds, as_of)


def job_period_parts(job_id, start, end) -> dict:
    """OEE inputs for one job clipped to a time window (e.g. hourly trend buckets)."""

    job = (ProductionJob.objects.select_related("state", "quality_policy", "product")
           .filter(pk=job_id).first())
    if job is None:
        raise ApiError("Unknown job.", code="not_found", status_code=404, details={"field": "job"})
    if end <= start:
        raise ApiError("end must be after start.", code="validation_error", status_code=400,
                       details={"field": "end"})
    as_of = timezone.now()
    state = job.state
    sessions = list(
        ProductionSession.objects.filter(job=job).select_related("station").order_by("started_at"))
    bounds = Span(start, end)
    return _job_parts_for_window(
        job, state, sessions, bounds, as_of, window_start=start, window_end=end)


def _job_parts_for_window(
        job, state, sessions, bounds: Span, as_of, *, window_start=None, window_end=None) -> dict:
    windowed = window_start is not None and window_end is not None
    spans = tuple(
        span for session in sessions
        if (span := _session_span(session, as_of, window_start, window_end)) is not None)
    if not spans and windowed:
        spans = ()
    calendar = _job_calendar(sessions, as_of)
    pauses = _pauses(
        PauseInterval.objects.filter(session__job=job).select_related("reason"), as_of)
    event_query = _processed(job_id=job.id, start=window_start, end=window_end)
    outputs = _outputs(event_query, _presence(sessions))
    if windowed:
        done = sum(row.quantity for row in outputs)
        quality = _job_quality_window(job, window_start, window_end, done)
        planned_quantity = state.current_planned_quantity
        remaining = ()
    else:
        done = state.processed_total
        quality = _job_quality(job, state)
        planned_quantity = state.current_planned_quantity
        cell_id, staffing = _run_context(job, sessions, as_of)
        fulfillment = order_fulfillment_quantity(
            quality, quality_definition=job.quality_policy.version)
        remaining_qty = max(0, planned_quantity - fulfillment)
        remaining = (Remaining(
            str(job.product_id), str(job.operation_id), remaining_qty, cell_id, staffing),)
    standards = _standards(outputs, sessions, job)
    if windowed:
        cell_id, staffing = _run_context(job, sessions, as_of)
        fulfillment = order_fulfillment_quantity(
            quality, quality_definition=job.quality_policy.version)
        remaining = (
            Remaining(
                str(job.product_id), str(job.operation_id),
                max(0, planned_quantity - fulfillment), cell_id, staffing),)
    station = _run_station(sessions)
    result = evaluate(Scope(
        calendar_status=calendar["status"],
        planned_production=calendar["spans"],
        bounds=bounds,
        pauses=pauses,
        outputs=outputs,
        standards=standards,
        quality=quality,
        session_spans=spans,
        done=done,
        planned_quantity=planned_quantity,
        remaining=remaining,
        as_of=as_of,
        future_planned=_future(station, as_of) if station is not None else (),
        quality_definition=job.quality_policy.version,
    ))
    clip_start = window_start if windowed else bounds.start
    clip_end = window_end if windowed else bounds.end
    recorded = _recorded_seconds(pauses, clip_start, clip_end)
    public = _envelope(
        "job_run", station, job, bounds, as_of, result)
    return {
        "public": public,
        "result": result,
        "quality": quality,
        "pauses": pauses,
        "recorded_downtime_seconds": recorded,
        "station": station,
        "bounds": bounds,
        "job": job,
    }


def _station(station_id):
    station = Station.objects.select_related("site").filter(pk=station_id).first()
    if station is None:
        raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                       details={"field": "workstation"})
    return station


def _calendar(station, start, end) -> dict:
    try:
        result = planned_time(workstation=station, start=start, end=end)
    except CalendarError as exc:
        raise ApiError(exc.message, code=exc.code, status_code=exc.status_code,
                       details=exc.details) from exc
    return {"status": result["status"], "spans": _spans(result)}


def _job_calendar(sessions, as_of) -> dict:
    if not sessions:
        return {"status": "missing", "spans": ()}
    by_station: dict = {}
    for session in sessions:
        by_station.setdefault(session.station_id, {"station": session.station, "sessions": []})
        by_station[session.station_id]["sessions"].append(session)
    status = "ok"
    spans = []
    for group in by_station.values():
        group_spans = [
            span for session in group["sessions"]
            if (span := _session_span(session, as_of)) is not None]
        if not group_spans:
            continue
        start = min(span.start for span in group_spans)
        end = max(span.end for span in group_spans)
        if end <= start:
            continue
        calendar = _calendar(group["station"], start, end)
        if calendar["status"] == "conflict":
            return {"status": "conflict", "spans": ()}
        if calendar["status"] != "ok":
            status = "missing"
            continue
        spans.extend(_clip_to(calendar["spans"], group_spans))
    if status != "ok":
        return {"status": status, "spans": ()}
    return {"status": "ok", "spans": tuple(spans)}


def _spans(result) -> tuple[Span, ...]:
    if result["status"] != "ok":
        return ()
    spans = []
    for segment in result["segments"]:
        if segment["kind"] not in _PLANNED_KINDS:
            continue
        start = parse_datetime(segment["start"])
        end = parse_datetime(segment["end"])
        if start is None or end is None or end <= start:
            continue
        spans.append(Span(start, end))
    return tuple(spans)


def _clip_to(planned: tuple[Span, ...], windows: list[Span]) -> list[Span]:
    clipped = []
    for planned_span in planned:
        for window in windows:
            start = max(planned_span.start, window.start)
            end = min(planned_span.end, window.end)
            if end > start:
                clipped.append(Span(start, end))
    return clipped


def _session_span(session, as_of, window_start=None, window_end=None):
    end = session.ended_at or as_of
    start = session.started_at
    if window_start is not None:
        start = max(start, window_start)
    if window_end is not None:
        end = min(end, window_end)
    if end <= start:
        return None
    return Span(start, end)


def _pauses(rows, as_of) -> tuple[Pause, ...]:
    pauses = []
    for row in rows:
        end = row.ended_at or as_of
        if end <= row.started_at:
            continue
        pauses.append(Pause(
            start=row.started_at,
            end=end,
            verified=counts_as_immediate_availability_loss(
                reason_id=row.reason_id, classification=row.classification),
            planned_reason=row.classification == "PLANNED_NON_PRODUCTION",
        ))
    return tuple(pauses)


def _processed(station_id=None, job_id=None, start=None, end=None, scope=None):
    events = ProductionEvent.objects.filter(
        event_type=EventType.QUANTITY_RECORDED,
        quantity_category=QuantityCategory.PROCESSED,
        session_id__isnull=False,
        payload__actor_method=SERVICE_ACTOR,
    )
    if station_id is not None:
        events = events.filter(station_id=station_id)
    if job_id is not None:
        events = events.filter(job_id=job_id)
    if start is not None:
        events = events.filter(occurred_at__gte=start)
    if end is not None:
        events = events.filter(occurred_at__lt=end)
    if scope is not None and scope.active:
        events = scope.filter_events(events)
    return events.order_by("occurred_at", "id")


def _presence(sessions):
    job_ids = {session.job_id for session in sessions}
    rows = ParticipationInterval.objects.filter(job_id__in=job_ids)
    by_job: dict = {}
    for row in rows:
        by_job.setdefault(row.job_id, []).append(row)
    return by_job


def _outputs(events, presence) -> tuple[Output, ...]:
    outputs = []
    for event in events:
        if not event.quantity:
            continue
        outputs.append(Output(
            occurred_at=event.occurred_at,
            product_id=str(event.product_id),
            operation_id=str(event.operation_id),
            quantity=event.quantity,
            cell_id=None if event.cell_id is None else str(event.cell_id),
            staffing=_staffing(presence.get(event.job_id, []), event.occurred_at),
        ))
    return tuple(outputs)


def _staffing(rows, moment) -> str:
    operators = {
        row.operator_id for row in rows
        if row.started_at <= moment and (row.ended_at is None or row.ended_at > moment)
    }
    if len(operators) >= 2:
        return _TWO
    if len(operators) == 1:
        return _ONE
    return _NONE


def _quality_definition_for_sessions(sessions) -> str:
    versions = {
        session.job.quality_policy.version
        for session in sessions
        if session.job_id and session.job.quality_policy_id
    }
    if len(versions) == 1:
        return versions.pop()
    return QUALITY_DEFINITION


def _quality_in_window(station_id, start, end, processed: int, scope=None) -> QualityCounts:
    totals = {
        QuantityCategory.FIRST_PASS_GOOD: 0,
        QuantityCategory.REWORK_REQUIRED: 0,
        QuantityCategory.FIRST_PASS_SCRAP: 0,
        QuantityCategory.REWORK_ACCEPTED: 0,
        QuantityCategory.REWORK_SCRAP: 0,
    }
    events = ProductionEvent.objects.filter(
        station_id=station_id, event_type__in=QUALITY_EVENTS,
        occurred_at__gte=start, occurred_at__lt=end,
    )
    if scope is not None and scope.active:
        events = scope.filter_events(events)
    for event in events:
        if event.quantity_category in totals and event.quantity:
            totals[event.quantity_category] += event.quantity
    return QualityCounts(
        processed=processed,
        first_pass_good=totals[QuantityCategory.FIRST_PASS_GOOD],
        rework_required=totals[QuantityCategory.REWORK_REQUIRED],
        first_pass_scrap=totals[QuantityCategory.FIRST_PASS_SCRAP],
        rework_accepted=totals[QuantityCategory.REWORK_ACCEPTED],
        rework_scrap=totals[QuantityCategory.REWORK_SCRAP],
    )


def _job_quality_window(job, start, end, processed: int) -> QualityCounts:
    totals = {
        QuantityCategory.FIRST_PASS_GOOD: 0,
        QuantityCategory.REWORK_REQUIRED: 0,
        QuantityCategory.FIRST_PASS_SCRAP: 0,
        QuantityCategory.REWORK_ACCEPTED: 0,
        QuantityCategory.REWORK_SCRAP: 0,
    }
    events = ProductionEvent.objects.filter(
        job_id=job.id, event_type__in=QUALITY_EVENTS,
        occurred_at__gte=start, occurred_at__lt=end,
    )
    for event in events:
        if event.quantity_category in totals and event.quantity:
            totals[event.quantity_category] += event.quantity
    return QualityCounts(
        processed=processed,
        first_pass_good=totals[QuantityCategory.FIRST_PASS_GOOD],
        rework_required=totals[QuantityCategory.REWORK_REQUIRED],
        first_pass_scrap=totals[QuantityCategory.FIRST_PASS_SCRAP],
        rework_accepted=totals[QuantityCategory.REWORK_ACCEPTED],
        rework_scrap=totals[QuantityCategory.REWORK_SCRAP],
    )


def job_order_fulfillment_good(job, state: JobState | None = None) -> int:
    state = state or job.state
    quality = _job_quality(job, state)
    return order_fulfillment_quantity(quality, quality_definition=job.quality_policy.version)


def _job_quality(job, state: JobState) -> QualityCounts:
    row = JobQuality.objects.filter(job_id=job.id).first()
    if row is None:
        return QualityCounts(processed=state.processed_total)
    if row.processed_total != state.processed_total:
        raise ApiError(
            "Quality processed total does not match the job.",
            code="projection_inconsistent", status_code=500)
    return QualityCounts(
        processed=row.processed_total,
        first_pass_good=row.first_pass_good,
        rework_required=row.rework_required,
        first_pass_scrap=row.first_pass_scrap,
        rework_accepted=row.rework_accepted,
        rework_scrap=row.rework_scrap,
    )


def _standards(outputs, sessions, job=None) -> tuple[Standard, ...]:
    product_ids = {output.product_id for output in outputs}
    operation_ids = {output.operation_id for output in outputs}
    if job is not None:
        product_ids.add(str(job.product_id))
        operation_ids.add(str(job.operation_id))
    for session in sessions:
        product_ids.add(str(session.job.product_id))
        operation_ids.add(str(session.job.operation_id))
    if not product_ids:
        return ()
    rows = StandardVersion.objects.filter(
        product_id__in=product_ids, operation_id__in=operation_ids)
    return tuple(
        Standard(
            version_id=str(row.id),
            product_id=str(row.product_id),
            operation_id=str(row.operation_id),
            cycle_milliseconds=row.cycle_milliseconds,
            effective_from=row.effective_from,
            cell_id=None if row.cell_id is None else str(row.cell_id),
            staffing=row.staffing_arrangement,
        )
        for row in rows
    )


def _remaining_jobs(sessions, as_of) -> tuple[Remaining, ...]:
    seen = set()
    remaining = []
    for session in sessions:
        if session.job_id in seen:
            continue
        seen.add(session.job_id)
        state = JobState.objects.filter(job_id=session.job_id).first()
        if state is None:
            continue
        cell_id, staffing = _run_context(session.job, [session], as_of)
        remaining.append(Remaining(
            str(session.job.product_id), str(session.job.operation_id),
            max(0, state.current_planned_quantity - state.processed_total),
            cell_id, staffing,
        ))
    return tuple(remaining)


def _planned_quantity(sessions) -> int:
    seen = set()
    total = 0
    for session in sessions:
        if session.job_id in seen:
            continue
        seen.add(session.job_id)
        state = JobState.objects.filter(job_id=session.job_id).first()
        if state is not None:
            total += state.current_planned_quantity
    return total


def _run_context(job, sessions, as_of):
    cell_id = job.cell_id
    for session in sessions:
        if session.ended_at is None or session.state in ("ACTIVE", "PAUSED"):
            cell_id = session.cell_id or cell_id
            break
    else:
        if sessions and sessions[-1].cell_id:
            cell_id = sessions[-1].cell_id
    presence = _presence(sessions if sessions else [])
    staffing = _staffing(presence.get(job.id, []), as_of)
    return (None if cell_id is None else str(cell_id), staffing)


def _run_station(sessions):
    for session in sessions:
        if session.ended_at is None or session.state in ("ACTIVE", "PAUSED"):
            return session.station
    if sessions:
        return sessions[-1].station
    return None


def _future(station, as_of) -> tuple[Span, ...]:
    if station is None:
        return ()
    calendar = _calendar(station, as_of, as_of + _HORIZON)
    if calendar["status"] != "ok":
        return ()
    return calendar["spans"]


def _envelope(scope_name, station, job, bounds: Span, as_of, result) -> dict:
    body = to_public_dict(result)
    body["scope"] = scope_name
    body["workstation"] = None if station is None else {
        "id": str(station.id), "code": station.code, "name": station.name}
    body["job"] = None if job is None else {"id": str(job.id), "job_number": job.job_number}
    if job is not None:
        body["unit_of_measure"] = job.product.unit_of_measure
    body["interval"] = {"start": bounds.start.isoformat(), "end": bounds.end.isoformat()}
    body["as_of"] = as_of.isoformat()
    return body
