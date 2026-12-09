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
    assert ProductionJob.objects.filter(site=site).count() == 2


def test_time_zone_must_be_iana(db):
    with pytest.raises(ValidationError):
        md.Site(code="x", name="X", time_zone="Mars/Olympus").full_clean()


def test_codes_unique_per_site_not_globally(db):
    a = md.Site.objects.create(code="a", name="A")
    b = md.Site.objects.create(code="b", name="B")
    md.Product.objects.create(site=a, code="P1", name="P1")
    md.Product.objects.create(site=b, code="P1", name="P1")
    with pytest.raises(IntegrityError), transaction.atomic():
        md.Product.objects.create(site=a, code="P1", name="dup")


def test_planned_stop_only_for_downtime_reasons(site):
    with pytest.raises(IntegrityError), transaction.atomic():
        md.ReasonCode.objects.create(site=site, kind="SCRAP", code="S", name="S",
                                     is_planned_stop=True)


def test_single_unit_job_has_quantity_one(job):
    with pytest.raises(IntegrityError), transaction.atomic():
        ProductionJob.objects.create(site=job.site, job_number="J2", product=job.product,
                                     operation=job.operation, quantity_mode="SINGLE_UNIT",
                                     planned_quantity=2)
