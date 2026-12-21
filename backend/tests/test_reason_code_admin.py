"""Exercise the actual admin form and the operator reason catalogue."""

import pytest

from apps.masterdata.models import ReasonCode

URL = "/django-admin/masterdata/reasoncode/"


@pytest.fixture
def admin_client(client, make_user):
    client.force_login(make_user("reason-admin", superuser=True))
    return client


def payload(site, reason_type="UNPLANNED_DOWNTIME", **extra):
    return {
        "site": str(site.pk), "reason_type": reason_type, "code": "MATERIAL",
        "name": "Waiting for material", "category": "Material",
        "operator_selectable": "on", "is_active": "on", "_save": "Save", **extra,
    }


def test_add_form_offers_one_reason_type_without_technical_fields(site, admin_client):
    response = admin_client.get(URL + "add/")
    assert response.status_code == 200
    form = response.context["adminform"].form
    assert form["reason_type"].value() == "UNPLANNED_DOWNTIME"
    assert form["operator_selectable"].value() is True
    assert {"kind", "classification", "is_planned_stop"}.isdisjoint(form.fields)
    assert all(not key.startswith("LEGACY_") for key, _ in form.fields["reason_type"].choices)
    assert b"Unplanned downtime" in response.content


def test_unplanned_reason_from_admin_is_available_in_report_downtime(
    site, admin_client, api_client, make_user,
):
    # Irrelevant technical fields cannot override the chosen reason type.
    response = admin_client.post(URL + "add/", payload(
        site, kind="DOWNTIME", classification="TEMPORARY_PAUSE", is_planned_stop="on",
    ))
    assert response.status_code == 302, response.context["adminform"].form.errors
    reason = ReasonCode.objects.get(site=site, code="MATERIAL")
    assert (reason.kind, reason.classification, reason.is_planned_stop) == (
        "PAUSE", "UNPLANNED_DOWNTIME", False,
    )
    assert reason.operator_selectable
    api_client.force_login(make_user("reason-op", "operator"))
    got = api_client.get("/api/v1/reason-codes/?kind=PAUSE")
    assert got.status_code == 200
    assert any(row["id"] == str(reason.pk) for row in got.json()["results"])


@pytest.mark.parametrize(("value", "kind", "classification", "outcomes"), [
    ("PLANNED_NON_PRODUCTION", "PAUSE", "PLANNED_NON_PRODUCTION", []),
    ("TEMPORARY_PAUSE", "PAUSE", "TEMPORARY_PAUSE", []),
    ("UNKNOWN_INTERRUPTION", "PAUSE", "UNKNOWN_INTERRUPTION", []),
    ("SCRAP", "SCRAP", "", ["FIRST_PASS_SCRAP", "REWORK_SCRAP"]),
    ("REWORK", "REWORK", "", ["REWORK_REQUIRED"]),
    ("SUSPEND", "SUSPEND", "", []),
])
def test_reason_types_map_to_valid_existing_schema(
    site, admin_client, value, kind, classification, outcomes,
):
    data = payload(site, value)
    if value == "PLANNED_NON_PRODUCTION":
        del data["operator_selectable"]
    response = admin_client.post(URL + "add/", data)
    assert response.status_code == 302, response.context["adminform"].form.errors
    reason = ReasonCode.objects.get(site=site, code="MATERIAL")
    assert (reason.kind, reason.classification, reason.applies_to) == (
        kind, classification, outcomes,
    )
    assert reason.operator_selectable == (value != "PLANNED_NON_PRODUCTION")
    assert not reason.is_planned_stop
    reason.full_clean()


def test_duplicate_pause_code_is_a_friendly_form_error(site, admin_client):
    ReasonCode.objects.create(site=site, kind="PAUSE", classification="TEMPORARY_PAUSE",
                              code="MATERIAL", name="Existing")
    response = admin_client.post(URL + "add/", payload(site))
    assert response.status_code == 200
    assert "already used" in str(response.context["adminform"].form.errors["code"])
    assert ReasonCode.objects.filter(site=site, code="MATERIAL").count() == 1


def test_legacy_placeholders_are_preserved_but_cannot_be_created(site, admin_client):
    reason = ReasonCode.objects.create(site=site, kind="DOWNTIME", code="MATERIAL",
                                       name="Legacy placeholder", is_planned_stop=True)
    response = admin_client.post(URL + f"{reason.pk}/change/", payload(
        site, "LEGACY_PLANNED", name="Edited wording",
    ))
    assert response.status_code == 302, response.context["adminform"].form.errors
    reason.refresh_from_db()
    assert reason.kind == "DOWNTIME" and reason.is_planned_stop
    assert not reason.operator_selectable and not reason.classification
    response = admin_client.post(URL + "add/", payload(site, "LEGACY_DOWNTIME", code="NEW"))
    assert response.status_code == 200
    assert "reason_type" in response.context["adminform"].form.errors
    assert not ReasonCode.objects.filter(site=site, code="NEW").exists()


def test_existing_quality_outcomes_and_operator_visibility_remain_editable(site, admin_client):
    reason = ReasonCode.objects.create(
        site=site, kind="SCRAP", code="MATERIAL", name="Damaged",
        applies_to=["REWORK_SCRAP"], operator_selectable=False,
    )
    url = URL + f"{reason.pk}/change/"
    form = admin_client.get(url).context["adminform"].form
    assert form["reason_type"].value() == "SCRAP"
    assert form["applies_to"].value() == ["REWORK_SCRAP"]
    data = payload(site, "SCRAP", applies_to=["REWORK_SCRAP"])
    del data["operator_selectable"]
    assert admin_client.post(url, data).status_code == 302
    reason.refresh_from_db()
    assert reason.applies_to == ["REWORK_SCRAP"]
    assert not reason.operator_selectable
    response = admin_client.post(url, payload(site, "SCRAP", applies_to=["REWORK_REQUIRED"]))
    assert response.status_code == 200
    assert "applies_to" in response.context["adminform"].form.errors
