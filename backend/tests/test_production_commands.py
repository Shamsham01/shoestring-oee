"""Command services and the jobs projector, on PostgreSQL.

Concurrency cases use separate connections. Sequential tests are not a substitute
for them.
"""

import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from datetime import time as wall_time

import pytest
from django.contrib.auth.models import Group
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError, close_old_connections, connection, transaction

from apps.calendar.models import CalendarAssignment, Shift
from apps.core.errors import ApiError
from apps.events.models import ProductionEvent
from apps.events.services import IdempotencyConflict, rebuild_projections, record_event
from apps.jobs import services
from apps.jobs.actor import Actor
from apps.jobs.models import JobState, PauseInterval, ProductionSession, WorkstationState
from apps.jobs.projector import JobsProjector
from apps.jobs.services import (
    complete_job,
    create_job,
    pause_job,
    record_quantity,
    resume_job,
    set_pause_reason,
    start_job,
)
from apps.masterdata.models import ReasonCode, Station
from shoestring_oee.settings import job_creation_roles

NOW = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)


def key():
    return uuid.uuid4().hex  # 32 characters, inside the 8–120 limit


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-A", name="Workstation A")


@pytest.fixture
def station_b(site):
    return Station.objects.create(site=site, code="ST-B", name="Workstation B")


@pytest.fixture
def pause_reason(site):
    return ReasonCode.objects.create(
        site=site, code="P-FLT", name="Fault", kind=ReasonCode.Kind.PAUSE,
        classification="UNPLANNED_DOWNTIME", operator_selectable=True)


@pytest.fixture
def hidden_reason(site):
    return ReasonCode.objects.create(
        site=site, code="P-MTG", name="Meeting", kind=ReasonCode.Kind.PAUSE,
        classification="PLANNED_NON_PRODUCTION", operator_selectable=False)


@pytest.fixture
def supervisor(make_user):
    return Actor(make_user("supervisor-1", "supervisor"))


@pytest.fixture
def operator(make_user):
    return Actor(make_user("operator-1", "operator"))


@pytest.fixture
def other_operator(make_user):
    return Actor(make_user("operator-2", "operator"))


def test_job_creation_roles_allow_an_operator_and_reject_other_roles():
    # Decision 11 (11 Dec 2026): operators may create jobs. The permitted set
    # is still a code change; reporting cannot be added through the environment.
    assert job_creation_roles("operator,supervisor") == ("operator", "supervisor")
    assert job_creation_roles("operator,supervisor,administrator") == (
        "operator", "supervisor", "administrator")
    with pytest.raises(ImproperlyConfigured):
        job_creation_roles("reporting")
    with pytest.raises(ImproperlyConfigured):
        job_creation_roles("operator,reporting")
    assert job_creation_roles("administrator") == ("administrator",)


@pytest.mark.django_db
def test_supervisor_and_operator_can_create_a_job(site, station, supervisor, operator):
    product, operation = station and _product(site)
    created = create_job(
        actor=supervisor, idempotency_key=key(), site_id=site.pk, job_number="J-NEW",
        product_id=product.pk, operation_id=operation.pk, station_id=station.pk,
        quantity_mode="SINGLE_UNIT")
    assert created.created is True
    assert created.job.planned_quantity == 1
    assert created.job.state.status == "NOT_STARTED"
    assert created.events == ()
    again = create_job(
        actor=supervisor, idempotency_key=created.job.creation_key, site_id=site.pk,
        job_number="J-NEW", product_id=product.pk, operation_id=operation.pk,
        station_id=station.pk, quantity_mode="SINGLE_UNIT")
    assert again.created is False and again.job.pk == created.job.pk
    with pytest.raises(IdempotencyConflict):
        create_job(
            actor=supervisor, idempotency_key=created.job.creation_key, site_id=site.pk,
            job_number="J-OTHER", product_id=product.pk, operation_id=operation.pk,
            station_id=station.pk, quantity_mode="SINGLE_UNIT")
    operator_job = create_job(
        actor=operator, idempotency_key=key(), site_id=site.pk, job_number="J-OP",
        product_id=product.pk, operation_id=operation.pk, station_id=station.pk,
        quantity_mode="SINGLE_UNIT")
    assert operator_job.created is True
    assert operator_job.job.planned_quantity == 1
    with pytest.raises(ApiError) as batch:
        create_job(
            actor=supervisor, idempotency_key=key(), site_id=site.pk, job_number="J-BATCH",
            product_id=product.pk, operation_id=operation.pk, station_id=station.pk,
            quantity_mode="BATCH")
    assert batch.value.get_codes() == "validation_error"
    batch_job = create_job(
        actor=supervisor, idempotency_key=key(), site_id=site.pk, job_number="J-B2",
        product_id=product.pk, operation_id=operation.pk, station_id=station.pk,
        quantity_mode="BATCH", planned_quantity=4)
    assert batch_job.job.planned_quantity == 4
    with pytest.raises(ApiError) as duplicate:
        create_job(
            actor=supervisor, idempotency_key=key(), site_id=site.pk, job_number="J-B2",
            product_id=product.pk, operation_id=operation.pk, station_id=station.pk,
            quantity_mode="BATCH", planned_quantity=4)
    assert duplicate.value.get_codes() == "job_number_exists"


@pytest.mark.django_db
def test_commands_record_events_projections_and_order(
        job, station, station_b, supervisor, operator, pause_reason, hidden_reason):
    job.station = station
    job.planned_quantity = 40
    job.save()
    started = start_job(actor=operator, idempotency_key=key(), job_id=job.pk,
                        station_id=station.pk, now=NOW)
    assert started.created and started.session.state == "ACTIVE"
    assert started.job.state.status == "IN_PROGRESS"
    assert started.events[0].sequence >= 1
    assert started.events[0].command_index == 1
    assert started.events[0].job_sequence == 1
    assert started.events[0].station_sequence == 1
    assert started.events[0].payload["actor_method"] == "SESSION_LOGIN"
    assert "sequence" not in started.events[0].payload

    paused = pause_job(actor=operator, idempotency_key=key(), session_id=started.session.pk,
                       now=NOW)
    assert paused.events[0].occurred_at == started.events[0].occurred_at
    assert paused.events[0].sequence > started.events[0].sequence
    pause = PauseInterval.objects.get(pause_event=paused.events[0])
    assert pause.classification == "UNKNOWN_INTERRUPTION"
    assert pause.classification_status == "UNVERIFIED"
    assert pause.reason_id is None

    with pytest.raises(ApiError) as hidden:
        set_pause_reason(actor=operator, idempotency_key=key(), session_id=started.session.pk,
                         pause_event_id=pause.pk, reason_id=hidden_reason.pk, now=NOW)
    assert hidden.value.get_codes() == "reason_not_permitted"
    reason_key = key()
    reasoned = set_pause_reason(
        actor=operator, idempotency_key=reason_key, session_id=started.session.pk,
        pause_event_id=pause.pk, reason_id=pause_reason.pk, now=NOW)
    replay_reason = set_pause_reason(
        actor=operator, idempotency_key=reason_key, session_id=started.session.pk,
        pause_event_id=pause.pk, reason_id=pause_reason.pk, now=NOW)
    assert replay_reason.created is False
    assert replay_reason.events[0].pk == reasoned.events[0].pk
    pause.refresh_from_db()
    assert pause.classification == "UNPLANNED_DOWNTIME"
    assert pause.classification_status == "OPERATOR_RECORDED"
    assert reasoned.events[0].payload["classification_status"] == "OPERATOR_RECORDED"
    assert pause.reason_id == pause_reason.pk

    resume_job(actor=operator, idempotency_key=key(), session_id=started.session.pk, now=NOW)
    added = record_quantity(
        actor=operator, idempotency_key=key(), session_id=started.session.pk,
        method="ADDITIONAL", value=5, now=NOW)
    assert added.job.state.processed_total == 5
    replay = record_quantity(
        actor=operator, idempotency_key=added.events[0].idempotency_key,
        session_id=started.session.pk, method="ADDITIONAL", value=5, now=NOW)
    assert replay.created is False
    assert replay.events[0].pk == added.events[0].pk
    assert JobState.objects.get(job=job).processed_total == 5
    with pytest.raises(IdempotencyConflict):
        record_quantity(actor=operator, idempotency_key=added.events[0].idempotency_key,
                        session_id=started.session.pk, method="ADDITIONAL", value=6, now=NOW)
    with pytest.raises(IdempotencyConflict):
        record_quantity(actor=supervisor, idempotency_key=added.events[0].idempotency_key,
                        session_id=started.session.pk, method="ADDITIONAL", value=5, now=NOW)
    record_quantity(actor=operator, idempotency_key=key(), session_id=started.session.pk,
                    method="CUMULATIVE", value=12, now=NOW)
    assert JobState.objects.get(job=job).processed_total == 12

    other = _second_job(job, station_b)
    switched = start_job(actor=operator, idempotency_key=key(), job_id=other.pk,
                         station_id=station.pk, now=NOW)
    assert [event.event_type for event in switched.events] == ["SESSION_SUSPENDED", "JOB_STARTED"]
    assert [event.command_index for event in switched.events] == [1, 2]
    assert switched.events[0].command_id == switched.events[1].command_id
    assert switched.events[0].occurred_at == switched.events[1].occurred_at
    assert switched.events[0].sequence < switched.events[1].sequence
    assert switched.events[1].idempotency_key == switched.events[0].idempotency_key + ":2"
    assert JobState.objects.get(job=job).status == "SUSPENDED"
    assert ProductionSession.objects.filter(state__in=["ACTIVE", "PAUSED"]).count() == 1
    replayed = start_job(actor=operator, idempotency_key=switched.events[0].idempotency_key,
                         job_id=other.pk, station_id=station.pk, now=NOW)
    assert replayed.created is False
    assert ProductionEvent.objects.filter(command_id=switched.events[0].command_id).count() == 2

    with pytest.raises(ApiError) as suspended:
        complete_job(actor=operator, idempotency_key=key(), session_id=started.session.pk,
                     short_close_reason="too early", now=NOW)
    assert suspended.value.get_codes() == "invalid_state"
    record_quantity(actor=operator, idempotency_key=key(), session_id=switched.session.pk,
                    method="ADDITIONAL", value=1, now=NOW)
    with pytest.raises(ApiError) as over:
        record_quantity(actor=operator, idempotency_key=key(), session_id=switched.session.pk,
                        method="ADDITIONAL", value=20, now=NOW)
    assert over.value.get_codes() == "over_production_unconfirmed"
    with pytest.raises(ApiError) as below:
        complete_job(actor=operator, idempotency_key=key(), session_id=switched.session.pk,
                     now=NOW)
    assert below.value.get_codes() == "short_close_reason_required"
    finished = complete_job(
        actor=supervisor, idempotency_key=key(), session_id=switched.session.pk,
        short_close_reason="Material shortage", now=NOW)
    assert finished.job.state.short_closed is True
    assert finished.job.state.short_close_reason == "Material shortage"
    assert finished.job.planned_quantity == 10
    assert finished.job.state.current_planned_quantity == 10

    # Resuming the suspended job at the other workstation is a transfer. The
    # operator is placed on the shift scheduled there.
    day = Shift.objects.create(
        site=job.site, name="Restart day", local_start=wall_time(0, 0),
        local_end=wall_time(0, 0), effective_from=NOW.date(),
        working_days=[1, 2, 3, 4, 5, 6, 7])
    CalendarAssignment.objects.create(
        site=job.site, name="Restart day", shift=day, effective_from=NOW.date(),
        workstation=station_b)
    restarted = start_job(actor=operator, idempotency_key=key(), job_id=job.pk,
                          station_id=station_b.pk, now=NOW)
    with pytest.raises(ApiError) as unconfirmed:
        record_quantity(actor=operator, idempotency_key=key(), session_id=restarted.session.pk,
                        method="CUMULATIVE", value=50, now=NOW)
    assert unconfirmed.value.get_codes() == "over_production_unconfirmed"
    recorded = record_quantity(
        actor=operator, idempotency_key=key(), session_id=restarted.session.pk,
        method="CUMULATIVE", value=50, confirm_over_production=True, now=NOW)
    done = complete_job(actor=operator, idempotency_key=key(), session_id=restarted.session.pk,
                        now=NOW)
    assert done.job.state.status == "COMPLETED"
    assert done.job.state.over_produced is True
    assert done.job.planned_quantity == 40
    assert done.job.state.current_planned_quantity == 40
    assert recorded.job.state.processed_total == 50


@pytest.mark.django_db
def test_late_submission_backdated_command_and_future_clock(job, station, operator):
    late = start_job(actor=operator, idempotency_key=key(), job_id=job.pk, station_id=station.pk,
                     occurred_at=NOW - timedelta(minutes=20), now=NOW)
    assert late.events[0].payload["late_submission"] is True
    with pytest.raises(ApiError) as early:
        pause_job(actor=operator, idempotency_key=key(), session_id=late.session.pk,
                  occurred_at=NOW - timedelta(minutes=30), now=NOW)
    assert early.value.get_codes() == "validation_error"
    with pytest.raises(ApiError) as future:
        pause_job(actor=operator, idempotency_key=key(), session_id=late.session.pk,
                  occurred_at=NOW + timedelta(minutes=3), now=NOW)
    assert future.value.get_codes() == "validation_error"


@pytest.mark.django_db
def test_missing_job_state_is_a_fault_not_an_unknown_job(job, station, operator):
    JobState.objects.filter(job=job).delete()
    with pytest.raises(ApiError) as exc:
        start_job(actor=operator, idempotency_key=key(), job_id=job.pk, station_id=station.pk,
                  now=NOW)
    assert exc.value.get_codes() == "engine_state_invalid"
    assert exc.value.status_code == 500
    with pytest.raises(ApiError) as missing:
        start_job(actor=operator, idempotency_key=key(), job_id=uuid.uuid4(),
                  station_id=station.pk, now=NOW)
    assert missing.value.get_codes() == "not_found"


@pytest.mark.django_db
def test_phase2_events_are_not_treated_as_a_new_job(job, station, operator):
    record_event(idempotency_key=key(), event_type="JOB_STARTED", occurred_at=NOW,
                 source="SYSTEM", site=job.site, job=job, station=station,
                 product=job.product, operation=job.operation, cell=job.cell)
    before = ProductionEvent.objects.filter(job=job).count()
    with pytest.raises(ApiError) as exc:
        start_job(actor=operator, idempotency_key=key(), job_id=job.pk, station_id=station.pk,
                  now=NOW)
    assert exc.value.get_codes() == "projection_inconsistent"
    assert exc.value.status_code == 500
    assert JobState.objects.get(job=job).status == "NOT_STARTED"
    assert JobState.objects.get(job=job).last_event_id is None
    assert ProductionEvent.objects.filter(job=job).count() == before


@pytest.mark.django_db
def test_stale_projection_is_rebuilt_before_the_next_command(job, station, operator):
    started = start_job(actor=operator, idempotency_key=key(), job_id=job.pk,
                        station_id=station.pk, now=NOW)
    record_quantity(actor=operator, idempotency_key=key(), session_id=started.session.pk,
                    method="ADDITIONAL", value=3, now=NOW)
    _wipe_projection(job, station)
    assert JobState.objects.get(job=job).status == "NOT_STARTED"
    record_quantity(actor=operator, idempotency_key=key(), session_id=started.session.pk,
                    method="ADDITIONAL", value=4, now=NOW)
    state = JobState.objects.get(job=job)
    assert state.status == "IN_PROGRESS"
    assert state.processed_total == 7
    assert state.last_job_sequence == 3
    numbers = list(ProductionEvent.objects.filter(job=job).order_by("sequence")
                   .values_list("job_sequence", flat=True))
    assert numbers == [1, 2, 3]


@pytest.mark.django_db
def test_rebuild_projections_reproduces_the_incremental_state(
        job, station, operator, pause_reason):
    job.planned_quantity = 40
    job.save()
    started = start_job(actor=operator, idempotency_key=key(), job_id=job.pk,
                        station_id=station.pk, now=NOW)
    paused = pause_job(actor=operator, idempotency_key=key(), session_id=started.session.pk,
                       now=NOW)
    set_pause_reason(actor=operator, idempotency_key=key(), session_id=started.session.pk,
                     pause_event_id=paused.events[0].pk, reason_id=pause_reason.pk, now=NOW)
    resume_job(actor=operator, idempotency_key=key(), session_id=started.session.pk, now=NOW)
    record_quantity(actor=operator, idempotency_key=key(), session_id=started.session.pk,
                    method="ADDITIONAL", value=5, now=NOW)
    record_quantity(actor=operator, idempotency_key=key(), session_id=started.session.pk,
                    method="CUMULATIVE", value=12, now=NOW)
    before = _projection(job, station)
    report = rebuild_projections()
    assert report.folded == ProductionEvent.objects.count()
    assert report.replayed == report.folded
    assert report.incompatible == ()
    assert report.trusted
    assert _projection(job, station) == before


def _projection(job, station):
    state = JobState.objects.get(job=job)
    workstation = WorkstationState.objects.get(station=station)
    sessions = tuple(ProductionSession.objects.filter(job=job).order_by("id").values_list(
        "id", "state", "end_reason", "started_at", "ended_at", "last_event_id"))
    pauses = tuple(PauseInterval.objects.filter(session__job=job).order_by("pause_event_id")
                   .values_list("pause_event_id", "classification", "classification_status",
                                "reason_id", "ended_at", "reason_event_id"))
    return (state.status, state.processed_total, state.current_planned_quantity,
            state.current_session_id, state.last_event_id, state.last_job_sequence,
            state.short_closed, state.over_produced,
            workstation.current_session_id, workstation.last_event_id,
            workstation.last_station_sequence, sessions, pauses)


@pytest.mark.django_db
def test_a_wiped_in_progress_job_is_not_started_again(job, station, operator):
    start_job(actor=operator, idempotency_key=key(), job_id=job.pk, station_id=station.pk,
              now=NOW)
    _wipe_projection(job, station)
    with pytest.raises(ApiError) as exc:
        start_job(actor=operator, idempotency_key=key(), job_id=job.pk, station_id=station.pk,
                  now=NOW)
    assert exc.value.get_codes() == "invalid_state"
    assert ProductionSession.objects.filter(job=job, state__in=["ACTIVE", "PAUSED"]).count() == 1
    assert ProductionEvent.objects.filter(job=job).count() == 1


@pytest.mark.django_db
def test_missing_workstation_state_is_a_fault(job, station, operator):
    WorkstationState.objects.filter(station=station).delete()
    with pytest.raises(ApiError) as exc:
        start_job(actor=operator, idempotency_key=key(), job_id=job.pk, station_id=station.pk,
                  now=NOW)
    assert exc.value.get_codes() == "engine_state_invalid"
    assert exc.value.status_code == 500


@pytest.mark.django_db
def test_inconsistent_projection_is_a_fault(job, station, operator):
    started = start_job(actor=operator, idempotency_key=key(), job_id=job.pk,
                        station_id=station.pk, now=NOW)
    other = _second_job(job, station)
    session = started.session
    session.state = "ENDED"
    session.ended_at = NOW
    session.end_reason = "SUSPENDED_MANUAL"
    session.save()
    with pytest.raises(ApiError) as exc:
        start_job(actor=operator, idempotency_key=key(), job_id=other.pk, station_id=station.pk,
                  now=NOW)
    assert exc.value.get_codes() == "engine_state_invalid"
    assert ProductionEvent.objects.filter(job=other).count() == 0


@pytest.mark.django_db
def test_a_failed_command_rolls_back_events_and_projections(job, station, operator, monkeypatch):
    other = _second_job(job, station)
    started = start_job(actor=operator, idempotency_key=key(), job_id=job.pk,
                        station_id=station.pk, now=NOW)
    original = JobsProjector.apply

    def explode(self, event):
        if event.payload.get("switched_from_session"):
            raise RuntimeError("injected failure")
        return original(self, event)

    monkeypatch.setattr(JobsProjector, "apply", explode)
    with pytest.raises(RuntimeError, match="injected"):
        start_job(actor=operator, idempotency_key=key(), job_id=other.pk, station_id=station.pk,
                  now=NOW)
    assert ProductionEvent.objects.filter(job=other).count() == 0
    assert JobState.objects.get(job=job).status == "IN_PROGRESS"
    assert JobState.objects.get(job=job).current_session_id == started.session.pk
    assert ProductionSession.objects.filter(state__in=["ACTIVE", "PAUSED"]).count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_starts_leave_one_current_session(site, make_user):
    _ensure_roles()
    operator = Actor(make_user("race-op", "operator"))
    station = Station.objects.create(site=site, code="R1", name="Race")
    product, operation = _product(site)
    first = create_job(actor=Actor(make_user("race-sup", "supervisor")), idempotency_key=key(),
                       site_id=site.pk, job_number="R-A", product_id=product.pk,
                       operation_id=operation.pk, station_id=station.pk, quantity_mode="BATCH",
                       planned_quantity=2)
    second = create_job(actor=Actor(make_user("race-sup2", "supervisor")), idempotency_key=key(),
                        site_id=site.pk, job_number="R-B", product_id=product.pk,
                        operation_id=operation.pk, station_id=station.pk, quantity_mode="BATCH",
                        planned_quantity=2)
    results = _run_together(
        lambda: start_job(actor=operator, idempotency_key=key(), job_id=first.job.pk,
                          station_id=station.pk, now=NOW),
        lambda: start_job(actor=operator, idempotency_key=key(), job_id=second.job.pk,
                          station_id=station.pk, now=NOW),
    )
    assert all(not isinstance(result, Exception) for result in results), results
    assert ProductionSession.objects.filter(station=station, state__in=["ACTIVE", "PAUSED"]
                                            ).count() == 1


@pytest.mark.django_db(transaction=True)
def test_one_job_cannot_be_current_at_two_workstations(site, make_user):
    _ensure_roles()
    operator = Actor(make_user("two-op", "operator"))
    supervisor = Actor(make_user("two-sup", "supervisor"))
    left = Station.objects.create(site=site, code="L", name="Left")
    right = Station.objects.create(site=site, code="R", name="Right")
    product, operation = _product(site)
    created = create_job(actor=supervisor, idempotency_key=key(), site_id=site.pk,
                         job_number="ONE", product_id=product.pk, operation_id=operation.pk,
                         station_id=left.pk, quantity_mode="BATCH", planned_quantity=2)
    results = _run_together(
        lambda: start_job(actor=operator, idempotency_key=key(), job_id=created.job.pk,
                          station_id=left.pk, now=NOW),
        lambda: start_job(actor=operator, idempotency_key=key(), job_id=created.job.pk,
                          station_id=right.pk, now=NOW),
    )
    codes = [result.get_codes() if isinstance(result, ApiError) else "ok" for result in results]
    assert codes.count("ok") == 1
    # The loser sees the job already in progress at the other workstation, so
    # start refuses it as a transfer of a job that is not suspended.
    assert "transfer_not_suspended" in codes
    assert ProductionSession.objects.filter(job=created.job, state__in=["ACTIVE", "PAUSED"]
                                            ).count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_retries_of_one_command_store_one_event(site, make_user):
    _ensure_roles()
    operator = Actor(make_user("retry-op", "operator"))
    supervisor = Actor(make_user("retry-sup", "supervisor"))
    station = Station.objects.create(site=site, code="RET", name="Retry")
    product, operation = _product(site)
    created = create_job(actor=supervisor, idempotency_key=key(), site_id=site.pk,
                         job_number="RET-1", product_id=product.pk, operation_id=operation.pk,
                         station_id=station.pk, quantity_mode="BATCH", planned_quantity=5)
    started = start_job(actor=operator, idempotency_key=key(), job_id=created.job.pk,
                        station_id=station.pk, now=NOW)
    shared = key()
    results = _run_together(
        lambda: record_quantity(actor=operator, idempotency_key=shared,
                                session_id=started.session.pk, method="ADDITIONAL", value=2,
                                now=NOW),
        lambda: record_quantity(actor=operator, idempotency_key=shared,
                                session_id=started.session.pk, method="ADDITIONAL", value=2,
                                now=NOW),
    )
    assert all(not isinstance(result, Exception) for result in results), results
    assert sum(1 for result in results if result.created) == 1
    assert ProductionEvent.objects.filter(job=created.job, event_type="QUANTITY_RECORDED"
                                          ).count() == 1
    assert JobState.objects.get(job=created.job).processed_total == 2


@pytest.mark.django_db
def test_retry_after_a_timeout_returns_the_original_events(job, station, operator):
    """The client keeps the key and the original occurred_at and sends them again."""
    shared = key()
    at = NOW
    first = start_job(actor=operator, idempotency_key=shared, job_id=job.pk,
                      station_id=station.pk, occurred_at=at, now=NOW)
    second = start_job(actor=operator, idempotency_key=shared, job_id=job.pk,
                       station_id=station.pk, occurred_at=at,
                       now=NOW + timedelta(hours=3))
    assert second.created is False
    assert [event.pk for event in second.events] == [event.pk for event in first.events]
    assert ProductionEvent.objects.filter(job=job, event_type="JOB_STARTED").count() == 1


@pytest.mark.django_db
def test_the_same_key_with_a_new_client_time_conflicts(job, station, operator):
    shared = key()
    start_job(actor=operator, idempotency_key=shared, job_id=job.pk, station_id=station.pk,
              occurred_at=NOW, now=NOW)
    with pytest.raises(IdempotencyConflict):
        start_job(actor=operator, idempotency_key=shared, job_id=job.pk, station_id=station.pk,
                  occurred_at=NOW + timedelta(minutes=1), now=NOW + timedelta(hours=1))
    assert ProductionEvent.objects.filter(job=job).count() == 1


@pytest.mark.django_db
def test_an_omitted_client_time_matches_after_the_server_clock_moves(job, station, operator):
    shared = key()
    first = start_job(actor=operator, idempotency_key=shared, job_id=job.pk,
                      station_id=station.pk, now=NOW)
    second = start_job(actor=operator, idempotency_key=shared, job_id=job.pk,
                       station_id=station.pk, now=NOW + timedelta(hours=5))
    assert second.created is False
    assert second.events[0].pk == first.events[0].pk
    assert ProductionEvent.objects.filter(job=job).count() == 1


@pytest.mark.django_db
def test_retry_after_rollback_reuses_the_same_key(job, station, operator, monkeypatch):
    original = JobsProjector.apply
    calls = {"n": 0}

    def explode(self, event):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("simulated timeout")
        return original(self, event)

    monkeypatch.setattr(JobsProjector, "apply", explode)
    shared = key()
    with pytest.raises(RuntimeError, match="simulated timeout"):
        start_job(actor=operator, idempotency_key=shared, job_id=job.pk,
                  station_id=station.pk, now=NOW)
    assert ProductionEvent.objects.filter(job=job).count() == 0
    result = start_job(actor=operator, idempotency_key=shared, job_id=job.pk,
                       station_id=station.pk, now=NOW)
    assert result.created is True
    assert ProductionEvent.objects.filter(job=job, event_type="JOB_STARTED").count() == 1


@pytest.mark.django_db
def test_other_database_errors_are_not_retried(job, station, operator, monkeypatch):
    def boom(*args, **kwargs):
        raise OperationalError("connection refused")

    monkeypatch.setattr(services, "_prepare", boom)
    services.lock_conflict_retries = 0
    with pytest.raises(OperationalError, match="connection refused"):
        start_job(actor=operator, idempotency_key=key(), job_id=job.pk,
                  station_id=station.pk, now=NOW)
    assert services.lock_conflict_retries == 0
    assert ProductionEvent.objects.filter(job=job).count() == 0


@pytest.mark.django_db
def test_rebuild_reports_unrebuildable_history_and_keeps_it(job, station, operator, event_fields):
    stored = record_event(idempotency_key=key(), **event_fields()).event
    snapshot = (stored.event_type, stored.sequence, dict(stored.payload), stored.session_id)
    report = rebuild_projections()
    stored.refresh_from_db()
    assert (stored.event_type, stored.sequence, dict(stored.payload), stored.session_id) == snapshot
    assert report.replayed == 1
    assert report.folded == 0
    assert report.skipped == ()
    assert report.incompatible == (str(stored.id),)
    assert report.trusted is False
    assert JobState.objects.get(job=job).status == "NOT_STARTED"
    assert JobState.objects.get(job=job).current_session_id is None
    with pytest.raises(CommandError, match="cannot be trusted"):
        call_command("rebuild_projections")
    stored.refresh_from_db()
    assert stored.sequence == snapshot[1]
    assert dict(stored.payload) == snapshot[2]
    with pytest.raises(ApiError) as exc:
        start_job(actor=operator, idempotency_key=key(), job_id=job.pk,
                  station_id=station.pk, now=NOW)
    assert exc.value.get_codes() == "projection_inconsistent"
    assert ProductionEvent.objects.filter(job=job).count() == 1


@pytest.mark.django_db(transaction=True)
def test_a_held_lock_blocks_conflicting_starts_until_commit(site, make_user):
    operator, supervisor, station, product, operation = _crew(site, make_user, "HOLD")
    first = _batch(supervisor, site, product, operation, station, "HOLD-A")
    second = _batch(supervisor, site, product, operation, station, "HOLD-B")
    ready, release, pids = threading.Event(), threading.Event(), []
    holder = threading.Thread(
        target=_hold_workstation, args=(station.pk, ready, release, pids))
    holder.start()
    assert ready.wait(timeout=10)
    results = []

    def start(job):
        close_old_connections()
        try:
            return start_job(actor=operator, idempotency_key=key(), job_id=job.pk,
                             station_id=station.pk, now=NOW)
        finally:
            connection.close()

    waiters = [
        threading.Thread(target=lambda job=job: results.append(_call(start, job)))
        for job in (first, second)
    ]
    for thread in waiters:
        thread.start()
    assert _wait_until(lambda: _ungranted_locks(pids[0]) >= 2), _lock_rows(pids[0])
    release.set()
    for thread in waiters:
        thread.join(timeout=20)
        assert not thread.is_alive()
    holder.join(timeout=10)
    assert all(not isinstance(result, Exception) for result in results), results
    assert ProductionSession.objects.filter(
        station=station, state__in=["ACTIVE", "PAUSED"]).count() == 1


@pytest.mark.django_db(transaction=True)
def test_a_held_lock_blocks_a_switch_until_commit(site, make_user):
    operator, supervisor, station, product, operation = _crew(site, make_user, "SW")
    current = _batch(supervisor, site, product, operation, station, "SW-A")
    incoming = _batch(supervisor, site, product, operation, station, "SW-B")
    start_job(actor=operator, idempotency_key=key(), job_id=current.pk,
              station_id=station.pk, now=NOW)
    ready, release, pids = threading.Event(), threading.Event(), []
    holder = threading.Thread(
        target=_hold_workstation, args=(station.pk, ready, release, pids))
    holder.start()
    assert ready.wait(timeout=10)
    outcome = []

    def run():
        close_old_connections()
        try:
            outcome.append(start_job(actor=operator, idempotency_key=key(), job_id=incoming.pk,
                                     station_id=station.pk, now=NOW))
        except Exception as exc:  # noqa: BLE001
            outcome.append(exc)
        finally:
            connection.close()

    waiter = threading.Thread(target=run)
    waiter.start()
    assert _wait_until(lambda: _ungranted_locks(pids[0]) >= 1), _lock_rows(pids[0])
    release.set()
    waiter.join(timeout=20)
    holder.join(timeout=10)
    assert not waiter.is_alive()
    assert not isinstance(outcome[0], Exception), outcome
    assert JobState.objects.get(job=current).status == "SUSPENDED"
    assert JobState.objects.get(job=incoming).status == "IN_PROGRESS"
    assert ProductionSession.objects.filter(
        station=station, state__in=["ACTIVE", "PAUSED"]).count() == 1


@pytest.mark.django_db(transaction=True)
def test_a_held_lock_blocks_duplicate_quantities_until_commit(site, make_user):
    operator, supervisor, station, product, operation = _crew(site, make_user, "QTY")
    job = _batch(supervisor, site, product, operation, station, "QTY-1", planned=20)
    started = start_job(actor=operator, idempotency_key=key(), job_id=job.pk,
                        station_id=station.pk, now=NOW)
    ready, release, pids = threading.Event(), threading.Event(), []
    holder = threading.Thread(
        target=_hold_workstation, args=(station.pk, ready, release, pids))
    holder.start()
    assert ready.wait(timeout=10)
    shared = key()
    results = []

    def record():
        close_old_connections()
        try:
            return record_quantity(actor=operator, idempotency_key=shared,
                                   session_id=started.session.pk, method="ADDITIONAL",
                                   value=2, now=NOW)
        finally:
            connection.close()

    waiters = [threading.Thread(target=lambda: results.append(_call(record))) for _ in range(2)]
    for thread in waiters:
        thread.start()
    assert _wait_until(lambda: _ungranted_locks(pids[0]) >= 2), _lock_rows(pids[0])
    release.set()
    for thread in waiters:
        thread.join(timeout=20)
        assert not thread.is_alive()
    holder.join(timeout=10)
    assert all(not isinstance(result, Exception) for result in results), results
    assert sum(1 for result in results if result.created) == 1
    assert ProductionEvent.objects.filter(job=job, event_type="QUANTITY_RECORDED").count() == 1
    assert JobState.objects.get(job=job).processed_total == 2


@pytest.mark.django_db(transaction=True)
def test_a_deadlock_with_the_job_row_stores_one_event(site, make_user, monkeypatch):
    monkeypatch.setattr(services, "LOCK_BACKOFF_SECONDS", 0)
    monkeypatch.setattr(services, "LOCK_ATTEMPTS", 4)
    services.lock_conflict_retries = 0
    operator, supervisor, station, product, operation = _crew(site, make_user, "DL")
    job = _batch(supervisor, site, product, operation, station, "DL-1")
    got_job = threading.Event()
    command_waiting = threading.Event()
    holder_codes = []

    def opposite():
        close_old_connections()
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT id FROM jobs_productionjob WHERE id = %s FOR UPDATE", [job.pk])
                got_job.set()
                assert command_waiting.wait(timeout=15)
                try:
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT set_config('deadlock_timeout', '100ms', true)")
                        cursor.execute("SELECT set_config('lock_timeout', '3s', true)")
                        cursor.execute(
                            "SELECT station_id FROM jobs_workstationstate "
                            "WHERE station_id = %s FOR UPDATE", [station.pk])
                except OperationalError as exc:
                    holder_codes.append(services._lock_conflict(exc))
                    raise
        except OperationalError:
            pass
        finally:
            connection.close()

    outcome = []

    def run():
        close_old_connections()
        try:
            assert got_job.wait(timeout=15)
            outcome.append(start_job(actor=operator, idempotency_key=key(), job_id=job.pk,
                                     station_id=station.pk, now=NOW))
        except Exception as exc:  # noqa: BLE001
            outcome.append(exc)
        finally:
            connection.close()

    holder = threading.Thread(target=opposite)
    worker = threading.Thread(target=run)
    holder.start()
    assert got_job.wait(timeout=10)
    worker.start()
    assert _wait_until(lambda: _ungranted_locks(None) >= 1 or bool(outcome))
    command_waiting.set()
    holder.join(timeout=20)
    worker.join(timeout=20)
    assert not holder.is_alive() and not worker.is_alive()
    assert ProductionEvent.objects.filter(job=job, event_type="JOB_STARTED").count() == 1
    assert holder_codes == ["40P01"] or services.lock_conflict_retries >= 1, (
        holder_codes, services.lock_conflict_retries, outcome)
    assert not isinstance(outcome[0], Exception), outcome


@pytest.mark.django_db(transaction=True)
def test_lock_timeout_stops_and_a_later_command_still_works(site, make_user, monkeypatch):
    monkeypatch.setattr(services, "LOCK_TIMEOUT", "200ms")
    monkeypatch.setattr(services, "LOCK_ATTEMPTS", 2)
    monkeypatch.setattr(services, "LOCK_BACKOFF_SECONDS", 0)
    operator, supervisor, station, product, operation = _crew(site, make_user, "LT")
    job = _batch(supervisor, site, product, operation, station, "LT-1")
    ready, release, pids = threading.Event(), threading.Event(), []
    holder = threading.Thread(
        target=_hold_workstation, args=(station.pk, ready, release, pids))
    holder.start()
    assert ready.wait(timeout=10)
    outcome = []

    def run():
        close_old_connections()
        try:
            outcome.append(start_job(actor=operator, idempotency_key=key(), job_id=job.pk,
                                     station_id=station.pk, now=NOW))
        except Exception as exc:  # noqa: BLE001
            outcome.append(exc)
        finally:
            connection.close()

    waiter = threading.Thread(target=run)
    waiter.start()
    assert _wait_until(lambda: _ungranted_locks(pids[0]) >= 1), _lock_rows(pids[0])
    waiter.join(timeout=15)
    assert not waiter.is_alive()
    release.set()
    holder.join(timeout=10)
    assert isinstance(outcome[0], ApiError), outcome
    assert outcome[0].get_codes() == "lock_timeout"
    assert outcome[0].status_code == 503
    assert ProductionEvent.objects.filter(job=job).count() == 0
    started = start_job(actor=operator, idempotency_key=key(), job_id=job.pk,
                        station_id=station.pk, now=NOW)
    assert started.created is True
    assert JobState.objects.get(job=job).status == "IN_PROGRESS"


def _run_together(*functions):
    barrier = threading.Barrier(len(functions))
    results = [None] * len(functions)

    def wrap(index, function):
        close_old_connections()
        try:
            barrier.wait(timeout=15)
            results[index] = function()
        except Exception as exc:  # noqa: BLE001 — the assertion reports the real exception
            results[index] = exc
        finally:
            close_old_connections()
            connection.close()

    threads = [threading.Thread(target=wrap, args=(index, function))
               for index, function in enumerate(functions)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
        assert not thread.is_alive()
    return results


def _ensure_roles():
    """Transaction tests flush auth_group, which holds the roles migration data."""
    from apps.accounts.roles import ALL_ROLES
    for role in ALL_ROLES:
        Group.objects.get_or_create(name=role.value)


def _wipe_projection(job, station):
    JobState.objects.filter(job=job).update(
        status="NOT_STARTED", current_session=None, processed_total=0, first_started_at=None,
        completed_at=None, last_event=None, last_event_at=None, last_job_sequence=0,
        short_closed=False, short_close_reason="", over_produced=False)
    WorkstationState.objects.filter(station=station).update(
        current_session=None, last_event=None, last_event_at=None, last_station_sequence=0)


def _second_job(job, station):
    from apps.jobs.models import ProductionJob
    return ProductionJob.objects.create(
        site=job.site, job_number="J2", product=job.product, operation=job.operation,
        cell=job.cell, station=station, quantity_mode="BATCH", planned_quantity=10)


def _product(site):
    from apps.masterdata.models import Operation, Product
    product = Product.objects.create(site=site, code=f"P-{uuid.uuid4().hex[:6]}", name="Part")
    operation = Operation.objects.create(site=site, code=f"O-{uuid.uuid4().hex[:6]}", name="Op")
    return product, operation


def _crew(site, make_user, code):
    _ensure_roles()
    operator = Actor(make_user(f"op-{code}", "operator"))
    supervisor = Actor(make_user(f"sup-{code}", "supervisor"))
    station = Station.objects.create(site=site, code=code, name=code)
    product, operation = _product(site)
    return operator, supervisor, station, product, operation


def _batch(supervisor, site, product, operation, station, number, planned=2):
    created = create_job(
        actor=supervisor, idempotency_key=key(), site_id=site.pk, job_number=number,
        product_id=product.pk, operation_id=operation.pk, station_id=station.pk,
        quantity_mode="BATCH", planned_quantity=planned)
    return created.job


def _call(function, *args):
    try:
        return function(*args)
    except Exception as exc:  # noqa: BLE001 — the assertion reports the real exception
        return exc


def _hold_workstation(station_id, ready, release, pids):
    close_old_connections()
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
                cursor.execute(
                    "SELECT station_id FROM jobs_workstationstate "
                    "WHERE station_id = %s FOR UPDATE", [station_id])
            ready.set()
            assert release.wait(timeout=20)
    finally:
        connection.close()


def _ungranted_locks(holder_pid):
    """How many other backends are waiting for a lock. One waiter can hold several."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT count(DISTINCT pid) FROM pg_locks
            WHERE NOT granted
              AND pid <> pg_backend_pid()
              AND (%s IS NULL OR pid <> %s)
            """,
            [holder_pid, holder_pid])
        return cursor.fetchone()[0]


def _lock_rows(holder_pid):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT pid, granted, locktype, mode FROM pg_locks
            WHERE pid <> pg_backend_pid()
              AND (%s IS NULL OR pid <> %s OR NOT granted)
            ORDER BY pid, granted
            """,
            [holder_pid, holder_pid])
        return cursor.fetchall()


def _wait_until(predicate, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False
