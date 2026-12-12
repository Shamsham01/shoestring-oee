"""Schedule CSV import onto production orders. PostgreSQL is required."""

import uuid
from datetime import UTC, datetime

import pytest
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from rest_framework.test import APIClient

from apps.accounts.roles import ALL_ROLES
from apps.events.models import ProductionEvent
from apps.jobs.actor import Actor
from apps.jobs.models import ProductionJob
from apps.jobs.services import record_quantity, start_job
from apps.masterdata.models import Operation, Product, Station
from apps.orders.models import ProductionOrder, ProductionOrderRevision, ScheduleImport
from apps.quality.models import JobQuality

from .conftest import TEST_PASSWORD

pytestmark = pytest.mark.django_db

HEADER = (
    "order_number,item_number,planned_quantity,operation,workstation,"
    "planned_start,due_date,priority,cancelled\n"
)
NOW = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def roles(db):
    for role in ALL_ROLES:
        Group.objects.get_or_create(name=role.value)


def login(client, user):
    assert client.login(username=user.username, password=TEST_PASSWORD)


def csv_file(text, name="schedule.csv"):
    return SimpleUploadedFile(name, text.encode(), content_type="text/csv")


def preview(client, text, name="schedule.csv"):
    return client.post("/api/v1/orders/schedule/import/preview/",
                       {"file": csv_file(text, name)}, format="multipart")


def commit(client, text, key=None, name="schedule.csv"):
    return client.post(
        "/api/v1/orders/schedule/import/commit/",
        {"file": csv_file(text, name)},
        format="multipart",
        HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()),
    )


def row(**overrides):
    values = {
        "order_number": "SYN-ORD-100",
        "item_number": "SYN-WIDGET-100",
        "planned_quantity": "40",
        "operation": "OP20",
        "workstation": "ST-01",
        "planned_start": "2026-12-15T06:00:00Z",
        "due_date": "2026-12-20",
        "priority": "1",
        "cancelled": "false",
    }
    values.update(overrides)
    return ",".join(values[name] for name in (
        "order_number", "item_number", "planned_quantity", "operation", "workstation",
        "planned_start", "due_date", "priority", "cancelled",
    ))


def sheet(*lines):
    return HEADER + "\n".join(lines) + "\n"


def world(site, *, item="SYN-WIDGET-100", operation="OP20", station="ST-01"):
    product = Product.objects.create(site=site, code=item, name="Synthetic widget")
    operation_row = Operation.objects.create(site=site, code=operation, name="Final assembly")
    station_row = Station.objects.create(site=site, code=station, name="Bench 1")
    return product, operation_row, station_row


def test_operator_and_anonymous_cannot_import_schedule(make_user):
    anonymous = APIClient()
    assert anonymous.get("/api/v1/orders/schedule/template/").status_code == 401
    assert anonymous.post("/api/v1/orders/schedule/import/preview/").status_code == 401
    operator = APIClient()
    login(operator, make_user("op-sched", "operator"))
    assert preview(operator, sheet(row())).status_code == 403
    assert commit(operator, sheet(row())).status_code == 403
    assert operator.get("/api/v1/orders/schedule/imports/").status_code == 403
    reporting = APIClient()
    login(reporting, make_user("rep-sched", "reporting"))
    assert commit(reporting, sheet(row())).status_code == 403
    administrator = APIClient()
    login(administrator, make_user("adm-sched", "administrator"))
    template = administrator.get("/api/v1/orders/schedule/template/")
    assert template.status_code == 200
    assert template["Content-Type"].startswith("text/csv")
    assert b"order_number,item_number,planned_quantity" in template.content


def test_preview_does_not_write_and_commit_creates_one_order_and_planned_job(make_user, site):
    world(site)
    client = APIClient()
    login(client, make_user("sup-sched", "supervisor"))
    text = sheet(row())
    shown = preview(client, text)
    assert shown.status_code == 200, shown.content
    body = shown.json()
    assert body["committable"] is True
    assert body["commit_mode"] == "reject_file"
    assert body["created"] == 1
    assert body["jobs_created"] == 1
    assert body["errors"] == 0
    assert ProductionOrder.objects.count() == 0
    assert ScheduleImport.objects.count() == 0
    stored = commit(client, text, key="schedule-create-1")
    assert stored.status_code == 201, stored.content
    order = ProductionOrder.objects.get(order_number="SYN-ORD-100")
    assert order.planned_quantity == 40
    assert order.current_planned_quantity == 40
    assert order.source == "SYSTEM"
    assert order.status == "OPEN"
    assert order.priority == 1
    assert str(order.due_date) == "2026-12-20"
    assert order.planned_start.isoformat().startswith("2026-12-15T06:00:00")
    job = ProductionJob.objects.get(order=order)
    assert job.job_number == "SYN-ORD-100"
    assert job.operation.code == "OP20"
    assert job.station.code == "ST-01"
    assert job.planned_quantity == 40
    assert job.state.status == "NOT_STARTED"
    assert job.state.processed_total == 0
    assert ProductionEvent.objects.filter(job=job).count() == 0
    assert stored.json()["samples"]["new"][0]["job"] == "create"


def test_blank_operation_creates_the_order_without_a_job(make_user, site):
    world(site)
    client = APIClient()
    login(client, make_user("sup-plain", "supervisor"))
    text = sheet(row(operation="", workstation="", planned_start="", due_date="", priority="",
                     cancelled=""))
    shown = preview(client, text)
    assert shown.status_code == 200, shown.content
    assert shown.json()["jobs_created"] == 0
    assert shown.json()["warnings"] == 1
    assert "separate action" in shown.json()["samples"]["warnings"][0]["message"]
    stored = commit(client, text)
    assert stored.status_code == 201, stored.content
    order = ProductionOrder.objects.get()
    assert order.priority == 0
    assert order.due_date is None
    assert order.planned_start is None
    assert ProductionJob.objects.filter(order=order).count() == 0


def test_reimport_is_idempotent_and_same_key_replays(make_user, site):
    world(site)
    client = APIClient()
    login(client, make_user("sup-again", "supervisor"))
    text = sheet(row())
    first = commit(client, text, key="schedule-replay-1")
    assert first.status_code == 201, first.content
    again = commit(client, text, key="schedule-replay-1")
    assert again.status_code == 200, again.content
    assert again["Idempotent-Replayed"] == "true"
    assert again.json()["replayed"] is True
    second = commit(client, text, key="schedule-replay-2")
    assert second.status_code == 201, second.content
    assert second.json()["created"] == 0
    assert second.json()["unchanged"] == 1
    assert second.json()["jobs_created"] == 0
    assert ProductionOrder.objects.count() == 1
    assert ProductionJob.objects.count() == 1
    assert ScheduleImport.objects.count() == 2
    other = commit(client, sheet(row(planned_quantity="41")), key="schedule-replay-1")
    assert other.status_code == 409
    assert other.json()["error"]["code"] == "idempotency_conflict"


def test_reimport_updates_plan_fields_and_resizes_a_job_with_no_events(make_user, site):
    world(site)
    client = APIClient()
    login(client, make_user("sup-update", "supervisor"))
    assert commit(client, sheet(row())).status_code == 201
    updated = commit(client, sheet(row(
        planned_quantity="48", due_date="2026-12-22", priority="3",
        planned_start="2026-12-16T08:00:00Z",
    )))
    assert updated.status_code == 201, updated.content
    body = updated.json()
    assert body["updated"] == 1
    assert body["jobs_updated"] == 1
    assert "planned_quantity" in body["samples"]["updates"][0]["changes"]
    order = ProductionOrder.objects.get()
    assert order.planned_quantity == 40
    assert order.current_planned_quantity == 48
    assert str(order.due_date) == "2026-12-22"
    assert order.priority == 3
    job = ProductionJob.objects.get()
    assert job.planned_quantity == 48
    assert job.state.current_planned_quantity == 48
    assert ProductionOrderRevision.objects.filter(order=order, quantity=48).count() == 1
    assert ProductionEvent.objects.count() == 0


def test_invalid_row_rejects_the_whole_file(make_user, site):
    world(site)
    Product.objects.create(site=site, code="SYN-WIDGET-101", name="Second widget")
    client = APIClient()
    login(client, make_user("sup-bad", "supervisor"))
    text = sheet(
        row(),
        row(order_number="SYN-ORD-101", item_number="MISSING", planned_quantity="0"),
        row(order_number="SYN-ORD-100"),
    )
    shown = preview(client, text)
    assert shown.status_code == 200, shown.content
    assert shown.json()["committable"] is False
    assert shown.json()["errors"] >= 2
    messages = " ".join(item["message"] for item in shown.json()["samples"]["errors"])
    assert "Unknown item number MISSING" in messages
    assert "Planned quantity must be a whole number" in messages
    assert "repeated" in messages
    stored = commit(client, text)
    assert stored.status_code == 400
    assert stored.json()["error"]["code"] == "validation_error"
    assert ProductionOrder.objects.count() == 0
    assert ProductionJob.objects.count() == 0
    assert ScheduleImport.objects.get().status == "rejected"


def test_unknown_operation_and_workstation_are_row_errors(make_user, site):
    world(site)
    client = APIClient()
    login(client, make_user("sup-unknown", "supervisor"))
    text = sheet(row(operation="OP99", workstation="ST-99"))
    shown = preview(client, text)
    messages = " ".join(item["message"] for item in shown.json()["samples"]["errors"])
    assert "Unknown operation OP99" in messages
    assert "Unknown workstation ST-99" in messages
    assert commit(client, text).status_code == 400
    assert ProductionOrder.objects.count() == 0


def test_one_of_operation_or_workstation_is_rejected(make_user, site):
    world(site)
    client = APIClient()
    login(client, make_user("sup-half", "supervisor"))
    shown = preview(client, sheet(row(workstation="")))
    messages = " ".join(item["message"] for item in shown.json()["samples"]["errors"])
    assert "Name both operation and workstation" in messages


def test_job_with_quantity_event_is_not_rewritten(make_user, site):
    product, operation, station = world(site)
    client = APIClient()
    user = make_user("sup-history", "supervisor")
    login(client, user)
    assert commit(client, sheet(row(planned_quantity="10"))).status_code == 201
    job = ProductionJob.objects.get()
    actor = Actor(user)
    started = start_job(actor=actor, idempotency_key=uuid.uuid4().hex, job_id=job.pk,
                        station_id=station.pk, now=NOW)
    record_quantity(actor=actor, idempotency_key=uuid.uuid4().hex, session_id=started.session.pk,
                    method="ADDITIONAL", value=4, now=NOW)
    job.refresh_from_db()
    before_events = list(ProductionEvent.objects.filter(job=job).order_by("sequence")
                         .values_list("id", "event_type"))
    assert any(event_type == "QUANTITY_RECORDED" for _event_id, event_type in before_events)
    processed = job.state.processed_total
    quality = JobQuality.objects.filter(job=job).first()
    quality_processed = None if quality is None else quality.processed_total
    moved = commit(client, sheet(row(
        planned_quantity="12", due_date="2026-12-28", priority="4",
    )))
    assert moved.status_code == 201, moved.content
    job.refresh_from_db()
    order = ProductionOrder.objects.get()
    assert order.current_planned_quantity == 12
    assert str(order.due_date) == "2026-12-28"
    assert order.priority == 4
    assert job.product_id == product.id
    assert job.operation_id == operation.id
    assert job.station_id == station.id
    assert job.planned_quantity == 10
    assert job.state.processed_total == processed
    assert job.state.current_planned_quantity == 10
    after = list(ProductionEvent.objects.filter(job=job).order_by("sequence")
                 .values_list("id", "event_type"))
    assert after == before_events
    later = JobQuality.objects.filter(job=job).first()
    assert (None if later is None else later.processed_total) == quality_processed
    assert ProductionJob.objects.count() == 1


def test_changing_operation_on_a_job_with_events_commits_nothing(make_user, site):
    _product, operation, station = world(site)
    Operation.objects.create(site=site, code="OP30", name="Pack")
    client = APIClient()
    user = make_user("sup-protect", "supervisor")
    login(client, user)
    created = commit(client, sheet(row(planned_quantity="10", due_date="2026-12-20")))
    assert created.status_code == 201, created.content
    job = ProductionJob.objects.get()
    actor = Actor(user)
    started = start_job(actor=actor, idempotency_key=uuid.uuid4().hex, job_id=job.pk,
                        station_id=station.pk, now=NOW)
    record_quantity(actor=actor, idempotency_key=uuid.uuid4().hex, session_id=started.session.pk,
                    method="ADDITIONAL", value=4, now=NOW)
    rejected = commit(client, sheet(row(
        planned_quantity="10", operation="OP30", due_date="2026-12-31",
    )))
    assert rejected.status_code == 400, rejected.content
    samples = rejected.json()["error"]["details"]["samples"]["errors"]
    message = " ".join(item["message"] for item in samples)
    assert "production history" in message
    job.refresh_from_db()
    order = ProductionOrder.objects.get()
    assert job.operation_id == operation.id
    assert str(order.due_date) == "2026-12-20"
    assert order.current_planned_quantity == 10


def test_quantity_below_processed_is_rejected(make_user, site):
    _product, _operation, station = world(site)
    client = APIClient()
    user = make_user("sup-low", "supervisor")
    login(client, user)
    assert commit(client, sheet(row(planned_quantity="10"))).status_code == 201
    job = ProductionJob.objects.get()
    actor = Actor(user)
    started = start_job(actor=actor, idempotency_key=uuid.uuid4().hex, job_id=job.pk,
                        station_id=station.pk, now=NOW)
    record_quantity(actor=actor, idempotency_key=uuid.uuid4().hex, session_id=started.session.pk,
                    method="ADDITIONAL", value=4, now=NOW)
    rejected = commit(client, sheet(row(planned_quantity="3")))
    assert rejected.status_code == 400, rejected.content
    message = " ".join(
        item["message"] for item in rejected.json()["error"]["details"]["samples"]["errors"])
    assert "already processed (4)" in message
    assert ProductionOrder.objects.get().current_planned_quantity == 10
    assert job.state.processed_total == 4


def test_cancelled_flag_keeps_jobs_and_clears_outstanding(make_user, site):
    world(site)
    client = APIClient()
    login(client, make_user("sup-cancel", "supervisor"))
    assert commit(client, sheet(row(planned_quantity="10"))).status_code == 201
    order = ProductionOrder.objects.get()
    job_id = ProductionJob.objects.get().pk
    cancelled = commit(client, sheet(row(planned_quantity="10", cancelled="yes")))
    assert cancelled.status_code == 201, cancelled.content
    assert cancelled.json()["cancelled"] == 1
    order.refresh_from_db()
    assert order.status == "CANCELLED"
    assert ProductionJob.objects.filter(pk=job_id).exists()
    summary = client.get(f"/api/v1/orders/{order.pk}/quantity/").json()
    assert summary["cancelled"] == 10
    assert summary["outstanding"] == 0
    assert summary["processed"] == 0
    reopened = commit(client, sheet(row(planned_quantity="10", cancelled="false")))
    assert reopened.status_code == 201, reopened.content
    order.refresh_from_db()
    assert order.status == "OPEN"
    assert client.get(f"/api/v1/orders/{order.pk}/quantity/").json()["cancelled"] == 0


def test_item_change_is_rejected_and_order_identity_stays_fixed(make_user, site):
    product, _operation, _station = world(site)
    other = Product.objects.create(site=site, code="SYN-WIDGET-200", name="Other widget")
    client = APIClient()
    login(client, make_user("sup-item", "supervisor"))
    assert commit(client, sheet(row())).status_code == 201
    rejected = commit(client, sheet(row(item_number="SYN-WIDGET-200")))
    assert rejected.status_code == 400
    message = rejected.json()["error"]["details"]["samples"]["errors"][0]["message"]
    assert "already for item SYN-WIDGET-100" in message
    order = ProductionOrder.objects.get()
    assert order.product_id == product.id
    order.product = other
    with pytest.raises(IntegrityError), transaction.atomic():
        order.save()
    order.refresh_from_db()
    assert order.product_id == product.id


def test_import_history_lists_the_commit(make_user, site):
    world(site)
    client = APIClient()
    login(client, make_user("sup-hist", "supervisor"))
    stored = commit(client, sheet(row()), key="schedule-history-1")
    assert stored.status_code == 201
    listed = client.get("/api/v1/orders/schedule/imports/")
    assert listed.status_code == 200
    assert listed.json()["count"] == 1
    assert listed.json()["results"][0]["file_name"] == "schedule.csv"
    detail = client.get(f"/api/v1/orders/schedule/imports/{stored.json()['id']}/")
    assert detail.status_code == 200
    assert detail.json()["samples"]["new"][0]["order_number"] == "SYN-ORD-100"
