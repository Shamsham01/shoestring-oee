"""Product catalogue CSV import. PostgreSQL is required for the locks and constraints."""

import io
import threading
import time
import tracemalloc
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.models.query import QuerySet
from rest_framework.test import APIClient

from apps.catalogue.csvimport import ERROR_SAMPLE_LIMIT
from apps.catalogue.lookup import unfinished_jobs
from apps.catalogue.models import CatalogueImport
from apps.catalogue.rules import suggested_family
from apps.catalogue.services import commit_catalogue
from apps.events.models import ProductionEvent
from apps.events.services import record_event
from apps.jobs.models import JobState, JobStatus, ProductionJob
from apps.masterdata.models import Product, ProductFamily
from tests.conftest import TEST_PASSWORD

pytestmark = pytest.mark.django_db

LONG_PRODUCT_FAMILY = (
    "BP BioPure High Purity Gaskets BP BioPure High Purity Gaskets Viton "
    "BP BioPure High Purity Gaskets Viton Extended Catalogue Label"
)


def login(client, user):
    assert client.login(username=user.username, password=TEST_PASSWORD)


def csv_file(text, name="catalogue.csv", encoding="utf-8"):
    return SimpleUploadedFile(name, text.encode(encoding), content_type="text/csv")


def xlsx_file(rows, name="catalogue.xlsx"):
    """Build an in-memory .xlsx from a list of rows (each row is a list of cell values)."""
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    payload = io.BytesIO()
    book.save(payload)
    book.close()
    return SimpleUploadedFile(
        name,
        payload.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def preview(client, text, name="catalogue.csv", *, encoding="utf-8", uploaded=None):
    file = uploaded if uploaded is not None else csv_file(text, name, encoding=encoding)
    return client.post(
        "/api/v1/catalogue/import/preview/",
        {"file": file},
        format="multipart",
    )


def preview_upload(client, uploaded):
    return client.post(
        "/api/v1/catalogue/import/preview/",
        {"file": uploaded},
        format="multipart",
    )


def commit_upload(client, uploaded, key=None):
    return client.post(
        "/api/v1/catalogue/import/commit/",
        {"file": uploaded},
        format="multipart",
        HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()),
    )


def commit(client, text, key=None, name="catalogue.csv"):
    return client.post(
        "/api/v1/catalogue/import/commit/",
        {"file": csv_file(text, name)},
        format="multipart",
        HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()),
    )


def test_suggested_family_does_not_classify(site):
    assert suggested_family(site_id=site.id, item_number="WIDGET-A100") is None


def test_anonymous_and_non_administrators_cannot_import(make_user):
    anonymous = APIClient()
    assert anonymous.post("/api/v1/catalogue/import/preview/").status_code == 401
    assert anonymous.get("/api/v1/catalogue/template/").status_code == 401
    operator = APIClient()
    login(operator, make_user("op", "operator"))
    assert preview(operator, "item_number,description\nSYN-1,One\n").status_code == 403
    supervisor = APIClient()
    login(supervisor, make_user("sup", "supervisor"))
    assert commit(supervisor, "item_number,description\nSYN-1,One\n").status_code == 403
    assert supervisor.get("/api/v1/catalogue/imports/").status_code == 403


def test_two_column_file_creates_an_unassigned_product_and_preview_does_not_write(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    text = "item_number,description\nSYN-100,Synthetic widget 100\n"
    before = Product.objects.count()
    shown = preview(client, text)
    assert shown.status_code == 200, shown.content
    body = shown.json()
    assert body["committable"] is True
    assert body["created"] == 1
    assert body["families_created"] == 0
    assert body["samples"]["new"][0]["family"] is None
    assert Product.objects.count() == before
    stored = commit(client, text, key="catalogue-create-1")
    assert stored.status_code == 201, stored.content
    product = Product.objects.get(code="SYN-100")
    assert product.name == "Synthetic widget 100"
    assert product.description == "Synthetic widget 100"
    assert product.family_id is None
    assert product.is_active is True
    assert product.quantity_mode == "BATCH"
    assert CatalogueImport.objects.get().created_count == 1


def test_preview_returns_every_error_with_row_context_even_among_many_valid_rows(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    lines = ["item_number,description,product_family"]
    lines.append(",Missing item,")
    for index in range(120):
        lines.append(f"SYN-{index:03d},Valid item {index},FAM-A")
    lines.append("X" * 65 + ",Item number too long,")
    lines.append("DUP-1,Duplicate first,FAM-A")
    lines.append("DUP-1,Duplicate second,FAM-A")
    shown = preview(client, "\n".join(lines) + "\n")
    assert shown.status_code == 200, shown.content
    body = shown.json()
    assert body["created"] == 120
    assert body["errors"] == 4
    assert body["committable"] is False
    assert len(body["samples"]["errors"]) == 4
    for err in body["samples"]["errors"]:
        assert err["message"]
        assert "description" in err
        assert "family" in err
        if err["row"] is not None:
            assert err["row"] >= 2
    messages = {err["message"] for err in body["samples"]["errors"]}
    assert any("required" in message.lower() for message in messages)
    assert len(body["samples"]["new"]) == 20
    assert body["created"] > len(body["samples"]["new"])


def test_error_samples_are_capped_separately_from_other_preview_samples(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    lines = ["item_number,description"]
    for index in range(ERROR_SAMPLE_LIMIT + 5):
        lines.append(f",Missing {index}")
    shown = preview(client, "\n".join(lines) + "\n")
    assert shown.status_code == 200, shown.content
    body = shown.json()
    assert body["errors"] == ERROR_SAMPLE_LIMIT + 5
    assert len(body["samples"]["errors"]) == ERROR_SAMPLE_LIMIT
    assert len(body["samples"]["new"]) == 0


def test_missing_columns_bad_item_numbers_and_duplicate_rows_commit_nothing(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    missing = preview(client, "code,name\nSYN-1,One\n")
    assert missing.status_code == 200
    assert missing.json()["committable"] is False
    assert "description" in missing.json()["samples"]["errors"][0]["message"]
    bad_text = "item_number,description\n,Missing\n" + ("A" * 65) + ",Long\n"
    bad = preview(client, bad_text)
    assert bad.json()["errors"] == 2
    assert bad.json()["committable"] is False
    duplicated = "item_number,description\nSYN-DUP,First\nSYN-DUP,Second\n"
    refused = commit(client, duplicated, key="catalogue-dup")
    assert refused.status_code == 400
    assert Product.objects.filter(code="SYN-DUP").count() == 0
    assert CatalogueImport.objects.get(idempotency_key="catalogue-dup").status == "rejected"
    again = commit(client, duplicated, key="catalogue-dup")
    assert again.status_code == 400
    assert CatalogueImport.objects.count() == 1


def test_update_keeps_the_uuid_history_and_leaves_other_products(make_user, job, event_fields):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    other = Product.objects.create(site=job.site, code="KEEP", name="Leave me", family=None)
    event = record_event(idempotency_key=str(uuid.uuid4()), **event_fields())
    original = job.product_id
    text = "item_number,description\nP1,Renamed product\n"
    shown = preview(client, text)
    assert shown.json()["updated"] == 1
    assert "description" in shown.json()["samples"]["updates"][0]["changes"]
    stored = commit(client, text, key="catalogue-rename")
    assert stored.status_code == 201, stored.content
    product = Product.objects.get(pk=original)
    assert product.code == "P1"
    assert product.description == "Renamed product"
    assert product.name == "Renamed product"
    job.refresh_from_db()
    event.event.refresh_from_db()
    assert job.product_id == original
    assert job.job_number == "J1"
    assert event.event.product_id == original
    assert ProductionEvent.objects.count() == 1
    assert Product.objects.get(pk=other.pk).name == "Leave me"


def test_family_is_created_only_when_named_and_a_later_file_can_assign_it(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    Product.objects.create(site=site, code="SYN-200", name="Old", description="Old")
    created = commit(
        client,
        "item_number,description,product_family,product_family_description\n"
        "SYN-201,Synthetic 201,SYN-FAM,Synthetic family\n"
        "SYN-200,Old\n",
        key="catalogue-family",
    )
    assert created.status_code == 201, created.content
    family = ProductFamily.objects.get(code="SYN-FAM")
    assert family.name == "Synthetic family"
    assert Product.objects.get(code="SYN-201").family_id == family.id
    assert Product.objects.get(code="SYN-200").family_id is None
    assigned = commit(
        client,
        "item_number,description,product_family\nSYN-200,Old,SYN-FAM\n",
        key="catalogue-assign",
    )
    assert assigned.status_code == 201, assigned.content
    assert Product.objects.get(code="SYN-200").family_id == family.id
    assert ProductFamily.objects.filter(code="SYN-FAM").count() == 1


def test_omitted_or_blank_family_does_not_change_an_existing_one(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    family = ProductFamily.objects.create(site=site, code="FAM-A", name="Widget family A")
    product = Product.objects.create(
        site=site, code="WIDGET-A100", name="Widget A100", description="Widget A100", family=family)
    omitted = commit(
        client, "item_number,description\nWIDGET-A100,Widget A100\n", key="catalogue-omit-family")
    assert omitted.status_code == 201, omitted.content
    product.refresh_from_db()
    assert product.family_id == family.id
    blank = commit(
        client,
        "item_number,description,product_family\nWIDGET-A100,Widget A100,\n",
        key="catalogue-blank-family",
    )
    assert blank.status_code == 201, blank.content
    product.refresh_from_db()
    family.refresh_from_db()
    assert product.family_id == family.id
    assert family.name == "Widget family A"
    assert omitted.json()["unchanged"] == 1 or blank.json()["unchanged"] == 1


def test_active_flag_and_unchanged_reimport(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    text = "item_number,description,active\nSYN-OFF,Synthetic off,false\n"
    first = commit(client, text, key="catalogue-off")
    assert first.status_code == 201, first.content
    product = Product.objects.get(code="SYN-OFF")
    assert product.is_active is False
    original_id = product.id
    second = commit(client, text, key="catalogue-off-again")
    assert second.status_code == 201
    body = second.json()
    assert body["created"] == 0
    assert body["updated"] == 0
    assert body["unchanged"] == 1
    assert Product.objects.get(pk=original_id).is_active is False
    turned_on = commit(
        client, "item_number,description,active\nSYN-OFF,Synthetic off,yes\n", key="catalogue-on")
    assert turned_on.json()["updated"] == 1
    assert Product.objects.get(pk=original_id).is_active is True


def test_same_key_replays_and_a_different_file_conflicts(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    text = "item_number,description\nSYN-KEY,Synthetic key\n"
    first = commit(client, text, key="catalogue-same-key")
    replay = commit(client, text, key="catalogue-same-key")
    assert first.status_code == 201
    assert replay.status_code == 200
    assert replay["Idempotent-Replayed"] == "true"
    assert replay.json()["replayed"] is True
    assert Product.objects.filter(code="SYN-KEY").count() == 1
    other = commit(client, "item_number,description\nSYN-OTHER,Other\n", key="catalogue-same-key")
    assert other.status_code == 409
    assert Product.objects.filter(code="SYN-OTHER").count() == 0


def test_erp_item_numbers_with_symbols_csv_xlsx_and_product_lookup(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    rows = [
        ("WM+100", "Pump with plus"),
        ("A/B&C", "Slash ampersand"),
        ("PART#1", "Hash symbol"),
        ("X(Y)*Z", "Parens and star"),
        ("BAD ITEM", "Spaces in code"),
    ]
    lines = ["item_number,description\n"] + [f"{code},{text}\n" for code, text in rows]
    shown = preview(client, "".join(lines))
    assert shown.status_code == 200, shown.content
    body = shown.json()
    assert body["committable"] is True
    assert body["errors"] == 0
    assert body["created"] == len(rows)
    stored = commit(client, "".join(lines), key="catalogue-erp-symbols")
    assert stored.status_code == 201, stored.content
    for code, text in rows:
        product = Product.objects.get(code=code)
        assert product.description == text
    lookup = client.get("/api/v1/products/lookup/", {"code": "WM+100"})
    assert lookup.status_code == 200, lookup.content
    assert lookup.json()["code"] == "WM+100"
    item = client.get("/api/v1/products/item/", {"code": "A/B&C"})
    assert item.status_code == 200, item.content
    assert item.json()["product"]["code"] == "A/B&C"
    xlsx_rows = [
        ["item_number", "description"],
        ["PLUS+XLS", "From Excel"],
    ]
    assert commit_upload(client, xlsx_file(xlsx_rows), key="catalogue-plus-xlsx").status_code == 201
    assert Product.objects.get(code="PLUS+XLS").description == "From Excel"


def test_item_number_rejects_control_characters(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    text = "item_number,description\nA\x01B,Broken\n"
    shown = preview(client, text)
    assert shown.json()["errors"] == 1
    assert shown.json()["committable"] is False


def test_cp1252_csv_imports_without_utf8_error(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    text = (
        "item_number,description,product_family\n"
        "SYN-CP,Widget café,Tubing & Fittings\n"
    )
    shown = preview(client, text, encoding="cp1252")
    assert shown.status_code == 200, shown.content
    body = shown.json()
    assert body["committable"] is True
    assert body["created"] == 1
    assert body["errors"] == 0
    stored = commit_upload(client, csv_file(text, encoding="cp1252"), key="catalogue-win-csv")
    assert stored.status_code == 201, stored.content
    product = Product.objects.get(code="SYN-CP")
    assert product.description == "Widget café"
    family = ProductFamily.objects.get(code="Tubing & Fittings")
    assert family.name == "Tubing & Fittings"
    assert product.family_id == family.id


def test_product_family_accepts_spaces_and_punctuation_round_trip(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    text = (
        "item_number,description,product_family,product_family_description\n"
        "PUMP-1,Pump head A,Pump Heads (Gen 2),Pump Heads line\n"
        "FIT-1,Elbow,Tubing & Fittings,\n"
    )
    shown = preview(client, text)
    assert shown.status_code == 200, shown.content
    assert shown.json()["committable"] is True
    assert shown.json()["errors"] == 0
    stored = commit(client, text, key="catalogue-family-labels")
    assert stored.status_code == 201, stored.content
    pump_family = ProductFamily.objects.get(code="Pump Heads (Gen 2)")
    assert pump_family.name == "Pump Heads line"
    assert Product.objects.get(code="PUMP-1").family_id == pump_family.id
    assert ProductFamily.objects.get(code="Tubing & Fittings").name == "Tubing & Fittings"
    lookup = client.get("/api/v1/products/item/", {"code": "FIT-1"})
    assert lookup.status_code == 200, lookup.content
    assert lookup.json()["product"]["family"]["code"] == "Tubing & Fittings"


def test_product_family_accepts_long_erp_names_in_preview_and_commit(make_user, site):
    assert len(LONG_PRODUCT_FAMILY) > 120
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    text = (
        "item_number,description,product_family\n"
        f"LONG-1,Long family widget,{LONG_PRODUCT_FAMILY}\n"
    )
    shown = preview(client, text)
    assert shown.status_code == 200, shown.content
    body = shown.json()
    assert body["committable"] is True
    assert body["errors"] == 0
    assert body["families_created"] == 1
    assert body["samples"]["new"][0]["family"] == LONG_PRODUCT_FAMILY
    stored = commit(client, text, key="catalogue-long-family")
    assert stored.status_code == 201, stored.content
    family = ProductFamily.objects.get(code=LONG_PRODUCT_FAMILY)
    assert family.name == LONG_PRODUCT_FAMILY
    assert Product.objects.get(code="LONG-1").family_id == family.id


def test_xlsx_preview_commit_and_cell_typing(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    uploaded = xlsx_file([
        ["item_number", "description", "product_family", "active"],
        ["SYN-XLS", "Excel widget", "Pump Heads", True],
        [12345, "Numeric item stored as text", "", False],
        ["SYN-OFF", "Inactive from zero", "", 0],
    ])
    shown = preview_upload(client, uploaded)
    assert shown.status_code == 200, shown.content
    body = shown.json()
    assert body["committable"] is True
    assert body["created"] == 3
    rows = [
        ["item_number", "description", "product_family", "active"],
        ["SYN-XLS", "Excel widget", "Pump Heads", True],
        [12345, "Numeric item stored as text", "", False],
        ["SYN-OFF", "Inactive from zero", "", 0],
    ]
    stored = commit_upload(client, xlsx_file(rows), key="catalogue-xlsx")
    assert stored.status_code == 201, stored.content
    assert Product.objects.get(code="SYN-XLS").family.code == "Pump Heads"
    assert Product.objects.get(code="12345").is_active is False
    assert Product.objects.get(code="SYN-OFF").is_active is False


def test_invalid_xlsx_returns_validation_error_not_server_error(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    bogus = SimpleUploadedFile(
        "broken.xlsx",
        b"not a zip file",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    shown = preview_upload(client, bogus)
    assert shown.status_code == 200
    body = shown.json()
    assert body["committable"] is False
    assert body["errors"] >= 1
    assert Product.objects.count() == 0


def test_utf8_description_and_template(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    text = "item_number,description\nSYN-UTF,Boîtier 10 mm\n"
    stored = commit(client, text, key="catalogue-utf", name="synthétique.csv")
    assert stored.status_code == 201, stored.content
    assert Product.objects.get(code="SYN-UTF").description == "Boîtier 10 mm"
    template = client.get("/api/v1/catalogue/template/")
    assert template.status_code == 200
    assert template["Content-Type"].startswith("text/csv")
    assert template.content.decode("utf-8").startswith("item_number,description,")
    assert b"unit_cost,selling_price" in template.content
    assert b"SYN-WIDGET-100" in template.content


def test_catalogue_cost_columns_csv_create_update_and_blank(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    text = (
        "item_number,description,unit_cost,selling_price\n"
        "SYN-COST,Widget with costs,2.5,4.75\n"
        "SYN-BLANK,Widget without costs,,\n"
    )
    shown = preview(client, text)
    assert shown.status_code == 200, shown.content
    body = shown.json()
    assert body["committable"] is True
    sample = body["samples"]["new"][0]
    assert sample["unit_cost"] == "2.5000"
    assert sample["selling_price"] == "4.7500"
    stored = commit(client, text, key="catalogue-costs-create")
    assert stored.status_code == 201, stored.content
    with_cost = Product.objects.get(code="SYN-COST")
    assert with_cost.unit_cost == Decimal("2.5000")
    assert with_cost.selling_price == Decimal("4.7500")
    blank = Product.objects.get(code="SYN-BLANK")
    assert blank.unit_cost is None
    assert blank.selling_price is None

    update_text = (
        "item_number,description,unit_cost,selling_price\n"
        "SYN-COST,Updated label,3.00,\n"
    )
    shown = preview(client, update_text)
    changes = shown.json()["samples"]["updates"][0]["changes"]
    assert "description" in changes
    assert "unit_cost" in changes
    assert "selling_price" not in changes
    commit(client, update_text, key="catalogue-costs-update")
    with_cost.refresh_from_db()
    assert with_cost.description == "Updated label"
    assert with_cost.unit_cost == Decimal("3.0000")
    assert with_cost.selling_price == Decimal("4.7500")


def test_catalogue_cost_columns_reject_invalid_and_negative(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    text = (
        "item_number,description,unit_cost,selling_price\n"
        "SYN-BAD,Bad costs,abc,4\n"
        "SYN-ZERO,Zero cost,0,1\n"
        "SYN-NEG,Negative,2,-3\n"
    )
    shown = preview(client, text)
    assert shown.status_code == 200, shown.content
    body = shown.json()
    assert body["committable"] is False
    assert body["errors"] == 3
    messages = [err["message"] for err in body["samples"]["errors"]]
    assert any("Unit cost must be a number" in message for message in messages)
    assert any("greater than 0" in message for message in messages)
    assert any("Selling price" in message for message in messages)
    for err in body["samples"]["errors"]:
        assert err["row"] is not None
        assert "description" in err
        assert "unit_cost" in err
        assert "selling_price" in err


def test_catalogue_cost_columns_blank_does_not_clobber_stored_cost(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    create = (
        "item_number,description,unit_cost,selling_price\n"
        "KEEP-COST,Stored costs,1.25,2.50\n"
    )
    commit(client, create, key="catalogue-cost-keep")
    product = Product.objects.get(code="KEEP-COST")
    assert product.unit_cost == Decimal("1.2500")

    blank = "item_number,description,unit_cost,selling_price\nKEEP-COST,Stored costs,,\n"
    shown = preview(client, blank)
    assert shown.json()["unchanged"] == 1
    commit(client, blank, key="catalogue-cost-blank")
    product.refresh_from_db()
    assert product.unit_cost == Decimal("1.2500")
    assert product.selling_price == Decimal("2.5000")


def test_catalogue_without_cost_columns_stays_compatible(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    Product.objects.create(
        site=site,
        code="LEGACY-COST",
        name="Legacy",
        description="Legacy item",
        unit_cost=Decimal("9.9900"),
        selling_price=Decimal("12.5000"),
    )
    text = "item_number,description\nLEGACY-COST,Legacy item\nSYN-NO-COST,No cost columns\n"
    stored = commit(client, text, key="catalogue-no-cost-columns")
    assert stored.status_code == 201, stored.content
    legacy = Product.objects.get(code="LEGACY-COST")
    assert legacy.unit_cost == Decimal("9.9900")
    assert legacy.selling_price == Decimal("12.5000")
    assert Product.objects.get(code="SYN-NO-COST").unit_cost is None


def test_catalogue_cost_columns_xlsx(make_user, site):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    rows = [
        ["item_number", "description", "unit_cost", "selling_price"],
        ["SYN-XLS-COST", "Excel costs", 2.5, 4.0],
        ["SYN-XLS-BLANK", "Excel blank", "", None],
    ]
    shown = preview_upload(client, xlsx_file(rows))
    assert shown.status_code == 200, shown.content
    assert shown.json()["committable"] is True
    stored = commit_upload(client, xlsx_file(rows), key="catalogue-xlsx-costs")
    assert stored.status_code == 201, stored.content
    paid = Product.objects.get(code="SYN-XLS-COST")
    assert paid.unit_cost == Decimal("2.5000")
    assert paid.selling_price == Decimal("4.0000")
    assert Product.objects.get(code="SYN-XLS-BLANK").unit_cost is None


def test_item_lookup_lists_unfinished_jobs_and_changes_nothing(make_user, site, job):
    client = APIClient()
    operator = make_user("op-look", "operator")
    login(client, operator)
    done = ProductionJob.objects.create(
        site=site, job_number="J-DONE", product=job.product, operation=job.operation,
        quantity_mode="BATCH", planned_quantity=1)
    event_time = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    event = record_event(
        idempotency_key=str(uuid.uuid4()),
        event_type="QUANTITY_RECORDED",
        occurred_at=event_time,
        source="OPERATOR_UI",
        site=site,
        job=done,
        product=job.product,
        operation=job.operation,
        quantity=1,
        quantity_category="PROCESSED",
    ).event
    state, _created = JobState.objects.get_or_create(
        job=done, defaults={"current_planned_quantity": 1})
    state.status = JobStatus.COMPLETED
    state.current_planned_quantity = 1
    state.processed_total = 1
    state.completed_at = event_time
    state.last_event = event
    state.last_event_at = event_time
    state.last_job_sequence = 1
    state.save()
    before = list(
        ProductionJob.objects.order_by("job_number").values_list("job_number", "product_id"))
    found = client.get("/api/v1/products/item/", {"code": "P1"})
    assert found.status_code == 200, found.content
    body = found.json()
    assert body["product"]["code"] == "P1"
    numbers = [row["job_number"] for row in body["unfinished_jobs"]["results"]]
    assert numbers == ["J1"]
    assert "J-DONE" not in numbers
    assert list(ProductionJob.objects.order_by("job_number").values_list(
        "job_number", "product_id")) == before
    assert unfinished_jobs(job.product).count() == 1
    assert client.post("/api/v1/catalogue/import/commit/").status_code == 403


def test_failed_apply_rolls_back_the_catalogue(make_user, site, monkeypatch):
    client = APIClient()
    login(client, make_user("admin", "administrator"))
    real = QuerySet.bulk_create

    def boom(self, objs, *args, **kwargs):
        if objs and isinstance(objs[0], Product):
            raise RuntimeError("stop the import")
        return real(self, objs, *args, **kwargs)

    monkeypatch.setattr(QuerySet, "bulk_create", boom)
    stored = commit(client, "item_number,description\nSYN-ROLL,Synthetic\n", key="catalogue-roll")
    assert stored.status_code == 500
    assert Product.objects.filter(code="SYN-ROLL").count() == 0
    assert CatalogueImport.objects.count() == 0


@pytest.mark.django_db(transaction=True)
def test_concurrent_imports_do_not_duplicate(make_user, site):
    admin = make_user("admin-race", "administrator")
    barrier = threading.Barrier(2)
    results, errors = [], []

    def worker(key, text):
        try:
            barrier.wait(timeout=10)
            results.append(commit_catalogue(
                user=admin, uploaded=csv_file(text), idempotency_key=key))
        except Exception as exc:  # noqa: BLE001 — the test asserts the bucket is empty
            errors.append(exc)
        finally:
            connection.close()

    text = "item_number,description\nSYN-RACE,Synthetic race\n"
    threads = [
        threading.Thread(target=worker, args=("race-key-a", text)),
        threading.Thread(target=worker, args=("race-key-b", text)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert errors == []
    assert Product.objects.filter(site=site, code="SYN-RACE").count() == 1
    same = threading.Barrier(2)
    results.clear()

    def same_key():
        try:
            same.wait(timeout=10)
            results.append(commit_catalogue(
                user=admin, uploaded=csv_file(text), idempotency_key="race-same"))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=same_key) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert errors == []
    assert CatalogueImport.objects.filter(idempotency_key="race-same").count() == 1
    assert Product.objects.filter(code="SYN-RACE").count() == 1


def _relation_bytes():
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT COALESCE(SUM(pg_total_relation_size(oid)), 0)
            FROM pg_catalog.pg_class
            WHERE relname IN (
                'masterdata_product', 'masterdata_productfamily', 'catalogue_catalogueimport')
            """
        )
        return cursor.fetchone()[0]


def _rss_bytes():
    with open("/proc/self/status", encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    return 0


def test_catalogue_sizes(make_user, site):
    """Measure 100, 1,000, 10,000 and 70,000 synthetic rows in one transaction each."""
    admin = make_user("admin-size", "administrator")
    sizes = (100, 1_000, 10_000, 70_000)
    tracemalloc.start()
    for size in sizes:
        header = "item_number,description\n"
        body = "".join(f"SYN-{size}-{index:06d},Synthetic item {index}\n" for index in range(size))
        uploaded = csv_file(header + body, name=f"synthetic-{size}.csv")
        tracemalloc.reset_peak()
        rss_before = _rss_bytes()
        db_before = _relation_bytes()
        started = time.perf_counter()
        payload, status = commit_catalogue(
            user=admin, uploaded=uploaded, idempotency_key=f"size-{size}")
        duration = time.perf_counter() - started
        _current, peak = tracemalloc.get_traced_memory()
        print(
            "CATALOGUE_MEASURE "
            f"rows={size} status={status} duration_s={duration:.3f} "
            f"peak_python_bytes={peak} rss_before_bytes={rss_before} "
            f"rss_after_bytes={_rss_bytes()} db_before_bytes={db_before} "
            f"db_after_bytes={_relation_bytes()} created={payload['created']}",
            flush=True,
        )
        assert status == "completed"
        assert payload["created"] == size
        assert duration < 30, f"{size} rows took {duration:.1f}s, past the 30s server timeout"
    tracemalloc.stop()
    assert Product.objects.filter(code__startswith="SYN-").count() == sum(sizes)
