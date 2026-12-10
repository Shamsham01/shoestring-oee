"""Slice 2 schema on PostgreSQL: master data, projections, constraints and event ordering.

The round-trip tests drive the pure production engine, store its events with the
ordering metadata slice 3 will assign, write the resulting state into the projection
tables and read it back: proof that the schema holds the whole engine state contract
(docs/09 section 3.3). The mapping helpers here are test scaffolding, not the slice 3
services.
"""

import json
import uuid
from datetime import UTC, datetime

import pytest
from django.db import IntegrityError, connection, transaction

from apps.events.models import ProductionEvent
from apps.events.services import rebuild_projections, record_event
from apps.jobs import models as jm
from apps.jobs.limits import production_limits
from apps.jobs.models import (
    JobState,
    PauseInterval,
    ProductionJob,
    ProductionSession,
    WorkstationState,
)
from apps.masterdata import models as md
from engines import production as engine

AT = datetime(2026, 12, 9, 8, 0, tzinfo=UTC)


def key():
    return str(uuid.uuid4())


@pytest.fixture
def station(site):
    return md.Station.objects.create(site=site, code="ST1", name="Workstation 1")


@pytest.fixture
def station2(site):
    return md.Station.objects.create(site=site, code="ST2", name="Workstation 2")


@pytest.fixture
def job2(job):
    return ProductionJob.objects.create(site=job.site, job_number="J2", product=job.product,
                                        operation=job.operation, cell=job.cell,
                                        quantity_mode="SINGLE_UNIT", planned_quantity=2)


@pytest.fixture
def pause_reason(site):
    return md.ReasonCode.objects.create(site=site, kind="PAUSE", code="P-MAT",
                                        name="Waiting for material",
                                        classification="UNPLANNED_DOWNTIME",
                                        operator_selectable=True)


def violates(fn):
    with pytest.raises(IntegrityError), transaction.atomic():
        fn()


# --- Master data -------------------------------------------------------------------


def test_choices_match_the_engine():
    assert set(md.PauseClassification.values) == {c.value for c in engine.PauseClassification}
    assert set(jm.JobStatus.values) == {s.value for s in engine.JobStatus}
    assert set(jm.SessionState.values) == {s.value for s in engine.SessionState}
    assert set(jm.EndReason.values) == {r.value for r in engine.EndReason}
    assert set(jm.ClassificationStatus.values) == {c.value for c in engine.ClassificationStatus}
    assert set(ProductionJob.QuantityMode.values) == {m.value for m in engine.QuantityMode}
    from apps.events.models import EventType
    assert {t.value for t in engine.EventType} <= set(EventType.values)


def test_pause_reasons_need_a_valid_classification(site):
    violates(lambda: md.ReasonCode.objects.create(site=site, kind="PAUSE", code="P1", name="x"))
    violates(lambda: md.ReasonCode.objects.create(site=site, kind="PAUSE", code="P2", name="x",
                                                  classification="MADE_UP"))
    violates(lambda: md.ReasonCode.objects.create(site=site, kind="DOWNTIME", code="D1",
                                                  name="x", classification="TEMPORARY_PAUSE"))
    violates(lambda: md.ReasonCode.objects.create(site=site, kind="DOWNTIME", code="D2", name="x",
                                                  operator_selectable=True))
    violates(lambda: md.ReasonCode.objects.create(site=site, kind="SCRAP", code="S1", name="x",
                                                  operator_selectable=True))
    scrap = md.ReasonCode.objects.create(
        site=site, kind="SCRAP", code="S2", name="Damaged component", category="Material",
        operator_selectable=True, applies_to=["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    assert scrap.operator_selectable is True
    violates(lambda: md.ReasonCode.objects.create(site=site, kind="NOPE", code="N1", name="x"))
    reason = md.ReasonCode.objects.create(site=site, kind="PAUSE", code="P3", name="x",
                                          classification="TEMPORARY_PAUSE")
    assert reason.operator_selectable is False  # Decision 3: off until approved


def test_pause_and_downtime_reasons_may_share_a_code(site, pause_reason):
    md.ReasonCode.objects.create(site=site, kind="DOWNTIME", code="P-MAT", name="Material")
    violates(lambda: md.ReasonCode.objects.create(site=site, kind="PAUSE", code="P-MAT",
                                                  name="dup",
                                                  classification="TEMPORARY_PAUSE"))


def test_job_references_and_uniqueness(job, station):
    job.station = station
    job.save()
    violates(lambda: ProductionJob.objects.create(
        site=job.site, job_number="J1", product=job.product, operation=job.operation,
        quantity_mode="BATCH", planned_quantity=5))
    violates(lambda: ProductionJob.objects.create(
        site=job.site, job_number="J9", product=job.product, operation=job.operation,
        quantity_mode="BATCH", planned_quantity=0))
    violates(lambda: ProductionJob.objects.create(
        site=job.site, job_number="J10", product=job.product, operation=job.operation,
        quantity_mode="SOMETIMES", planned_quantity=1))
    with connection.cursor() as cursor:
        # Django creates foreign keys DEFERRABLE INITIALLY DEFERRED; check now.
        violates(lambda: cursor.execute(
            "SET CONSTRAINTS ALL IMMEDIATE;"
            " UPDATE jobs_productionjob SET station_id = %s WHERE id = %s",
            [uuid.uuid4(), job.pk]))
    with pytest.raises(Exception, match="protected"), transaction.atomic():
        station.delete()


def test_creation_key_is_unique_when_set(job):
    def create(number, creation_key):
        return ProductionJob.objects.create(
            site=job.site, job_number=number, product=job.product, operation=job.operation,
            quantity_mode="BATCH", planned_quantity=1, creation_key=creation_key)
    create("J5", None)
    create("J6", None)
    create("J7", "req-1")
    violates(lambda: create("J8", "req-1"))


def test_quantity_limits_come_from_settings(settings):
    assert production_limits() == engine.QuantityLimits()
    settings.PRODUCTION_MAX_QUANTITY_PER_ENTRY = 10
    settings.PRODUCTION_MAX_JOB_TOTAL = 25
    assert production_limits() == engine.QuantityLimits(max_per_entry=10, max_total=25)


# --- State rows always exist -------------------------------------------------------


def test_every_job_and_workstation_gets_a_state_row(job, station):
    state = JobState.objects.get(job=job)
    assert (state.status, state.current_planned_quantity, state.processed_total,
            state.current_session_id, state.last_event_id, state.last_event_at,
            state.last_job_sequence) == ("NOT_STARTED", 10, 0, None, None, None, 0)
    ws = WorkstationState.objects.get(station=station)
    assert (ws.current_session_id, ws.last_event_at, ws.last_station_sequence) == (None, None, 0)


def test_state_rows_are_created_for_bulk_and_raw_inserts(job, site):
    md.Station.objects.bulk_create([md.Station(site=site, code=f"B{i}", name="b")
                                    for i in range(3)])
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO masterdata_station (id, site_id, code, name, is_active, created_at,"
            " updated_at) VALUES (gen_random_uuid(), %s, 'RAW', 'raw', true, now(), now())",
            [site.pk])
    assert WorkstationState.objects.count() == md.Station.objects.count() == 4


def test_planned_quantity_follows_the_job_until_production_starts(job, event_fields):
    job.planned_quantity = 12
    job.save()
    assert JobState.objects.get(job=job).current_planned_quantity == 12
    record_event(idempotency_key=key(), **event_fields())
    job.refresh_from_db()
    assert job.plan_locked
    job.planned_quantity = 20
    violates(job.save)
    job.refresh_from_db()
    job.quantity_mode = "SINGLE_UNIT"
    violates(job.save)
    job.refresh_from_db()
    job.external_reference = "PO-1"  # other fields stay editable
    job.save()
    assert JobState.objects.get(job=job).current_planned_quantity == 12


def test_current_planned_quantity_must_equal_the_job_plan(job):
    state = JobState.objects.get(job=job)
    state.current_planned_quantity = job.planned_quantity
    state.save()
    state.current_planned_quantity = job.planned_quantity + 1
    with transaction.atomic():
        with pytest.raises(IntegrityError, match="current_planned_quantity"):
            state.save()
    state.refresh_from_db()
    assert state.current_planned_quantity == job.planned_quantity


# --- Projection constraints -------------------------------------------------------


def _event(job, station, **extra):
    fields = {"event_type": "JOB_STARTED", "occurred_at": AT, "source": "OPERATOR_UI",
              "site": job.site, "job": job, "station": station, "product": job.product,
              "operation": job.operation, "cell": job.cell}
    fields.update(extra)
    return record_event(idempotency_key=key(), **fields).event


def _session(job, station, event, **extra):
    values = {"job": job, "station": station, "cell": job.cell, "state": "ACTIVE",
              "started_at": AT, "started_event": event, "last_event": event,
              "last_event_at": AT}
    values.update(extra)
    return ProductionSession.objects.create(**values)


def test_one_current_session_per_workstation_and_per_job(job, job2, station, station2):
    first = _session(job, station, _event(job, station))
    violates(lambda: _session(job2, station, _event(job2, station)))
    violates(lambda: _session(job, station2, _event(job, station2)))
    violates(lambda: _session(job, station, _event(job, station), state="PAUSED"))
    first.state, first.ended_at, first.end_reason = "ENDED", AT, "SUSPENDED_MANUAL"
    first.save()
    _session(job2, station, _event(job2, station))
    _session(job, station2, _event(job, station2))


def test_session_end_fields_match_its_state(job, station):
    ev = _event(job, station)
    violates(lambda: _session(job, station, ev, state="ENDED"))
    violates(lambda: _session(job, station, ev, state="ENDED", ended_at=AT))
    violates(lambda: _session(job, station, ev, state="ACTIVE", ended_at=AT,
                              end_reason="COMPLETED"))
    violates(lambda: _session(job, station, ev, state="STOPPED"))
    violates(lambda: _session(job, station, ev, state="ENDED", end_reason="COMPLETED",
                              ended_at=datetime(2026, 12, 9, 7, tzinfo=UTC)))
    violates(lambda: _session(job, station, ev, last_event_at=datetime(2026, 12, 9, 7,
                                                                        tzinfo=UTC)))


def test_job_state_constraints(job, station):
    ev = _event(job, station)
    session = _session(job, station, ev)
    rows = JobState.objects.filter(job=job)

    def update(**values):
        violates(lambda: rows.update(**values))

    update(status="IN_PROGRESS")                      # no current session
    update(status="NOT_STARTED", current_session=session)
    update(status="SUSPENDED", last_event=ev, last_event_at=AT, last_job_sequence=1,
           current_session=session)
    update(status="SUSPENDED")                        # started job without last event
    update(last_event=ev)                             # last event fields must go together
    update(status="BROKEN")
    update(processed_total=-1)
    update(current_planned_quantity=0)
    update(status="COMPLETED", last_event=ev, last_event_at=AT, last_job_sequence=1,
           processed_total=1)                         # no completed_at
    update(completed_at=AT)                           # completed_at only when completed
    update(short_closed=True, short_close_reason="Material shortage")  # not completed
    complete = {"status": "COMPLETED", "completed_at": AT, "last_event": ev,
                "last_event_at": AT, "last_job_sequence": 2}
    update(**complete, processed_total=0)            # completed with nothing processed
    update(**complete, processed_total=3, short_closed=True)  # short close needs a reason
    update(**complete, processed_total=3, short_closed=True, short_close_reason="x",
           over_produced=True)
    rows.update(status="IN_PROGRESS", current_session=session, last_event=ev,
                last_event_at=AT, last_job_sequence=1, processed_total=11, over_produced=True)
    rows.update(**complete, current_session=None, short_closed=False)


def test_workstation_state_constraints(job, job2, station, station2):
    ev = _event(job, station)
    session = _session(job, station, ev)
    rows = WorkstationState.objects.filter(station=station)
    violates(lambda: rows.update(current_session=session))  # current session needs history
    violates(lambda: rows.update(last_event=ev))
    rows.update(current_session=session, last_event=ev, last_event_at=AT,
                last_station_sequence=1)
    violates(lambda: WorkstationState.objects.filter(station=station2).update(
        current_session=session, last_event=ev, last_event_at=AT, last_station_sequence=1))


def test_pause_interval_constraints(job, station, pause_reason):
    ev = _event(job, station)
    session = _session(job, station, ev, state="PAUSED")
    pause_event = _event(job, station, event_type="JOB_PAUSED")
    PauseInterval.objects.create(pause_event=pause_event, session=session, started_at=AT)
    second = _event(job, station, event_type="JOB_PAUSED")
    violates(lambda: PauseInterval.objects.create(pause_event=second, session=session,
                                                  started_at=AT))
    violates(lambda: PauseInterval.objects.create(pause_event=second, session=session,
                                                  started_at=AT, ended_at=AT,
                                                  reason=pause_reason))
    violates(lambda: PauseInterval.objects.create(pause_event=second, session=session,
                                                  started_at=AT, ended_at=AT,
                                                  classification="TEMPORARY_PAUSE"))
    violates(lambda: PauseInterval.objects.create(pause_event=second, session=session,
                                                  started_at=AT, ended_at=AT,
                                                  classification_status="VERIFIED"))
    reason_event = _event(job, station, event_type="PAUSE_REASON_SET", reason=pause_reason)
    PauseInterval.objects.create(pause_event=second, session=session, started_at=AT,
                                 ended_at=AT, reason=pause_reason, reason_event=reason_event,
                                 reason_set_at=AT, classification="UNPLANNED_DOWNTIME")


# --- Event ordering ---------------------------------------------------------------


def test_sequence_is_assigned_in_recording_order_even_with_identical_timestamps(event_fields):
    with transaction.atomic():
        events = [record_event(idempotency_key=key(), **event_fields()).event
                  for _ in range(5)]
    stored = list(ProductionEvent.objects.filter(id__in=[e.id for e in events]))
    assert len({e.occurred_at for e in stored}) == 1
    assert [e.id for e in stored] == [e.id for e in events]  # default ordering is sequence
    sequences = [e.sequence for e in events]
    assert sequences == sorted(sequences) and len(set(sequences)) == 5


def test_sequence_cannot_be_supplied_or_changed(event_fields):
    event = record_event(idempotency_key=key(), **event_fields()).event
    with connection.cursor() as cursor:
        cursor.execute("SELECT max(sequence) FROM events_productionevent")
        highest = cursor.fetchone()[0]
    for supplied in (highest + 1000, highest):
        violates(lambda supplied=supplied: ProductionEvent.objects.create(
            idempotency_key=key(), request_fingerprint="f", sequence=supplied,
            **{k: v for k, v in event_fields().items()}))
    violates(lambda: ProductionEvent.objects.filter(pk=event.pk).update(sequence=1))
    violates(lambda: ProductionEvent.objects.filter(pk=event.pk).update(job_sequence=1))


def test_ordering_metadata_constraints(job, station, station2):
    command = uuid.uuid4()
    session = uuid.uuid4()
    base = {"session_id": session, "command_id": command, "job_sequence": 1,
            "station_sequence": 1, "command_index": 1}
    _event(job, station, **base)

    def bad(**changes):
        violates(lambda: _event(job, station, **{**base, **changes}))

    bad(command_index=1, job_sequence=2, station_sequence=2)   # same command position
    bad(command_index=2, station_sequence=2)                   # job_sequence reused
    bad(command_index=2, job_sequence=2)                       # station_sequence reused
    bad(command_index=None, job_sequence=2, station_sequence=2)
    bad(command_index=0, job_sequence=2, station_sequence=2)
    bad(command_id=None, command_index=None, job_sequence=2, station_sequence=2)
    bad(job_sequence=None, command_index=2, station_sequence=2)
    bad(station_sequence=None, command_index=2, job_sequence=2)
    violates(lambda: _event(job, None, **{**base, "command_index": 2, "job_sequence": 2,
                                          "station_sequence": None}))
    # The same station_sequence is fine at another workstation.
    _event(job, station2, **{**base, "command_index": 2, "job_sequence": 2})
    # Events outside production sessions (Phase 2 style) need none of it.
    _event(job, station, session_id=None, command_id=None, command_index=None)


def test_rebuild_uses_sequence_not_occurred_at(event_fields):
    from apps.events import projections

    class Recorder:
        name = "recorder"

        def __init__(self):
            self.seen = []

        def reset(self):
            self.seen = []

        def apply(self, event):
            self.seen.append(event.id)

    recorder = Recorder()
    projections.register(recorder)
    try:
        later = record_event(idempotency_key=key(), **event_fields(
            occurred_at=datetime(2026, 12, 9, 12, tzinfo=UTC))).event
        tie = [record_event(idempotency_key=key(), **event_fields()).event for _ in range(3)]
        early = record_event(idempotency_key=key(), **event_fields(
            occurred_at=datetime(2026, 12, 9, 6, tzinfo=UTC))).event
        report = rebuild_projections()
        assert report.replayed == 5
        assert set(report.incompatible) == {str(later.id), *[str(e.id) for e in tie], str(early.id)}
        assert recorder.seen == [later.id, *[e.id for e in tie], early.id]
    finally:
        projections.unregister("recorder")


# --- Engine state contract round trip ----------------------------------------------


class Recorder:
    """Stores engine events with the ordering metadata slice 3 will assign."""

    def __init__(self, site, jobs, limits):
        self.site, self.jobs, self.limits = site, jobs, limits
        self.job_seq, self.station_seq = {}, {}

    def store(self, events):
        command = uuid.uuid4()
        stored = []
        with transaction.atomic():
            for index, e in enumerate(events, start=1):
                job = self.jobs[e.job_id]
                self.job_seq[e.job_id] = self.job_seq.get(e.job_id, 0) + 1
                self.station_seq[e.station_id] = self.station_seq.get(e.station_id, 0) + 1
                fields = {
                    "event_type": e.type.value, "occurred_at": e.occurred_at,
                    "source": "OPERATOR_UI", "site": self.site, "job": job,
                    "station_id": uuid.UUID(e.station_id), "product": job.product,
                    "operation": job.operation, "cell": job.cell,
                    "session_id": uuid.UUID(e.session_id),
                    "payload": json.loads(json.dumps(dict(e.payload), default=str)),
                    "command_id": command, "command_index": index,
                    "job_sequence": self.job_seq[e.job_id],
                    "station_sequence": self.station_seq[e.station_id],
                }
                if e.quantity is not None:
                    fields.update(quantity=e.quantity, quantity_category="PROCESSED")
                if e.reason_id is not None:
                    fields["reason_id"] = uuid.UUID(e.reason_id)
                if e.event_id is not None:
                    fields["id"] = uuid.UUID(e.event_id)
                stored.append(record_event(idempotency_key=f"{command}:{index}",
                                           **fields).event)
        return stored


def base_state(jobs, stations):
    """Rebuild starting point: master data only (docs/09 section 3.3)."""
    return engine.ProductionState(
        jobs={str(j.pk): engine.Job(str(j.pk), engine.QuantityMode(j.quantity_mode),
                                    j.planned_quantity) for j in jobs},
        workstations={str(s.pk): engine.Workstation(str(s.pk)) for s in stations})


def to_engine_event(ev):
    return engine.Event(
        engine.EventType(ev.event_type), ev.occurred_at, str(ev.job_id), str(ev.station_id),
        str(ev.session_id), ev.payload, ev.quantity,
        str(ev.reason_id) if ev.reason_id else None,
        str(ev.id) if ev.event_type == "JOB_PAUSED" else None)


def persist(state, stored_events):
    """Write engine state into the projection tables (what the slice 3 projector does)."""
    by_session = {}
    for ev in stored_events:
        by_session.setdefault(str(ev.session_id), []).append(ev)
    last_by_job, last_by_station = {}, {}
    for ev in stored_events:
        last_by_job[str(ev.job_id)] = ev
        last_by_station[str(ev.station_id)] = ev
    for sid, s in state.sessions.items():
        events = by_session[sid]
        started = next(e for e in events if e.event_type == "JOB_STARTED")
        ProductionSession.objects.update_or_create(id=uuid.UUID(sid), defaults={
            "job_id": uuid.UUID(s.job_id), "station_id": uuid.UUID(s.station_id),
            "state": s.state.value, "started_at": s.started_at, "ended_at": s.ended_at,
            "end_reason": s.end_reason.value if s.end_reason else "",
            "started_event": started, "last_event": events[-1],
            "last_event_at": s.last_event_at})
        for p in s.pauses:
            reason_event = next((e for e in events if e.event_type == "PAUSE_REASON_SET"
                                 and e.payload["pause_event_id"] == p.pause_event_id), None)
            PauseInterval.objects.update_or_create(pause_event_id=uuid.UUID(p.pause_event_id),
                                                   defaults={
                "session_id": uuid.UUID(sid), "started_at": p.started_at,
                "ended_at": p.ended_at,
                "reason_id": uuid.UUID(p.reason_id) if p.reason_id else None,
                "classification": p.classification.value,
                "classification_status": p.classification_status.value,
                "reason_event": reason_event,
                "reason_set_at": reason_event.occurred_at if reason_event else None})
    for jid, j in state.jobs.items():
        last = last_by_job.get(jid)
        completed = next((e for e in reversed(stored_events) if str(e.job_id) == jid
                          and e.event_type == "JOB_COMPLETED"), None)
        first = next((e for e in stored_events if str(e.job_id) == jid
                      and e.event_type == "JOB_STARTED"), None)
        JobState.objects.filter(job_id=uuid.UUID(jid)).update(
            status=j.status.value, processed_total=j.processed_total,
            current_session_id=uuid.UUID(j.current_session_id) if j.current_session_id
            else None,
            first_started_at=first.occurred_at if first else None,
            completed_at=completed.occurred_at if completed else None,
            last_event=last, last_event_at=j.last_event_at,
            last_job_sequence=last.job_sequence if last else 0,
            short_closed=j.short_closed, short_close_reason=j.short_close_reason,
            over_produced=j.over_produced)
    for wid, w in state.workstations.items():
        last = last_by_station.get(wid)
        WorkstationState.objects.filter(station_id=uuid.UUID(wid)).update(
            current_session_id=uuid.UUID(w.current_session_id) if w.current_session_id
            else None,
            last_event=last, last_event_at=w.last_event_at,
            last_station_sequence=last.station_sequence if last else 0)


def load(job_ids, station_ids):
    """Read engine state back from the projection tables (what slice 3 will do under locks)."""
    jobs, sessions, workstations = {}, {}, {}
    for row in JobState.objects.filter(job_id__in=job_ids).select_related("job"):
        jobs[str(row.job_id)] = engine.Job(
            str(row.job_id), engine.QuantityMode(row.job.quantity_mode),
            row.current_planned_quantity, engine.JobStatus(row.status), row.processed_total,
            str(row.current_session_id) if row.current_session_id else None,
            row.last_event_at, row.short_closed, row.short_close_reason, row.over_produced)
    for row in WorkstationState.objects.filter(station_id__in=station_ids):
        workstations[str(row.station_id)] = engine.Workstation(
            str(row.station_id),
            str(row.current_session_id) if row.current_session_id else None,
            row.last_event_at)
    for row in ProductionSession.objects.filter(job_id__in=job_ids):
        pauses = tuple(
            engine.PauseRecord(str(p.pause_event_id), p.started_at, p.ended_at,
                               str(p.reason_id) if p.reason_id else None,
                               engine.PauseClassification(p.classification),
                               engine.ClassificationStatus(p.classification_status))
            for p in PauseInterval.objects.filter(session=row).order_by("started_at",
                                                                        "pause_event__sequence"))
        sessions[str(row.id)] = engine.Session(
            str(row.id), str(row.job_id), str(row.station_id), engine.SessionState(row.state),
            row.started_at, row.last_event_at, pauses, row.ended_at,
            engine.EndReason(row.end_reason) if row.end_reason else None)
    return engine.ProductionState(jobs=jobs, sessions=sessions, workstations=workstations)


@pytest.fixture
def scenario(job, job2, station, pause_reason):
    """A full engine run in which every command happens at the same instant."""
    recorder = Recorder(job.site, {str(job.pk): job, str(job2.pk): job2}, production_limits())
    state = base_state([job, job2], [station])
    a, b, s = str(job.pk), str(job2.pk), str(station.pk)
    sa, sb, sa2 = (str(uuid.uuid4()) for _ in range(3))
    p1, p2 = str(uuid.uuid4()), str(uuid.uuid4())
    commands = [
        engine.Start(a, s, sa, AT),
        engine.Pause(sa, p1, AT),
        engine.SetPauseReason(sa, p1, str(pause_reason.pk),
                              engine.PauseClassification.UNPLANNED_DOWNTIME, AT),
        engine.Resume(sa, AT),
        engine.RecordQuantity(sa, engine.QuantityEntry(engine.QuantityMethod.ADDITIONAL, 3), AT),
        engine.Start(b, s, sb, AT),                       # switch: two events, one command
        engine.Complete(sb, AT, final_quantity=engine.QuantityEntry(
            engine.QuantityMethod.CUMULATIVE, 2)),        # quantity + completion
        engine.Start(a, s, sa2, AT),
        engine.RecordQuantity(sa2, engine.QuantityEntry(engine.QuantityMethod.CUMULATIVE, 11),
                              AT, confirm_over_production=True),
        engine.Pause(sa2, p2, AT),
    ]
    stored = []
    for command in commands:
        events, state = engine.execute(state, command, recorder.limits)
        stored += recorder.store(events)
    return {"state": state, "stored": stored, "jobs": [job, job2], "stations": [station],
            "a": a, "sa2": sa2}


def test_engine_events_replay_from_the_database_in_sequence_order(scenario):
    stored = list(ProductionEvent.objects.order_by("sequence"))
    assert [e.id for e in stored] == [e.id for e in scenario["stored"]]
    assert {e.occurred_at for e in stored} == {AT}  # timestamps cannot order these
    rebuilt = engine.replay(base_state(scenario["jobs"], scenario["stations"]),
                            [to_engine_event(e) for e in stored])
    assert rebuilt == scenario["state"]
    # Per-job and per-workstation counters are gap-free and agree with sequence.
    for field, owner in (("job_sequence", "job_id"), ("station_sequence", "station_id")):
        per_owner = {}
        for e in stored:
            per_owner.setdefault(getattr(e, owner), []).append(getattr(e, field))
        for numbers in per_owner.values():
            assert numbers == list(range(1, len(numbers) + 1))


def test_one_commands_events_share_a_timestamp_and_are_ordered_by_index(scenario):
    stored = list(ProductionEvent.objects.order_by("sequence"))
    for event_type, expected in (("SESSION_SUSPENDED", ["SESSION_SUSPENDED", "JOB_STARTED"]),
                                 ("JOB_COMPLETED", ["QUANTITY_RECORDED", "JOB_COMPLETED"])):
        command_id = next(e.command_id for e in stored if e.event_type == event_type)
        events = [e for e in stored if e.command_id == command_id]
        assert [e.event_type for e in events] == expected
        assert [e.command_index for e in events] == [1, 2]
        assert len({e.occurred_at for e in events}) == 1
        assert events[0].sequence < events[1].sequence


def test_identically_timed_events_out_of_order_give_a_different_state(scenario):
    stored = list(ProductionEvent.objects.order_by("sequence"))
    i = next(n for n, e in enumerate(stored) if e.event_type == "JOB_PAUSED")
    assert stored[i + 1].event_type == "PAUSE_REASON_SET"
    assert stored[i].occurred_at == stored[i + 1].occurred_at
    swapped = stored[:i] + [stored[i + 1], stored[i]] + stored[i + 2:]
    base = base_state(scenario["jobs"], scenario["stations"])
    assert engine.replay(base, [to_engine_event(e) for e in swapped]) != scenario["state"]


def test_projection_tables_hold_the_engine_state_contract(scenario):
    persist(scenario["state"], scenario["stored"])
    job_ids = [j.pk for j in scenario["jobs"]]
    station_ids = [s.pk for s in scenario["stations"]]
    loaded = load(job_ids, station_ids)
    assert loaded == scenario["state"]
    # The engine decides the same with the loaded state as with its own state.
    resume = engine.Resume(scenario["sa2"], AT)
    assert engine.decide(loaded, resume) == engine.decide(scenario["state"], resume)
    # And the sequence counters on the state rows match the last events.
    a = JobState.objects.get(job_id=uuid.UUID(scenario["a"]))
    assert a.last_job_sequence == ProductionEvent.objects.filter(
        job_id=a.job_id).order_by("-sequence").first().job_sequence
    assert a.status == "IN_PROGRESS" and a.over_produced and a.processed_total == 11


def test_missing_state_rows_are_detected_not_read_as_idle(scenario):
    persist(scenario["state"], scenario["stored"])
    station_ids = [s.pk for s in scenario["stations"]]
    job_ids = [j.pk for j in scenario["jobs"]]
    WorkstationState.objects.filter(station_id__in=station_ids).delete()
    loaded = load(job_ids, station_ids)
    with pytest.raises(engine.InvalidEngineState):
        engine.decide(loaded, engine.Resume(scenario["sa2"], AT))


@pytest.mark.django_db(transaction=True)
def test_events_stay_immutable_including_ordering_columns(event_fields):
    event = record_event(idempotency_key=key(), **event_fields(
        session_id=None)).event
    for column, value in (("sequence", 999_999), ("command_id", uuid.uuid4()),
                          ("session_id", uuid.uuid4())):
        with pytest.raises(IntegrityError, match="append-only"), transaction.atomic():
            ProductionEvent.objects.filter(pk=event.pk).update(**{column: value})
    with pytest.raises(IntegrityError, match="append-only"), transaction.atomic():
        ProductionEvent.objects.filter(pk=event.pk).delete()
    assert ProductionEvent.objects.get(pk=event.pk).sequence == event.sequence
