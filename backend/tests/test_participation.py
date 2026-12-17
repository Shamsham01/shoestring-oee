"""Operator participation. The shift comes from the calendar. The job stays a job."""

import json
import uuid
from datetime import UTC, date, datetime, time, timedelta

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.calendar.models import CalendarAssignment, Shift
from apps.events.models import ProductionEvent
from apps.jobs.actor import Actor
from apps.jobs.models import PauseInterval, ProductionJob, ProductionSession
from apps.jobs.services import pause_job, record_quantity, resume_job, start_job
from apps.masterdata.models import ReasonCode, Station
from apps.participation.labour import totals
from apps.participation.models import ParticipationInterval
from apps.participation.services import (
    ParticipationError,
    coverage,
    end_shift,
    join_job,
    labour,
    leave_job,
    quantity_attribution,
    start_shift,
    suggest_shift,
)
from apps.quality.models import JobQuality
from apps.quality.services import record_disposition

from .test_api_auth import assert_error

OPEN = date(2026, 1, 1)
AT = datetime(2026, 1, 13, 10, 0, tzinfo=UTC)
DAY = [1, 2, 3, 4, 5, 6, 7]


def key():
    return uuid.uuid4().hex


def assert_no_engine_words(payload):
    text = json.dumps(payload).lower()
    assert "oee" not in text
    assert "availability" not in text
    assert "performance" not in text


def _station(site, code="ST-01"):
    return Station.objects.create(site=site, code=code, name=code)


def _shift(site, name, start, end, station=None):
    row = Shift.objects.create(
        site=site, name=name, local_start=start, local_end=end,
        effective_from=OPEN, working_days=DAY)
    CalendarAssignment.objects.create(
        site=site, name=name, shift=row, effective_from=OPEN, workstation=station)
    return row


def _days(site, station=None):
    return _shift(site, "Days", time(6, 0), time(14, 0), station)


def _all_day(site, station=None, name="All day"):
    return _shift(site, name, time(0, 0), time(0, 0), station)


def test_labour_merges_one_operator_and_adds_two():
    half = (datetime(2026, 1, 13, 10, tzinfo=UTC), datetime(2026, 1, 13, 10, 30, tzinfo=UTC))
    elapsed, labour_seconds = totals([(1, *half), (2, *half)])
    assert elapsed == 30 * 60
    assert labour_seconds == 60 * 60
    elapsed, labour_seconds = totals([(1, *half), (1, *half)])
    assert elapsed == 30 * 60
    assert labour_seconds == 30 * 60


@pytest.mark.django_db
def test_interval_is_not_a_session_or_a_login(site, make_user):
    names = {field.name for field in ParticipationInterval._meta.fields}
    assert "session" not in names
    assert {"operator", "scheduled_shift", "started_at", "recorded_at", "workstation",
            "job", "ended_at", "data_quality"} <= names
    make_user("op-login", "operator")
    assert ParticipationInterval.objects.count() == 0


@pytest.mark.django_db
def test_suggested_shift_is_stored_and_a_different_shift_is_refused(site, make_user):
    station = _station(site)
    shift = _days(site)
    operator = make_user("op-start", "operator")
    suggestion = suggest_shift(workstation=station, at=AT)
    assert suggestion["status"] == "ok"
    assert suggestion["shift"]["id"] == str(shift.id)
    assert suggestion["shift"]["name"] == "Days"
    assert "planned_minutes" not in suggestion
    assert_no_engine_words(suggestion)
    before = Shift.objects.count()
    row = start_shift(operator=operator, workstation=station, shift_id=shift.id, at=AT)
    assert row.scheduled_shift_id == shift.id
    assert row.operator_id == operator.id
    assert row.workstation_id == station.id
    assert row.job_id is None
    assert row.started_at == AT
    assert row.ended_at is None
    assert row.data_quality == "CONFIRMED"
    assert row.recorded_at is not None
    assert Shift.objects.count() == before
    assert ProductionEvent.objects.count() == 0
    assert ProductionSession.objects.count() == 0
    other = Shift.objects.create(
        site=site, name="Nights", local_start=time(22, 0), local_end=time(6, 0),
        effective_from=OPEN, working_days=DAY)
    end_shift(operator=operator, at=AT + timedelta(minutes=1))
    with pytest.raises(ParticipationError) as refused:
        start_shift(operator=operator, workstation=station, shift_id=other.id, at=AT)
    assert refused.value.code == "shift_not_suggested"
    assert ParticipationInterval.objects.filter(scheduled_shift=other).count() == 0


@pytest.mark.django_db
def test_missing_and_conflict_and_gap_do_not_invent_a_shift(site, make_user):
    station = _station(site)
    operator = make_user("op-cal", "operator")
    missing = suggest_shift(workstation=station, at=AT)
    assert missing["status"] == "missing"
    assert missing["shift"] is None
    assert missing["conflicts"] == []
    with pytest.raises(ParticipationError) as no_calendar:
        start_shift(operator=operator, workstation=station, shift_id=uuid.uuid4(), at=AT)
    assert no_calendar.value.code == "calendar_missing"
    assert no_calendar.value.details["status"] == "missing"
    assert ParticipationInterval.objects.count() == 0

    early = _shift(site, "Early", time(6, 0), time(14, 0), station)
    late = _shift(site, "Late", time(7, 0), time(15, 0), station)
    conflict = suggest_shift(workstation=station, at=AT)
    assert conflict["status"] == "conflict"
    assert conflict["shift"] is None
    assert {row["shift"]["id"] for row in conflict["conflicts"][0]["assignments"]} == {
        str(early.id), str(late.id)}
    with pytest.raises(ParticipationError) as refused:
        start_shift(operator=operator, workstation=station, shift_id=early.id, at=AT)
    assert refused.value.code == "calendar_conflict"
    assert ParticipationInterval.objects.count() == 0

    CalendarAssignment.objects.all().delete()
    days = _days(site)
    gap = suggest_shift(workstation=station, at=datetime(2026, 1, 13, 15, tzinfo=UTC))
    assert gap["status"] == "none"
    assert gap["shift"] is None
    with pytest.raises(ParticipationError) as empty:
        start_shift(
            operator=operator, workstation=station, shift_id=days.id,
            at=datetime(2026, 1, 13, 15, tzinfo=UTC))
    assert empty.value.code == "no_shift"
    assert ParticipationInterval.objects.count() == 0
    assert_no_engine_words(missing)
    assert_no_engine_words(conflict)
    assert_no_engine_words(gap)


@pytest.mark.django_db
def test_same_operator_cannot_overlap_one_job_and_another_operator_can(site, job, make_user):
    station = _station(site)
    shift = _days(site)
    first = make_user("op-1", "operator")
    second = make_user("op-2", "operator")
    other = ProductionJob.objects.create(
        site=site, job_number="J2", product=job.product, operation=job.operation,
        quantity_mode="BATCH", planned_quantity=10)

    start_shift(operator=first, workstation=station, shift_id=shift.id, at=AT)
    join_job(operator=first, job=job, at=AT)
    leave_job(operator=first, job=job, at=AT + timedelta(minutes=30))
    end_shift(operator=first, at=AT + timedelta(minutes=31))

    start_shift(operator=first, workstation=station, shift_id=shift.id,
                at=AT + timedelta(minutes=15))
    with pytest.raises(ParticipationError) as overlap:
        join_job(operator=first, job=job, at=AT + timedelta(minutes=15))
    assert overlap.value.code == "overlapping_participation"
    assert ParticipationInterval.objects.filter(operator=first, job=job).count() == 1
    end_shift(operator=first, at=AT + timedelta(minutes=50))

    start_shift(operator=second, workstation=station, shift_id=shift.id, at=AT)
    joined = join_job(operator=second, job=job, at=AT)
    assert joined.job_id == job.id
    leave_job(operator=second, job=job, at=AT + timedelta(minutes=30))
    end_shift(operator=second, at=AT + timedelta(minutes=31))
    assert ParticipationInterval.objects.filter(job=job).count() == 2

    start_shift(operator=first, workstation=station, shift_id=shift.id,
                at=AT + timedelta(hours=2))
    join_job(operator=first, job=other, at=AT + timedelta(hours=2))
    again = join_job(operator=first, job=job, at=AT + timedelta(hours=2))
    assert again.job_id == job.id
    assert ParticipationInterval.objects.filter(
        operator=first, job=job, ended_at__isnull=True).count() == 1


@pytest.mark.django_db
def test_database_rejects_an_overlapping_interval_for_one_operator_and_job(site, job, make_user):
    station = _station(site)
    shift = _days(site)
    operator = make_user("op-db", "operator")
    other = make_user("op-db-2", "operator")
    fields = dict(operator=operator, scheduled_shift=shift, workstation=station, job=job,
                  data_quality="CONFIRMED")
    ParticipationInterval.objects.create(
        started_at=AT, ended_at=AT + timedelta(minutes=30), **fields)
    ParticipationInterval.objects.create(
        started_at=AT + timedelta(minutes=30), ended_at=AT + timedelta(hours=1), **fields)
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ParticipationInterval.objects.create(
                started_at=AT + timedelta(minutes=15), ended_at=AT + timedelta(minutes=45),
                **fields)
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ParticipationInterval.objects.create(started_at=AT + timedelta(minutes=10), **fields)
    ParticipationInterval.objects.create(
        operator=other, scheduled_shift=shift, workstation=station, job=job,
        data_quality="CONFIRMED", started_at=AT, ended_at=AT + timedelta(minutes=30))


@pytest.mark.django_db
def test_two_operators_are_thirty_elapsed_and_sixty_labour(site, job, make_user):
    station = _station(site)
    shift = _days(site)
    other = ProductionJob.objects.create(
        site=site, job_number="J-OTHER", product=job.product, operation=job.operation,
        quantity_mode="BATCH", planned_quantity=10)
    first = make_user("op-labour-1", "operator")
    second = make_user("op-labour-2", "operator")
    end = AT + timedelta(minutes=30)
    for user in (first, second):
        start_shift(operator=user, workstation=station, shift_id=shift.id, at=AT)
        join_job(operator=user, job=job, at=AT)
        leave_job(operator=user, job=job, at=end)
        end_shift(operator=user, at=end + timedelta(minutes=1))
    figures = labour(job=job)
    assert figures["elapsed_minutes"] == 30
    assert figures["labour_minutes"] == 60
    assert figures["closed_intervals"] == 2
    assert figures["open_intervals"] == 0
    assert_no_engine_words(figures)

    third = make_user("op-labour-3", "operator")
    later = AT + timedelta(hours=2)
    start_shift(operator=third, workstation=station, shift_id=shift.id, at=later)
    join_job(operator=third, job=job, at=later)
    join_job(operator=third, job=other, at=later)
    leave_job(operator=third, job=job, at=later + timedelta(minutes=30))
    leave_job(operator=third, job=other, at=later + timedelta(minutes=30))
    end_shift(operator=third, at=later + timedelta(minutes=31))
    own = labour(operator=third)
    assert own["closed_intervals"] == 2
    assert own["elapsed_minutes"] == 30
    assert own["labour_minutes"] == 30


@pytest.mark.django_db
def test_handover_leaves_the_job_and_the_next_operator_takes_it(site, job, make_user):
    station = _station(site)
    shift = _days(site)
    first = make_user("op-hand-1", "operator")
    second = make_user("op-hand-2", "operator")
    actor = Actor(first)
    started = start_job(
        actor=actor, idempotency_key=key(), job_id=job.pk, station_id=station.pk, now=AT)
    record_quantity(
        actor=actor, idempotency_key=key(), session_id=started.session.pk,
        method="ADDITIONAL", value=4, now=AT)
    reason = ReasonCode.objects.create(
        site=site, kind="SCRAP", code="DMG", name="Damaged", operator_selectable=True,
        applies_to=["FIRST_PASS_SCRAP"])
    record_disposition(
        command="scrap", actor=actor, idempotency_key=key(), job_id=job.pk,
        station_id=station.pk, quantity=1, reason_id=reason.pk, now=AT)
    paused = pause_job(
        actor=actor, idempotency_key=key(), session_id=started.session.pk, now=AT)
    resume_job(actor=actor, idempotency_key=key(), session_id=started.session.pk, now=AT)
    pause = PauseInterval.objects.get(pause_event=paused.events[0])
    pause_snapshot = (
        pause.started_at, pause.ended_at, pause.classification_status, pause.reason_id)
    quality = JobQuality.objects.get(job=job)
    events_before = ProductionEvent.objects.filter(job=job).count()
    session_id = started.session.id

    start_shift(operator=first, workstation=station, shift_id=shift.id, at=AT)
    join_job(operator=first, job=job, at=AT)
    closed = end_shift(operator=first, at=AT + timedelta(minutes=30))
    job_interval = next(row for row in closed if row.job_id == job.id)
    assert job_interval.ended_at == AT + timedelta(minutes=30)
    assert job_interval.data_quality == "CONFIRMED"

    job.refresh_from_db()
    session = ProductionSession.objects.get(pk=session_id)
    pause.refresh_from_db()
    quality.refresh_from_db()
    assert job.state.status == "IN_PROGRESS"
    assert job.state.processed_total == 4
    assert session.state == "ACTIVE"
    assert session.ended_at is None
    assert quality.processed_total == 4
    assert quality.first_pass_scrap == 1
    assert (pause.started_at, pause.ended_at, pause.classification_status, pause.reason_id) == (
        pause_snapshot)
    assert ProductionEvent.objects.filter(job=job).count() == events_before
    assert ProductionJob.objects.count() == 1
    screen = coverage(workstation=station, at=AT + timedelta(minutes=30))
    assert screen["production_running"] is True
    assert screen["unattended"] is True
    assert screen["open_interval_count"] == 0
    assert screen["session_state"] == "ACTIVE"
    assert_no_engine_words(screen)

    start_shift(operator=second, workstation=station, shift_id=shift.id,
                at=AT + timedelta(minutes=30))
    taken = join_job(operator=second, job=job, at=AT + timedelta(minutes=30))
    assert taken.job_id == job.id
    assert ProductionJob.objects.count() == 1
    assert ProductionSession.objects.get(pk=session_id).state == "ACTIVE"
    assert job.state.processed_total == 4
    assert ParticipationInterval.objects.filter(job=job).count() == 2
    attended = coverage(workstation=station, at=AT + timedelta(minutes=30))
    assert attended["unattended"] is False
    assert attended["open_interval_count"] == 1


@pytest.mark.django_db
def test_an_interval_past_the_shift_is_flagged_and_keeps_its_times(site, job, make_user):
    station = _station(site)
    shift = _days(site)
    operator = make_user("op-uncertain", "operator")
    start = datetime(2026, 1, 13, 13, tzinfo=UTC)
    finish = datetime(2026, 1, 13, 15, tzinfo=UTC)
    start_shift(operator=operator, workstation=station, shift_id=shift.id, at=start)
    join_job(operator=operator, job=job, at=start)
    open_screen = coverage(workstation=station, at=finish)
    assert open_screen["intervals"][0]["data_quality"] == "CONFIRMED"
    assert open_screen["intervals"][0]["reconciliation"] == "needs_reconciliation"
    assert open_screen["uncertain_intervals"][0]["reconciliation"] == "needs_reconciliation"
    closed = end_shift(operator=operator, at=finish)
    row = next(item for item in closed if item.job_id == job.id)
    assert row.started_at == start
    assert row.ended_at == finish
    assert row.data_quality == "UNCERTAIN"
    assert row.scheduled_shift_id == shift.id
    flagged = coverage(workstation=station, at=finish)
    assert flagged["uncertain_intervals"][0]["started_at"] == start.isoformat()
    assert flagged["uncertain_intervals"][0]["ended_at"] == finish.isoformat()
    assert flagged["uncertain_intervals"][0]["reconciliation"] == "needs_reconciliation"


@pytest.mark.django_db
def test_uncertain_quantity_keeps_occurred_at(site, job, make_user):
    station = _station(site)
    operator = make_user("op-qty", "operator")
    actor = Actor(operator)
    started = start_job(
        actor=actor, idempotency_key=key(), job_id=job.pk, station_id=station.pk, now=AT)
    recorded = record_quantity(
        actor=actor, idempotency_key=key(), session_id=started.session.pk,
        method="ADDITIONAL", value=2, now=AT)
    event = recorded.events[0]
    original = event.occurred_at
    attributed = quantity_attribution(job=job)
    event.refresh_from_db()
    assert event.occurred_at == original
    assert attributed["quantities"][0]["occurred_at"] == original.isoformat()
    assert attributed["quantities"][0]["attribution"] == "uncertain_shift_attribution"
    assert attributed["quantities"][0]["shift"] is None
    assert attributed["quantities"][0]["calendar_status"] == "missing"
    assert_no_engine_words(attributed)

    _days(site)
    resolved = quantity_attribution(job=job)
    event.refresh_from_db()
    assert event.occurred_at == original
    assert resolved["quantities"][0]["occurred_at"] == original.isoformat()
    assert resolved["quantities"][0]["attribution"] == "resolved"
    assert resolved["quantities"][0]["shift"]["name"] == "Days"


def _running(site, job, user, station):
    actor = Actor(user)
    started = start_job(
        actor=actor, idempotency_key=key(), job_id=job.pk, station_id=station.pk)
    record_quantity(
        actor=actor, idempotency_key=key(), session_id=started.session.pk,
        method="ADDITIONAL", value=4)
    return started


@pytest.mark.django_db
def test_api_confirms_the_suggested_shift_and_hands_the_job_over(
        api_client, site, job, make_user):
    station = _station(site)
    shift = _all_day(site)
    operator = make_user("op-api", "operator")
    incoming = make_user("op-next", "operator")
    started = _running(site, job, operator, station)
    events_before = set(ProductionEvent.objects.filter(job=job).values_list("id", flat=True))
    processed = job.state.processed_total

    api_client.force_login(operator)
    suggestion = api_client.get(
        "/api/v1/participation/suggested-shift/", {"workstation": station.id})
    assert suggestion.status_code == 200, suggestion.content
    body = suggestion.json()
    assert body["status"] == "ok"
    assert body["shift"]["id"] == str(shift.id)
    assert_no_engine_words(body)

    refused = api_client.post("/api/v1/participation/start/", {
        "workstation": str(station.id), "shift": str(uuid.uuid4()),
        "operator": operator.id, "local_start": "06:00:00", "performance": 1,
    }, format="json")
    assert_error(refused, 400, "validation_error")
    assert ParticipationInterval.objects.count() == 0
    assert Shift.objects.count() == 1

    created = api_client.post("/api/v1/participation/start/", {
        "workstation": str(station.id), "shift": body["shift"]["id"],
    }, format="json")
    assert created.status_code == 201, created.content
    assert created.json()["scheduled_shift"]["id"] == str(shift.id)
    assert created.json()["job"] is None
    assert created.json()["operator"]["username"] == "op-api"
    assert created.json()["operator"]["display_name"] == "op-api"
    assert_no_engine_words(created.json())

    joined = api_client.post("/api/v1/participation/join/", {"job": str(job.id)}, format="json")
    assert joined.status_code == 200, joined.content
    assert joined.json()["job"]["job_number"] == job.job_number
    screen = api_client.get("/api/v1/participation/coverage/", {"workstation": station.id})
    assert screen.status_code == 200, screen.content
    assert screen.json()["unattended"] is False
    assert screen.json()["production_running"] is True

    ended = api_client.post("/api/v1/participation/end/", {}, format="json")
    assert ended.status_code == 200, ended.content
    assert ended.json()["intervals"][0]["ended_at"] is not None
    job.refresh_from_db()
    session = ProductionSession.objects.get(pk=started.session.pk)
    assert job.state.status == "IN_PROGRESS"
    assert job.state.processed_total == processed
    assert session.state == "ACTIVE"
    assert session.ended_at is None
    stored_ids = set(ProductionEvent.objects.filter(job=job).values_list("id", flat=True))
    assert stored_ids == events_before
    alone = api_client.get("/api/v1/participation/coverage/", {"workstation": station.id})
    assert alone.json()["unattended"] is True
    assert alone.json()["session_state"] == "ACTIVE"
    assert_no_engine_words(alone.json())

    api_client.force_login(incoming)
    incoming_shift = api_client.get(
        "/api/v1/participation/suggested-shift/", {"workstation": station.id}).json()
    taken = api_client.post("/api/v1/participation/start/", {
        "workstation": str(station.id), "shift": incoming_shift["shift"]["id"],
    }, format="json")
    assert taken.status_code == 201, taken.content
    joined_again = api_client.post(
        "/api/v1/participation/join/", {"job": str(job.id)}, format="json")
    assert joined_again.status_code == 200, joined_again.content
    assert ProductionJob.objects.count() == 1
    assert ParticipationInterval.objects.filter(job=job).count() == 2
    assert ProductionSession.objects.get(pk=session.pk).state == "ACTIVE"
    assert job.state.processed_total == processed
    api_client.force_login(make_user("labour-reader", "supervisor"))
    figures = api_client.get("/api/v1/participation/labour/", {"job": str(job.id)})
    assert figures.status_code == 200, figures.content
    assert "labour_minutes" in figures.json()
    assert_no_engine_words(figures.json())


@pytest.mark.django_db
def test_api_reports_missing_and_conflicting_calendars(api_client, site, make_user):
    station = _station(site)
    operator = make_user("op-gap", "operator")
    api_client.force_login(operator)
    missing = api_client.get("/api/v1/participation/suggested-shift/", {"workstation": station.id})
    assert missing.status_code == 200, missing.content
    assert missing.json()["status"] == "missing"
    assert missing.json()["shift"] is None
    refused = api_client.post("/api/v1/participation/start/", {
        "workstation": str(station.id), "shift": str(uuid.uuid4()),
    }, format="json")
    assert_error(refused, 409, "calendar_missing")
    assert ParticipationInterval.objects.count() == 0

    _all_day(site, station, "Early")
    _all_day(site, station, "Late")
    conflict = api_client.get("/api/v1/participation/suggested-shift/", {"workstation": station.id})
    assert conflict.status_code == 200, conflict.content
    assert conflict.json()["status"] == "conflict"
    assert conflict.json()["shift"] is None
    assert conflict.json()["conflicts"]
    suggested = conflict.json()["conflicts"][0]["assignments"][0]["shift"]["id"]
    blocked = api_client.post("/api/v1/participation/start/", {
        "workstation": str(station.id), "shift": suggested,
    }, format="json")
    assert_error(blocked, 409, "calendar_conflict")
    assert ParticipationInterval.objects.count() == 0
    assert Shift.objects.count() == 2


@pytest.mark.django_db
def test_logout_leaves_the_session_and_the_interval(api_client, site, job, make_user):
    station = _station(site)
    shift = _all_day(site)
    operator = make_user("op-out", "operator")
    started = _running(site, job, operator, station)
    api_client.force_login(operator)
    assert ParticipationInterval.objects.count() == 0
    created = api_client.post("/api/v1/participation/start/", {
        "workstation": str(station.id), "shift": str(shift.id),
    }, format="json")
    assert created.status_code == 201, created.content
    joined = api_client.post("/api/v1/participation/join/", {"job": str(job.id)}, format="json")
    assert joined.status_code == 200, joined.content
    events_before = ProductionEvent.objects.count()
    pauses_before = PauseInterval.objects.count()

    assert api_client.post("/api/v1/auth/logout/").status_code == 204
    assert api_client.get("/api/v1/auth/me/").status_code == 401
    session = ProductionSession.objects.get(pk=started.session.pk)
    assert session.state == "ACTIVE"
    assert session.ended_at is None
    assert job.state.status == "IN_PROGRESS"
    interval = ParticipationInterval.objects.get(job=job)
    assert interval.ended_at is None
    assert ProductionEvent.objects.count() == events_before
    assert PauseInterval.objects.count() == pauses_before
    assert not ProductionEvent.objects.filter(event_type="DOWNTIME_STARTED").exists()

    api_client.force_login(operator)
    pause_job(actor=Actor(operator), idempotency_key=key(), session_id=session.pk)
    events_before = ProductionEvent.objects.count()
    assert api_client.post("/api/v1/auth/logout/").status_code == 204
    session.refresh_from_db()
    interval.refresh_from_db()
    assert session.state == "PAUSED"
    assert interval.ended_at is None
    assert ProductionEvent.objects.count() == events_before
    assert ProductionEvent.objects.filter(job=job, event_type="JOB_PAUSED").count() == 1


@pytest.mark.django_db
def test_join_job_is_idempotent_when_already_on_the_job(site, job, make_user):
    station = _station(site)
    shift = _days(site)
    operator = make_user("op-idem", "operator")
    start_shift(operator=operator, workstation=station, shift_id=shift.id, at=AT)
    first = join_job(operator=operator, job=job, at=AT)
    second = join_job(operator=operator, job=job, at=AT + timedelta(minutes=5))
    assert second.pk == first.pk


@pytest.mark.django_db
def test_join_after_handover_does_not_backdate_into_a_closed_interval(site, job, make_user):
    station = _station(site)
    shift = _days(site)
    operator = make_user("op-rejoin", "operator")
    actor = Actor(operator)
    started = start_job(
        actor=actor, idempotency_key=key(), job_id=job.pk, station_id=station.pk, now=AT)
    start_shift(operator=operator, workstation=station, shift_id=shift.id, at=AT)
    join_job(operator=operator, job=job, at=AT)
    end_shift(operator=operator, at=AT + timedelta(minutes=30))

    shift_again = AT + timedelta(minutes=30)
    join_at = AT + timedelta(minutes=35)
    start_shift(operator=operator, workstation=station, shift_id=shift.id, at=shift_again)
    joined = join_job(operator=operator, job=job, at=join_at)
    assert joined.started_at >= shift_again
    assert joined.started_at <= join_at
    assert ParticipationInterval.objects.filter(operator=operator, job=job).count() == 2
    assert started.session.state == "ACTIVE"


@pytest.mark.django_db
def test_the_next_operator_is_not_given_the_earlier_session(site, job, make_user):
    station = _station(site)
    shift = _all_day(site)
    starter = make_user("op-start", "operator")
    incoming = make_user("op-next", "operator")
    now = timezone.now()
    shift_at = now - timedelta(seconds=120)
    session_at = now - timedelta(seconds=60)
    join_at = now - timedelta(seconds=5)
    start_shift(operator=starter, workstation=station, shift_id=shift.id, at=shift_at)
    started = start_job(
        actor=Actor(starter), idempotency_key=key(), job_id=job.pk, station_id=station.pk,
        occurred_at=session_at, now=now)
    assert started.session.started_by_id == starter.id
    start_shift(operator=incoming, workstation=station, shift_id=shift.id, at=shift_at)
    joined = join_job(operator=incoming, job=job, at=join_at)
    assert joined.started_at == join_at
    assert joined.started_at > started.session.started_at


@pytest.mark.django_db
def test_participation_permissions(api_client, site, job, make_user):
    station = _station(site)
    shift = _all_day(site)
    operator = make_user("op-perm", "operator")
    reporting = make_user("rep-perm", "reporting")
    labour_url = f"/api/v1/participation/labour/?job={job.id}"
    reads = [
        f"/api/v1/participation/suggested-shift/?workstation={station.id}",
        f"/api/v1/participation/coverage/?workstation={station.id}",
        f"/api/v1/participation/attribution/?job={job.id}",
    ]
    writes = [
        ("/api/v1/participation/start/", {"workstation": str(station.id), "shift": str(shift.id)}),
        ("/api/v1/participation/join/", {"job": str(job.id)}),
        ("/api/v1/participation/leave/", {"job": str(job.id)}),
        ("/api/v1/participation/end/", {}),
    ]
    for path in reads:
        assert_error(api_client.get(path), 401, "not_authenticated")
    for path, payload in writes:
        assert_error(api_client.post(path, payload, format="json"), 401, "not_authenticated")

    assert_error(api_client.get(labour_url), 401, "not_authenticated")
    api_client.force_login(reporting)
    assert api_client.get(labour_url).status_code == 200
    for path in reads:
        assert_error(api_client.get(path), 403, "permission_denied")
    for path, payload in writes:
        assert_error(api_client.post(path, payload, format="json"), 403, "permission_denied")
    assert_error(api_client.post("/api/v1/calendar/shifts/", {
        "site": str(site.id), "name": "Operator shift", "local_start": "06:00:00",
        "local_end": "14:00:00", "effective_from": "2026-01-01", "working_days": DAY,
    }, format="json"), 403, "permission_denied")

    api_client.force_login(operator)
    assert_error(api_client.get(labour_url), 403, "permission_denied")
    assert_error(api_client.post("/api/v1/calendar/shifts/", {
        "site": str(site.id), "name": "Operator shift", "local_start": "06:00:00",
        "local_end": "14:00:00", "effective_from": "2026-01-01", "working_days": DAY,
    }, format="json"), 403, "permission_denied")
    assert api_client.get(reads[0]).status_code == 200
    assert Shift.objects.count() == 1


@pytest.mark.django_db
def test_api_start_at_another_workstation_hands_over_and_joins_destination(
        api_client, site, job, make_user, monkeypatch):
    from apps.masterdata.models import ProductionCell

    cell = ProductionCell.objects.create(site=site, area=job.cell, code="PACK", name="Packing")
    origin = Station.objects.create(
        site=site, cell=job.cell, production_cell=cell, code="WS1", name="Assembly")
    target = _station(site, "WS2")
    operator = make_user("shift-transfer", "operator")
    colleague = make_user("shift-transfer-colleague", "operator")
    _all_day(site)
    shift = _shift(site, "Local night", time(0, 0), time(0, 0), station=target)
    destination_job = ProductionJob.objects.create(
        site=site, product=job.product, operation=job.operation, cell=job.cell, job_number="J2",
        quantity_mode="BATCH", planned_quantity=10)
    origin_run = _running(site, job, operator, origin)
    destination_run = _running(site, destination_job, colleague, target)
    origin_shift = suggest_shift(workstation=origin, at=timezone.now())["shift"]["id"]
    api_client.force_login(operator)
    started = api_client.post("/api/v1/participation/start/", {
        "workstation": str(origin.pk), "shift": origin_shift,
    }, format="json")
    assert started.status_code == 201
    joined = api_client.post(
        "/api/v1/participation/join/", {"job": str(job.pk)}, format="json")
    assert joined.status_code == 200
    old_interval = ParticipationInterval.objects.get(pk=joined.json()["id"])
    event_count = ProductionEvent.objects.count()

    moment = timezone.now() + timedelta(seconds=1)
    monkeypatch.setattr(timezone, "now", lambda: moment)
    refused = api_client.post("/api/v1/participation/start/", {
        "workstation": str(target.pk), "shift": origin_shift,
    }, format="json")
    assert_error(refused, 409, "shift_not_suggested")
    old_interval.refresh_from_db()
    assert old_interval.ended_at is None

    move = {"workstation": str(target.pk), "shift": str(shift.pk)}
    transferred = api_client.post("/api/v1/participation/start/", move, format="json")
    assert transferred.status_code == 201, transferred.content
    payload = transferred.json()
    assert payload["transferred_from"] == {
        "id": str(origin.pk), "code": "WS1", "name": "Assembly",
        "production_cell": {"id": str(cell.pk), "code": "PACK", "name": "Packing"},
    }
    assert payload["job"]["id"] == str(destination_job.pk)
    old_interval.refresh_from_db()
    current = ParticipationInterval.objects.get(operator=operator, ended_at__isnull=True)
    assert old_interval.ended_at == current.started_at == moment
    assert current.job_id == destination_job.pk
    assert current.workstation_id == target.pk
    assert current.scheduled_shift_id == shift.pk
    for run in (origin_run, destination_run):
        run.session.refresh_from_db()
        assert run.session.state == "ACTIVE"
        assert run.session.ended_at is None
    assert ProductionEvent.objects.count() == event_count

    retried = api_client.post("/api/v1/participation/start/", move, format="json")
    assert retried.status_code == 200
    assert retried.json()["id"] == payload["id"]
    assert "transferred_from" not in retried.json()
    coverage_response = api_client.get(
        "/api/v1/participation/coverage/", {"workstation": target.pk})
    assert coverage_response.json()["unattended"] is False
    assert coverage_response.json()["production_running"] is True


@pytest.mark.django_db
def test_api_same_station_retry_survives_the_shift_ending(api_client, site, make_user, monkeypatch):
    station = _station(site)
    shift = _days(site)
    operator = make_user("shift-retry-rollover", "operator")
    api_client.force_login(operator)
    payload = {"workstation": str(station.pk), "shift": str(shift.pk)}
    monkeypatch.setattr(timezone, "now", lambda: AT)
    started = api_client.post("/api/v1/participation/start/", payload, format="json")
    assert started.status_code == 201
    monkeypatch.setattr(timezone, "now", lambda: AT + timedelta(hours=5))
    assert suggest_shift(workstation=station, at=timezone.now())["status"] == "none"
    replay = api_client.post("/api/v1/participation/start/", payload, format="json")
    assert replay.status_code == 200, replay.content
    assert replay.json()["id"] == started.json()["id"]
    row = ParticipationInterval.objects.get(operator=operator)
    assert row.started_at == AT and row.ended_at is None


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("same_station", [True, False], ids=["same-station", "two-stations"])
def test_concurrent_api_claims_never_leave_two_open_intervals(site, make_user, same_station):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.contrib.auth.models import Group
    from django.db import connections
    from rest_framework.test import APIClient

    station = _station(site)
    other = station if same_station else _station(site, "ST-02")
    shift = _all_day(site)
    Group.objects.get_or_create(name="operator")
    operator = make_user("parallel-shift-claim", "operator")
    barrier = Barrier(2)

    def claim(target):
        client = APIClient()
        client.force_authenticate(user=operator)
        try:
            barrier.wait(timeout=10)
            response = client.post("/api/v1/participation/start/", {
                "workstation": str(target.pk), "shift": str(shift.pk),
            }, format="json")
            assert response.status_code in {200, 201}, response.content
            return response.status_code, response.json()["id"]
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(claim, (station, other)))
    rows = list(ParticipationInterval.objects.filter(operator=operator).order_by("started_at"))
    assert sum(row.ended_at is None for row in rows) == 1
    if same_station:
        assert sorted(status for status, _ in results) == [200, 201]
        assert len({row_id for _, row_id in results}) == len(rows) == 1
    else:
        assert sorted(status for status, _ in results) == [201, 201]
        assert len(rows) == 2
        assert rows[0].ended_at == rows[1].started_at
