"""Andon TV views scoped to several departments and/or zones, and carousel page size."""

import uuid

import pytest

from apps.masterdata.models import AssemblyCell, Department, Site, Station
from apps.oee.models import AndonView

from .test_api_auth import assert_error
from .test_production_api import login

LIST = "/api/v1/andon-views/"


@pytest.fixture
def hierarchy(site):
    assembly = Department.objects.create(site=site, code="AND-ASSY", name="Andon Assembly")
    finishing = Department.objects.create(site=site, code="AND-FIN", name="Andon Finishing")
    packing = Department.objects.create(site=site, code="AND-PACK", name="Andon Packing")
    a1 = AssemblyCell.objects.create(site=site, department=assembly, code="AND-A1", name="A1")
    a2 = AssemblyCell.objects.create(site=site, department=assembly, code="AND-A2", name="A2")
    f1 = AssemblyCell.objects.create(site=site, department=finishing, code="AND-F1", name="F1")
    p1 = AssemblyCell.objects.create(site=site, department=packing, code="AND-P1", name="P1")
    for code, cell in (("ANDS-A1", a1), ("ANDS-A2", a2), ("ANDS-F1", f1), ("ANDS-P1", p1)):
        Station.objects.create(site=site, cell=cell, code=code, name=code)
    Station.objects.create(site=site, code="ANDS-NONE", name="No area")
    return {
        "assembly": assembly, "finishing": finishing, "packing": packing,
        "a1": a1, "a2": a2, "f1": f1, "p1": p1,
    }


def _codes(payload):
    return {tile["workstation"]["code"] for tile in payload["tiles"]}


@pytest.mark.django_db
def test_selection_department_and_zone_union(api_client, make_user, site, hierarchy):
    login(api_client, make_user("andon-sel-sup", "supervisor"))
    created = api_client.post(LIST, {
        "name": "Finishing plus A1",
        "scope_type": "SELECTION",
        "scope_department_ids": [str(hierarchy["finishing"].id)],
        "scope_zone_ids": [str(hierarchy["a1"].id)],
        "layout_mode": "FOCUS_CAROUSEL",
        "display_options": {"cards_per_page": 4},
    }, format="json")
    assert created.status_code == 201, created.content
    body = created.json()
    assert body["scope_type"] == "SELECTION"
    assert body["scope_departments"] == [{
        "id": str(hierarchy["finishing"].id), "code": "AND-FIN", "name": "Andon Finishing"}]
    assert [row["name"] for row in body["scope_zones"]] == ["A1"]
    assert body["display_options"]["cards_per_page"] == 4

    live = api_client.get(f"/api/v1/andon-views/slug/{body['slug']}/live/")
    assert live.status_code == 200
    payload = live.json()
    assert _codes(payload) == {"ANDS-F1", "ANDS-A1"}
    assert payload["view"]["scope_label"] == "Department: Andon Finishing · Zone: A1"
    status = payload["summary"]["status"]
    assert sum(status.values()) == 2


@pytest.mark.django_db
def test_selection_several_zones(api_client, make_user, site, hierarchy):
    login(api_client, make_user("andon-sel-sup2", "supervisor"))
    body = api_client.post(LIST, {
        "name": "Two zones",
        "scope_type": "SELECTION",
        "scope_zone_ids": [str(hierarchy["a2"].id), str(hierarchy["p1"].id),
                           str(hierarchy["a2"].id)],
    }, format="json").json()
    assert body["scope_zone_ids"] == [str(hierarchy["a2"].id), str(hierarchy["p1"].id)]
    live = api_client.get(f"/api/v1/andon-views/{body['id']}/live/").json()
    assert _codes(live) == {"ANDS-A2", "ANDS-P1"}
    assert live["view"]["scope_label"] == "Zones: A2, P1"


@pytest.mark.django_db
def test_selection_validation(api_client, make_user, site, hierarchy):
    login(api_client, make_user("andon-sel-sup3", "supervisor"))
    empty = api_client.post(LIST, {"name": "Empty", "scope_type": "SELECTION"}, format="json")
    assert_error(empty, 400, "validation_error")
    bad = api_client.post(LIST, {
        "name": "Bad", "scope_type": "SELECTION", "scope_zone_ids": ["not-an-id"],
    }, format="json")
    assert_error(bad, 400, "validation_error")
    missing = api_client.post(LIST, {
        "name": "Missing", "scope_type": "SELECTION",
        "scope_department_ids": [str(uuid.uuid4())],
    }, format="json")
    assert_error(missing, 404, "not_found")
    too_many = api_client.post(LIST, {
        "name": "Too many pages", "scope_type": "SITE",
        "display_options": {"cards_per_page": 25},
    }, format="json")
    assert_error(too_many, 400, "validation_error")
    login(api_client, make_user("andon-sel-op", "operator"))
    denied = api_client.post(LIST, {
        "name": "Operator", "scope_type": "SELECTION",
        "scope_zone_ids": [str(hierarchy["a1"].id)],
    }, format="json")
    assert_error(denied, 403, "permission_denied")


@pytest.mark.django_db
def test_legacy_scopes_keep_working_and_switch(api_client, make_user, site, hierarchy):
    login(api_client, make_user("andon-sel-sup4", "supervisor"))
    legacy = api_client.post(LIST, {
        "name": "Legacy department",
        "scope_type": "DEPARTMENT",
        "department": str(hierarchy["assembly"].id),
    }, format="json")
    assert legacy.status_code == 201
    legacy = legacy.json()
    assert legacy["scope_department_ids"] == []
    live = api_client.get(f"/api/v1/andon-views/{legacy['id']}/live/").json()
    assert _codes(live) == {"ANDS-A1", "ANDS-A2"}
    assert live["view"]["scope_label"] == "Department: Andon Assembly"

    widened = api_client.patch(f"{LIST}{legacy['id']}/", {
        "scope_type": "SELECTION",
        "department": None,
        "scope_department_ids": [str(hierarchy["assembly"].id)],
        "scope_zone_ids": [str(hierarchy["f1"].id)],
    }, format="json")
    assert widened.status_code == 200, widened.content
    live = api_client.get(f"/api/v1/andon-views/{legacy['id']}/live/").json()
    assert _codes(live) == {"ANDS-A1", "ANDS-A2", "ANDS-F1"}

    back = api_client.patch(f"{LIST}{legacy['id']}/", {"scope_type": "SITE"}, format="json")
    assert back.status_code == 200, back.content
    assert back.json()["scope_department_ids"] == []
    assert back.json()["scope_zone_ids"] == []
    row = AndonView.objects.get(pk=legacy["id"])
    assert row.scope_type == "SITE"
    live = api_client.get(f"/api/v1/andon-views/{legacy['id']}/live/").json()
    assert live["view"]["scope_label"] == "Whole site"
    assert "ANDS-NONE" in _codes(live)


@pytest.mark.django_db
def test_existing_row_defaults(site):
    view = AndonView(site=site, name="Plain board")
    view.save()
    view.refresh_from_db()
    assert view.scope_department_ids == []
    assert view.scope_zone_ids == []
    assert view.display_options["cards_per_page"] == 6
    assert Site.objects.filter(pk=site.pk).exists()
