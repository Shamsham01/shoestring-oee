"""Organisation hierarchy: model validation and REST API."""

from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from apps.masterdata.models import AssemblyCell, Department, Station

from .test_api_auth import assert_error
from .test_production_api import login


@pytest.fixture
def supervisor(make_user):
    return make_user("sup-hier", "supervisor")


@pytest.fixture
def operator(make_user):
    return make_user("op-hier", "operator")


@pytest.fixture
def department(site):
    return Department.objects.create(site=site, code="CUT", name="Cutting")


@pytest.fixture
def area(site, department):
    return AssemblyCell.objects.create(site=site, code="A1", name="Line A1", department=department)


@pytest.mark.django_db
def test_assembly_area_must_match_site(site):
    from apps.masterdata.models import Site

    other_site = Site.objects.create(code="other", name="Other")
    other = Department.objects.create(site=other_site, code="D", name="D")
    with pytest.raises(ValidationError):
        AssemblyCell(site=site, code="X", name="X", department=other).full_clean()


@pytest.mark.django_db
def test_workstation_area_must_match_site(site, area):
    other_site = site.__class__.objects.create(code="other-2", name="Other 2")
    foreign = AssemblyCell.objects.create(site=other_site, code="F", name="Foreign")
    with pytest.raises(ValidationError):
        Station(site=site, code="ST", name="ST", cell=foreign).full_clean()


@pytest.mark.django_db
def test_operator_cannot_edit_hierarchy(api_client, operator, site, department):
    login(api_client, operator)
    for path in ("/api/v1/departments/", "/api/v1/areas/", "/api/v1/organisation/workstations/"):
        assert_error(api_client.post(path, {"code": "X", "name": "X", "site": str(site.id)},
                                    format="json"), 403, "permission_denied")


@pytest.mark.django_db
def test_supervisor_links_workstation_to_area(api_client, supervisor, site, department, area):
    login(api_client, supervisor)
    created = api_client.post("/api/v1/organisation/workstations/", {
        "code": "WS-1",
        "name": "Bench 1",
        "site": str(site.id),
        "area": str(area.id),
    }, format="json")
    assert created.status_code == 201, created.content
    body = created.json()
    assert body["area"] == str(area.id)
    assert body["cell"] == str(area.id)
    assert body["department"]["code"] == "CUT"
    assert body["area_detail"]["code"] == "A1"

    moved = api_client.patch(f"/api/v1/organisation/workstations/{body['id']}/", {
        "area": None,
    }, format="json")
    assert moved.status_code == 200, moved.content
    assert moved.json()["area"] is None
    assert moved.json()["department"] is None

    import uuid

    rejected = api_client.post("/api/v1/organisation/workstations/", {
        "code": "WS-2",
        "name": "Bench 2",
        "site": str(site.id),
        "area": str(uuid.uuid4()),
    }, format="json")
    assert rejected.status_code == 400


@pytest.mark.django_db
def test_standard_manning_accepts_a_fraction_and_rejects_zero(
        api_client, supervisor, site, area):
    login(api_client, supervisor)
    created = api_client.post("/api/v1/organisation/workstations/", {
        "code": "WS-M",
        "name": "Tended",
        "site": str(site.id),
        "area": str(area.id),
        "standard_manning": "0.5",
    }, format="json")
    assert created.status_code == 201, created.content
    assert created.json()["standard_manning"] == "0.50"

    for bad in ("0", "-1", "0.00"):
        rejected = api_client.post("/api/v1/organisation/workstations/", {
            "code": f"WS-{bad}",
            "name": "Rejected",
            "site": str(site.id),
            "standard_manning": bad,
        }, format="json")
        assert rejected.status_code == 400, bad

    blank = Station.objects.create(site=site, code="BLANK-M", name="Blank manning")
    assert blank.standard_manning is None
    for value in (Decimal("1"), Decimal("2"), Decimal("0.50")):
        blank.standard_manning = value
        blank.full_clean()
    blank.standard_manning = Decimal("0")
    with pytest.raises(ValidationError):
        blank.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        Station.objects.create(
            site=site, code="ZERO-M", name="Zero manning", standard_manning=Decimal("0"))
    with pytest.raises(IntegrityError), transaction.atomic():
        Station.objects.create(
            site=site, code="NEG-M", name="Negative manning", standard_manning=Decimal("-1"))


@pytest.mark.django_db
def test_station_list_includes_hierarchy_and_area_filter(
        api_client, supervisor, site, department, area):
    bench = Station.objects.create(site=site, code="B1", name="Bench", cell=area)
    login(api_client, supervisor)
    listed = api_client.get("/api/v1/stations/", {"area": str(area.id)})
    assert listed.status_code == 200, listed.content
    results = listed.json()["results"]
    assert len(results) == 1
    assert results[0]["id"] == str(bench.id)
    assert results[0]["department"]["code"] == "CUT"
    assert results[0]["area_detail"]["code"] == "A1"


@pytest.mark.django_db
def test_organisation_tree(api_client, supervisor, site, department, area):
    Station.objects.create(site=site, code="B1", name="Bench", cell=area)
    login(api_client, supervisor)
    tree = api_client.get("/api/v1/organisation/tree/")
    assert tree.status_code == 200, tree.content
    body = tree.json()
    assert body["site"]["code"] == site.code
    assert body["departments"][0]["areas"][0]["workstations"][0]["code"] == "B1"


@pytest.mark.django_db
def test_department_and_area_crud(api_client, supervisor, site):
    login(api_client, supervisor)
    dept = api_client.post("/api/v1/departments/", {
        "site": str(site.id), "code": "PKG", "name": "Packing",
    }, format="json")
    assert dept.status_code == 201, dept.content
    dept_id = dept.json()["id"]
    area = api_client.post("/api/v1/areas/", {
        "site": str(site.id), "code": "P1", "name": "Pack line 1", "department": dept_id,
    }, format="json")
    assert area.status_code == 201, area.content
    patched = api_client.patch(f"/api/v1/areas/{area.json()['id']}/", {
        "name": "Pack line 1 west",
    }, format="json")
    assert patched.status_code == 200, patched.content
    assert patched.json()["name"] == "Pack line 1 west"
