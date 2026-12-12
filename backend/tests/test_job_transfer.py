"""Transfer a suspended job by starting it at another workstation.

The job id, processed quantity, quality events, and the earlier session stay
where they were. The new session is at the destination. Quantity is not copied.
"""

import uuid
from datetime import UTC, date, datetime, time, timedelta

import pytest
from rest_framework.test import APIClient

from apps.calendar.models import CalendarAssignment, Shift
from apps.core.errors import ApiError
from apps.events.models import ProductionEvent
from apps.jobs.actor import Actor
from apps.jobs.models import JobState, ProductionJob, ProductionSession
from apps.jobs.services import (
    complete_job,
    pause_job,
    record_quantity,
    resume_job,
    start_job,
    suspend_job,
)
from apps.masterdata.models import ReasonCode, Site, Station
from apps.oee.assemble import workstation_parts
from apps.participation.models import ParticipationInterval
from apps.participation.services import end_shift, start_shift
from apps.quality.models import JobQuality
from apps.quality.services import record_disposition

from .test_api_auth import assert_error

NOW = datetime(2026, 6, 15, 10, 0, tzinfo=UTC)
OPEN = date(2026, 1, 1)
DAY = [1, 2, 3, 4, 5, 6, 7]


def key():
    return uuid.uuid4().hex


def _minutes(n):
    return NOW + timedelta(minutes=n)


def _all_day(site, station, name):
    row = Shift.objects.create(
        site=site, name=name, local_start=time(0, 0), local_end=time(0, 0),
        effective_from=OPEN, working_days=DAY)
    CalendarAssignment.objects.create(
        site=site, name=name, shift=row, effective_from=OPEN, workstation=station)
    return row


def _actor(make_user, name="op-transfer"):
    return Actor(make_user(name, "operator"))


def _station(site, code):
    return Station.objects.create(site=site, code=code, name=code)


def _reasons(site):
    scrap = ReasonCode.objects.create(
        site=site, kind="SCRAP", code="DMG", name="Damaged", operator_selectable=True,
        applies_to=["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    rework = ReasonCode.objects.create(
        site=site, kind="REWORK", code="ASM", name="Assemble again", operator_selectable=True,
        applies_to=["REWORK_REQUIRED"])
    return scrap, rework


def _suspend(actor, session, at):
    return suspend_job(
        actor=actor, idempotency_key=key(), session_id=session.pk,
        reason_text="Move to another bench", now=at)


def _run_until_suspended(site, actor, station):
    job = ProductionJob.objects.create(
        site=site, job_number="J-MOVE", product=_product(site), operation=_operation(site),
        station=station, quantity_mode="BATCH", planned_quantity=10)
    scrap, rework = _reasons(site)
    started = start_job(
        actor=actor, idempotency_key=key(), job_id=job.pk, station_id=station.pk,
        now=_minutes(5))
    record_quantity(
        actor=actor, idempotency_key=key(), session_id=started.session.pk,
        method="ADDITIONAL", value=4, now=_minutes(10))
    record_disposition(
        command="scrap", actor=actor, idempotency_key=key(), job_id=job.pk,
        station_id=station.pk, quantity=1, reason_id=scrap.pk, now=_minutes(15))
    record_disposition(
        command="rework_required", actor=actor, idempotency_key=key(), job_id=job.pk,
        station_id=station.pk, quantity=1, reason_id=rework.pk, now=_minutes(16))
    _suspend(actor, started.session, _minutes(20))
    job.refresh_from_db()
    return job, started.session


def _product(site):
    from apps.masterdata.models import Product
    return Product.objects.create(site=site, code="P-MOVE", name="Moved part")


def _operation(site):
    from apps.masterdata.models import Operation
    return Operation.objects.create(site=site, code="OP-MOVE", name="Move op")


def _quality_stamp(job):
    return list(
        ProductionEvent.objects.filter(
            job=job,
            event_type__in=["SCRAP_RECORDED", "REWORK_RECORDED"],
        ).order_by("sequence").values_list("id", "station_id", "quantity", "quantity_category"))


@pytest.mark.django_db
def test_suspended_job_transfers_to_another_workstation_at_the_same_site(site, make_user):
    actor = _actor(make_user)
    origin = _station(site, "ST-A")
    target = _station(site, "ST-B")
    _all_day(site, origin, "Days A")
    _all_day(site, target, "Days B")
    start_shift(operator=actor.user, workstation=origin, shift_id=_shift_id(origin), at=NOW)
    job, first = _run_until_suspended(site, actor, origin)
    end_shift(operator=actor.user, at=_minutes(25))
    closed = ParticipationInterval.objects.get(operator=actor.user, workstation=origin)
    closed_stamp = (
        closed.id, closed.started_at, closed.ended_at, closed.workstation_id, closed.job_id)
    quality_before = _quality_stamp(job)
    job_id, job_number = job.id, job.job_number
    assigned = job.station_id

    transfer_key = key()
    moved = start_job(
        actor=actor, idempotency_key=transfer_key, job_id=job.pk, station_id=target.pk,
        now=_minutes(40))
    replay = start_job(
        actor=actor, idempotency_key=transfer_key, job_id=job.pk, station_id=target.pk,
        now=_minutes(40))

    assert moved.created is True
    assert replay.created is False
    assert replay.session.pk == moved.session.pk
    assert moved.job.id == job_id
    assert moved.job.job_number == job_number
    assert moved.job.station_id == assigned
    assert moved.session.station_id == target.pk
    assert moved.session.state == "ACTIVE"
    assert [event.event_type for event in moved.events] == ["JOB_STARTED"]
    assert moved.events[0].quantity is None
    assert moved.events[0].payload["transferred_from_workstation_id"] == str(origin.pk)
    assert ProductionEvent.objects.filter(job=job, event_type="JOB_STARTED").count() == 2

    first.refresh_from_db()
    assert first.station_id == origin.pk
    assert first.state == "ENDED"
    assert first.end_reason == "SUSPENDED_MANUAL"
    assert JobState.objects.get(job=job).processed_total == 4
    assert _quality_stamp(job) == quality_before
    quality = JobQuality.objects.get(job=job)
    assert quality.first_pass_scrap == 1
    assert quality.rework_required == 1

    closed.refresh_from_db()
    assert closed_stamp == (
        closed.id, closed.started_at, closed.ended_at, closed.workstation_id, closed.job_id)
    opened = ParticipationInterval.objects.get(operator=actor.user, ended_at__isnull=True)
    assert opened.workstation_id == target.pk
    assert opened.job_id == job.id
    assert opened.id != closed.id

    record_quantity(
        actor=actor, idempotency_key=key(), session_id=moved.session.pk,
        method="ADDITIONAL", value=2, now=_minutes(50))
    window = (NOW, _minutes(180))
    made_at_origin = sum(row.quantity for row in workstation_parts(origin.pk, *window)["outputs"])
    made_at_target = sum(row.quantity for row in workstation_parts(target.pk, *window)["outputs"])
    assert made_at_origin == 4
    assert made_at_target == 2
    assert JobState.objects.get(job=job).processed_total == 6
    assert JobQuality.objects.get(job=job).first_pass_scrap == 1
    later_scrap = ProductionEvent.objects.get(job=job, quantity_category="FIRST_PASS_SCRAP")
    assert later_scrap.station_id == origin.pk
    sessions = list(ProductionSession.objects.filter(job=job).order_by("started_at"))
    assert [session.station_id for session in sessions] == [origin.pk, target.pk]


@pytest.mark.django_db
def test_transfer_joins_an_operator_already_on_the_target_shift(site, make_user):
    actor = _actor(make_user, "op-joined")
    origin = _station(site, "ST-A2")
    target = _station(site, "ST-B2")
    _all_day(site, origin, "Days origin")
    target_shift = _all_day(site, target, "Days target")
    start_shift(operator=actor.user, workstation=origin, shift_id=_shift_id(origin), at=NOW)
    job, _first = _run_until_suspended(site, actor, origin)
    end_shift(operator=actor.user, at=_minutes(25))
    closed_id = ParticipationInterval.objects.get(workstation=origin).id
    start_shift(
        operator=actor.user, workstation=target, shift_id=target_shift.id, at=_minutes(30))
    before = ParticipationInterval.objects.get(operator=actor.user, ended_at__isnull=True)
    assert before.job_id is None
    assert before.workstation_id == target.pk

    start_job(
        actor=actor, idempotency_key=key(), job_id=job.pk, station_id=target.pk,
        now=_minutes(40))

    before.refresh_from_db()
    assert before.ended_at == _minutes(40)
    assert before.job_id is None
    opened = ParticipationInterval.objects.get(operator=actor.user, ended_at__isnull=True)
    assert opened.workstation_id == target.pk
    assert opened.job_id == job.id
    assert opened.scheduled_shift_id == target_shift.id
    assert ParticipationInterval.objects.get(pk=closed_id).ended_at == _minutes(25)
    assert Shift.objects.filter(site=site).count() == 2


@pytest.mark.django_db
def test_transfer_refuses_when_the_target_has_no_shift(site, make_user):
    actor = _actor(make_user, "op-noshift")
    origin = _station(site, "ST-A3")
    target = _station(site, "ST-B3")
    _all_day(site, origin, "Days only origin")
    start_shift(operator=actor.user, workstation=origin, shift_id=_shift_id(origin), at=NOW)
    job, _first = _run_until_suspended(site, actor, origin)
    end_shift(operator=actor.user, at=_minutes(25))

    with pytest.raises(ApiError) as caught:
        start_job(
            actor=actor, idempotency_key=key(), job_id=job.pk, station_id=target.pk,
            now=_minutes(40))
    assert caught.value.status_code == 409
    assert caught.value.get_codes() == "shift_not_open"
    assert JobState.objects.get(job=job).status == "SUSPENDED"
    assert ProductionSession.objects.filter(job=job, station=target).count() == 0
    assert ParticipationInterval.objects.filter(workstation=target).count() == 0


@pytest.mark.django_db
def test_transfer_refuses_an_open_shift_at_another_workstation(site, make_user):
    actor = _actor(make_user, "op-busy")
    origin = _station(site, "ST-A4")
    target = _station(site, "ST-B4")
    _all_day(site, origin, "Days busy")
    _all_day(site, target, "Days busy target")
    start_shift(operator=actor.user, workstation=origin, shift_id=_shift_id(origin), at=NOW)
    job, _first = _run_until_suspended(site, actor, origin)
    open_row = ParticipationInterval.objects.get(operator=actor.user, ended_at__isnull=True)

    with pytest.raises(ApiError) as caught:
        start_job(
            actor=actor, idempotency_key=key(), job_id=job.pk, station_id=target.pk,
            now=_minutes(40))
    assert caught.value.status_code == 409
    assert caught.value.get_codes() == "already_on_shift"
    open_row.refresh_from_db()
    assert open_row.ended_at is None
    assert open_row.workstation_id == origin.pk
    assert JobState.objects.get(job=job).status == "SUSPENDED"


@pytest.mark.django_db
def test_transfer_rejects_a_workstation_at_another_site(site, make_user):
    actor = _actor(make_user, "op-site")
    origin = _station(site, "ST-A5")
    _all_day(site, origin, "Days home")
    job, _first = _run_until_suspended(site, actor, origin)
    # Suspend resolves a free-text reason against the earliest site id. Create
    # the foreign site after the job is suspended so that lookup stays on site.
    other = Site.objects.create(code="other-site", name="Other", time_zone="UTC")
    elsewhere = _station(other, "ST-X")

    with pytest.raises(ApiError) as caught:
        start_job(
            actor=actor, idempotency_key=key(), job_id=job.pk, station_id=elsewhere.pk,
            now=_minutes(40))
    assert caught.value.status_code == 403
    assert caught.value.get_codes() == "workstation_not_authorised"
    assert JobState.objects.get(job=job).status == "SUSPENDED"
    assert ProductionSession.objects.filter(station=elsewhere).count() == 0


@pytest.mark.django_db
def test_transfer_rejects_an_inactive_workstation(site, make_user):
    actor = _actor(make_user, "op-inactive")
    origin = _station(site, "ST-A6")
    target = _station(site, "ST-B6")
    target.is_active = False
    target.save(update_fields=["is_active"])
    job, _first = _run_until_suspended(site, actor, origin)

    with pytest.raises(ApiError) as caught:
        start_job(
            actor=actor, idempotency_key=key(), job_id=job.pk, station_id=target.pk,
            now=_minutes(40))
    assert caught.value.status_code == 400
    assert caught.value.get_codes() == "workstation_inactive"
    assert JobState.objects.get(job=job).status == "SUSPENDED"


@pytest.mark.django_db
def test_transfer_rejects_a_job_that_is_not_suspended(site, make_user):
    actor = _actor(make_user, "op-state")
    origin = _station(site, "ST-A7")
    target = _station(site, "ST-B7")
    running = ProductionJob.objects.create(
        site=site, job_number="J-RUN", product=_product(site), operation=_operation(site),
        station=origin, quantity_mode="BATCH", planned_quantity=4)
    started = start_job(
        actor=actor, idempotency_key=key(), job_id=running.pk, station_id=origin.pk, now=NOW)
    record_quantity(
        actor=actor, idempotency_key=key(), session_id=started.session.pk,
        method="ADDITIONAL", value=4, now=_minutes(5))
    with pytest.raises(ApiError) as in_progress:
        start_job(
            actor=actor, idempotency_key=key(), job_id=running.pk, station_id=target.pk,
            now=_minutes(10))
    assert in_progress.value.status_code == 409
    assert in_progress.value.get_codes() == "transfer_not_suspended"
    assert started.session.station_id == origin.pk
    assert JobState.objects.get(job=running).status == "IN_PROGRESS"

    complete_job(
        actor=actor, idempotency_key=key(), session_id=started.session.pk, now=_minutes(15))
    with pytest.raises(ApiError) as completed:
        start_job(
            actor=actor, idempotency_key=key(), job_id=running.pk, station_id=target.pk,
            now=_minutes(20))
    assert completed.value.status_code == 409
    assert completed.value.get_codes() == "transfer_not_suspended"
    assert JobState.objects.get(job=running).status == "COMPLETED"
    assert ProductionSession.objects.filter(job=running, station=target).count() == 0


@pytest.mark.django_db
def test_resume_at_another_workstation_is_not_a_transfer(site, make_user):
    actor = _actor(make_user, "op-resume")
    origin = _station(site, "ST-A8")
    target = _station(site, "ST-B8")
    job = ProductionJob.objects.create(
        site=site, job_number="J-PAUSE", product=_product(site), operation=_operation(site),
        station=origin, quantity_mode="BATCH", planned_quantity=4)
    started = start_job(
        actor=actor, idempotency_key=key(), job_id=job.pk, station_id=origin.pk, now=NOW)
    pause_job(
        actor=actor, idempotency_key=key(), session_id=started.session.pk, now=_minutes(5))
    with pytest.raises(ApiError) as caught:
        resume_job(
            actor=actor, idempotency_key=key(), session_id=started.session.pk,
            workstation_id=target.pk, now=_minutes(10))
    assert caught.value.status_code == 409
    assert caught.value.get_codes() == "transfer_not_suspended"
    started.session.refresh_from_db()
    assert started.session.state == "PAUSED"
    assert started.session.station_id == origin.pk


@pytest.mark.django_db
def test_first_start_at_another_workstation_is_not_a_transfer(site, make_user):
    actor = _actor(make_user, "op-first")
    origin = _station(site, "ST-A9")
    target = _station(site, "ST-B9")
    job = ProductionJob.objects.create(
        site=site, job_number="J-FIRST", product=_product(site), operation=_operation(site),
        station=origin, quantity_mode="BATCH", planned_quantity=4)
    started = start_job(
        actor=actor, idempotency_key=key(), job_id=job.pk, station_id=target.pk, now=NOW)
    assert "transferred_from_workstation_id" not in started.events[0].payload
    assert started.session.station_id == target.pk
    assert ParticipationInterval.objects.count() == 0


@pytest.mark.django_db
def test_start_api_accepts_workstation_id_for_a_suspended_job(site, make_user):
    actor = _actor(make_user, "op-api")
    origin = _station(site, "ST-A10")
    target = _station(site, "ST-B10")
    _all_day(site, origin, "Days api")
    _all_day(site, target, "Days api target")
    start_shift(operator=actor.user, workstation=origin, shift_id=_shift_id(origin), at=NOW)
    job, _first = _run_until_suspended(site, actor, origin)
    end_shift(operator=actor.user, at=_minutes(25))
    client = APIClient()
    client.force_login(actor.user)

    mismatch = client.post("/api/v1/production/start/", {
        "job": str(job.pk), "station": str(origin.pk), "workstation_id": str(target.pk),
    }, format="json", HTTP_IDEMPOTENCY_KEY=key())
    assert_error(mismatch, 400, "validation_error")

    transfer_key = key()
    at = _minutes(40).isoformat()
    moved = client.post("/api/v1/production/start/", {
        "job": str(job.pk), "workstation_id": str(target.pk), "trigger": "MANUAL",
        "occurred_at": at,
    }, format="json", HTTP_IDEMPOTENCY_KEY=transfer_key)
    assert moved.status_code == 201
    body = moved.json()
    assert body["job"]["id"] == str(job.pk)
    assert body["job"]["job_number"] == job.job_number
    assert body["job"]["processed_total"] == 4
    assert body["session"]["station"] == str(target.pk)
    started = ProductionEvent.objects.get(
        job=job, event_type="JOB_STARTED", station=target)
    assert started.payload["transferred_from_workstation_id"] == str(origin.pk)

    again = client.post("/api/v1/production/start/", {
        "job": str(job.pk), "workstation_id": str(target.pk), "trigger": "MANUAL",
        "occurred_at": at,
    }, format="json", HTTP_IDEMPOTENCY_KEY=transfer_key)
    assert again.status_code == 200
    assert again["Idempotent-Replayed"] == "true"
    assert ProductionEvent.objects.filter(job=job, event_type="JOB_STARTED").count() == 2

    paused = pause_job(
        actor=actor, idempotency_key=key(), session_id=body["session"]["id"],
        now=_minutes(45))
    refused = client.post("/api/v1/production/resume/", {
        "session": str(paused.session.pk), "workstation_id": str(origin.pk),
    }, format="json", HTTP_IDEMPOTENCY_KEY=key())
    assert_error(refused, 409, "transfer_not_suspended")


def _shift_id(station):
    return CalendarAssignment.objects.get(workstation=station).shift_id
