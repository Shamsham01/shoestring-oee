"""The operator's manual job list. It does not start a job or change its status."""

import uuid
from datetime import UTC, date, datetime, time
from unittest import mock
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth.models import Group
from rest_framework.test import APIClient

from apps.accounts.roles import ALL_ROLES
from apps.calendar.models import Shift
from apps.events.models import ProductionEvent
from apps.jobs.actor import Actor
from apps.jobs.models import ManualSchedule, ManualScheduleEntry, ProductionJob
from apps.jobs.schedule import ScheduleError, add_job, current
from apps.jobs.services import complete_job, record_quantity, start_job
from apps.masterdata.models import Operation, Product, Station
from apps.participation.models import ParticipationInterval

from .test_api_auth import assert_error


@pytest.fixture(autouse=True)
def roles(db):
    for role in ALL_ROLES:
        Group.objects.get_or_create(name=role.value)


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-A", name="Bench A")


@pytest.fixture
def other_station(site):
    return Station.objects.create(site=site, code="ST-B", name="Bench B")


@pytest.fixture
def operation(site):
    return Operation.objects.create(site=site, code="OP20", name="Final assembly")


@pytest.fixture
def unit(site):
    return Product.objects.create(
        site=site, code="WIDGET-B100", name="Widget B100", barcode="B100",
        quantity_mode="SINGLE_UNIT")


@pytest.fixture
def operator_user(make_user):
    return make_user("op-sched", "operator")


@pytest.fixture
def client(operator_user):
    api = APIClient()
    api.force_login(operator_user)
    return api


def _job(site, station, operation, product, number="J-1", quantity=1):
    return ProductionJob.objects.create(
        site=site, job_number=number, product=product, operation=operation, station=station,
        quantity_mode="SINGLE_UNIT", planned_quantity=quantity)


def _events(job):
    return list(ProductionEvent.objects.filter(job=job).order_by("sequence").values_list(
        "id", "event_type"))


def test_add_reorder_and_remove_leave_the_job_alone(
        client, site, station, other_station, operation, unit):
    first = _job(site, station, operation, unit, "J-1")
    second = _job(site, station, operation, unit, "J-2")
    before = {first.pk: (first.state.status, _events(first)),
              second.pk: (second.state.status, _events(second))}

    added = client.post("/api/v1/schedules/entries/", {
        "workstation": str(station.pk), "job": str(first.pk),
    }, format="json")
    assert added.status_code == 201, added.content
    body = added.json()
    assert body["added"] is True
    assert body["schedule"]["period"] == "day"
    assert body["schedule"]["shift"] is None
    assert body["schedule"]["time_zone"] == "UTC"
    assert [row["job"]["id"] for row in body["schedule"]["entries"]] == [str(first.pk)]
    assert body["schedule"]["entries"][0]["done"] is False
    assert "oee" not in body["schedule"]

    again = client.post("/api/v1/schedules/entries/", {
        "workstation": str(station.pk), "job": str(first.pk),
    }, format="json")
    assert again.status_code == 200, again.content
    assert again.json()["added"] is False
    assert ManualScheduleEntry.objects.filter(job=first).count() == 1

    second_add = client.post("/api/v1/schedules/entries/", {
        "workstation": str(station.pk), "job": str(second.pk),
    }, format="json")
    assert second_add.status_code == 201, second_add.content
    ids = [row["id"] for row in second_add.json()["schedule"]["entries"]]
    assert [row["job"]["job_number"] for row in second_add.json()["schedule"]["entries"]] == [
        "J-1", "J-2"]

    reordered = client.post("/api/v1/schedules/reorder/", {
        "workstation": str(station.pk), "entries": list(reversed(ids)),
    }, format="json")
    assert reordered.status_code == 200, reordered.content
    assert [row["job"]["job_number"] for row in reordered.json()["schedule"]["entries"]] == [
        "J-2", "J-1"]

    refused = client.post("/api/v1/schedules/reorder/", {
        "workstation": str(station.pk), "entries": [ids[0]],
    }, format="json")
    assert_error(refused, 400, "validation_error")

    removed = client.delete(f"/api/v1/schedules/entries/{ids[0]}/")
    assert removed.status_code == 200, removed.content
    assert [row["job"]["job_number"] for row in removed.json()["schedule"]["entries"]] == ["J-2"]

    elsewhere = client.get("/api/v1/schedules/current/", {"workstation": str(other_station.pk)})
    assert elsewhere.status_code == 200, elsewhere.content
    assert elsewhere.json()["entries"] == []
    assert elsewhere.json()["id"] is None

    for job in (first, second):
        job.state.refresh_from_db()
        status, events = before[job.pk]
        assert job.state.status == status
        assert _events(job) == events
    assert ManualSchedule.objects.count() == 1


def test_completed_job_is_marked_done_and_cannot_be_added(
        client, site, station, operation, unit, operator_user):
    waiting = _job(site, station, operation, unit, "J-WAIT")
    finished = _job(site, station, operation, unit, "J-DONE")
    client.post("/api/v1/schedules/entries/", {
        "workstation": str(station.pk), "job": str(finished.pk),
    }, format="json")
    client.post("/api/v1/schedules/entries/", {
        "workstation": str(station.pk), "job": str(waiting.pk),
    }, format="json")
    actor = Actor(operator_user)
    started = start_job(
        actor=actor, idempotency_key=uuid.uuid4().hex, job_id=finished.pk, station_id=station.pk)
    record_quantity(
        actor=actor, idempotency_key=uuid.uuid4().hex, session_id=started.session.pk,
        method="ADDITIONAL", value=1)
    complete_job(
        actor=actor, idempotency_key=uuid.uuid4().hex, session_id=started.session.pk)

    listed = client.get("/api/v1/schedules/current/", {"workstation": str(station.pk)})
    assert listed.status_code == 200, listed.content
    body = listed.json()
    assert [(row["job"]["job_number"], row["done"]) for row in body["entries"]] == [
        ("J-WAIT", False)]
    assert [(row["job"]["job_number"], row["done"]) for row in body["completed_entries"]] == [
        ("J-DONE", True)]
    finished.state.refresh_from_db()
    assert finished.state.status == "COMPLETED"

    refused = client.post("/api/v1/schedules/entries/", {
        "workstation": str(station.pk), "job": str(finished.pk),
    }, format="json")
    assert_error(refused, 409, "job_completed")
    assert ManualScheduleEntry.objects.filter(job=finished).count() == 1


def test_create_from_scan_adds_without_starting(client, station, operation, unit):
    created = client.post("/api/v1/schedules/from-scan/", {
        "code": "B100", "station": str(station.pk), "target": "item", "product": str(unit.pk),
    }, format="json")
    assert created.status_code == 201, created.content
    body = created.json()
    assert body["created"] is True
    assert body["started"] is False
    assert body["outcome"] == "created"
    assert body["job"]["status"] == "NOT_STARTED"
    assert body["schedule"]["entries"][0]["job"]["id"] == body["job"]["id"]
    assert body["schedule"]["entries"][0]["done"] is False
    assert _events(ProductionJob.objects.get(pk=body["job"]["id"])) == []

    again = client.post("/api/v1/schedules/from-scan/", {
        "code": "B100", "station": str(station.pk), "target": "item", "product": str(unit.pk),
    }, format="json")
    assert again.status_code == 200, again.content
    assert again.json()["created"] is False
    assert again.json()["started"] is False
    assert again.json()["job"]["status"] == "NOT_STARTED"
    assert ProductionJob.objects.filter(product=unit).count() == 1
    assert ManualScheduleEntry.objects.count() == 1


def test_shift_that_crosses_midnight_keeps_one_list(
        client, site, station, operation, unit, operator_user):
    site.time_zone = "Pacific/Auckland"
    site.save(update_fields=["time_zone"])
    zone = ZoneInfo("Pacific/Auckland")
    started_at = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)
    assert started_at.astimezone(zone).date() == date(2026, 12, 11)
    later = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    assert later.astimezone(zone).date() == date(2026, 12, 12)

    job = _job(site, station, operation, unit, "J-NIGHT")
    _schedule, entry, added = add_job(
        workstation_id=station.pk, job_id=job.pk, operator=operator_user, now=started_at)
    assert added is True
    shift = Shift.objects.create(
        site=site, name="Nights", local_start=time(22, 0), local_end=time(6, 0),
        effective_from=date(2026, 1, 1), working_days=[1, 2, 3, 4, 5, 6, 7])
    ParticipationInterval.objects.create(
        operator=operator_user, scheduled_shift=shift, started_at=started_at,
        workstation=station, data_quality="CONFIRMED")

    with mock.patch("apps.jobs.schedule.timezone.now", return_value=later):
        listed = client.get("/api/v1/schedules/current/", {"workstation": str(station.pk)})
    assert listed.status_code == 200, listed.content
    body = listed.json()
    assert body["period"] == "shift"
    assert body["local_date"] == "2026-12-11"
    assert body["shift"]["name"] == "Nights"
    assert body["time_zone"] == "Pacific/Auckland"
    assert [row["job"]["job_number"] for row in body["entries"]] == ["J-NIGHT"]
    assert body["id"] == str(entry.schedule_id)


def test_day_without_a_shift_uses_the_local_date(site, station, operation, unit, operator_user):
    site.time_zone = "Pacific/Auckland"
    site.save(update_fields=["time_zone"])
    later = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    _station, local_date, shift, period, schedule, entries, completed = current(
        workstation_id=station.pk, operator=operator_user, now=later)
    assert period == "day"
    assert shift is None
    assert local_date == date(2026, 12, 12)
    assert schedule is None
    assert entries == []
    assert completed == []


def test_another_site_is_refused(site, station, operation, unit, operator_user):
    from apps.masterdata.models import Site
    other = Site.objects.create(code="other", name="Other", time_zone="UTC")
    product = Product.objects.create(site=other, code="P", name="Other product")
    op = Operation.objects.create(site=other, code="OP", name="Other op")
    foreign = ProductionJob.objects.create(
        site=other, job_number="J-X", product=product, operation=op,
        quantity_mode="SINGLE_UNIT", planned_quantity=1)
    with pytest.raises(ScheduleError) as caught:
        add_job(workstation_id=station.pk, job_id=foreign.pk, operator=operator_user)
    assert caught.value.code == "site_mismatch"
    assert ManualSchedule.objects.count() == 0


def test_completed_entries_are_listed_separately_and_sorted_by_finish_time(
        client, site, station, operation, unit, operator_user):
    first = _job(site, station, operation, unit, "J-OPEN")
    done_early = _job(site, station, operation, unit, "J-EARLY")
    done_late = _job(site, station, operation, unit, "J-LATE")
    for job in (first, done_early, done_late):
        client.post("/api/v1/schedules/entries/", {
            "workstation": str(station.pk), "job": str(job.pk),
        }, format="json")
    actor = Actor(operator_user)
    for job in (done_early, done_late):
        started = start_job(
            actor=actor, idempotency_key=uuid.uuid4().hex, job_id=job.pk, station_id=station.pk)
        record_quantity(
            actor=actor, idempotency_key=uuid.uuid4().hex, session_id=started.session.pk,
            method="ADDITIONAL", value=1)
        complete_job(
            actor=actor, idempotency_key=uuid.uuid4().hex, session_id=started.session.pk)

    listed = client.get("/api/v1/schedules/current/", {"workstation": str(station.pk)})
    assert listed.status_code == 200, listed.content
    body = listed.json()
    assert [row["job"]["job_number"] for row in body["entries"]] == ["J-OPEN"]
    numbers = [row["job"]["job_number"] for row in body["completed_entries"]]
    assert numbers == ["J-LATE", "J-EARLY"]
    assert all(row["added_at"] for row in body["entries"] + body["completed_entries"])


def test_schedule_rejects_status_and_unknown_callers(
        client, make_user, site, station, operation, unit):
    job = _job(site, station, operation, unit, "J-1")
    forged = client.post("/api/v1/schedules/entries/", {
        "workstation": str(station.pk), "job": str(job.pk), "status": "IN_PROGRESS",
    }, format="json")
    assert_error(forged, 400, "validation_error")
    assert ManualScheduleEntry.objects.count() == 0

    missing = client.get("/api/v1/schedules/current/")
    assert_error(missing, 400, "validation_error")
    unknown = client.get("/api/v1/schedules/current/", {"workstation": str(uuid.uuid4())})
    assert_error(unknown, 404, "not_found")

    reporting = APIClient()
    reporting.force_login(make_user("rep-sched", "reporting"))
    assert_error(reporting.get("/api/v1/schedules/current/", {"workstation": str(station.pk)}),
                 403, "permission_denied")
    anonymous = APIClient()
    assert_error(anonymous.post("/api/v1/schedules/entries/", {}, format="json"),
                 401, "not_authenticated")
