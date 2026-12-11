"""Jobs projector: fold production events into the engine state tables.

The pure engine is the only state machine. This module loads the rows it needs,
calls ``evolve``, and writes the result back. Replay is always in ``sequence``
order. ``sequence`` is not a reporting watermark; extraction stays on ``txid``.

Only events written by the command service are folded. They carry
``payload.actor_method``. Events without it (Phase 2 rows, and tests that insert
the envelope directly) are left for the command service to refuse, because a
``NOT_STARTED`` row must not be read as "no events" and those rows do not contain
enough to rebuild a session.
"""

from __future__ import annotations

import uuid

from django.db.models import Q

from apps.events.models import EventType, ProductionEvent
from apps.jobs.models import (
    JobState,
    JobStatus,
    PauseInterval,
    ProductionSession,
    WorkstationState,
)
from engines import production as engine

SERVICE_ACTOR = "SESSION_LOGIN"
PROJECTOR_NAME = "jobs"


class ProjectionInconsistent(Exception):
    """The event history cannot be folded into the projection tables.

    ``job``, ``station``, ``expected`` and ``found`` are for the server log.
    ``str(self)`` stays the plain message the API returns. It does not include
    those values.
    """

    def __init__(self, message, *, job=None, station=None, expected=None, found=None):
        super().__init__(message)
        self.job = job
        self.station = station
        self.expected = expected
        self.found = found


class JobsProjector:
    name = PROJECTOR_NAME

    def reset(self) -> None:
        """Return every projection row to master data. Events are not touched."""
        job_ids = list(JobState.objects.values_list("job_id", flat=True))
        station_ids = list(WorkstationState.objects.values_list("station_id", flat=True))
        reset_locked(job_ids, station_ids)

    def apply(self, event) -> None:
        # A plan revision has no session, so it is not a production fold. It still
        # moves the current plan, and a rebuild must do the same. The original
        # planned_quantity column is not written.
        if event.event_type == EventType.PLAN_REVISED:
            _apply_plan_revision(event)
            return
        if not is_service_event(event):
            return
        if event.job_sequence is None or event.station_sequence is None:
            raise ProjectionInconsistent(
                "A production event is missing its job or workstation sequence.")
        try:
            job_state = JobState.objects.select_related("job").get(job_id=event.job_id)
            station_state = WorkstationState.objects.get(station_id=event.station_id)
        except (JobState.DoesNotExist, WorkstationState.DoesNotExist) as exc:
            raise ProjectionInconsistent(
                "A production event refers to a job or workstation with no state row.") from exc
        if event.job_sequence != job_state.last_job_sequence + 1:
            raise ProjectionInconsistent(
                "The job's event history is not contiguous.",
                job=str(event.job_id), expected=job_state.last_job_sequence + 1,
                found=event.job_sequence)
        if event.station_sequence != station_state.last_station_sequence + 1:
            raise ProjectionInconsistent(
                "The workstation's event history is not contiguous.",
                station=str(event.station_id),
                expected=station_state.last_station_sequence + 1,
                found=event.station_sequence)
        state = _load_for_event(job_state, station_state, event)
        try:
            state = engine.evolve(state, _to_engine_event(event))
        except (KeyError, engine.Rejected) as exc:
            raise ProjectionInconsistent(
                "The event history does not match the production state machine.") from exc
        _write(state, event, job_state)


def authorised_job_plan(job) -> int:
    """The original plan, or the latest PLAN_REVISED payload. Events are not rewritten."""
    payload = (ProductionEvent.objects.filter(job_id=job.pk, event_type=EventType.PLAN_REVISED)
               .order_by("-sequence").values_list("payload", flat=True).first())
    if payload is None:
        return job.planned_quantity
    quantity = payload.get("planned_quantity") if isinstance(payload, dict) else None
    if type(quantity) is not int or quantity < 1:
        raise ProjectionInconsistent("A plan revision does not name a whole-number plan.")
    return quantity


def _apply_plan_revision(event) -> None:
    if event.job_id is None:
        raise ProjectionInconsistent("A plan revision names a job.")
    try:
        row = JobState.objects.select_related("job").get(job_id=event.job_id)
    except JobState.DoesNotExist as exc:
        raise ProjectionInconsistent(
            "A plan revision refers to a job with no state row.") from exc
    plan = authorised_job_plan(row.job)
    if row.current_planned_quantity != plan:
        row.current_planned_quantity = plan
        row.save(update_fields=["current_planned_quantity"])


def is_service_event(event) -> bool:
    payload = event.payload or {}
    return payload.get("actor_method") == SERVICE_ACTOR and event.session_id is not None


def classify_event(event) -> str:
    """How a rebuild should report this event. It does not invent a session.

    ``folded`` is a command-service event. ``incompatible`` is an engine event
    without ``actor_method`` and a session (Phase 2 history, or a row inserted
    past the service). ``skipped`` is not an engine production event. None of
    these labels rewrite the event.
    """
    if is_service_event(event):
        return "folded"
    if event.event_type in {item.value for item in engine.EventType}:
        return "incompatible"
    return "skipped"


def service_events_for(job_ids, station_ids):
    # A session is what makes an event part of the production fold. Quality
    # events carry the same actor method and no session, so they must not make
    # a workstation look like it has production history that was never folded.
    return ProductionEvent.objects.filter(
        Q(job_id__in=job_ids) | Q(station_id__in=station_ids),
        payload__actor_method=SERVICE_ACTOR,
        session_id__isnull=False,
    )


def bare_production_events(job_ids, station_ids):
    """Engine event types that the projector cannot rebuild.

    A missing ``actor_method`` counts. JSON exclusion treats a missing key as
    unknown, which would hide the Phase 2 rows this check exists to catch.
    """
    return ProductionEvent.objects.filter(
        Q(job_id__in=job_ids) | Q(station_id__in=station_ids),
        event_type__in=[item.value for item in engine.EventType],
    ).filter(Q(payload__actor_method__isnull=True) | ~Q(payload__actor_method=SERVICE_ACTOR))


def projection_is_stale(job_ids, station_ids) -> bool:
    """True when service events exist and the projection has not folded them.

    The upgrade backfill leaves exactly this shape: events in the store, and a
    ``NOT_STARTED`` / idle state row with no last event.
    """
    for job_id in job_ids:
        if not service_events_for([job_id], []).exists():
            continue
        if not JobState.objects.filter(job_id=job_id, last_event__isnull=False).exists():
            return True
    for station_id in station_ids:
        if not service_events_for([], [station_id]).exists():
            continue
        if not WorkstationState.objects.filter(
                station_id=station_id, last_event__isnull=False).exists():
            return True
    return False


def involved_ids(job_ids, station_ids):
    """Jobs and workstations a rebuild of this set would also have to lock."""
    events = ProductionEvent.objects.filter(
        Q(job_id__in=job_ids) | Q(station_id__in=station_ids))
    jobs = {job for job in events.values_list("job_id", flat=True) if job}
    stations = {station for station in events.values_list("station_id", flat=True) if station}
    jobs.update(ProductionSession.objects.filter(station_id__in=station_ids)
                .values_list("job_id", flat=True))
    stations.update(ProductionSession.objects.filter(job_id__in=job_ids)
                    .values_list("station_id", flat=True))
    return jobs, stations


def rebuild_locked(job_ids, station_ids) -> int:
    """Rebuild the locked jobs and workstations from their service events.

    Caller holds the row locks. Events stay immutable. Returns the number folded.
    """
    reset_locked(list(job_ids), list(station_ids))
    events = list(service_events_for(job_ids, station_ids).order_by("sequence"))
    for event in events:
        jobs_projector.apply(event)
    return len(events)


def reset_locked(job_ids, station_ids) -> None:
    """Clear projection rows for these jobs and workstations. Events stay."""
    if not job_ids and not station_ids:
        return
    sessions = ProductionSession.objects.filter(
        Q(job_id__in=job_ids) | Q(station_id__in=station_ids))
    session_ids = list(sessions.values_list("id", flat=True))
    WorkstationState.objects.filter(
        Q(station_id__in=station_ids) | Q(current_session_id__in=session_ids)
    ).update(current_session=None, last_event=None, last_event_at=None, last_station_sequence=0)
    for row in JobState.objects.filter(job_id__in=job_ids).select_related("job"):
        row.status = JobStatus.NOT_STARTED
        row.current_planned_quantity = authorised_job_plan(row.job)
        row.processed_total = 0
        row.current_session = None
        row.first_started_at = None
        row.completed_at = None
        row.last_event = None
        row.last_event_at = None
        row.last_job_sequence = 0
        row.short_closed = False
        row.short_close_reason = ""
        row.over_produced = False
        row.save()
    PauseInterval.objects.filter(session_id__in=session_ids).delete()
    ProductionSession.objects.filter(id__in=session_ids).delete()


def _load_for_event(job_state, station_state, event) -> engine.ProductionState:
    job = _job_record(job_state)
    workstation = _workstation_record(station_state)
    sessions = {}
    if event.event_type != engine.EventType.JOB_STARTED:
        session = _session_record(event.session_id)
        if session.job_id != str(event.job_id) or session.station_id != str(event.station_id):
            raise ProjectionInconsistent(
                "The event's job or workstation does not match its session.")
        sessions[session.id] = session
    elif station_state.current_session_id is not None:
        sessions[str(station_state.current_session_id)] = _session_record(
            station_state.current_session_id)
    return engine.ProductionState(
        jobs={job.id: job}, sessions=sessions, workstations={workstation.id: workstation})


def _job_record(row: JobState) -> engine.Job:
    return engine.Job(
        str(row.job_id), engine.QuantityMode(row.job.quantity_mode),
        row.current_planned_quantity, engine.JobStatus(row.status), row.processed_total,
        str(row.current_session_id) if row.current_session_id else None,
        row.last_event_at, row.short_closed, row.short_close_reason, row.over_produced)


def _workstation_record(row: WorkstationState) -> engine.Workstation:
    return engine.Workstation(
        str(row.station_id),
        str(row.current_session_id) if row.current_session_id else None,
        row.last_event_at)


def _session_record(session_id) -> engine.Session:
    try:
        row = ProductionSession.objects.get(pk=session_id)
    except ProductionSession.DoesNotExist as exc:
        raise ProjectionInconsistent("The event's session is not in the projection.") from exc
    pauses = tuple(
        engine.PauseRecord(
            str(pause.pause_event_id), pause.started_at, pause.ended_at,
            str(pause.reason_id) if pause.reason_id else None,
            engine.PauseClassification(pause.classification),
            engine.ClassificationStatus(pause.classification_status))
        for pause in row.pauses.order_by("started_at", "pause_event__sequence"))
    return engine.Session(
        str(row.id), str(row.job_id), str(row.station_id), engine.SessionState(row.state),
        row.started_at, row.last_event_at, pauses, row.ended_at,
        engine.EndReason(row.end_reason) if row.end_reason else None)


def _to_engine_event(event) -> engine.Event:
    return engine.Event(
        engine.EventType(event.event_type), event.occurred_at, str(event.job_id),
        str(event.station_id), str(event.session_id), event.payload or {}, event.quantity,
        str(event.reason_id) if event.reason_id else None,
        str(event.id) if event.event_type == engine.EventType.JOB_PAUSED else None)


def _write(state: engine.ProductionState, event, job_state: JobState) -> None:
    job = state.jobs[str(event.job_id)]
    workstation = state.workstations[str(event.station_id)]
    session = state.sessions[str(event.session_id)]
    started = event if event.event_type == engine.EventType.JOB_STARTED else (
        ProductionEvent.objects.get(session_id=event.session_id,
                                    event_type=engine.EventType.JOB_STARTED))
    session_uuid = uuid.UUID(str(event.session_id))
    row, created = ProductionSession.objects.update_or_create(
        id=session_uuid,
        defaults={
            "job_id": event.job_id,
            "station_id": event.station_id,
            "cell_id": event.cell_id,
            "state": session.state.value,
            "started_at": session.started_at,
            "ended_at": session.ended_at,
            "end_reason": session.end_reason.value if session.end_reason else "",
            "started_event": started,
            "last_event": event,
            "last_event_at": session.last_event_at,
        })
    if created and started.recorded_by_id:
        row.started_by_id = started.recorded_by_id
        row.save(update_fields=["started_by"])
    for pause in session.pauses:
        reason_event = None
        if pause.reason_id is not None:
            reason_event = ProductionEvent.objects.filter(
                session_id=event.session_id, event_type=engine.EventType.PAUSE_REASON_SET,
                payload__pause_event_id=str(pause.pause_event_id)).order_by("sequence").first()
        PauseInterval.objects.update_or_create(
            pause_event_id=uuid.UUID(str(pause.pause_event_id)),
            defaults={
                "session_id": session_uuid,
                "started_at": pause.started_at,
                "ended_at": pause.ended_at,
                "reason_id": pause.reason_id,
                "classification": pause.classification.value,
                "classification_status": pause.classification_status.value,
                "reason_event": reason_event,
                "reason_set_at": reason_event.occurred_at if reason_event else None,
                "reason_set_by_id": reason_event.recorded_by_id if reason_event else None,
            })
    first_started = job_state.first_started_at
    if event.event_type == engine.EventType.JOB_STARTED and first_started is None:
        first_started = event.occurred_at
    if job.status is engine.JobStatus.COMPLETED:
        completed_at = job_state.completed_at or event.occurred_at
    else:
        completed_at = None
    JobState.objects.filter(job_id=event.job_id).update(
        status=job.status.value,
        processed_total=job.processed_total,
        current_session_id=(uuid.UUID(job.current_session_id) if job.current_session_id
                            else None),
        first_started_at=first_started,
        completed_at=completed_at,
        last_event=event,
        last_event_at=job.last_event_at,
        last_job_sequence=event.job_sequence,
        short_closed=job.short_closed,
        short_close_reason=job.short_close_reason,
        over_produced=job.over_produced)
    WorkstationState.objects.filter(station_id=event.station_id).update(
        current_session_id=(uuid.UUID(workstation.current_session_id)
                            if workstation.current_session_id else None),
        last_event=event,
        last_event_at=workstation.last_event_at,
        last_station_sequence=event.station_sequence)


def engine_state(job_states, station_states, extra_session_id=None) -> engine.ProductionState:
    """The engine state for the locked rows, including every current session they name.

    ``extra_session_id`` is the session a command addressed. It is loaded even when
    it has ended, so the engine can reject it instead of the service calling a
    session that exists "unknown".
    """
    for row in (*job_states, *station_states):
        row.refresh_from_db()
    session_ids = set()
    for row in job_states:
        if row.current_session_id:
            session_ids.add(row.current_session_id)
    for row in station_states:
        if row.current_session_id:
            session_ids.add(row.current_session_id)
    if extra_session_id is not None:
        session_ids.add(extra_session_id)
    sessions = {str(session_id): _session_record(session_id) for session_id in session_ids}
    jobs = {}
    for row in job_states:
        record = _job_record(row)
        jobs[record.id] = record
    workstations = {}
    for row in station_states:
        record = _workstation_record(row)
        workstations[record.id] = record
    return engine.ProductionState(jobs=jobs, sessions=sessions, workstations=workstations)


jobs_projector = JobsProjector()
