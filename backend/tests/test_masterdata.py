import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction

from apps.jobs.models import ProductionJob
from apps.masterdata import models as md


def test_example_site_loads_idempotently(db):
    call_command("load_example_site")
    call_command("load_example_site")
    site = md.Site.objects.get(code="example-site")
    assert md.AssemblyCell.objects.filter(site=site).count() == 3
    assert md.ReasonCode.objects.filter(site=site, kind="DOWNTIME").count() == 4
    assert ProductionJob.objects.filter(site=site).count() == 3


def test_new_products_default_to_batch_quantity_mode(site):
    product = md.Product.objects.create(site=site, code="BATCH-DEFAULT", name="Batch default")
    assert product.quantity_mode == "BATCH"


def test_time_zone_must_be_iana(db):
    with pytest.raises(ValidationError):
        md.Site(code="x", name="X", time_zone="Mars/Olympus").full_clean()


LONG_PRODUCT_FAMILY_CODE = (
    "BP BioPure High Purity Gaskets BP BioPure High Purity Gaskets Viton "
    "BP BioPure High Purity Gaskets Viton Extended Catalogue Label"
)


def test_product_family_accepts_long_code_and_name(site):
    assert len(LONG_PRODUCT_FAMILY_CODE) > 120
    family = md.ProductFamily.objects.create(
        site=site,
        code=LONG_PRODUCT_FAMILY_CODE,
        name=LONG_PRODUCT_FAMILY_CODE,
    )
    family.refresh_from_db()
    assert family.code == LONG_PRODUCT_FAMILY_CODE
    assert family.name == LONG_PRODUCT_FAMILY_CODE


def test_codes_unique_per_site_not_globally(db):
    a = md.Site.objects.create(code="a", name="A")
    b = md.Site.objects.create(code="b", name="B")
    md.Product.objects.create(site=a, code="P1", name="P1")
    md.Product.objects.create(site=b, code="P1", name="P1")
    with pytest.raises(IntegrityError), transaction.atomic():
        md.Product.objects.create(site=a, code="P1", name="dup")


def test_planned_stop_only_for_downtime_reasons(site):
    with pytest.raises(IntegrityError), transaction.atomic():
        md.ReasonCode.objects.create(
            site=site, kind="SCRAP", code="S", name="S", is_planned_stop=True,
            applies_to=["FIRST_PASS_SCRAP"])


def test_single_unit_job_defaults_to_one_but_is_not_limited_to_one(job):
    """Decision 2: quantity 1 is the default for single-unit jobs, not a hard limit."""
    default = ProductionJob.objects.create(site=job.site, job_number="J2", product=job.product,
                                           operation=job.operation, quantity_mode="SINGLE_UNIT")
    assert default.planned_quantity == 1
    two = ProductionJob.objects.create(site=job.site, job_number="J3", product=job.product,
                                       operation=job.operation, quantity_mode="SINGLE_UNIT",
                                       planned_quantity=2)
    assert two.planned_quantity == 2


def test_example_site_has_pause_reasons_and_assigned_workstations(db):
    call_command("load_example_site")
    site = md.Site.objects.get(code="example-site")
    pauses = md.ReasonCode.objects.filter(site=site, kind="PAUSE")
    assert pauses.count() == 8
    assert set(pauses.filter(code__in=["P-MAT", "P-FLT", "P-BRK", "P-MTG"]).values_list(
        "code", flat=True)) == {"P-MAT", "P-FLT", "P-BRK", "P-MTG"}
    assert pauses.get(code="P-TOOL").name == "Tooling issue"
    # Decision 3 / P3: planned non-production is not something operators choose.
    for reason in pauses:
        assert reason.classification
        assert reason.operator_selectable == (reason.classification != "PLANNED_NON_PRODUCTION")
    assert not ProductionJob.objects.filter(site=site, station__isnull=True).exists()
    st01 = md.Station.objects.get(site=site, code="ST-01")
    st02 = md.Station.objects.get(site=site, code="ST-02")
    assert st01.cell.code == "CELL-01"
    assert st02.cell.code == "CELL-02"
    assert md.Station.objects.get(site=site, code="ST-03").cell is None
    scrap = md.ReasonCode.objects.filter(site=site, kind="SCRAP")
    assert set(scrap.values_list("code", flat=True)) == {"DMG", "ASM", "CMP", "INS", "MAT", "OTH"}
    assert scrap.get(code="DMG").name == "Damaged component"
    assert all(row.operator_selectable and row.applies_to == ["FIRST_PASS_SCRAP", "REWORK_SCRAP"]
               for row in scrap)
    rework = md.ReasonCode.objects.filter(site=site, kind="REWORK")
    assert set(rework.values_list("name", flat=True)) == {
        "Assembly defect", "Failed inspection", "Incorrect component", "Other"}
    suspended = md.ReasonCode.objects.filter(site=site, kind="SUSPEND")
    assert set(suspended.values_list("name", flat=True)) == {
        "Awaiting components", "Workstation unavailable", "Shift handover",
        "Work reassigned", "Other"}
    assert all(row.operator_selectable and not row.is_planned_stop and row.classification == ""
               and row.applies_to == [] for row in suspended)


def test_loader_never_changes_a_started_jobs_plan(db, tmp_path):
    import json

    from apps.events.services import record_event
    from apps.masterdata.management.commands.load_example_site import DEFAULT_FILE

    call_command("load_example_site")
    started = ProductionJob.objects.get(job_number="JOB-0001")
    record_event(idempotency_key="loader-test", event_type="JOB_STARTED",
                 occurred_at=started.created_at, source="SYSTEM", site=started.site,
                 job=started)
    data = json.loads(DEFAULT_FILE.read_text())
    for row in data["jobs"]:
        row["planned_quantity"] += 7
        row["external_reference"] = "REV-B"
    changed = tmp_path / "site.json"
    changed.write_text(json.dumps(data))
    call_command("load_example_site", file=changed)
    started.refresh_from_db()
    assert (started.planned_quantity, started.external_reference) == (50, "REV-B")
    assert ProductionJob.objects.get(job_number="JOB-0002").planned_quantity == 8


def test_admin_makes_the_plan_read_only_once_production_starts(job, rf, make_user):
    from django.contrib.admin.sites import site as admin_site

    from apps.events.services import record_event

    model_admin = admin_site._registry[ProductionJob]
    request = rf.get("/")
    request.user = make_user("boss", superuser=True)
    assert "planned_quantity" not in model_admin.get_readonly_fields(request, job)
    assert "planned_quantity" not in model_admin.get_readonly_fields(request, None)
    record_event(idempotency_key="admin-test", event_type="JOB_STARTED",
                 occurred_at=job.created_at, source="SYSTEM", site=job.site, job=job)
    assert {"planned_quantity", "quantity_mode"} <= set(
        model_admin.get_readonly_fields(request, job))


def test_admin_pages_render_with_the_new_fields(job, client, make_user):
    from apps.events.services import record_event

    client.force_login(make_user("admin", superuser=True))
    record_event(idempotency_key="admin-render", event_type="JOB_STARTED",
                 occurred_at=job.created_at, source="SYSTEM", site=job.site, job=job)
    for url in (f"/django-admin/jobs/productionjob/{job.pk}/change/",
                "/django-admin/jobs/productionjob/", "/django-admin/masterdata/reasoncode/add/",
                "/django-admin/masterdata/station/"):
        response = client.get(url)
        assert response.status_code == 200, url
    assert b'name="planned_quantity"' not in client.get(
        f"/django-admin/jobs/productionjob/{job.pk}/change/").content
