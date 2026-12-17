import pytest
from django.urls import reverse

from apps.masterdata.models import AssemblyCell, ProductionCell, Site, Station
from apps.orders.models import ProductionOrder

from .test_production_api import login, post

SETUP = "/api/v1/organisation/workstations/"


@pytest.fixture
def parent(job):
    return ProductionCell.objects.create(
        site=job.site, area=job.cell, code="SETUP", name="Cell setup", flow_mode="pull_cell")


@pytest.mark.django_db
def test_cell_is_the_location_source_even_on_partial_save(parent):
    other_site = Site.objects.create(code="another-site", name="Other site")
    other_area = AssemblyCell.objects.create(site=other_site, code="OTHER", name="Other area")
    station = Station(code="IN", name="Entry", production_cell=parent, step_sequence=1)
    station.full_clean()
    assert station.site_id == parent.site_id
    assert station.cell_id == parent.area_id
    station.save()
    station.site, station.cell = other_site, other_area
    station.name = "Updated"
    station.save(update_fields={"name"})
    station.refresh_from_db()
    assert (station.site_id, station.cell_id) == (parent.site_id, parent.area_id)
    assert station.name == "Updated"
    other_parent = ProductionCell.objects.create(
        site=other_site, area=other_area, code="OTHER-CELL", name="Other cell")
    station.production_cell = other_parent
    station.cell = other_area
    station.save(update_fields={"cell"})
    station.refresh_from_db()
    assert (station.production_cell_id, station.site_id, station.cell_id) == (
        parent.id, parent.site_id, parent.area_id)
    standalone = Station.objects.create(
        code="LEGACY", name="Standalone", site=other_site, cell=other_area)
    assert standalone.cell == other_area


@pytest.mark.django_db
def test_api_append_assign_reorder_and_guard_history(api_client, job, parent, make_user):
    supervisor = make_user("setup-lead", "supervisor")
    path = f"/api/v1/cells/{parent.id}/"
    login(api_client, make_user("setup-op", "operator"))
    assert post(api_client, f"{path}workstations/", {"code": "NO", "name": "No"}).status_code == 403
    login(api_client, supervisor)
    area = AssemblyCell.objects.create(site=job.site, code="A2", name="Area 2")
    standalone = Station.objects.create(site=job.site, cell=area, code="OLD", name="Old")
    denied = api_client.patch(f"{SETUP}{standalone.id}/", {
        "production_cell": str(parent.id), "area": str(area.id), "step_sequence": 1,
    }, format="json")
    assert denied.status_code == 400, denied.content
    first = post(api_client, f"{path}workstations/", {
        "code": "WS1", "name": "First step",
    })
    assert first.status_code == 201, first.content
    second = post(api_client, f"{path}workstations/", {"station_id": str(standalone.id)})
    assert second.status_code == 201, second.content
    assert second.json()["area"] == str(parent.area_id)
    first_id, second_id = first.json()["id"], second.json()["id"]
    assert list(parent.stations.order_by("step_sequence").values_list(
        "step_sequence", "is_output_station")) == [(1, False), (2, True)]

    rejected = post(api_client, f"{path}workstation-order/",
                    {"station_ids": [first_id, first_id]})
    assert rejected.status_code == 400
    swapped = post(api_client, f"{path}workstation-order/",
                   {"station_ids": [second_id, first_id]})
    assert swapped.status_code == 200, swapped.content
    assert [(row["id"], row["is_output_station"]) for row in swapped.json()["workstations"]] == [
        (second_id, False), (first_id, True)]
    detached = api_client.delete(f"{path}workstations/{first_id}/")
    assert detached.status_code == 204, detached.content
    reset = Station.objects.get(pk=first_id)
    assert (reset.cell_id, reset.production_cell_id, reset.step_sequence,
            reset.is_output_station) == (parent.area_id, None, None, True)
    standalone.refresh_from_db()
    assert (standalone.step_sequence, standalone.is_output_station) == (1, True)
    reattached = post(api_client, f"{path}workstations/", {"station_id": first_id})
    assert reattached.status_code == 201, reattached.content
    assert api_client.delete(path).status_code == 409
    deleted = api_client.delete(f"{SETUP}{first_id}/")
    assert deleted.status_code == 204, deleted.content
    standalone.refresh_from_db()
    assert (standalone.step_sequence, standalone.is_output_station) == (1, True)

    ProductionOrder.objects.create(
        site=job.site, order_number="HISTORY", product=job.product, planned_quantity=1,
        current_planned_quantity=1, production_cell=parent, flow_operation=job.operation,
        source="MANUAL", created_by=supervisor,
    )
    assert post(api_client, f"{path}workstations/", {
        "code": "WS3", "name": "Third step",
    }).status_code == 409
    assert post(api_client, f"{path}workstation-order/", {
        "station_ids": [second_id],
    }).status_code == 409
    assert api_client.delete(f"{SETUP}{second_id}/").status_code == 409


@pytest.mark.django_db
def test_django_cell_inline_adds_a_workstation(admin_client, parent):
    url = reverse("admin:masterdata_productioncell_change", args=[parent.id])
    response = admin_client.get(url)
    assert response.status_code == 200
    fields = response.context["inline_admin_formsets"][0].formset.empty_form.fields
    assert "site" not in fields and "cell" not in fields
    response = admin_client.post(url, {
        "code": parent.code, "name": parent.name, "is_active": "on",
        "site": str(parent.site_id), "area": str(parent.area_id), "flow_mode": parent.flow_mode,
        "stations-TOTAL_FORMS": "1", "stations-INITIAL_FORMS": "0",
        "stations-MIN_NUM_FORMS": "0", "stations-MAX_NUM_FORMS": "1000",
        "stations-0-code": "IN-A", "stations-0-name": "Inline workstation",
        "_save": "Save",
    })
    assert response.status_code == 302, response.context and [
        formset.formset.errors for formset in response.context["inline_admin_formsets"]]
    station = parent.stations.get(code="IN-A")
    assert (station.site_id, station.cell_id) == (parent.site_id, parent.area_id)
    assert (station.step_sequence, station.is_output_station) == (1, True)
