"""Production orders and authorised plan revisions on PostgreSQL."""

import importlib
import threading
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from django.contrib.auth.models import Group
from django.db import IntegrityError, connection, migrations, transaction
from rest_framework.test import APIClient

from apps.accounts.roles import ALL_ROLES
from apps.events.models import ProductionEvent
from apps.events.services import rebuild_projections, record_event
from apps.jobs.actor import Actor
from apps.jobs.models import JobState, ProductionJob
from apps.jobs.services import create_job, record_quantity, revise_job_plan, start_job
from apps.masterdata.models import Operation, Product, ReasonCode, Station
from apps.orders.models import ProductionOrder, ProductionOrderRevision
from apps.orders.services import create_order, revise_order
from apps.quality.models import JobQuality
from apps.quality.policy import select_policy
from apps.quality.services import record_disposition

from .test_api_auth import assert_error

NOW = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def roles(db):
    # A transactional test flushes the groups the migrations inserted.
    for role in ALL_ROLES:
        Group.objects.get_or_create(name=role.value)


def key():
    return uuid.uuid4().hex


def post(client, path, body, idempotency_key=None):
    return client.post(path, body, format="json", HTTP_IDEMPOTENCY_KEY=idempotency_key or key())


def supervisor(make_user):
    return make_user(f"sup-{uuid.uuid4().hex[:8]}", "supervisor")


def _station(site, code="ST-01"):
    return Station.objects.create(site=site, code=code, name="Workstation")


def _product(site, code="WIDGET-A100"):
    return Product.objects.create(site=site, code=code, name="Example widget")


def _operation(site):
    return Operation.objects.create(site=site, code="OP20", name="Example operation")


def _order(actor, product, number="ORD-100", quantity=10, **extra):
    return create_order(actor=actor, idempotency_key=key(), product_id=product.pk,
                        order_number=number, planned_quantity=quantity, **extra)


def _job(actor, site, product, operation, station, number, planned, order=None):
    result = create_job(
        actor=actor, idempotency_key=key(), site_id=site.pk, job_number=number,
        product_id=product.pk, operation_id=operation.pk, station_id=station.pk,
        quantity_mode="BATCH", planned_quantity=planned,
        order_id=None if order is None else order.pk)
    return result.job


@pytest.mark.django_db
def test_manual_and_system_orders_keep_a_stable_id(site, make_user):
    actor = Actor(supervisor(make_user))
    product = _product(site)
    shared = key()
    first = create_order(
        actor=actor, idempotency_key=shared, product_id=product.pk, order_number="ORD-100",
        planned_quantity=10, source="MANUAL", external_reference="REF-1",
        due_date=date(2026, 12, 31), priority=2)
    assert first.created
    order = first.order
    assert order.planned_quantity == order.current_planned_quantity == 10
    assert order.status == "OPEN"
    assert order.source == "MANUAL"
    assert order.created_by_id == actor.user.pk
    assert order.due_date == date(2026, 12, 31)
    assert order.priority == 2
    again = create_order(
        actor=actor, idempotency_key=shared, product_id=product.pk, order_number="ORD-100",
        planned_quantity=10, source="MANUAL", external_reference="REF-1",
        due_date=date(2026, 12, 31), priority=2)
    assert not again.created
    assert again.order.pk == order.pk
    system = _order(actor, product, number="ORD-SYS", quantity=4, source="SYSTEM")
    assert system.order.source == "SYSTEM"
    assert ProductionOrder.objects.count() == 2


@pytest.mark.django_db
def test_order_number_is_unique_per_site_and_a_different_body_conflicts(site, make_user):
    actor = Actor(supervisor(make_user))
    product = _product(site)
    _order(actor, product, number="ORD-100")
    from apps.core.errors import ApiError
    with pytest.raises(ApiError) as duplicate:
        _order(actor, product, number="ORD-100")
    assert duplicate.value.get_codes() == "order_number_exists"
    shared = key()
    create_order(actor=actor, idempotency_key=shared, product_id=product.pk,
                 order_number="ORD-200", planned_quantity=3)
    from apps.events.services import IdempotencyConflict
    with pytest.raises(IdempotencyConflict):
        create_order(actor=actor, idempotency_key=shared, product_id=product.pk,
                     order_number="ORD-201", planned_quantity=3)


@pytest.mark.django_db
def test_one_order_has_many_jobs_and_old_jobs_stay_unassigned(site, make_user, job):
    actor = Actor(supervisor(make_user))
    product = job.product
    operation = job.operation
    station = _station(site)
    order = _order(actor, product, quantity=10).order
    first = _job(actor, site, product, operation, station, "J-A", 4, order)
    second = _job(actor, site, product, operation, station, "J-B", 3, order)
    assert {first.order_id, second.order_id} == {order.pk}
    assert first.pk != second.pk
    assert job.order_id is None
    assert job.planned_quantity == 10
    other = _product(site, "WIDGET-B200")
    from apps.core.errors import ApiError
    with pytest.raises(ApiError) as mismatch:
        _job(actor, site, other, operation, station, "J-C", 1, order)
    assert mismatch.value.get_codes() == "order_mismatch"
    with pytest.raises(ApiError) as over:
        _job(actor, site, product, operation, station, "J-D", 4, order)
    assert over.value.get_codes() == "plan_exceeds_order"
    assert not ProductionJob.objects.filter(job_number="J-D").exists()
    job.order = order
    with pytest.raises(IntegrityError), transaction.atomic():
        job.save()
    job.refresh_from_db()
    assert job.order_id is None


@pytest.mark.django_db
def test_quantity_summary_keeps_both_policies_and_does_not_treat_scrap_as_demand(
        site, make_user):
    actor = Actor(supervisor(make_user))
    product = _product(site)
    operation = _operation(site)
    station = _station(site)
    order = _order(actor, product, quantity=20).order
    select_policy("EXPLICIT_CONFIRMATION")
    explicit = _job(actor, site, product, operation, station, "J-EX", 8, order)
    select_policy("GOOD_BY_DEFAULT")
    good = _job(actor, site, product, operation, station, "J-GD", 4, order)
    select_policy("EXPLICIT_CONFIRMATION")
    JobState.objects.filter(job=explicit).update(processed_total=5)
    JobState.objects.filter(job=good).update(processed_total=4)
    JobQuality.objects.create(
        job=explicit, processed_total=5, first_pass_good=2, rework_required=2,
        rework_accepted=1, rework_scrap=1, first_pass_scrap=1)
    JobQuality.objects.create(
        job=good, processed_total=4, first_pass_scrap=1, rework_required=1, rework_accepted=1)
    client = APIClient()
    client.force_login(actor.user)
    body = client.get(f"/api/v1/orders/{order.pk}/quantity/").json()
    assert body == {
        "original_ordered": 20,
        "current_ordered": 20,
        "allocated": 12,
        "processed": 9,
        "final_accepted": 6,
        "scrap": 3,
        "outstanding": 14,
        "cancelled": 0,
    }
    assert body["processed"] != body["final_accepted"]
    assert body["current_ordered"] == order.planned_quantity
    assert explicit.quality_policy.code == "EXPLICIT_CONFIRMATION"
    assert good.quality_policy.code == "GOOD_BY_DEFAULT"


@pytest.mark.django_db
def test_recorded_scrap_and_rework_do_not_fulfil_the_order(site, make_user):
    user = supervisor(make_user)
    actor = Actor(user)
    product = _product(site)
    operation = _operation(site)
    station = _station(site)
    order = _order(actor, product, quantity=10).order
    job = _job(actor, site, product, operation, station, "J-1", 4, order)
    started = start_job(actor=actor, idempotency_key=key(), job_id=job.pk,
                        station_id=station.pk, now=NOW)
    record_quantity(actor=actor, idempotency_key=key(), session_id=started.session.pk,
                    method="ADDITIONAL", value=3, now=NOW)
    scrap = ReasonCode.objects.create(
        site=site, kind="SCRAP", code="DMG", name="Damaged", operator_selectable=True,
        applies_to=["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    rework = ReasonCode.objects.create(
        site=site, kind="REWORK", code="ASM", name="Assemble again", operator_selectable=True,
        applies_to=["REWORK_REQUIRED"])
    record_disposition(command="scrap", actor=actor, idempotency_key=key(), job_id=job.pk,
                       station_id=station.pk, quantity=1, reason_id=scrap.pk, now=NOW)
    record_disposition(command="rework_required", actor=actor, idempotency_key=key(),
                       job_id=job.pk, station_id=station.pk, quantity=1, reason_id=rework.pk,
                       now=NOW + timedelta(minutes=1))
    record_disposition(command="rework_accepted", actor=actor, idempotency_key=key(),
                       job_id=job.pk, station_id=station.pk, quantity=1,
                       now=NOW + timedelta(minutes=2))
    client = APIClient()
    client.force_login(user)
    body = client.get(f"/api/v1/orders/{order.pk}/quantity/").json()
    assert body["processed"] == 3
    assert body["scrap"] == 1
    assert body["final_accepted"] == 2
    assert body["outstanding"] == 8
    other = _job(actor, site, product, operation, station, "J-2", 2, order)
    assert JobState.objects.get(job=other).processed_total == 0
    assert ProductionEvent.objects.filter(job=job, event_type="SCRAP_RECORDED").count() == 1
    assert not ProductionEvent.objects.filter(job=other, event_type="SCRAP_RECORDED").exists()


@pytest.mark.django_db
def test_authorised_revisions_keep_the_original_and_reject_a_broken_balance(site, make_user):
    actor = Actor(supervisor(make_user))
    product = _product(site)
    operation = _operation(site)
    station = _station(site)
    order = _order(actor, product, quantity=10).order
    job = _job(actor, site, product, operation, station, "J-1", 6, order)
    JobState.objects.filter(job=job).update(processed_total=4)
    from apps.core.errors import ApiError
    with pytest.raises(ApiError) as low_job:
        revise_job_plan(actor=actor, idempotency_key=key(), job_id=job.pk, quantity=3,
                        reason="Below what was made", now=NOW)
    assert low_job.value.get_codes() == "plan_below_processed"
    assert ProductionEvent.objects.filter(event_type="PLAN_REVISED").count() == 0
    with pytest.raises(ApiError) as low_order:
        revise_order(actor=actor, idempotency_key=key(), order_id=order.pk, quantity=5,
                     reason="Below the jobs")
    assert low_order.value.get_codes() == "plan_below_allocated"
    assert ProductionOrderRevision.objects.count() == 0
    revised = revise_job_plan(actor=actor, idempotency_key=key(), job_id=job.pk, quantity=8,
                              reason="Customer added two", now=NOW)
    job.refresh_from_db()
    assert job.planned_quantity == 6
    assert JobState.objects.get(job=job).current_planned_quantity == 8
    assert revised.events[0].payload["previous_quantity"] == 6
    assert revised.events[0].payload["reason"] == "Customer added two"
    assert revised.events[0].recorded_by_id == actor.user.pk
    order_revision = revise_order(actor=actor, idempotency_key=key(), order_id=order.pk,
                                  quantity=12, reason="The order grew")
    order.refresh_from_db()
    assert order.planned_quantity == 10
    assert order.current_planned_quantity == 12
    assert order_revision.revision.previous_quantity == 10
    assert order_revision.revision.revised_by_id == actor.user.pk
    assert order_revision.revision.reason == "The order grew"
    with pytest.raises(IntegrityError), transaction.atomic():
        order.planned_quantity = 99
        order.save()
    with pytest.raises(IntegrityError), transaction.atomic():
        row = ProductionOrderRevision.objects.get()
        row.quantity = 1
        row.save()
    state = JobState.objects.get(job=job)
    with pytest.raises(IntegrityError, match="current_planned_quantity"), transaction.atomic():
        state.current_planned_quantity = 99
        state.save()


@pytest.mark.django_db
def test_job_revision_rebuild_leaves_events_and_the_current_plan(site, make_user):
    actor = Actor(supervisor(make_user))
    product = _product(site)
    operation = _operation(site)
    station = _station(site)
    job = _job(actor, site, product, operation, station, "J-1", 6)
    before = list(ProductionEvent.objects.order_by("sequence").values_list("id", "payload"))
    revise_job_plan(actor=actor, idempotency_key=key(), job_id=job.pk, quantity=9,
                    reason="A later release", now=NOW)
    event = ProductionEvent.objects.get(event_type="PLAN_REVISED")
    payload = dict(event.payload)
    sequence = event.sequence
    report = rebuild_projections()
    assert report.trusted
    event.refresh_from_db()
    assert event.payload == payload
    assert event.sequence == sequence
    assert list(ProductionEvent.objects.filter(id__in=[row[0] for row in before])
                .order_by("sequence").values_list("id", "payload")) == before
    job.refresh_from_db()
    assert job.planned_quantity == 6
    assert JobState.objects.get(job=job).current_planned_quantity == 9
    state = JobState.objects.get(job=job)
    state.current_planned_quantity = 6
    with pytest.raises(IntegrityError), transaction.atomic():
        state.save()


@pytest.mark.django_db
def test_a_plan_revision_below_processed_stores_nothing_at_the_trigger(site, make_user, job):
    JobState.objects.filter(job=job).update(processed_total=4)
    with pytest.raises(IntegrityError, match="already processed"), transaction.atomic():
        record_event(
            idempotency_key=key(), event_type="PLAN_REVISED", occurred_at=NOW,
            source="SUPERVISOR_UI", site=site, job=job, payload={"planned_quantity": 2})
    assert not ProductionEvent.objects.filter(event_type="PLAN_REVISED").exists()
    assert JobState.objects.get(job=job).current_planned_quantity == job.planned_quantity


@pytest.mark.django_db
def test_revision_retry_is_idempotent(site, make_user):
    actor = Actor(supervisor(make_user))
    product = _product(site)
    order = _order(actor, product, quantity=10).order
    shared = key()
    first = revise_order(actor=actor, idempotency_key=shared, order_id=order.pk, quantity=14,
                         reason="Added a release")
    second = revise_order(actor=actor, idempotency_key=shared, order_id=order.pk, quantity=14,
                          reason="Added a release")
    assert first.created and not second.created
    assert first.revision.pk == second.revision.pk
    assert ProductionOrderRevision.objects.count() == 1
    from apps.events.services import IdempotencyConflict
    with pytest.raises(IdempotencyConflict):
        revise_order(actor=actor, idempotency_key=shared, order_id=order.pk, quantity=15,
                     reason="Added a release")


@pytest.mark.django_db
def test_revision_rolls_back(site, make_user, monkeypatch):
    actor = Actor(supervisor(make_user))
    product = _product(site)
    order = _order(actor, product, quantity=10).order
    original = ProductionOrder.save

    def boom(self, *args, **kwargs):
        if kwargs.get("update_fields") == ["current_planned_quantity"]:
            raise RuntimeError("stop")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(ProductionOrder, "save", boom)
    with pytest.raises(RuntimeError):
        revise_order(actor=actor, idempotency_key=key(), order_id=order.pk, quantity=12,
                     reason="This must not stick")
    order.refresh_from_db()
    assert order.current_planned_quantity == 10
    assert order.planned_quantity == 10
    assert ProductionOrderRevision.objects.count() == 0


@pytest.mark.django_db(transaction=True)
def test_concurrent_revisions_do_not_lose_an_update(site, make_user):
    actor = Actor(supervisor(make_user))
    product = _product(site)
    order = _order(actor, product, quantity=10).order
    errors = []

    def revise(quantity, token):
        from django.db import close_old_connections
        close_old_connections()
        try:
            revise_order(actor=actor, idempotency_key=token, order_id=order.pk,
                         quantity=quantity, reason=f"Release {quantity}")
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=revise, args=(20, key())),
               threading.Thread(target=revise, args=(30, key()))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
        assert not thread.is_alive()
    assert errors == []
    order.refresh_from_db()
    latest = ProductionOrderRevision.objects.order_by("-sequence").first()
    assert ProductionOrderRevision.objects.count() == 2
    assert order.current_planned_quantity == latest.quantity
    assert order.planned_quantity == 10


@pytest.mark.django_db(transaction=True)
def test_concurrent_reduction_and_new_job_cannot_both_succeed(site, make_user):
    actor = Actor(supervisor(make_user))
    product = _product(site)
    operation = _operation(site)
    station = _station(site)
    order = _order(actor, product, quantity=10).order
    _job(actor, site, product, operation, station, "J-1", 6, order)
    results = []

    def run(label):
        from django.db import close_old_connections
        close_old_connections()
        try:
            if label == "revise":
                revise_order(actor=actor, idempotency_key=key(), order_id=order.pk,
                             quantity=6, reason="Match the job")
            else:
                _job(actor, site, product, operation, station, "J-2", 4, order)
            results.append(label)
        except Exception as exc:  # noqa: BLE001
            results.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=("revise",)),
               threading.Thread(target=run, args=("job",))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
        assert not thread.is_alive()
    assert len(results) == 2
    assert sum(1 for result in results if result in {"revise", "job"}) == 1
    order.refresh_from_db()
    allocated = sum(JobState.objects.filter(job__order=order)
                    .values_list("current_planned_quantity", flat=True))
    processed = sum(JobState.objects.filter(job__order=order)
                    .values_list("processed_total", flat=True))
    assert allocated <= order.current_planned_quantity
    assert processed <= order.current_planned_quantity


@pytest.mark.django_db
def test_api_auth_permissions_and_csrf(api_client, csrf_client, site, make_user):
    user = supervisor(make_user)
    operator = make_user("op-order", "operator")
    reporting = make_user("rep-order", "reporting")
    administrator = make_user("adm-order", "administrator")
    product = _product(site)
    body = {"order_number": "ORD-100", "product": str(product.pk), "planned_quantity": 10,
            "source": "MANUAL", "external_reference": "REF-1", "due_date": "2026-12-31",
            "priority": 1}
    assert_error(post(api_client, "/api/v1/orders/", body), 401, "not_authenticated")
    api_client.force_login(operator)
    assert_error(post(api_client, "/api/v1/orders/", body), 403, "permission_denied")
    api_client.force_login(reporting)
    assert_error(api_client.get("/api/v1/orders/"), 403, "permission_denied")
    api_client.force_login(user)
    created = post(api_client, "/api/v1/orders/", body)
    assert created.status_code == 201, created.content
    order_id = created.json()["id"]
    assert created.json()["quantity"]["original_ordered"] == 10
    stored = ProductionOrder.objects.get(pk=order_id)
    replay = post(api_client, "/api/v1/orders/", body, stored.creation_key)
    assert replay.status_code == 200
    assert replay["Idempotent-Replayed"] == "true"
    assert replay.json()["id"] == order_id
    detail = api_client.get(f"/api/v1/orders/{order_id}/")
    assert detail.status_code == 200
    assert detail.json()["order_number"] == "ORD-100"
    api_client.force_login(operator)
    assert api_client.get(f"/api/v1/orders/{order_id}/").status_code == 200
    assert_error(post(api_client, f"/api/v1/orders/{order_id}/planned-quantity/",
                      {"quantity": 12, "reason": "Operators cannot revise"}),
                 403, "permission_denied")
    api_client.force_login(administrator)
    revised = post(api_client, f"/api/v1/orders/{order_id}/planned-quantity/",
                   {"quantity": 12, "reason": "Administrator release"})
    assert revised.status_code == 201, revised.content
    assert revised.json()["order"]["planned_quantity"] == 10
    assert revised.json()["order"]["current_planned_quantity"] == 12
    listed = api_client.get("/api/v1/orders/", {"search": "ORD-100"})
    assert listed.json()["count"] == 1

    csrf_client.force_login(administrator)
    refused = csrf_client.post(
        "/api/v1/orders/", {"order_number": "ORD-CSRF", "product": str(product.pk),
                            "planned_quantity": 2},
        format="json", HTTP_IDEMPOTENCY_KEY=key())
    assert refused.status_code == 403
    assert csrf_client.get("/api/v1/auth/csrf/").status_code == 204
    token = csrf_client.cookies["csrftoken"].value
    allowed = csrf_client.post(
        "/api/v1/orders/", {"order_number": "ORD-CSRF", "product": str(product.pk),
                            "planned_quantity": 2},
        format="json", HTTP_IDEMPOTENCY_KEY=key(), HTTP_X_CSRFTOKEN=token)
    assert allowed.status_code == 201, allowed.content


@pytest.mark.django_db
def test_job_revision_api_and_a_job_without_an_order_still_starts(
        api_client, site, make_user, job):
    user = supervisor(make_user)
    operator = make_user("op-job", "operator")
    station = _station(site)
    actor = Actor(user)
    created = _job(actor, site, job.product, job.operation, station, "J-API", 5)
    api_client.force_login(operator)
    assert_error(post(api_client, f"/api/v1/jobs/{created.pk}/planned-quantity/",
                      {"quantity": 7, "reason": "No"}), 403, "permission_denied")
    api_client.force_login(user)
    response = post(api_client, f"/api/v1/jobs/{created.pk}/planned-quantity/",
                    {"quantity": 7, "reason": "Supervisor release"})
    assert response.status_code == 201, response.content
    assert response.json()["job"]["planned_quantity"] == 5
    assert response.json()["job"]["current_planned_quantity"] == 7
    assert response.json()["job"]["order"] is None
    started = start_job(actor=Actor(operator), idempotency_key=key(), job_id=job.pk,
                        station_id=station.pk, now=NOW)
    assert started.created
    assert job.order_id is None
    jobs = api_client.get("/api/v1/orders/")
    assert jobs.status_code == 200


@pytest.mark.django_db
def test_migrations_do_not_rewrite_events_or_invent_orders(site, make_user, job, event_fields):
    stored = record_event(idempotency_key=key(), **event_fields()).event
    snapshot = (stored.id, stored.event_type, stored.quantity, dict(stored.payload),
                stored.sequence, stored.idempotency_key)
    actor = Actor(supervisor(make_user))
    order = _order(actor, job.product, quantity=10).order
    revise_order(actor=actor, idempotency_key=key(), order_id=order.pk, quantity=11,
                 reason="After the old event")
    stored.refresh_from_db()
    assert (stored.id, stored.event_type, stored.quantity, dict(stored.payload),
            stored.sequence, stored.idempotency_key) == snapshot
    job.refresh_from_db()
    assert job.order_id is None
    assert job.planned_quantity == 10
    root = Path(__file__).resolve().parents[1]
    for name in ("apps/orders/migrations/0001_production_order.py",
                 "apps/jobs/migrations/0007_production_order.py",
                 "apps/events/migrations/0006_production_order.py"):
        module = importlib.import_module(name.replace("/", ".").removesuffix(".py"))
        assert not any(isinstance(op, migrations.RunPython) for op in module.Migration.operations)
        assert "UPDATE events_productionevent" not in Path(root, name).read_text()
    names = {field.name for field in ProductionJob._meta.fields}
    assert "order" in names
    assert not any(name.startswith("split") or name.startswith("transfer") for name in names)
    for path in (root / "apps/orders/services.py", root / "apps/jobs/services.py"):
        assert "allow_event_maintenance" not in path.read_text()


@pytest.mark.django_db
def test_order_api_lists_jobs_separately(api_client, site, make_user):
    user = supervisor(make_user)
    actor = Actor(user)
    product = _product(site)
    operation = _operation(site)
    station = _station(site)
    order = _order(actor, product, quantity=10).order
    _job(actor, site, product, operation, station, "J-A", 4, order)
    _job(actor, site, product, operation, station, "J-B", 3, order)
    api_client.force_login(user)
    body = api_client.get(f"/api/v1/orders/{order.pk}/jobs/").json()
    assert body["order"] == str(order.pk)
    assert [row["job_number"] for row in body["jobs"]] == ["J-A", "J-B"]
    assert [row["planned_quantity"] for row in body["jobs"]] == [4, 3]
    assert [row["current_planned_quantity"] for row in body["jobs"]] == [4, 3]
