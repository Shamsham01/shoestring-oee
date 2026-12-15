"""Live Site → Department → Area → Workstation overview."""

import json
from datetime import UTC, datetime, timedelta
from unittest import mock

import pytest

from apps.calendar.models import Shift
from apps.jobs.actor import Actor
from apps.jobs.models import PauseInterval
from apps.jobs.services import pause_job, set_pause_reason, start_job
from apps.masterdata.models import Department, ReasonCode, Station
from apps.participation.models import ParticipationInterval
from tests.test_api_auth import assert_error
from tests.test_dashboard_api import HOME, _attach, _calendar
from tests.test_oee_api import AS_OF, _run, _standard
from tests.test_production_api import login

OVERVIEW = "/api/v1/dashboards/overview/"


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-OEE", name="OEE bench")


@pytest.fixture
def operator(make_user):
    return Actor(make_user("overview-actor", "operator"))


def _open(client, path, params=None, as_of=AS_OF):
    with (
        mock.patch("apps.oee.overview.timezone.now", return_value=as_of),
        mock.patch("apps.oee.dashboard.timezone.now", return_value=as_of),
        mock.patch("apps.oee.assemble.timezone.now", return_value=as_of),
    ):
        return client.get(path, params or {})


@pytest.mark.django_db
def test_overview_is_open_to_shop_floor_roles_and_hides_costs(api_client, make_user, site):
    assert_error(api_client.get(OVERVIEW), 401, "not_authenticated")
    for username, role in (
        ("overview-op", "operator"),
        ("overview-rep", "reporting"),
        ("overview-sup", "supervisor"),
        ("overview-admin", "administrator"),
    ):
        login(api_client, make_user(username, role))
        response = _open(api_client, OVERVIEW)
        assert response.status_code == 200, response.content
        body = response.json()
        assert body["definition"] == "OEE_V1"
        assert "costs" not in body["site"]
        assert "labour_cost" not in json.dumps(body)
    login(api_client, make_user("overview-op2", "operator"))
    assert_error(api_client.get(HOME), 403, "permission_denied")
    assert_error(api_client.post(OVERVIEW, {}, format="json"), 405, "method_not_allowed")


@pytest.mark.django_db
def test_overview_rolls_site_department_area_and_keeps_unassigned(
        api_client, make_user, operator, job, station):
    department, cell = _attach(job.site, job, station, "CUT", "Cutting")
    _calendar(job.site, station)
    _standard(job, operator.user, cycle_ms=120_000, effective=datetime(2026, 6, 1, tzinfo=UTC))
    _run(operator, job, station)
    loose = Station.objects.create(site=job.site, code="LOOSE", name="Loose tablet")
    Department.objects.create(site=job.site, code="EMPTY", name="Empty hall")
    person = make_user("ada", "operator")
    person.first_name = "Ada"
    person.last_name = "Lovelace"
    person.save(update_fields=["first_name", "last_name"])
    ParticipationInterval.objects.create(
        operator=person,
        scheduled_shift=Shift.objects.filter(site=job.site).order_by("name").first(),
        started_at=AS_OF,
        workstation=station,
        job=job,
        data_quality="CONFIRMED",
    )
    login(api_client, make_user("overview-sup2", "supervisor"))

    body = _open(api_client, OVERVIEW, {"period": "today"}).json()
    assert body["as_of"]
    assert body["period"]["key"] == "today"
    assert body["site"]["name"] == job.site.name
    assert body["site"]["counts"]["processed"] == 10
    assert body["site"]["counts"]["good"] == 7
    assert body["site"]["counts"]["scrap"] == 3
    assert body["site"]["counts"]["unit_of_measure"] == "pcs"
    assert body["site"]["counts"]["processed_mixed_units"] is False
    assert body["site"]["status"]["running"] == 1
    assert body["site"]["status"]["idle"] == 1

    departments = {row["name"]: row for row in body["departments"]}
    assert set(departments) == {"Cutting", "Empty hall", "Unassigned"}
    assert departments["Unassigned"]["unassigned"] is True
    assert departments["Unassigned"]["id"] is None
    assert departments["Empty hall"]["status"] == {
        "running": 0, "paused": 0, "downtime": 0, "idle": 0}
    assert departments["Empty hall"]["counts"]["processed"] == 0
    assert departments["Empty hall"]["oee"]["available"] is False
    cutting = departments["Cutting"]
    assert cutting["id"] == str(department.id)
    assert cutting["status"]["running"] == 1
    assert cutting["oee"]["available"] is True
    assert cutting["counts"]["processed"] == 10
    assert cutting["counts"]["good"] == 7

    areas = {row["name"]: row for row in body["areas"]}
    assert "Cutting line" in areas
    assert areas["Cutting line"]["department_id"] == str(department.id)
    assert areas["Cutting line"]["code"] == "CUT-A"
    assert areas["Unassigned"]["unassigned"] is True
    assert areas["Unassigned"]["department_id"] is None

    stations = {row["code"]: row for row in body["workstations"]}
    assert set(stations) == {"ST-OEE", "LOOSE"}
    bench = stations["ST-OEE"]
    assert bench["state"] == "running"
    assert bench["department_id"] == str(department.id)
    assert bench["area_id"] == str(cell.id)
    assert bench["department_name"] == "Cutting"
    assert bench["area_name"] == "Cutting line"
    assert bench["job"]["job_number"] == job.job_number
    assert bench["job"]["product_code"] == "P1"
    assert bench["job"]["product_name"] == "Product 1"
    assert bench["job"]["planned"] == 10
    assert bench["job"]["processed"] == 10
    assert bench["job"]["unit_of_measure"] == "pcs"
    assert bench["operators"] == ["Ada Lovelace"]
    assert bench["interruption"] is None
    assert bench["oee"]["available"] is True
    assert stations["LOOSE"]["state"] == "idle"
    assert stations["LOOSE"]["department_id"] is None
    assert stations["LOOSE"]["area_id"] is None
    assert stations["LOOSE"]["job"] is None
    assert loose.code == "LOOSE"
    assert body["charts"]["scope"]["kind"] == "site"
    assert body["charts"]["trend"]
    assert "output" in body["charts"]["trend"][0]
    assert "costs" not in bench


@pytest.mark.django_db
def test_unassigned_bucket_is_omitted_when_every_station_is_placed(
        api_client, make_user, operator, job, station):
    _attach(job.site, job, station, "FIN", "Finishing")
    _calendar(job.site, station)
    _run(operator, job, station, accept=10)
    login(api_client, make_user("overview-sup3", "supervisor"))
    body = _open(api_client, OVERVIEW, {"period": "today"}).json()
    assert [row["name"] for row in body["departments"]] == ["Finishing"]
    assert all(row["unassigned"] is False for row in body["areas"])
    assert body["workstations"][0]["department_id"]
    assert body["site"]["counts"]["processed"] == 10
    assert body["site"]["counts"]["good"] == 10
    assert body["site"]["status"]["idle"] == 0
    assert body["site"]["status"]["running"] == 1


@pytest.mark.django_db
def test_open_downtime_and_planned_pause_are_different_states(
        api_client, make_user, operator, job, station):
    _attach(job.site, job, station, "ASM", "Assembly")
    fault = ReasonCode.objects.create(
        site=job.site, kind="PAUSE", code="P-EQ", name="Equipment fault",
        classification="UNPLANNED_DOWNTIME", operator_selectable=True)
    started = start_job(
        actor=operator, idempotency_key="overview-start", job_id=job.id,
        station_id=station.id, occurred_at=datetime(2026, 6, 2, 10, 0, tzinfo=UTC), now=AS_OF)
    paused = pause_job(
        actor=operator, idempotency_key="overview-pause", session_id=started.session.id,
        occurred_at=datetime(2026, 6, 2, 10, 5, tzinfo=UTC), now=AS_OF)
    set_pause_reason(
        actor=operator, idempotency_key="overview-reason", session_id=started.session.id,
        pause_event_id=paused.events[0].pk, reason_id=fault.pk,
        occurred_at=datetime(2026, 6, 2, 10, 6, tzinfo=UTC), now=AS_OF)
    login(api_client, make_user("overview-sup4", "supervisor"))
    down = _open(api_client, OVERVIEW, {"period": "today"}).json()
    row = down["workstations"][0]
    assert row["state"] == "downtime"
    assert row["interruption"]["reason"] == "Equipment fault"
    assert row["job"]["job_number"] == job.job_number
    assert down["site"]["status"]["downtime"] == 1
    assert down["departments"][0]["status"]["downtime"] == 1

    PauseInterval.objects.filter(pk=paused.events[0].pk).update(
        classification="TEMPORARY_PAUSE")
    held = _open(api_client, OVERVIEW, {"period": "today"}).json()["workstations"][0]
    assert held["state"] == "paused"
    assert held["interruption"]["classification"] == "TEMPORARY_PAUSE"


@pytest.mark.django_db
def test_chart_scope_does_not_hide_other_workstations(
        api_client, make_user, operator, job, station):
    department, cell = _attach(job.site, job, station, "CUT", "Cutting")
    _calendar(job.site, station)
    _run(operator, job, station)
    Station.objects.create(site=job.site, code="LOOSE", name="Loose tablet")
    login(api_client, make_user("overview-sup5", "supervisor"))
    scoped = _open(api_client, OVERVIEW, {
        "period": "today", "department": str(department.id), "area": str(cell.id),
    }).json()
    assert scoped["charts"]["scope"]["kind"] == "area"
    assert scoped["charts"]["scope"]["name"] == "Cutting line"
    assert {row["code"] for row in scoped["workstations"]} == {"ST-OEE", "LOOSE"}
    assert len(scoped["departments"]) >= 2
    missing = _open(api_client, OVERVIEW, {
        "period": "today", "department": "00000000-0000-4000-8000-000000000099",
    }).json()
    assert missing["charts"]["empty_reason"] == "unknown_department"
    assert missing["charts"]["trend"] == []
    assert any(row["code"] == "ST-OEE" for row in missing["workstations"])


@pytest.mark.django_db
def test_custom_range_uses_site_dates(api_client, make_user, operator, job, station):
    _attach(job.site, job, station, "CUT", "Cutting")
    _calendar(job.site, station)
    _run(operator, job, station)
    login(api_client, make_user("overview-sup6", "supervisor"))
    body = _open(api_client, OVERVIEW, {
        "period": "custom", "start": "2026-06-02", "end": "2026-06-02",
    }).json()
    assert body["period"]["key"] == "custom"
    assert body["period"]["label"] == "Custom range"
    assert body["site"]["counts"]["processed"] == 10
    assert body["period"]["start"].startswith("2026-06-02")
    assert body["period"]["end"].startswith("2026-06-03")
    assert_error(_open(api_client, OVERVIEW, {"period": "custom", "start": "2026-06-02"}),
                 400, "validation_error")
    assert_error(_open(api_client, OVERVIEW, {"period": "week"}), 400, "validation_error")
    assert_error(_open(api_client, OVERVIEW, {"period": "custom", "start": "2026-06-03",
                                              "end": "2026-06-02"}), 400, "validation_error")


@pytest.mark.django_db
def test_the_headline_carries_good_output_and_manning_for_every_viewer(
        api_client, make_user, operator, job, station):
    """The hero cards are the Home board's figures, from the same engine rollup."""

    _attach(job.site, job, station, "CUT", "Cutting")
    _calendar(job.site, station)
    _standard(job, operator.user, cycle_ms=120_000, effective=datetime(2026, 6, 1, tzinfo=UTC))
    _run(operator, job, station)
    person = make_user("headline-ada", "operator")
    person.first_name = "Ada"
    person.last_name = "Lovelace"
    person.save(update_fields=["first_name", "last_name"])
    ParticipationInterval.objects.create(
        operator=person,
        scheduled_shift=Shift.objects.filter(site=job.site).order_by("name").first(),
        started_at=AS_OF - timedelta(hours=1), workstation=station, job=job,
        data_quality="CONFIRMED")

    for username, role in (
        ("headline-op", "operator"),
        ("headline-rep", "reporting"),
        ("headline-sup", "supervisor"),
        ("headline-admin", "administrator"),
    ):
        login(api_client, make_user(username, role))
        body = _open(api_client, OVERVIEW, {"period": "today"}).json()
        headline = body["headline"]
        assert headline["oee"] == body["site"]["oee"]
        assert headline["good_output"]["output"] == body["site"]["counts"]["good"]
        assert headline["manning"]["stations"] == 1
        assert headline["manning"]["active"] == 1
        assert headline["workstations"] == 1
        if role in {"supervisor", "administrator"}:
            # Money only for the roles that already see costs elsewhere.
            assert "sales_value" in headline
            assert "gross_margin" in headline
        else:
            assert "sales_value" not in headline
            assert "gross_margin" not in headline
            assert "costs" not in body["site"]


@pytest.mark.django_db
def test_the_headline_is_empty_when_the_selection_has_nothing_to_show(
        api_client, make_user, operator, job, station):
    _attach(job.site, job, station, "CUT", "Cutting")
    _calendar(job.site, station)
    _run(operator, job, station)
    login(api_client, make_user("overview-sup7", "supervisor"))
    missing = _open(api_client, OVERVIEW, {
        "period": "today", "department": "00000000-0000-4000-8000-000000000099",
    }).json()
    assert missing["empty_reason"] == "unknown_department"
    assert missing["headline"] == {}
