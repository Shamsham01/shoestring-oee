"""Split remaining planned quantity onto a new job.

The source plan is revised down through PLAN_REVISED. The new job starts at
processed quantity 0. Scrap, rework, and production time stay on the source.
There is no merge.
"""

import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from django.contrib.auth.models import Group
from django.db import connection
from django.urls import NoReverseMatch, reverse

from apps.accounts.roles import ALL_ROLES
from apps.core.errors import ApiError
from apps.events.models import ProductionEvent
from apps.events.services import IdempotencyConflict, rebuild_projections
from apps.jobs import services
from apps.jobs.actor import Actor
from apps.jobs.interruptions import job_time
from apps.jobs.models import JobState, ProductionJob, ProductionSession
from apps.jobs.services import (
    complete_job,
    record_quantity,
    split_remaining_plan,
    start_job,
    suspend_job,
)
from apps.masterdata.models import Operation, Product, ReasonCode, Site, Station
from apps.orders.quantities import quantity_summary
from apps.orders.services import create_order
from apps.quality.models import JobQuality
from apps.quality.services import record_disposition

from .test_api_auth import assert_error

NOW = datetime(2026, 6, 15, 10, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def roles(db):
    # A transactional test flushes the groups the migrations inserted.
    for role in ALL_ROLES:
        Group.objects.get_or_create(name=role.value)


def key():
    return uuid.uuid4().hex


def _minutes(n):
    return NOW + timedelta(minutes=n)


def _supervisor(make_user, name="sup-split"):
    return Actor(make_user(name, "supervisor"))


def _operator(make_user, name="op-split"):
    return Actor(make_user(name, "operator"))


def _product(site, code="P-SPLIT"):
    return Product.objects.create(site=site, code=code, name="Split part")


def _operation(site):
    return Operation.objects.create(site=site, code="OP-SPLIT", name="Split op")


def _station(site, code="ST-A"):
    return Station.objects.create(site=site, code=code, name=code)


def _job(site, station, product, operation, number="J-SPLIT", quantity=10, order=None):
    return ProductionJob.objects.create(
        site=site, job_number=number, product=product, operation=operation,
        station=station, quantity_mode="BATCH", planned_quantity=quantity, order=order)


def _order(actor, product, quantity=10, number="ORD-SPLIT"):
    return create_order(
        actor=actor, idempotency_key=key(), product_id=product.pk,
        order_number=number, planned_quantity=quantity).order


def _reasons(site):
    scrap = ReasonCode.objects.create(
        site=site, kind="SCRAP", code="DMG", name="Damaged", operator_selectable=True,
        applies_to=["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    rework = ReasonCode.objects.create(
        site=site, kind="REWORK", code="ASM", name="Assemble again", operator_selectable=True,
        applies_to=["REWORK_REQUIRED"])
    return scrap, rework


def _produce(operator, job, station, quantity=4, scrap=False):
    started = start_job(
        actor=operator, idempotency_key=key(), job_id=job.pk, station_id=station.pk,
        now=_minutes(5))
    record_quantity(
        actor=operator, idempotency_key=key(), session_id=started.session.pk,
        method="ADDITIONAL", value=quantity, now=_minutes(10))
    if scrap:
        scrap_reason, rework_reason = _reasons(job.site)
        record_disposition(
            command="scrap", actor=operator, idempotency_key=key(), job_id=job.pk,
            station_id=station.pk, quantity=1, reason_id=scrap_reason.pk, now=_minutes(12))
        record_disposition(
            command="rework_required", actor=operator, idempotency_key=key(), job_id=job.pk,
            station_id=station.pk, quantity=1, reason_id=rework_reason.pk, now=_minutes(13))
    return started


def _suspend(operator, session):
    return suspend_job(
        actor=operator, idempotency_key=key(), session_id=session.pk,
        reason_text="Hold the remainder", now=_minutes(20))


def _split(actor, job, token=None, **kwargs):
    return split_remaining_plan(
        actor=actor, idempotency_key=token or key(), job_id=job.pk,
        now=_minutes(30), **kwargs)


def post(client, path, body, idempotency_key=None):
    return client.post(path, body, format="json", HTTP_IDEMPOTENCY_KEY=idempotency_key or key())


@pytest.mark.django_db
def test_full_remaining_split_revises_the_source_and_opens_a_new_job(site, make_user):
    supervisor = _supervisor(make_user)
    operator = _operator(make_user)
    product = _product(site)
    operation = _operation(site)
    station = _station(site)
    order = _order(supervisor, product, quantity=10)
    job = _job(site, station, product, operation, quantity=10, order=order)
    started = _produce(operator, job, station, scrap=True)
    _suspend(operator, started.session)
    before = job_time(job.pk, _minutes(30))
    quality_ids = list(ProductionEvent.objects.filter(
        job=job, event_type__in=["SCRAP_RECORDED", "REWORK_RECORDED"],
    ).values_list("id", flat=True))
    source_station = job.station_id
    token = key()

    result = _split(supervisor, job, token, reason="Move the remainder to the next bench")
    replay = _split(supervisor, job, token, reason="Move the remainder to the next bench")

    assert result.created is True
    assert replay.created is False
    assert replay.job.pk == result.job.pk
    assert replay.events[0].pk == result.events[0].pk
    source = JobState.objects.get(job=job)
    new_state = JobState.objects.get(job=result.job)
    job.refresh_from_db()
    assert job.planned_quantity == 10
    assert job.station_id == source_station
    assert source.current_planned_quantity == 4
    assert source.processed_total == 4
    assert source.status == "SUSPENDED"
    assert result.job.pk != job.pk
    assert result.job.job_number != job.job_number
    assert result.job.job_number.startswith("J-SPLIT-S")
    assert result.job.order_id == order.pk
    assert result.job.product_id == job.product_id
    assert result.job.operation_id == job.operation_id
    assert result.job.site_id == job.site_id
    assert result.job.station_id == source_station
    assert result.job.planned_quantity == 6
    assert new_state.current_planned_quantity == 6
    assert new_state.processed_total == 0
    assert new_state.status == "NOT_STARTED"
    assert new_state.current_session_id is None
    assert not ProductionSession.objects.filter(job=result.job).exists()
    assert not JobQuality.objects.filter(job=result.job).exists()
    assert not ProductionEvent.objects.filter(
        job=result.job, event_type__in=["SCRAP_RECORDED", "REWORK_RECORDED", "QUANTITY_RECORDED"],
    ).exists()
    assert job_time(result.job.pk, _minutes(30))["production_elapsed_seconds"] == 0
    assert job_time(job.pk, _minutes(30))["production_elapsed_seconds"] == (
        before["production_elapsed_seconds"])
    assert list(ProductionEvent.objects.filter(
        job=job, event_type__in=["SCRAP_RECORDED", "REWORK_RECORDED"],
    ).values_list("id", flat=True)) == quality_ids
    quality = JobQuality.objects.get(job=job)
    assert quality.first_pass_scrap == 1
    assert quality.rework_required == 1
    event = ProductionEvent.objects.get(job=job, event_type="PLAN_REVISED")
    assert event.payload["reason"] == "Move the remainder to the next bench"
    assert event.payload["previous_quantity"] == 10
    assert event.payload["planned_quantity"] == 4
    assert event.payload["split_quantity"] == 6
    assert event.payload["split_job_id"] == str(result.job.pk)
    assert event.quantity is None
    assert event.session_id is None
    summary = quantity_summary(order)
    assert summary["allocated"] == 10
    assert summary["processed"] == 4
    assert JobState.objects.filter(job__order=order).count() == 2

    with pytest.raises(ApiError) as again:
        _split(supervisor, job, reason="Nothing left")
    assert again.value.get_codes() == "nothing_to_split"
    assert ProductionJob.objects.filter(order=order).count() == 2


@pytest.mark.django_db
def test_partial_split_and_target_workstation(site, make_user):
    supervisor = _supervisor(make_user)
    operator = _operator(make_user)
    product = _product(site, "P-PART")
    operation = _operation(site)
    origin = _station(site, "ST-A")
    target = _station(site, "ST-B")
    order = _order(supervisor, product, quantity=10, number="ORD-PART")
    job = _job(site, origin, product, operation, number="J-PART", quantity=10, order=order)
    started = _produce(operator, job, origin)
    session_id = started.session.pk

    result = _split(
        supervisor, job, reason="Two benches", split_quantity=2,
        target_workstation_id=target.pk)

    job.refresh_from_db()
    source = JobState.objects.get(job=job)
    assert job.station_id == origin.pk
    assert source.status == "IN_PROGRESS"
    assert source.current_planned_quantity == 8
    assert source.processed_total == 4
    assert source.current_session_id == session_id
    assert result.job.station_id == target.pk
    assert result.job.planned_quantity == 2
    assert JobState.objects.get(job=result.job).processed_total == 0
    assert quantity_summary(order)["allocated"] == 10
    assert ProductionEvent.objects.get(event_type="PLAN_REVISED").payload["split_quantity"] == 2


@pytest.mark.django_db
def test_partial_split_of_a_job_that_has_not_started(site, make_user):
    supervisor = _supervisor(make_user)
    product = _product(site, "P-NEW")
    job = _job(site, _station(site), product, _operation(site), number="J-NEW", quantity=10)
    with pytest.raises(ApiError) as full:
        _split(supervisor, job, reason="All of it")
    assert full.value.get_codes() == "split_not_allowed"
    assert ProductionEvent.objects.filter(event_type="PLAN_REVISED").count() == 0
    assert ProductionJob.objects.count() == 1

    result = _split(supervisor, job, reason="Part of a job not yet started", split_quantity=3)
    source = JobState.objects.get(job=job)
    job.refresh_from_db()
    assert job.planned_quantity == 10
    assert source.current_planned_quantity == 7
    assert source.processed_total == 0
    assert source.status == "NOT_STARTED"
    assert result.job.planned_quantity == 3
    assert JobState.objects.get(job=result.job).status == "NOT_STARTED"
    assert JobState.objects.get(job=result.job).processed_total == 0


@pytest.mark.django_db
def test_split_rejects_completed_zero_processed_and_bad_quantities(site, make_user):
    supervisor = _supervisor(make_user)
    operator = _operator(make_user)
    product = _product(site, "P-NO")
    operation = _operation(site)
    station = _station(site)
    running = _job(site, station, product, operation, number="J-ZERO", quantity=10)
    started = start_job(
        actor=operator, idempotency_key=key(), job_id=running.pk, station_id=station.pk,
        now=_minutes(1))
    with pytest.raises(ApiError) as idle:
        _split(supervisor, running, reason="Nothing made", split_quantity=2)
    assert idle.value.get_codes() == "split_not_allowed"

    record_quantity(
        actor=operator, idempotency_key=key(), session_id=started.session.pk,
        method="ADDITIONAL", value=4, now=_minutes(2))
    with pytest.raises(ApiError) as too_many:
        _split(supervisor, running, reason="Too many", split_quantity=7)
    assert too_many.value.get_codes() == "split_quantity_invalid"
    with pytest.raises(ApiError) as zero:
        _split(supervisor, running, reason="Zero", split_quantity=0)
    assert zero.value.get_codes() == "validation_error"
    with pytest.raises(ApiError) as blank:
        _split(supervisor, running, reason="   ")
    assert blank.value.get_codes() == "validation_error"
    assert ProductionJob.objects.filter(job_number="J-ZERO").count() == 1
    assert not ProductionEvent.objects.filter(event_type="PLAN_REVISED").exists()

    complete_job(
        actor=operator, idempotency_key=key(), session_id=started.session.pk,
        short_close_reason="Stopped early", now=_minutes(4))
    with pytest.raises(ApiError) as done:
        _split(supervisor, running, reason="After completion", split_quantity=2)
    assert done.value.get_codes() == "split_not_allowed"
    assert JobState.objects.get(job=running).status == "COMPLETED"
    assert JobState.objects.get(job=running).current_planned_quantity == 10


@pytest.mark.django_db
def test_split_workstation_must_be_active_at_the_same_site(site, make_user):
    supervisor = _supervisor(make_user)
    operator = _operator(make_user)
    product = _product(site, "P-SITE")
    operation = _operation(site)
    station = _station(site, "ST-HOME")
    job = _job(site, station, product, operation, number="J-SITE", quantity=8)
    started = _produce(operator, job, station, quantity=3)
    _suspend(operator, started.session)
    other = Site.objects.create(code="other-site", name="Other", time_zone="UTC")
    foreign = Station.objects.create(site=other, code="ST-FAR", name="Far")
    inactive = Station.objects.create(
        site=site, code="ST-OFF", name="Off", is_active=False)

    with pytest.raises(ApiError) as cross:
        _split(supervisor, job, reason="Other site", target_workstation_id=foreign.pk)
    assert cross.value.get_codes() == "workstation_not_authorised"
    with pytest.raises(ApiError) as quiet:
        _split(supervisor, job, reason="Inactive", target_workstation_id=inactive.pk)
    assert quiet.value.get_codes() == "workstation_inactive"
    assert ProductionJob.objects.count() == 1


@pytest.mark.django_db
def test_split_is_supervisor_only_and_replays_one_result(site, make_user, api_client):
    supervisor_user = make_user("sup-api", "supervisor")
    operator_user = make_user("op-api", "operator")
    reporting = make_user("rep-api", "reporting")
    administrator = make_user("adm-api", "administrator")
    supervisor = Actor(supervisor_user)
    operator = Actor(operator_user)
    product = _product(site, "P-ROLE")
    operation = _operation(site)
    station = _station(site, "ST-ROLE")
    order = _order(supervisor, product, quantity=10, number="ORD-ROLE")
    job = _job(site, station, product, operation, number="J-ROLE", quantity=10, order=order)
    started = _produce(operator, job, station)
    _suspend(operator, started.session)
    body = {"reason": "Release the remainder", "split_quantity": 2}

    with pytest.raises(ApiError) as denied:
        _split(operator, job, reason="Operators cannot revise a plan", split_quantity=2)
    assert denied.value.get_codes() == "permission_denied"

    api_client.force_login(operator_user)
    assert_error(post(api_client, f"/api/v1/jobs/{job.pk}/split/", body), 403, "permission_denied")
    api_client.force_login(reporting)
    assert_error(post(api_client, f"/api/v1/jobs/{job.pk}/split/", body), 403, "permission_denied")
    api_client.force_login(supervisor_user)
    assert_error(post(api_client, f"/api/v1/jobs/{job.pk}/split/", {}), 400, "validation_error")
    missing_key = api_client.post(
        f"/api/v1/jobs/{job.pk}/split/", {"reason": "No key"}, format="json")
    assert_error(missing_key, 400, "idempotency_key_required")

    token = key()
    first = post(api_client, f"/api/v1/jobs/{job.pk}/split/", body, token)
    assert first.status_code == 201, first.content
    payload = first.json()
    assert payload["source_job"]["current_planned_quantity"] == 8
    assert payload["source_job"]["processed_total"] == 4
    assert payload["source_job"]["planned_quantity"] == 10
    assert payload["job"]["planned_quantity"] == 2
    assert payload["job"]["processed_total"] == 0
    assert payload["job"]["status"] == "NOT_STARTED"
    assert payload["job"]["job_number"] != payload["source_job"]["job_number"]
    assert payload["revision"]["reason"] == "Release the remainder"
    assert payload["revision"]["split_quantity"] == 2
    assert payload["revision"]["quantity"] == 8

    replay = post(api_client, f"/api/v1/jobs/{job.pk}/split/", body, token)
    assert replay.status_code == 200
    assert replay["Idempotent-Replayed"] == "true"
    assert replay.json()["job"]["id"] == payload["job"]["id"]
    assert ProductionEvent.objects.filter(event_type="PLAN_REVISED").count() == 1

    conflict = post(
        api_client, f"/api/v1/jobs/{job.pk}/split/",
        {"reason": "A different reason", "split_quantity": 2}, token)
    assert_error(conflict, 409, "idempotency_conflict")

    api_client.force_login(administrator)
    admin = post(api_client, f"/api/v1/jobs/{job.pk}/split/", {
        "reason": "Administrator split", "target_workstation_id": str(station.pk),
    })
    assert admin.status_code == 201, admin.content
    assert admin.json()["source_job"]["current_planned_quantity"] == 4
    assert admin.json()["job"]["planned_quantity"] == 4
    assert admin.json()["job"]["station"] == str(station.pk)
    assert quantity_summary(order)["allocated"] == 10

    with pytest.raises(IdempotencyConflict):
        _split(supervisor, job, token, reason="A different split", split_quantity=2)
    assert not hasattr(services, "merge_remaining_plan")
    with pytest.raises(NoReverseMatch):
        reverse("job-merge")


@pytest.mark.django_db
def test_projection_rebuild_keeps_the_split_links(site, make_user):
    supervisor = _supervisor(make_user)
    operator = _operator(make_user)
    product = _product(site, "P-REBUILD")
    station = _station(site, "ST-RE")
    job = _job(site, station, product, _operation(site), number="J-RE", quantity=10)
    started = _produce(operator, job, station, scrap=True)
    _suspend(operator, started.session)
    result = _split(supervisor, job, reason="Rebuild must keep this")
    report = rebuild_projections()
    assert report.trusted
    assert JobState.objects.get(job=job).current_planned_quantity == 4
    assert JobState.objects.get(job=job).processed_total == 4
    assert JobState.objects.get(job=result.job).current_planned_quantity == 6
    assert JobState.objects.get(job=result.job).processed_total == 0
    assert JobQuality.objects.get(job=job).first_pass_scrap == 1
    assert not JobQuality.objects.filter(job=result.job).exists()
    assert result.job.order_id is None


@pytest.mark.django_db(transaction=True)
def test_two_splits_cannot_both_take_the_same_remainder(site, make_user):
    supervisor = _supervisor(make_user)
    operator = _operator(make_user)
    product = _product(site, "P-RACE")
    station = _station(site, "ST-RACE")
    order = _order(supervisor, product, quantity=10, number="ORD-RACE")
    job = _job(site, station, product, _operation(site), number="J-RACE",
               quantity=10, order=order)
    started = _produce(operator, job, station)
    _suspend(operator, started.session)
    results = []

    def run():
        from django.db import close_old_connections
        close_old_connections()
        try:
            split_remaining_plan(
                actor=supervisor, idempotency_key=key(), job_id=job.pk,
                reason="Take the remainder", now=_minutes(40))
            results.append("ok")
        except Exception as exc:  # noqa: BLE001
            results.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=run), threading.Thread(target=run)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
        assert not thread.is_alive()
    assert results.count("ok") == 1
    assert any(isinstance(item, ApiError) and item.get_codes() == "nothing_to_split"
               for item in results)
    assert ProductionJob.objects.filter(order=order).count() == 2
    allocated = sum(JobState.objects.filter(job__order=order)
                    .values_list("current_planned_quantity", flat=True))
    processed = sum(JobState.objects.filter(job__order=order)
                    .values_list("processed_total", flat=True))
    assert allocated == 10
    assert processed == 4
    assert JobState.objects.get(job=job).current_planned_quantity == 4
