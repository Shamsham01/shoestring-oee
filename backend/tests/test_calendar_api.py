"""Administrator calendar API. Operators can read planned time and cannot edit it."""

import json

import pytest

from apps.calendar.models import Shift
from apps.masterdata.models import Station

from .test_api_auth import assert_error


def login(client, user):
    client.force_login(user)
    return client


PATHS = [
    "/api/v1/calendar/shifts/",
    "/api/v1/calendar/assignments/",
    "/api/v1/calendar/breaks/",
    "/api/v1/calendar/holidays/",
    "/api/v1/calendar/overtime/",
    "/api/v1/calendar/non-production/",
    "/api/v1/calendar/exceptions/",
]


@pytest.fixture
def administrator(make_user):
    return make_user("admin1", "administrator")


@pytest.fixture
def operator(make_user):
    return make_user("op1", "operator")


@pytest.fixture
def supervisor(make_user):
    return make_user("sup1", "supervisor")


def _shift_body(site, name="Days"):
    return {
        "site": str(site.id),
        "name": name,
        "local_start": "06:00:00",
        "local_end": "14:00:00",
        "effective_from": "2026-01-01",
        "working_days": [1, 2, 3, 4, 5],
    }


@pytest.mark.django_db
@pytest.mark.parametrize("path", PATHS)
def test_anonymous_and_operator_and_supervisor_cannot_edit(api_client, path, operator, supervisor):
    assert_error(api_client.get(path), 401, "not_authenticated")
    assert_error(api_client.post(path, {}, format="json"), 401, "not_authenticated")
    login(api_client, operator)
    assert_error(api_client.get(path), 403, "permission_denied")
    assert_error(api_client.post(path, {}, format="json"), 403, "permission_denied")
    api_client.logout()
    login(api_client, supervisor)
    assert_error(api_client.post(path, {}, format="json"), 403, "permission_denied")
    assert_error(api_client.get(path), 403, "permission_denied")


@pytest.mark.django_db
def test_operator_cannot_change_an_existing_shift(api_client, operator, site):
    row = Shift.objects.create(
        site=site, name="Days", local_start="06:00", local_end="14:00",
        effective_from="2026-01-01", working_days=[1, 2, 3, 4, 5])
    login(api_client, operator)
    assert_error(api_client.patch(
        f"/api/v1/calendar/shifts/{row.id}/", {"name": "Renamed"}, format="json"),
        403, "permission_denied")
    assert_error(api_client.delete(f"/api/v1/calendar/shifts/{row.id}/"), 403, "permission_denied")
    row.refresh_from_db()
    assert row.name == "Days"


@pytest.mark.django_db
def test_administrator_crud_and_operator_read_of_planned_time(
        api_client, administrator, operator, site):
    login(api_client, administrator)
    created = api_client.post("/api/v1/calendar/shifts/", _shift_body(site), format="json")
    assert created.status_code == 201, created.content
    body = created.json()
    assert body["local_start"] == "06:00:00"
    assert body["local_end"] == "14:00:00"
    assert "utc_start" not in body
    assert "utc_end" not in body
    shift_id = body["id"]

    rejected = api_client.post(
        "/api/v1/calendar/shifts/", {**_shift_body(site, "UTC copy"), "utc_start": "06:00:00Z"},
        format="json")
    assert_error(rejected, 400, "validation_error")

    outside = api_client.post("/api/v1/calendar/breaks/", {
        "site": str(site.id), "name": "Too early", "shift": shift_id,
        "local_start": "05:00:00", "local_end": "05:15:00", "effective_from": "2026-01-01",
    }, format="json")
    assert_error(outside, 400, "validation_error")

    lunch = api_client.post("/api/v1/calendar/breaks/", {
        "site": str(site.id), "name": "Lunch", "shift": shift_id,
        "local_start": "12:00:00", "local_end": "12:30:00", "effective_from": "2026-01-01",
    }, format="json")
    assert lunch.status_code == 201, lunch.content

    workstation = Station.objects.create(site=site, code="ST-01", name="Bench 1")
    assignment = api_client.post("/api/v1/calendar/assignments/", {
        "site": str(site.id), "name": "Site days", "shift": shift_id,
        "effective_from": "2026-01-01",
    }, format="json")
    assert assignment.status_code == 201, assignment.content
    assert assignment.json()["level"] == "site"

    holiday = api_client.post("/api/v1/calendar/holidays/", {
        "site": str(site.id), "name": "Christmas", "effective_from": "2026-12-25",
        "effective_to": "2026-12-26",
    }, format="json")
    assert holiday.status_code == 201, holiday.content
    assert holiday.json()["level"] == "site"

    overtime = api_client.post("/api/v1/calendar/overtime/", {
        "site": str(site.id), "name": "Saturday extra", "local_start": "08:00:00",
        "local_end": "12:00:00", "effective_from": "2026-01-10", "effective_to": "2026-01-10",
    }, format="json")
    assert overtime.status_code == 201, overtime.content

    non_production = api_client.post("/api/v1/calendar/non-production/", {
        "site": str(site.id), "name": "Briefing", "shift": shift_id,
        "local_start": "10:00:00", "local_end": "10:15:00", "effective_from": "2026-01-01",
    }, format="json")
    assert non_production.status_code == 201, non_production.content

    exception = api_client.post("/api/v1/calendar/exceptions/", {
        "site": str(site.id), "name": "Stocktake", "kind": "CANCEL", "shift": shift_id,
        "effective_from": "2026-02-02", "effective_to": "2026-02-02",
    }, format="json")
    assert exception.status_code == 201, exception.content

    renamed = api_client.patch(
        f"/api/v1/calendar/shifts/{shift_id}/", {"name": "Day shift"}, format="json")
    assert renamed.status_code == 200, renamed.content
    assert renamed.json()["name"] == "Day shift"

    listed = api_client.get("/api/v1/calendar/shifts/")
    assert listed.status_code == 200
    assert listed.json()["results"][0]["name"] == "Day shift"

    api_client.logout()
    login(api_client, operator)
    planned = api_client.get("/api/v1/calendar/planned/", {
        "workstation": str(workstation.id),
        "start": "2026-01-13T06:00:00Z",
        "end": "2026-01-13T14:00:00Z",
    })
    assert planned.status_code == 200, planned.content
    payload = planned.json()
    assert payload["status"] == "ok"
    assert payload["planned_minutes"] == (8 * 60) - 30 - 15
    assert "oee" not in json.dumps(payload).lower()
    assert "availability" not in json.dumps(payload).lower()
    assert_error(api_client.post(
        "/api/v1/calendar/shifts/", _shift_body(site, "Operator shift"), format="json"),
        403, "permission_denied")

    api_client.logout()
    login(api_client, administrator)
    removed = api_client.delete(f"/api/v1/calendar/breaks/{lunch.json()['id']}/")
    assert removed.status_code == 204
    assert_error(api_client.delete(f"/api/v1/calendar/shifts/{shift_id}/"), 409, "in_use")
