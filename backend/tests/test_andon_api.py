"""Andon TV saved views and live payloads."""

import uuid

import pytest

from apps.masterdata.models import AssemblyCell, Department, ProductionCell, Station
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


@pytest.mark.django_db
def test_demo_options_do_not_backfill_when_editing_an_existing_view(
    api_client, make_user, site, station,
):
    view = _create(site)
    view.display_options = {"cards_per_page": 4, "show_eta": True}
    view.save(update_fields=["display_options"])
    login(api_client, make_user("andon-demo-sup", "supervisor"))

    patched = api_client.patch(f"{LIST}{view.id}/", {
        "display_options": {"show_eta": False},
    }, format="json")
    assert patched.status_code == 200
    options = patched.json()["display_options"]
    assert options["cards_per_page"] == 4
    for key in ("show_reason_needed", "show_loss_ticker", "rotate_tv_pages", "show_shift_target"):
        assert options[key] is False
    live = api_client.get(f"{LIST}{view.id}/live/").json()
    assert not {"loss_ticker", "shift_trend", "demo_paretos"} & live.keys()
    assert "shift_target" not in live["tiles"][0]

    created = api_client.post(LIST, {"name": "New demo board"}, format="json")
    assert created.status_code == 201
    options = created.json()["display_options"]
    for key in ("show_reason_needed", "show_loss_ticker", "rotate_tv_pages", "show_shift_target"):
        assert options[key] is True


@pytest.mark.django_db
def test_demo_trend_is_bounded_and_reuses_its_cache(site, station):
    """A 24/7 calendar stretches the shift window across the whole 36-hour probe.

    Charting all of it took over ten seconds per request, and hashing the
    window's sub-second start into the key meant the cache never repeated.
    """
    from datetime import UTC, datetime, time, timedelta
    from unittest import mock

    from django.core.cache import cache

    from apps.oee import andon_live
    from apps.oee.andon_live import _TREND_HOURS

    from .test_calendar import _assign, _shift

    _assign(site, _shift(site, "Always", time(0, 0), time(0, 0)), "Site always")
    view = AndonView(site=site, name="Demo wall", scope_type="SITE")
    assert view.display_options["rotate_tv_pages"] is True
    now = datetime(2026, 6, 2, 12, 34, tzinfo=UTC)

    keys = []
    real = cache.get_or_set

    def spy(key, default, timeout=None, **kwargs):
        keys.append(key)
        return real(key, default, timeout, **kwargs)

    cache.clear()
    with mock.patch.object(cache, "get_or_set", side_effect=spy):
        first = andon_live.live_for_view(view, now=now)
        second = andon_live.live_for_view(view, now=now + timedelta(milliseconds=250))

    trend_keys = [key for key in keys if key.startswith("andon:trend:")]
    assert len(trend_keys) == 2
    assert trend_keys[0] == trend_keys[1], "the trend cache key moved between refreshes"
    assert first["shift_trend"] == second["shift_trend"]
    points = first["shift_trend"]
    assert 0 < len(points) <= _TREND_HOURS
    # The bucket holding "now" must survive the cap: the shift window itself is
    # far wider, so a naive cap silently drops the hour the TV viewer is in.
    assert points[-1]["end"] == now.isoformat()


def test_demo_target_uses_elapsed_planned_time_and_only_approved_standards():
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace

    from apps.oee.assemble import _shift_target
    from engines.oee import Span, Standard

    start = datetime(2026, 6, 2, 9, tzinfo=UTC)
    end = start + timedelta(minutes=30)
    job = SimpleNamespace(
        id="job", product_id="p", operation_id="op", cell_id=None,
        product=SimpleNamespace(unit_of_measure="pcs"),
    )
    session = SimpleNamespace(started_at=start, ended_at=None, job=job, cell_id=None)
    # Ten elapsed minutes of planned break: only twenty minutes earn target.
    calendar = {"status": "ok", "spans": (
        Span(start, start + timedelta(minutes=10)),
        Span(start + timedelta(minutes=20), end),
    )}
    standard = Standard("v1", "p", "op", 60_000, start)

    assert _shift_target([session], calendar, (standard,), {}, start, end, 18) == {
        "planned": 20, "produced": 18, "unit": "pcs",
    }
    assert _shift_target([session], calendar, (), {}, start, end, 18) is None
    assert _shift_target([session, session], calendar, (standard,), {}, start, end, 18) is None


@pytest.mark.django_db
def test_andon_groups_cell_benches_without_expanding_explicit_view_scope(
        api_client, make_user, site, station):
    area = AssemblyCell.objects.create(site=site, code="PA", name="Packing area")
    cell = ProductionCell.objects.create(
        site=site, area=area, code="LINE", name="Packing line", flow_mode="pull_cell")
    downstream = Station.objects.create(
        code="A5", name="Packing bench", production_cell=cell, step_sequence=2)
    upstream = Station.objects.create(
        code="Z1", name="Sealing bench", production_cell=cell, step_sequence=1,
        is_output_station=False)
    login(api_client, make_user("cell-andon", "supervisor"))
    response = api_client.get(LIVE)
    assert response.status_code == 200, response.content
    body = response.json()
    assert len(body["tiles"]) == 3
    assert len(body["locations"]) == 2
    line = next(row for row in body["locations"] if row["kind"] == "cell")
    assert line["total_workstations"] == 2
    assert not line["partial"]
    assert [row["workstation"]["id"] for row in line["benches"]] == [
        str(upstream.id), str(downstream.id),
    ]
    assert {"kind": "workstation", "id": str(station.id)} in body["locations"]

    selection = api_client.post(LIST, {
        "name": "Only sealing", "scope_type": "WORKSTATIONS",
        "workstation_ids": [str(upstream.id)],
    }, format="json")
    assert selection.status_code == 201, selection.content
    payload = api_client.get(f"{LIST}{selection.json()['id']}/live/").json()
    selected, = payload["locations"]
    assert selected["partial"]
    assert selected["finished_output"] is None
    assert selected["oee"] is None
    assert selected["benches"][0]["workstation"]["id"] == str(upstream.id)
    assert len(payload["tiles"]) == 1
