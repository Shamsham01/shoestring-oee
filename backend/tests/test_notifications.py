"""Supervisor ownership, queue scope, idle-gap alerts, escalation and the bell API."""

from datetime import UTC, datetime, time, timedelta

import pytest

from apps.masterdata.models import AssemblyCell, Department, ReasonCode, Station
from apps.notifications.idle_alerts import detect
from apps.notifications.models import Notification
from apps.notifications.scope import owned_station_ids

from .test_api_auth import assert_error
from .test_calendar import _assign, _shift
from .test_production_api import login

QUEUE = "/api/v1/interruptions/unexplained/"
NOW = datetime(2026, 6, 4, 10, 0, tzinfo=UTC)


@pytest.fixture
def org(site, make_user):
    manager = make_user("n-manager", "supervisor")
    sup = make_user("n-sup", "supervisor")
    dept = Department.objects.create(site=site, code="D1", name="Assembly", manager=manager)
    other = Department.objects.create(site=site, code="D2", name="Packing")
    area_a = AssemblyCell.objects.create(site=site, code="A", name="Area A", department=dept)
    area_b = AssemblyCell.objects.create(site=site, code="B", name="Area B", department=dept)
    area_c = AssemblyCell.objects.create(site=site, code="C", name="Area C", department=other)
    area_a.supervisors.add(sup)
    shift = _shift(site, "Days", time(8, 0), time(16, 0))
    stations = {}
    for code, cell in (("SA", area_a), ("SB", area_b), ("SC", area_c)):
        station = Station.objects.create(site=site, code=code, name="Bench " + code, cell=cell)
        _assign(site, shift, "Days " + code, workstation=station)
        stations[code] = station
    return {"manager": manager, "sup": sup, "dept": dept, "areas": (area_a, area_b, area_c),
            "stations": stations, "site": site}


def _rows(user, **filters):
    return list(Notification.objects.filter(recipient=user, **filters).order_by("gap_start"))


def test_owned_stations_cover_supervised_areas_and_managed_departments(org):
    st = org["stations"]
    assert owned_station_ids(org["sup"]) == {st["SA"].id}
    assert owned_station_ids(org["manager"]) == {st["SA"].id, st["SB"].id}


def test_queue_defaults_to_my_areas_with_a_toggle(api_client, make_user, org):
    login(api_client, org["sup"])
    mine = api_client.get(QUEUE, {"date": "2026-06-02"}).json()
    assert {r["workstation"]["code"] for r in mine["results"]} == {"SA"}
    assert mine["scope"]["applied"] == "mine"
    every = api_client.get(QUEUE, {"date": "2026-06-02", "scope": "all"}).json()
    assert {r["workstation"]["code"] for r in every["results"]} == {"SA", "SB", "SC"}
    assert_error(api_client.get(QUEUE, {"scope": "some"}), 400, "validation_error")

    login(api_client, org["manager"])
    managed = api_client.get(QUEUE, {"date": "2026-06-02"}).json()
    assert {r["workstation"]["code"] for r in managed["results"]} == {"SA", "SB"}

    login(api_client, make_user("n-free", "supervisor"))
    free = api_client.get(QUEUE, {"date": "2026-06-02"}).json()
    assert free["count"] == 3
    assert free["scope"]["assigned"] is False and free["scope"]["hint"]

    login(api_client, make_user("n-admin", "administrator"))
    admin = api_client.get(QUEUE, {"date": "2026-06-02"}).json()
    assert admin["count"] == 3 and admin["scope"]["applied"] == "all"


def test_detection_alerts_area_supervisors_once_and_escalates_ended_shifts(org):
    sup, manager = org["sup"], org["manager"]
    first = detect(now=NOW, station_ids=[org["stations"]["SA"].id])
    assert first["created"] >= 2
    # Yesterday's whole shift (ended) and today's ongoing gap at SA.
    sup_rows = _rows(sup)
    assert [r.gap_date.isoformat() for r in sup_rows] == ["2026-06-03", "2026-06-04"]
    assert all(r.kind == "idle_gap" and not r.escalated for r in sup_rows)
    assert sup_rows[1].unexplained_seconds == 2 * 3600
    assert "/interruptions/unexplained?" in sup_rows[1].link
    # The manager only gets the gap whose shift has ended, flagged escalated.
    (escalated,) = _rows(manager)
    assert escalated.escalated and escalated.gap_date.isoformat() == "2026-06-03"

    again = detect(now=NOW + timedelta(minutes=30), station_ids=[org["stations"]["SA"].id])
    assert again["created"] == 0
    assert len(_rows(sup)) == 2 and len(_rows(manager)) == 1
    assert _rows(sup)[1].unexplained_seconds == int(2.5 * 3600)

    # Today's shift ends at 16:00: the manager now gets today's gap too, still no duplicates.
    detect(now=NOW.replace(hour=17), station_ids=[org["stations"]["SA"].id])
    assert len(_rows(sup)) == 2
    assert [r.escalated for r in _rows(manager)] == [True, True]


def test_an_area_without_supervisors_alerts_the_manager_straight_away(org):
    detect(now=NOW, station_ids=[org["stations"]["SB"].id])
    rows = _rows(org["manager"])
    assert [r.gap_date.isoformat() for r in rows] == ["2026-06-03", "2026-06-04"]
    assert [r.escalated for r in rows] == [True, False]
    assert _rows(org["sup"]) == []
    # An area in a department with no manager and no supervisors alerts nobody.
    detect(now=NOW, station_ids=[org["stations"]["SC"].id])
    assert Notification.objects.filter(workstation=org["stations"]["SC"]).count() == 0


def test_operators_never_get_supervisor_alerts(org, make_user):
    operator = make_user("n-op", "operator")
    org["areas"][0].supervisors.add(operator)
    detect(now=NOW, station_ids=[org["stations"]["SA"].id])
    assert _rows(operator) == []
    assert len(_rows(org["sup"])) == 2


def test_declaring_the_whole_gap_resolves_the_alert(api_client, org):
    station = org["stations"]["SA"]
    detect(now=NOW, station_ids=[station.id])
    reason = ReasonCode.objects.create(
        site=org["site"], kind=ReasonCode.Kind.PAUSE, code="CHG", name="Changeover",
        classification="UNPLANNED_DOWNTIME", operator_selectable=True)
    login(api_client, org["sup"])
    start = datetime(2026, 6, 3, 8, 0, tzinfo=UTC)
    half = {"start": start.isoformat(), "end": (start + timedelta(hours=4)).isoformat(),
            "reason": str(reason.id)}
    assert api_client.post("/api/v1/production/idle-reason/",
                           {"workstation": str(station.id), "parts": [half]}, format="json",
                           HTTP_IDEMPOTENCY_KEY="queue-declare-0011").status_code == 201
    detect(now=NOW, station_ids=[station.id])
    row = _rows(org["sup"], gap_date="2026-06-03")[0]
    assert row.resolved_at is None and row.unexplained_seconds == 4 * 3600
    rest = {"start": (start + timedelta(hours=4)).isoformat(),
            "end": (start + timedelta(hours=8)).isoformat(), "reason": str(reason.id)}
    assert api_client.post("/api/v1/production/idle-reason/",
                           {"workstation": str(station.id), "parts": [rest]}, format="json",
                           HTTP_IDEMPOTENCY_KEY="queue-declare-0012").status_code == 201
    result = detect(now=NOW, station_ids=[station.id])
    assert result["resolved"] >= 1
    for user in (org["sup"], org["manager"]):
        (done,) = _rows(user, gap_date="2026-06-03")
        assert done.resolved_at is not None
    # Today's gap stays open.
    assert _rows(org["sup"], gap_date="2026-06-04")[0].resolved_at is None


def test_escalation_at_the_end_of_a_shift_that_crosses_midnight(site, make_user):
    manager = make_user("night-manager", "supervisor")
    sup = make_user("night-sup", "supervisor")
    dept = Department.objects.create(site=site, code="N", name="Nights", manager=manager)
    area = AssemblyCell.objects.create(site=site, code="NA", name="Night area", department=dept)
    area.supervisors.add(sup)
    station = Station.objects.create(site=site, code="SN", name="Night bench", cell=area)
    _assign(site, _shift(site, "Night", time(22, 0), time(6, 0)), "Nights", workstation=station)

    before_end = datetime(2026, 6, 4, 5, 0, tzinfo=UTC)
    detect(now=before_end, station_ids=[station.id])
    rows = _rows(sup)
    tonight = [r for r in rows if r.gap_date.isoformat() == "2026-06-03"]
    assert len(tonight) == 1
    assert tonight[0].gap_start == datetime(2026, 6, 3, 22, 0, tzinfo=UTC)
    assert not [r for r in _rows(manager) if r.gap_date.isoformat() == "2026-06-03"]

    after_end = datetime(2026, 6, 4, 6, 30, tzinfo=UTC)
    detect(now=after_end, station_ids=[station.id])
    detect(now=after_end + timedelta(minutes=5), station_ids=[station.id])
    escalated = [r for r in _rows(manager) if r.gap_date.isoformat() == "2026-06-03"]
    assert len(escalated) == 1 and escalated[0].escalated
    assert escalated[0].gap_end == datetime(2026, 6, 4, 6, 0, tzinfo=UTC)
    assert len([r for r in _rows(sup) if r.gap_date.isoformat() == "2026-06-03"]) == 1


def test_bell_api_shows_only_my_notifications(api_client, make_user, org):
    detect(now=NOW, station_ids=[org["stations"]["SA"].id])
    login(api_client, org["sup"])
    body = api_client.get("/api/v1/notifications/").json()
    assert body["unread_count"] == 2
    assert len(body["results"]) == 2
    mine = body["results"][0]["id"]
    managers = str(_rows(org["manager"])[0].id)
    assert_error(api_client.post("/api/v1/notifications/" + managers + "/read/"), 404,
                 "not_found")
    read = api_client.post("/api/v1/notifications/" + mine + "/read/")
    assert read.status_code == 200 and read.json()["read_at"]
    assert api_client.get("/api/v1/notifications/").json()["unread_count"] == 1
    assert api_client.post("/api/v1/notifications/read-all/").json()["marked"] == 1
    assert api_client.get("/api/v1/notifications/").json()["unread_count"] == 0
    attention = api_client.get("/api/v1/notifications/attention/").json()
    assert attention["count"] == 2 and attention["unexplained_seconds"] == 10 * 3600
    assert attention["results"][0]["workstation_code"] == "SA"

    login(api_client, make_user("n-op2", "operator"))
    empty = api_client.get("/api/v1/notifications/").json()
    assert empty == {"unread_count": 0, "results": []}
    assert_error(api_client.get("/api/v1/notifications/attention/"), 403, "permission_denied")
    deferred = api_client.post("/api/v1/production/idle-gap/defer/",
                               {"workstation": str(org["stations"]["SA"].id)}, format="json")
    assert deferred.status_code == 200
    assert_error(api_client.post("/api/v1/production/idle-gap/defer/", {}, format="json"),
                 404, "not_found")
    api_client.logout()
    assert api_client.get("/api/v1/notifications/").status_code in (401, 403)


def test_ownership_settings_are_admin_only_and_validated(api_client, make_user, org):
    url = "/api/v1/organisation/ownership/"
    login(api_client, org["sup"])
    assert_error(api_client.get(url), 403, "permission_denied")
    login(api_client, make_user("own-admin", "administrator"))
    body = api_client.get(url).json()
    assert {d["code"] for d in body["departments"]} == {"D1", "D2"}
    assert "n-sup" in {u["username"] for u in body["eligible_users"]}
    operator = make_user("own-op", "operator")
    assert "own-op" not in {u["username"] for u in api_client.get(url).json()["eligible_users"]}
    area_b = org["areas"][1]
    ok = api_client.patch(url + "areas/" + str(area_b.id) + "/",
                          {"supervisors": [org["sup"].pk]}, format="json")
    assert ok.status_code == 200 and ok.json()["supervisors"][0]["username"] == "n-sup"
    assert_error(api_client.patch(url + "areas/" + str(area_b.id) + "/",
                                  {"supervisors": [operator.pk]}, format="json"),
                 400, "validation_error")
    other = Department.objects.get(code="D2")
    done = api_client.patch(url + "departments/" + str(other.id) + "/",
                            {"manager": org["sup"].pk}, format="json")
    assert done.status_code == 200 and done.json()["manager"]["username"] == "n-sup"
    cleared = api_client.patch(url + "departments/" + str(other.id) + "/", {"manager": None},
                               format="json")
    assert cleared.json()["manager"] is None
    assert_error(api_client.patch(url + "departments/" + str(other.id) + "/",
                                  {"manager": operator.pk}, format="json"),
                 400, "validation_error")
