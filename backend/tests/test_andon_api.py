"""Andon TV saved views and live payloads."""

import uuid

import pytest

from apps.masterdata.models import AssemblyCell, Department, Station
from apps.oee.models import AndonView

from .test_api_auth import assert_error
from .test_production_api import login

LIST = "/api/v1/andon-views/"
LIVE = "/api/v1/andon-views/live/"


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ANDON-01", name="Andon bench")


def _create(site, **extra):
    body = {
        "name": "Assembly line board",
        "scope_type": "SITE",
        "layout_mode": "SUMMARY_AND_GRID",
    }
    body.update(extra)
    view = AndonView(site=site, **{k: v for k, v in body.items()
                                   if k in {"name", "scope_type", "layout_mode",
                                            "theme", "rotate_seconds", "refresh_seconds"}})
    view.save()
    return view


@pytest.mark.django_db
def test_andon_permissions(api_client, make_user, site, station):
    assert_error(api_client.get(LIST), 401, "not_authenticated")
    assert_error(api_client.post(LIST, {"name": "x", "scope_type": "SITE"}, format="json"),
                 401, "not_authenticated")
    login(api_client, make_user("andon-rep", "reporting"))
    assert_error(api_client.get(LIST), 403, "permission_denied")
    login(api_client, make_user("andon-op", "operator"))
    assert api_client.get(LIST).status_code == 200
    assert_error(api_client.post(LIST, {"name": "Board", "scope_type": "SITE"}, format="json"),
                 403, "permission_denied")
    live = api_client.get(LIVE)
    assert live.status_code == 200
    body = live.json()
    assert body["definition"] == "ANDON_LIVE_V1"
    assert any(tile["workstation"]["code"] == "ANDON-01" for tile in body["tiles"])
    login(api_client, make_user("andon-sup", "supervisor"))
    created = api_client.post(LIST, {
        "name": "Finishing wall",
        "scope_type": "SITE",
        "refresh_seconds": 15,
    }, format="json")
    assert created.status_code == 201
    payload = created.json()
    assert payload["slug"] == "finishing-wall"
    detail = api_client.get(f"{LIST}{payload['id']}/")
    assert detail.status_code == 200
    patched = api_client.patch(f"{LIST}{payload['id']}/", {
        "rotate_seconds": 30,
    }, format="json")
    assert patched.status_code == 200
    assert patched.json()["rotate_seconds"] == 30
    assert api_client.delete(f"{LIST}{payload['id']}/").status_code == 204


@pytest.mark.django_db
def test_andon_workstation_scope(api_client, make_user, site, station):
    other = Station.objects.create(site=site, code="ANDON-02", name="Other bench")
    department = Department.objects.create(site=site, code="CUT", name="Cutting")
    cell = AssemblyCell.objects.create(site=site, department=department, code="Z1", name="Zone 1")
    station.cell = cell
    station.save()
    login(api_client, make_user("andon-sup2", "supervisor"))
    dept_view = api_client.post(LIST, {
        "name": "Cutting only",
        "scope_type": "DEPARTMENT",
        "department": str(department.id),
    }, format="json").json()
    live = api_client.get(f"/api/v1/andon-views/{dept_view['id']}/live/").json()
    codes = {tile["workstation"]["code"] for tile in live["tiles"]}
    assert codes == {"ANDON-01"}
    zone_view = api_client.post(LIST, {
        "name": "Zone board",
        "scope_type": "ZONE",
        "zone": str(cell.id),
    }, format="json").json()
    live_zone = api_client.get(f"/api/v1/andon-views/slug/{zone_view['slug']}/live/").json()
    assert {tile["workstation"]["code"] for tile in live_zone["tiles"]} == {"ANDON-01"}
    custom = api_client.post(LIST, {
        "name": "Cherry pick",
        "scope_type": "WORKSTATIONS",
        "workstation_ids": [str(other.id), str(station.id)],
    }, format="json").json()
    live_custom = api_client.get(f"/api/v1/andon-views/{custom['id']}/live/").json()
    ordered = [tile["workstation"]["code"] for tile in live_custom["tiles"]]
    assert ordered == ["ANDON-02", "ANDON-01"]


@pytest.mark.django_db
def test_andon_unique_name(api_client, make_user, site):
    login(api_client, make_user("andon-sup3", "supervisor"))
    api_client.post(LIST, {"name": "Main line", "scope_type": "SITE"}, format="json")
    duplicate = api_client.post(LIST, {"name": "Main line", "scope_type": "SITE"}, format="json")
    assert duplicate.status_code == 400


@pytest.mark.django_db
def test_andon_unknown(api_client, make_user):
    login(api_client, make_user("andon-op2", "operator"))
    missing = uuid.uuid4()
    assert_error(api_client.get(f"{LIST}{missing}/"), 404, "not_found")
    assert_error(api_client.get(f"/api/v1/andon-views/{missing}/live/"), 404, "not_found")
