"""Cell-first Operator route visibility and the read model used by the live screen."""

import uuid
from datetime import UTC, datetime, time, timedelta
from unittest.mock import patch

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.calendar.models import CalendarAssignment, Shift
from apps.events.models import EventType, ProductionEvent
from apps.masterdata.models import ProductionCell, ReasonCode, Station
from apps.participation.models import ParticipationInterval
from apps.quality.policy import GOOD_BY_DEFAULT, select_policy
from apps.standards.models import StandardVersion

from .test_cell_flow import _order, _pull, _quantity, _scrap, line
from .test_production_api import login, post

__all__ = ["line"]

DIRECTORY = "/api/v1/cells/operator-directory/"
START = datetime(2026, 12, 17, 8, tzinfo=UTC)


def _url(cell):
    return f"/api/v1/cells/{cell.pk}/cockpit/"


@pytest.mark.django_db
def test_cell_directory_keeps_single_and_legacy_stations_reachable(
        api_client, line, job, make_user):
    cell, stations = line
    single = ProductionCell.objects.create(
        site=job.site, area=job.cell, code="S", name="Single workstation cell")
    one = Station.objects.create(
        site=job.site, production_cell=single, cell=job.cell, code="ONE", name="One")
    standalone = Station.objects.create(site=job.site, code="LEG", name="Legacy station")
    Station.objects.create(
        site=job.site, cell=job.cell, production_cell=single, code="OLD", name="Old",
        is_active=False)
    login(api_client, make_user("cockpit-op", "operator"))
    response = api_client.get(DIRECTORY)
    assert response.status_code == 200, response.content
    body = response.json()
    active = {row["id"]: row for row in body["cells"]}
    assert active[str(cell.pk)]["area_name"] == job.cell.name
    assert [s["id"] for s in active[str(cell.pk)]["stations"]] == [str(s.pk) for s in stations]
    assert [s["id"] for s in active[str(single.pk)]["stations"]] == [str(one.pk)]
    assert [s["id"] for s in body["standalone_stations"]] == [
        str(standalone.pk)]
    response = api_client.get(_url(single))
    assert response.status_code == 200, response.content
    assert [s["id"] for s in response.json()["stations"]] == [str(one.pk)]
    assert response.json()["wip"] == []
    assert api_client.post(_url(single), {}, format="json").status_code == 405
    login(api_client, make_user("cockpit-reporter", "reporting"))
    assert api_client.get(DIRECTORY).status_code == 403
    assert api_client.get(_url(single)).status_code == 403


def _pause(client, step, reason):
    res = post(client, "/api/v1/production/pause/", {"session": step["session_id"]})
    assert res.status_code == 201, res.content
    response = post(client, "/api/v1/production/pause-reason/", {
        "session": step["session_id"], "pause_event": res.json()["events"][0]["id"],
        "reason": str(reason.pk),
    })
    assert response.status_code == 201, response.content


@pytest.mark.django_db
def test_live_cockpit_rolls_up_scope_and_preserves_flow(api_client, line, job, make_user):
    cell, stations = line
    user = make_user("cockpit-lead", "supervisor")
    login(api_client, user)
    with patch("django.utils.timezone.now", return_value=START):
        select_policy(GOOD_BY_DEFAULT)
    job.site.time_zone = "America/New_York"
    job.site.save(update_fields=["time_zone"])
    shift = Shift.objects.create(
        site=job.site, name="Day", local_start=time(3), local_end=time(11),
        working_days=list(range(1, 8)), effective_from=START.date())
    CalendarAssignment.objects.create(
        site=job.site, shift=shift, name="Day site calendar", effective_from=START.date())
    order = _order(job, cell, user, "COCKPIT", quantity=10)
    scrap = ReasonCode.objects.create(
        site=job.site, kind=ReasonCode.Kind.SCRAP, code="CK-S", name="Damaged",
        operator_selectable=True, applies_to=["FIRST_PASS_SCRAP"])
    corrected = ReasonCode.objects.create(
        site=job.site, kind=ReasonCode.Kind.SCRAP, code="CK-C", name="Misaligned",
        operator_selectable=True, applies_to=["FIRST_PASS_SCRAP"])
    fault = ReasonCode.objects.create(
        site=job.site, kind="PAUSE", code="CK-P", name="Material shortage",
        operator_selectable=True, classification="UNPLANNED_DOWNTIME")
    for index, station in enumerate(stations, 1):
        StandardVersion.objects.create(
            product=job.product, operation=job.operation, cell=job.cell, station=station,
            staffing_arrangement="ONE", version_number=1,
            cycle_milliseconds=index * 1000, effective_from=START,
            approved_at=START, approved_by=user, approval_key=f"cockpit-standard-{index}")
    with patch("django.utils.timezone.now", return_value=START + timedelta(minutes=5)):
        first, second, *rest = stations
        previous = [
            _pull(api_client, first, order),
        ]
        _quantity(api_client, previous[0], 10)
        previous.append(_pull(api_client, second, order))
        _quantity(api_client, previous[1], 7)
        _scrap(api_client, second, previous[1], scrap, status=201)
        for station in rest:
            current = _pull(api_client, station, order)
            _quantity(api_client, current, 4)
            previous.append(current)
    with patch("django.utils.timezone.now", return_value=START + timedelta(minutes=6)):
        _pause(api_client, previous[0], fault)
        _pause(api_client, previous[1], fault)
        step_job = previous[1]["job_id"]
        scrap_event = ProductionEvent.objects.get(
            job_id=step_job, event_type=EventType.SCRAP_RECORDED)
        response = api_client.patch(
            f"/api/v1/jobs/{step_job}/scrap/{scrap_event.pk}/reason/",
            {"reason": str(corrected.pk)}, format="json", HTTP_IDEMPOTENCY_KEY=uuid.uuid4().hex,
        )
        assert response.status_code == 200, response.content
        outside = Station.objects.create(site=job.site, code="OTHER", name="Other")
        for station, message in [(first, "from first"), (second, "from second"),
                                 (outside, "outside the cell")]:
            response = api_client.post(f"/api/v1/workstations/{station.pk}/chat/",
                                       {"body": message}, format="json")
            assert response.status_code == 201, response.content
    ParticipationInterval.objects.create(
        operator=user, scheduled_shift=shift, started_at=START + timedelta(minutes=5),
        workstation=stations[-1], job_id=previous[-1]["job_id"], data_quality="CONFIRMED")

    now = START + timedelta(minutes=10)
    with (
        patch("django.utils.timezone.now", return_value=now),
        CaptureQueriesContext(connection) as qs,
    ):
        result = api_client.get(_url(cell))
    assert result.status_code == 200, result.content
    body = result.json()
    assert body["shift"]["name"] == "Day"
    assert body["shift"]["time_zone"] == "America/New_York"
    assert body["hourly"][0]["starts_at"] == START.isoformat().replace("+00:00", "Z")
    assert body["metrics"] == {
        "oee": 2.7, "oee_reason": None, "planned_quantity": 60, "good_quantity": 4,
        "scrap_quantity": 1, "downtime_seconds": 480,
        "unit": job.product.unit_of_measure, "scrap_unit": job.product.unit_of_measure,
        "mixed_units": False,
    }
    assert len(body["hourly"]) == 1 and body["hourly"][0]["good_quantity"] == 4
    assert [link["available"] for link in body["wip"]] == [3, 2, 0, 0]
    assert body["orders"][0]["good_quantity"] == 4
    assert [s["good_quantity"] for s in body["orders"][0]["steps"]] == [10, 6, 4, 4, 4]
    assert body["stations"][0]["status"] == "down"
    assert body["stations"][2]["status"] == "unstaffed"
    assert body["stations"][4]["status"] == "running"
    assert body["stations"][4]["operators"] == [user.username]
    assert body["downtime"] == [{
        "reason": fault.name, "seconds": 480,
        "stations": [{"station_id": str(station.pk), "seconds": 240} for station in stations[:2]],
    }]
    assert body["scrap"] == [{
        "reason": corrected.name, "quantity": 1, "unit": job.product.unit_of_measure,
        "stations": [{"station_id": str(second.pk), "quantity": 1}],
    }]
    assert {(row["station_id"], row["body"]) for row in body["messages"]} == {
        (str(first.pk), "from first"), (str(second.pk), "from second"),
    }
    assert {row["station_id"] for row in body["events"]} == {str(s.pk) for s in stations}
    # Queries stay fixed for the populated line, including history and calendar reads.
    assert len(qs) <= 37, f"Expected at most 37 queries, got {len(qs)}"
    timeline = {lane["station_id"]: lane["segments"] for lane in body["timeline"]}
    assert list(timeline) == [str(row.pk) for row in stations]
    assert [segment["state"] for segment in timeline[str(first.pk)]] == [
        "idle", "running", "downtime", "future",
    ]
    assert timeline[str(first.pk)][2]["reason"]["name"] == fault.name
    assert timeline[str(first.pk)][0]["local_start"].startswith("2026-12-17T03:00")
