"""Operator scan: create a job from an item or order, and do not create it twice."""

import uuid

import pytest
from django.contrib.auth.models import Group
from rest_framework.test import APIClient

from apps.accounts.roles import ALL_ROLES
from apps.core.errors import ApiError
from apps.events.models import ProductionEvent
from apps.jobs.actor import Actor
from apps.jobs.models import ProductionJob
from apps.jobs.scan import create_and_start_from_scan, resolve_scan
from apps.jobs.services import complete_job, record_quantity
from apps.masterdata.models import Operation, Product, Station
from apps.orders.services import create_order

from .test_api_auth import assert_error


def key():
    return uuid.uuid4().hex


@pytest.fixture(autouse=True)
def roles(db):
    for role in ALL_ROLES:
        Group.objects.get_or_create(name=role.value)


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-A", name="Bench A")


@pytest.fixture
def operation(site):
    return Operation.objects.create(site=site, code="OP20", name="Final assembly")


@pytest.fixture
def unit(site):
    return Product.objects.create(
        site=site, code="WIDGET-B100", name="Widget B100", barcode="B100",
        quantity_mode="SINGLE_UNIT")


@pytest.fixture
def batch(site):
    return Product.objects.create(
        site=site, code="WIDGET-A100", name="Widget A100", barcode="A100",
        quantity_mode="BATCH")


@pytest.fixture
def operator(make_user):
    return Actor(make_user("op-scan", "operator"))


@pytest.fixture
def supervisor(make_user):
    return Actor(make_user("sup-scan", "supervisor"))


@pytest.fixture
def api_operator(make_user):
    client = APIClient()
    client.force_login(make_user("op-api", "operator"))
    return client


def _start(actor, station, product, code, quantity=None, target="item", order=None):
    return create_and_start_from_scan(
        actor=actor, code=code, station_id=station.pk, target=target,
        product_id=None if target == "order" else product.pk,
        order_id=None if order is None else order.pk,
        planned_quantity=quantity)


@pytest.mark.django_db
def test_scan_resolves_item_code_with_plus_and_starts_a_job(site, operator, station, operation):
    product = Product.objects.create(
        site=site, code="WM+902", name="Watson part", quantity_mode="SINGLE_UNIT")
    resolved = resolve_scan(code="WM+902", station_id=station.pk)
    assert resolved.outcome == "item"
    assert resolved.product.pk == product.pk
    result = _start(operator, station, product, "WM+902")
    assert result.created is True and result.started is True
    assert ProductionJob.objects.get(pk=result.job.pk).product_id == product.pk


@pytest.mark.django_db
def test_operator_scan_of_a_single_unit_item_creates_and_starts(
        operator, station, operation, unit):
    resolved = resolve_scan(code="B100", station_id=station.pk)
    assert resolved.outcome == "item"
    assert resolved.product.pk == unit.pk
    assert resolved.quantity_mode == "SINGLE_UNIT"
    assert resolved.suggested_quantity == 1
    assert resolved.can_create is True

    result = _start(operator, station, unit, "B100")
    assert result.created is True and result.started is True
    job = ProductionJob.objects.get(pk=result.job.pk)
    assert job.planned_quantity == 1
    assert job.quantity_mode == "SINGLE_UNIT"
    assert job.station_id == station.pk
    assert job.product_id == unit.pk
    assert job.operation_id == operation.pk
    assert job.order_id is None
    assert job.state.status == "IN_PROGRESS"
    assert job.scan_identity == f"b100|item|{unit.pk}"
    assert ProductionEvent.objects.filter(job=job, event_type="JOB_STARTED").count() == 1


@pytest.mark.django_db
def test_repeat_scan_selects_the_open_job_and_does_not_start_again(
        operator, station, operation, unit):
    first = _start(operator, station, unit, "WIDGET-B100")
    again = _start(operator, station, unit, "widget-b100")
    assert again.created is False and again.started is False
    assert again.outcome == "already_open"
    assert again.job.pk == first.job.pk
    assert "this workstation" in again.message
    assert ProductionJob.objects.filter(product=unit).count() == 1
    assert ProductionEvent.objects.filter(job=first.job, event_type="JOB_STARTED").count() == 1

    resolved = resolve_scan(code="WIDGET-B100", station_id=station.pk)
    assert resolved.outcome == "already_open"
    assert resolved.job.pk == first.job.pk


@pytest.mark.django_db
def test_a_product_without_an_explicit_mode_defaults_to_batch_and_accepts_a_quantity(
        operator, station, operation, site):
    imported = Product.objects.create(
        site=site, code="033.3411.000", name="Imported part", barcode="033.3411.000")
    assert imported.quantity_mode == "BATCH"
    resolved = resolve_scan(code="033.3411.000", station_id=station.pk)
    assert resolved.outcome == "item"
    assert resolved.quantity_mode == "BATCH"
    assert resolved.suggested_quantity == 1
    created = _start(operator, station, imported, "033.3411.000", quantity=25)
    assert created.job.planned_quantity == 25
    assert created.job.quantity_mode == "BATCH"


@pytest.mark.django_db
def test_a_batch_item_needs_a_quantity_and_a_repeat_does_not_add_a_job(
        operator, station, operation, batch):
    with pytest.raises(ApiError) as missing:
        _start(operator, station, batch, "A100")
    assert missing.value.get_codes() == "validation_error"
    created = _start(operator, station, batch, "A100", quantity=12)
    assert created.job.planned_quantity == 12
    assert created.job.quantity_mode == "BATCH"
    repeat = _start(operator, station, batch, "A100", quantity=12)
    assert repeat.job.pk == created.job.pk
    assert ProductionJob.objects.filter(product=batch).count() == 1
    assert ProductionEvent.objects.filter(event_type="JOB_STARTED").count() == 1


@pytest.mark.django_db
def test_unknown_code_resolves_to_none_and_a_catalogue_pick_can_start(
        operator, station, operation, unit):
    resolved = resolve_scan(code="NO-SUCH", station_id=station.pk)
    assert resolved.outcome == "none"
    assert resolved.job is None and resolved.product is None and resolved.order is None
    assert "Nothing matches NO-SUCH" in resolved.message
    assert resolved.can_create is False

    result = _start(operator, station, unit, "NO-SUCH")
    assert result.created is True
    assert result.job.product_id == unit.pk
    assert result.job.job_number == "NO-SUCH"
    assert result.job.scan_identity == f"no-such|item|{unit.pk}"


@pytest.mark.django_db
def test_an_order_scan_links_the_job_and_a_repeat_does_not_add_another(
        operator, supervisor, station, operation, batch):
    order = create_order(
        actor=supervisor, idempotency_key=key(), product_id=batch.pk,
        order_number="AX-100", planned_quantity=20).order
    resolved = resolve_scan(code="AX-100", station_id=station.pk)
    assert resolved.outcome == "order"
    assert resolved.order.pk == order.pk
    assert resolved.quantity_mode == "BATCH"
    assert resolved.suggested_quantity == 20

    result = _start(operator, station, batch, "AX-100", quantity=8, target="order", order=order)
    assert result.job.order_id == order.pk
    assert result.job.product_id == batch.pk
    assert result.job.station_id == station.pk
    assert result.job.planned_quantity == 8
    assert result.job.state.status == "IN_PROGRESS"
    repeat = _start(operator, station, batch, "AX-100", quantity=8, target="order", order=order)
    assert repeat.outcome == "already_open"
    assert repeat.job.pk == result.job.pk
    assert ProductionJob.objects.filter(order=order).count() == 1


@pytest.mark.django_db
def test_an_existing_job_number_is_selected_and_not_created(
        operator, station, operation, unit):
    existing = ProductionJob.objects.create(
        site=station.site, job_number="JOB-0001", product=unit, operation=operation,
        station=station, quantity_mode="SINGLE_UNIT", planned_quantity=1)
    resolved = resolve_scan(code="JOB-0001", station_id=station.pk)
    assert resolved.outcome == "job"
    assert resolved.job.pk == existing.pk
    with pytest.raises(ApiError) as refused:
        _start(operator, station, unit, "JOB-0001")
    assert refused.value.get_codes() == "validation_error"
    assert ProductionJob.objects.filter(job_number="JOB-0001").count() == 1


@pytest.mark.django_db
def test_a_completed_scan_can_open_another_job(operator, station, operation, unit):
    first = _start(operator, station, unit, "B100")
    record_quantity(
        actor=operator, idempotency_key=key(), session_id=first.session.pk,
        method="ADDITIONAL", value=1)
    complete_job(actor=operator, idempotency_key=key(), session_id=first.session.pk)
    again = resolve_scan(code="B100", station_id=station.pk)
    assert again.outcome == "item"
    assert again.can_create is True
    second = _start(operator, station, unit, "B100")
    assert second.created is True
    assert second.job.pk != first.job.pk
    assert second.job.job_number != first.job.job_number
    assert ProductionJob.objects.filter(scan_identity=first.job.scan_identity).count() == 2


@pytest.mark.django_db
def test_reporting_cannot_create_from_a_scan_and_a_supervisor_still_can(
        api_operator, make_user, station, operation, unit, supervisor):
    denied = APIClient()
    denied.force_login(make_user("rep-scan", "reporting"))
    assert_error(denied.get("/api/v1/jobs/scan/", {"code": "B100", "station": str(station.pk)}),
                 403, "permission_denied")
    anonymous = APIClient()
    assert_error(anonymous.post("/api/v1/jobs/from-scan/", {}, format="json"),
                 401, "not_authenticated")

    created = api_operator.post("/api/v1/jobs/from-scan/", {
        "code": "B100", "station": str(station.pk), "target": "item",
        "product": str(unit.pk),
    }, format="json")
    assert created.status_code == 201, created.content
    body = created.json()
    assert body["outcome"] == "created"
    assert body["started"] is True
    assert body["job"]["planned_quantity"] == 1
    assert body["job"]["station"] == str(station.pk)

    repeat = api_operator.post("/api/v1/jobs/from-scan/", {
        "code": "B100", "station": str(station.pk), "target": "item",
        "product": str(unit.pk),
    }, format="json")
    assert repeat.status_code == 200
    assert repeat["Idempotent-Replayed"] == "true"
    assert repeat.json()["outcome"] == "already_open"
    assert repeat.json()["job"]["id"] == body["job"]["id"]
    assert ProductionEvent.objects.filter(event_type="JOB_STARTED").count() == 1

    looked = api_operator.get("/api/v1/jobs/scan/", {"code": "MISSING", "station": str(station.pk)})
    assert looked.status_code == 200
    assert looked.json()["outcome"] == "none"

    other = _start(supervisor, station, unit, "WIDGET-B100")
    assert other.created is True
    assert str(other.job.pk) != body["job"]["id"]
