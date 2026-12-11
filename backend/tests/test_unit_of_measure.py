"""Per-product units of measure across master data, imports, APIs and rollups."""

import pytest
from django.core.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.masterdata.models import Product
from apps.masterdata.unit_of_measure import DEFAULT_UNIT_OF_MEASURE, normalize_unit_of_measure
from tests.test_production_api import login

pytestmark = pytest.mark.django_db


def test_product_defaults_and_normalizes_unit_of_measure(site):
    product = Product.objects.create(site=site, code="UOM-1", name="Widget")
    assert product.unit_of_measure == DEFAULT_UNIT_OF_MEASURE
    product.unit_of_measure = "  KG "
    product.full_clean()
    product.save()
    product.refresh_from_db()
    assert product.unit_of_measure == "kg"


def test_product_rejects_invalid_unit_of_measure(site):
    product = Product(site=site, code="UOM-2", name="Widget", unit_of_measure="not valid!")
    with pytest.raises(ValidationError) as exc:
        product.full_clean()
    assert "unit_of_measure" in exc.value.message_dict


def test_job_payload_includes_product_unit_of_measure(api_client, make_user, job):
    login(api_client, make_user("uom-op", "operator"))
    body = api_client.get(f"/api/v1/jobs/{job.id}/").json()
    assert body["product_unit_of_measure"] == DEFAULT_UNIT_OF_MEASURE


def test_catalogue_import_reads_and_updates_unit_of_measure(make_user, site):
    from tests.test_catalogue_import import commit, login, preview

    admin = APIClient()
    login(admin, make_user("uom-admin", "administrator"))
    text = (
        "item_number,description,unit_of_measure\n"
        "CABLE-01,Power cable,m\n"
    )
    assert preview(admin, text).json()["created"] == 1
    commit(admin, text)
    product = Product.objects.get(site=site, code="CABLE-01")
    assert product.unit_of_measure == "m"

    unchanged = (
        "item_number,description,unit_of_measure\n"
        "CABLE-01,Power cable,\n"
    )
    assert commit(admin, unchanged).status_code in (200, 201)
    product.refresh_from_db()
    assert product.unit_of_measure == "m"

    update = (
        "item_number,description,unit_of_measure\n"
        "CABLE-01,Power cable,kg\n"
    )
    commit(admin, update)
    product.refresh_from_db()
    assert product.unit_of_measure == "kg"


def test_catalogue_rejects_invalid_unit_of_measure(make_user, site):
    from tests.test_catalogue_import import login, preview

    admin = APIClient()
    login(admin, make_user("uom-admin2", "administrator"))
    text = "item_number,description,unit_of_measure\nBAD-1,Widget,!!!\n"
    body = preview(admin, text).json()
    assert body["committable"] is False
    assert body["errors"] == 1


def test_quantity_count_splits_mixed_units(site):
    from apps.oee.dashboard import _quantity_count

    metres = Product.objects.create(
        site=site, code="CABLE-M", name="Cable metres", unit_of_measure="m")
    kilos = Product.objects.create(
        site=site, code="RESIN-KG", name="Resin kilo", unit_of_measure="kg")
    info = _quantity_count({str(metres.id): 6, str(kilos.id): 4})
    assert info["mixed_units"] is True
    assert info["quantity"] is None
    assert {row["unit"]: row["quantity"] for row in info["by_unit"]} == {"kg": 4, "m": 6}


def test_quantity_count_keeps_single_unit_total(site):
    from apps.oee.dashboard import _quantity_count

    product = Product.objects.create(site=site, code="ONLY", name="Only one", unit_of_measure="pcs")
    info = _quantity_count({str(product.id): 12})
    assert info["mixed_units"] is False
    assert info["quantity"] == 12
    assert info["unit_of_measure"] == "pcs"


def test_normalize_unit_of_measure_helper():
    assert normalize_unit_of_measure(" PCS ") == "pcs"
    assert normalize_unit_of_measure("") == DEFAULT_UNIT_OF_MEASURE
