"""Load recorded rows and call the pure OEE engine.

Planned time comes only from the calendar read model. This module does not
store a period cache and it has no command that sets an OEE figure.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import timedelta
from fractions import Fraction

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
from apps.oee.quality_history import quality_window
from apps.oee.read_cache import memo, participation_for
from apps.quality.models import JobQuality
from apps.quality.projector import QUALITY_EVENTS, counts_of
from apps.standards.models import StandardVersion
from engines.oee import (
    QUALITY_DEFINITION,
    QUALITY_INVALID,
    Output,
    Pause,
    Remaining,
    Scope,
    Span,
    Standard,
    evaluate,
    official_oee,
    to_public_dict,
)
from engines.quality import Counts as QualityCounts
from engines.quality import (
    WindowQuantity,
    attribute_job_window,
    counts_for_definition,
    order_fulfillment_quantity,
    quality_record_problem,
)

_HORIZON = timedelta(days=14)
_PLANNED_KINDS = {KIND_PRODUCTION, KIND_OVERTIME}
_ONE = "ONE"
_TWO = "TWO_OR_MORE"
_NONE = "UNSTAFFED"
# Sessions either side of a window are also read: an idle gap is judged on its
# whole length, so it needs the sessions that bound it.
_SESSION_CONTEXT = timedelta(hours=16)


def workstation_period(station_id, start, end) -> dict:
    return workstation_parts(station_id, start, end)["public"]


def workstation_parts(station_id, start, end, scope=None, *, shift_target=False) -> dict:
    """The public OEE read plus the inputs a dashboard rollup needs.

    ``recorded_downtime_seconds`` is the recorded pause time inside the window.
    It is not the verified Availability loss. ``scope`` keeps only the jobs,
    sessions, and events for the selected product, family, or operation.
    """

    return station_read(station_id, start, end, scope).parts(
        start, end, shift_target=shift_target)


def station_read(station_id, start, end, scope=None) -> StationRead:
    """Rows of one workstation over a window, reusable for narrower windows in it."""

    return StationRead(station_id, start, end, scope)


class StationRead:
    """The recorded rows of one workstation over one window.

    Every row a narrower window needs is loaded once here and clipped in
    memory. An hourly trend over the same station therefore reads each session,
    pause, output, and quality event once instead of once per bucket. The
    engine is still called per window, so the figures are unchanged.
    """

    def __init__(self, station_id, start, end, scope=None):
        self.station = station_id if isinstance(station_id, Station) else _station(station_id)
        self.scope = scope
        self.start = start
        self.end = end
        self.as_of = timezone.now()
        self._sessions = None
        self._pauses = None
        self._processed = None
        self._standards = None
        self._states = None
        self._future = None
        self._history = None

    def parts(self, start, end, *, shift_target=False) -> dict:
        """The OEE read for ``start``..``end``, which must lie inside this window."""

        station = self.station
        as_of = self.as_of
        calendar = _calendar(station, start, end)
        sessions = self.sessions_between(start, end)
        spans = tuple(
            span for session in sessions
            if (span := _session_span(session, as_of, start, end)) is not None)
        pauses = _pauses(self.pauses_between(sessions), as_of)
        presence = _presence(sessions)
        outputs = self.outputs_between(start, end, presence)
        definition = _quality_definition_for_sessions(sessions)
        history = self.quality_history(start, end)
        quality, problems = _window_quality(
            station_id=station.id, job=None, start=start, end=end, scope=self.scope,
            definition=definition, history=history)
        standards = self.standards_between(outputs, sessions)
        states = self.states()
        remaining = _remaining_jobs(sessions, as_of, states)
        done = sum(row.quantity for row in outputs)
        planned_qty = _planned_quantity(sessions, states)
        future = self.future()
        # Idle gaps belong to the workstation, not to a product or operation, so a
        # scoped read (product, family, operation) leaves them out.
        idle = () if (self.scope is not None and self.scope.active) else idle_loss_pauses(
            station, start, end, as_of, session_rows=self.sessions())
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
            quality_definition=definition,
        ))
        result = _apply_quality_problems(result, problems)
        finished_quality, finished_problems = quality, problems
        finished_good_by_product = None
        if station.is_pull_step:
            job_ids = history.job_ids()
            events = history.events_for(job_ids)
            if not station.is_output_station:
                finished_events = [event for event in events if event.job.step_sequence is None]
            else:
                finished_events = events
            projections = history.projections(job_ids)
            if len(finished_events) != len(events):
                finished_quality, finished_problems = _charge_quality(
                    finished_events, station.id, start, end, definition, projections)
            by_product = {}
            for event in finished_events:
                if event.product_id:
                    by_product.setdefault(str(event.product_id), []).append(event)
            finished_good_by_product = {
                pid: order_fulfillment_quantity(
                    _charge_quality(rows, station.id, start, end, definition, projections)[0],
                    quality_definition=definition,
                )
                for pid, rows in by_product.items()
            }
        return {
            "public": _envelope(
                "workstation_period", station, None, Span(start, end), as_of, result),
            "result": result,
            "quality": quality,
            "finished_quality": finished_quality,
            "finished_problems": finished_problems,
            "quality_problems": problems,
            "finished_good_by_product": finished_good_by_product,
            "outputs": outputs,
            "flow_active": any(row.job.step_sequence is not None for row in sessions)
            or any(row.flow_step is not None for row in outputs),
            "recorded_downtime_seconds": _recorded_seconds(pauses, start, end),
            "idle_loss_seconds": _recorded_seconds(idle, start, end),
            "station": station,
            **({"shift_target": _shift_target(
                sessions, calendar, standards, presence, start, min(end, as_of), done,
            )} if shift_target else {}),
        }

    def sessions(self):
        """Sessions overlapping this window, and those that bound an idle gap in it."""

        if self._sessions is None:
            rows = (
                ProductionSession.objects.filter(station=self.station)
                .filter(started_at__lt=self.end + _SESSION_CONTEXT)
                .filter(Q(ended_at__isnull=True)
                        | Q(ended_at__gt=self.start - _SESSION_CONTEXT))
                .select_related("job", "job__quality_policy", "job__product")
            )
            self._sessions = list(rows)
            # Every job this window can touch, in one read, so a bucket that starts
            # later does not pay for the presence rows of a job it has just met.
            participation_for({session.job_id for session in self._sessions})
        return self._sessions

    def sessions_between(self, start, end):
        rows = [
            session for session in self.sessions()
            if session.started_at < end
            and (session.ended_at is None or session.ended_at > start)
        ]
        if self.scope is not None and self.scope.active:
            rows = [session for session in rows if self.scope.matches_job(session.job)]
        return rows

    def pauses(self):
        if self._pauses is None:
            self._pauses = list(
                PauseInterval.objects.filter(session__in=self.sessions())
                .select_related("reason"))
        return self._pauses

    def pauses_between(self, sessions):
        wanted = {session.id for session in sessions}
        return [row for row in self.pauses() if row.session_id in wanted]

    def processed(self):
        if self._processed is None:
            self._processed = list(_processed(
                station_id=self.station.id, start=self.start, end=self.end, scope=self.scope))
        return self._processed

    def outputs_between(self, start, end, presence):
        return _outputs(
            (event for event in self.processed() if start <= event.occurred_at < end),
            presence)

    def standards(self):
        if self._standards is None:
            self._standards = _standards(self.processed(), self.sessions(), station=self.station)
        return self._standards

    def standards_between(self, outputs, sessions):
        product_ids = {output.product_id for output in outputs}
        operation_ids = {output.operation_id for output in outputs}
        product_ids.update(str(session.job.product_id) for session in sessions)
        operation_ids.update(str(session.job.operation_id) for session in sessions)
        return tuple(
            row for row in self.standards()
            if row.product_id in product_ids and row.operation_id in operation_ids)

    def states(self):
        if self._states is None:
            job_ids = {session.job_id for session in self.sessions() if session.job_id}
            self._states = {
                row.job_id: row
                for row in JobState.objects.filter(job_id__in=job_ids)} if job_ids else {}
        return self._states

    def future(self):
        if self._future is None:
            self._future = _future(self.station, self.as_of)
        return self._future

    def quality_history(self, start, end):
        if self._history is None:
            self._history = quality_window(
                {self.station.id}, self.start, self.end, self.scope)
        return self._history.window(start, end, {self.station.id})


def cell_station_reads(stations, start, end, *, as_of):
    """Hydrate OEE reads for a shared cell window without per-station SQL."""

    reads = {station.pk: StationRead(station, start, end) for station in stations}
    if not reads:
        return reads
    sessions = list(
        ProductionSession.objects.filter(station_id__in=reads)
        .filter(started_at__lt=end + _SESSION_CONTEXT)
        .filter(Q(ended_at__isnull=True) | Q(ended_at__gt=start - _SESSION_CONTEXT))
        .select_related("job", "job__quality_policy", "job__product")
    )
    by_station = defaultdict(list)
    for session in sessions:
        by_station[session.station_id].append(session)
    pauses = defaultdict(list)
    for pause in PauseInterval.objects.filter(session__in=sessions).select_related("reason"):
        pauses[pause.session_id].append(pause)
    by_output = defaultdict(list)
    for event in _processed(start=start, end=end).filter(station_id__in=reads):
        by_output[event.station_id].append(event)
    jobs = {session.job_id: session.job for session in sessions}
    jobs.update({event.job_id: event.job for output in by_output.values() for event in output})
    states = {row.job_id: row for row in JobState.objects.filter(job_id__in=jobs)}
    participation_for(jobs)
    standards = list(StandardVersion.objects.filter(
        Q(station_id__in=reads) | Q(station_id__isnull=True),
        product_id__in={job.product_id for job in jobs.values()},
        operation_id__in={job.operation_id for job in jobs.values()},
    ))
    history = quality_window(reads, start, end)
    history.projections(history.job_ids())
    for station_id, read in reads.items():
        read.as_of = as_of
        read._sessions = by_station[station_id]
        read._pauses = [pause for row in read._sessions for pause in pauses[row.pk]]
        read._processed = by_output[station_id]
        read._states = states
        read._standards = _standard_rows(
            row for row in standards if row.station_id in {None, station_id})
        read._history = history
        # A shift snapshot needs neither per-station nor per-hour ETA forecasts.
        read._future = ()
    return reads


def _shift_target(sessions, calendar, standards, presence, start, end, done):
    from engines.oee import resolve_standard

    if calendar["status"] != "ok":
        return None
    target = Fraction()
    units = set()
    occupied = []
    for session in sessions:
        window = _session_span(session, end, start, end)
        if window is None:
            continue
        spans = _clip_to(calendar["spans"], [window])
        if not spans:
            continue
        if any(a.start < b.end and b.start < a.end for a in spans for b in occupied):
            return None
        occupied.extend(spans)
        job = session.job
        cell_id = session.cell_id or job.cell_id
        station_scope = str(session.station_id) if getattr(job, "step_sequence", None) else None
        operators = presence.get(job.id, [])
        relevant = tuple(row for row in standards if (
            row.product_id == str(job.product_id) and row.operation_id == str(job.operation_id)
        ))
        changes = {row.effective_from for row in relevant}
        changes.update(t for row in operators for t in (row.started_at, row.ended_at) if t)
        for span in spans:
            splits = sorted(t for t in changes if span.start < t < span.end)
            points = [span.start, *splits, span.end]
            for begin, finish in zip(points, points[1:], strict=False):
                standard = resolve_standard(
                    relevant, str(job.product_id), str(job.operation_id), begin,
                    cell_id=str(cell_id) if cell_id else None, staffing=_staffing(operators, begin),
                    station_id=station_scope)
                if standard is None:
                    return None
                target += Fraction(
                    (finish - begin) // timedelta(milliseconds=1), standard.cycle_milliseconds,
                )
        units.add(job.product.unit_of_measure)
    if len(units) != 1:
        return None
    return {"planned": int(target), "produced": done, "unit": units.pop()}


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
        quality, problems = _window_quality(
            station_id=None, job=job, start=window_start, end=window_end, scope=None,
            definition=job.quality_policy.version)
        planned_quantity = state.current_planned_quantity
        remaining = ()
    else:
        done = state.processed_total
        quality = _job_quality(job, state)
        problems = _problems_for_counts(job, quality)
        planned_quantity = state.current_planned_quantity
        cell_id, staffing = _run_context(job, sessions, as_of)
        fulfillment = order_fulfillment_quantity(
            quality, quality_definition=job.quality_policy.version)
        remaining_qty = max(0, planned_quantity - fulfillment)
        remaining = (Remaining(
            str(job.product_id), str(job.operation_id), remaining_qty, cell_id, staffing,
            str(job.station_id) if job.step_sequence is not None else None),)
    standards = _standards(outputs, sessions, job)
    if windowed:
        cell_id, staffing = _run_context(job, sessions, as_of)
        fulfillment = order_fulfillment_quantity(
            quality, quality_definition=job.quality_policy.version)
        remaining = (
            Remaining(
                str(job.product_id), str(job.operation_id),
                max(0, planned_quantity - fulfillment), cell_id, staffing,
                str(job.station_id) if job.step_sequence is not None else None),)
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
    result = _apply_quality_problems(result, problems)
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
    return memo(
        ("station", str(station_id)),
        lambda: _load_station(station_id),
    )


def _load_station(station_id):
    station = (
        Station.objects.select_related("site", "cell", "cell__department", "production_cell")
        .filter(pk=station_id).first()
    )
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
    return events.select_related("job").order_by("occurred_at", "id")


def _presence(sessions):
    return participation_for({session.job_id for session in sessions})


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
            flow_step=event.job.step_sequence if event.job_id else None,
            station_id=(str(event.station_id) if event.job_id
                        and event.job.step_sequence is not None else None),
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


def _window_quality(*, station_id, job, start, end, scope, definition, history=None):
    """Quality for the window, plus any job whose lifetime records cannot be used.

    Dispositions are walked in time order against units already processed, including
    units processed before ``start``. A scrap entry for earlier output does not by
    itself make this window's quality unavailable.

    ``history`` is the already-loaded quality history of the same window, when the
    caller has one; the figures are the same either way.
    """

    if history is not None:
        return _quality_from_history(history, station_id, start, end, definition)

    processed_q = Q(
        event_type=EventType.QUANTITY_RECORDED,
        quantity_category=QuantityCategory.PROCESSED,
        session_id__isnull=False,
        payload__actor_method=SERVICE_ACTOR,
    )
    recorded = ProductionEvent.objects.filter(occurred_at__lt=end).filter(
        processed_q | Q(event_type__in=QUALITY_EVENTS))
    if job is not None:
        recorded = recorded.filter(job_id=job.id)
    else:
        touched = ProductionEvent.objects.filter(
            station_id=station_id, occurred_at__gte=start, occurred_at__lt=end,
        ).filter(processed_q | Q(event_type__in=QUALITY_EVENTS))
        if scope is not None and scope.active:
            touched = scope.filter_events(touched)
        job_ids = list(touched.values_list("job_id", flat=True).distinct())
        if not job_ids:
            return QualityCounts(), []
        recorded = recorded.filter(job_id__in=job_ids)
    events = list(recorded.select_related("job", "job__quality_policy"))
    events.sort(key=_quality_event_key)
    projections = None
    return _charge_quality(events, station_id, start, end, definition, projections)


def _quality_from_history(window, station_id, start, end, definition):
    """The same charge, from a history that was read once for a wider window."""

    job_ids = window.job_ids()
    if not job_ids:
        return QualityCounts(), []
    return _charge_quality(
        window.events_for(job_ids), station_id, start, end, definition,
        projections=window.projections(job_ids))


def _charge_quality(events, station_id, start, end, definition, projections):
    by_job: dict = {}
    for event in events:
        in_window = start <= event.occurred_at < end
        if in_window and station_id is not None and event.station_id != station_id:
            continue
        if not event.quantity:
            continue
        by_job.setdefault(event.job_id, []).append((event, in_window))
    if not by_job:
        return QualityCounts(), []
    if projections is None:
        projections = {
            row.job_id: row for row in JobQuality.objects.filter(job_id__in=by_job)
        }
    slices = []
    problems = []
    for job_id, rows in by_job.items():
        job_row = rows[0][0].job
        quantities = tuple(
            WindowQuantity(
                kind=_quantity_kind(event),
                quantity=event.quantity,
                in_window=in_window,
                rework_completed=(event.payload or {}).get("quality_command") == "rework_completed",
            )
            for event, in_window in rows
        )
        slices.append((
            job_row.quality_policy.code,
            attribute_job_window(job_row.quality_policy.code, quantities),
        ))
        projection = projections.get(job_id)
        if projection is not None:
            problems.extend(_problems_for_counts(job_row, counts_of(projection)))
    return counts_for_definition(definition, tuple(slices)), problems


def _quality_event_key(event):
    processed = (
        event.event_type == EventType.QUANTITY_RECORDED
        and event.quantity_category == QuantityCategory.PROCESSED
    )
    return (event.occurred_at, 0 if processed else 1, event.pk)


def _quantity_kind(event) -> str:
    if (event.event_type == EventType.QUANTITY_RECORDED
            and event.quantity_category == QuantityCategory.PROCESSED):
        return "PROCESSED"
    return event.quantity_category


def _problems_for_counts(job, counts) -> list[str]:
    text = quality_record_problem(
        job.job_number, counts, policy_code=job.quality_policy.code)
    return [text] if text else []


def _apply_quality_problems(result, problems: list[str]):
    if not problems:
        return result
    quality = replace(
        result.quality,
        available=False,
        value=None,
        reason=QUALITY_INVALID,
        detail=" ".join(problems),
        final_yield=None,
    )
    return replace(
        result,
        quality=quality,
        oee=official_oee(result.availability, result.performance, quality),
    )


def job_order_fulfillment_good(job, state: JobState | None = None) -> int:
    state = state or job.state
    quality = _job_quality(job, state)
    return order_fulfillment_quantity(quality, quality_definition=job.quality_policy.version)


def _job_quality(job, state: JobState) -> QualityCounts:
    row = memo(("job_quality", str(job.id)),
               lambda: JobQuality.objects.filter(job_id=job.id).first())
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


def _standards(outputs, sessions, job=None, *, station=None) -> tuple[Standard, ...]:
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
    if job is not None and job.step_sequence is not None:
        rows = rows.filter(station_id=job.station_id)
    elif station is not None and station.production_cell_id:
        rows = rows.filter(Q(station_id=station.id) | Q(station_id__isnull=True))
    else:
        rows = rows.filter(station_id__isnull=True)
    return _standard_rows(rows)


def _standard_rows(rows):
    return tuple(
        Standard(
            version_id=str(row.id),
            product_id=str(row.product_id),
            operation_id=str(row.operation_id),
            cycle_milliseconds=row.cycle_milliseconds,
            effective_from=row.effective_from,
            cell_id=None if row.cell_id is None else str(row.cell_id),
            staffing=row.staffing_arrangement,
            station_id=str(row.station_id) if row.station_id else None,
        )
        for row in rows
    )


def _remaining_jobs(sessions, as_of, states=None) -> tuple[Remaining, ...]:
    seen = set()
    remaining = []
    for session in sessions:
        if session.job_id in seen:
            continue
        seen.add(session.job_id)
        state = _job_state(session.job_id, states)
        if state is None:
            continue
        cell_id, staffing = _run_context(session.job, [session], as_of)
        remaining.append(Remaining(
            str(session.job.product_id), str(session.job.operation_id),
            max(0, state.current_planned_quantity - state.processed_total),
            cell_id, staffing,
            str(session.station_id) if session.job.step_sequence is not None else None,
        ))
    return tuple(remaining)


def _planned_quantity(sessions, states=None) -> int:
    seen = set()
    total = 0
    for session in sessions:
        if session.job_id in seen:
            continue
        seen.add(session.job_id)
        state = _job_state(session.job_id, states)
        if state is not None:
            total += state.current_planned_quantity
    return total


def _job_state(job_id, states):
    if states is None:
        return JobState.objects.filter(job_id=job_id).first()
    return states.get(job_id)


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
