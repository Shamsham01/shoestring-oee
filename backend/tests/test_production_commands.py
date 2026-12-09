"""Command services and the jobs projector, on PostgreSQL.

Concurrency cases use separate connections. Sequential tests are not a substitute
for them.
"""

import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from django.contrib.auth.models import Group
from django.core.exceptions import ImproperlyConfigured
from django.db import close_old_connections, connection

from apps.core.errors import ApiError
from apps.events.models import ProductionEvent
from apps.events.services import IdempotencyConflict, rebuild_projections, record_event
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


def test_job_creation_roles_reject_an_operator():
    with pytest.raises(ImproperlyConfigured):
        job_creation_roles("operator,supervisor")
    with pytest.raises(ImproperlyConfigured):
        job_creation_roles("reporting")
    assert job_creation_roles("administrator") == ("administrator",)


@pytest.mark.django_db
def test_supervisor_creates_a_job_and_an_operator_cannot(site, station, supervisor, operator):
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
    with pytest.raises(ApiError) as denied:
        create_job(
            actor=operator, idempotency_key=key(), site_id=site.pk, job_number="J-OP",
            product_id=product.pk, operation_id=operation.pk, station_id=station.pk,
            quantity_mode="SINGLE_UNIT")
    assert denied.value.get_codes() == "permission_denied"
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
    reasoned = set_pause_reason(
        actor=operator, idempotency_key=key(), session_id=started.session.pk,
        pause_event_id=pause.pk, reason_id=pause_reason.pk, now=NOW)
    pause.refresh_from_db()
    assert pause.classification == "UNPLANNED_DOWNTIME"
    assert pause.classification_status == "UNVERIFIED"
    assert reasoned.events[0].payload["classification_status"] == "UNVERIFIED"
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
    assert rebuild_projections() == ProductionEvent.objects.count()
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
    assert "job_active_elsewhere" in codes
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
