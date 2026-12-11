import pytest

from apps.masterdata.models import ReasonCode, Station
from apps.masterdata.suspend_reasons import DEFAULT_SUSPEND_REASONS, ensure_suspend_reasons

from .test_production_api import login, post


@pytest.mark.django_db
def test_ensure_suspend_reasons_seeds_defaults(site):
    assert not ReasonCode.objects.filter(site=site, kind="SUSPEND").exists()
    ensure_suspend_reasons(site)
    names = set(ReasonCode.objects.filter(site=site, kind="SUSPEND").values_list("name", flat=True))
    assert names == {row["name"] for row in DEFAULT_SUSPEND_REASONS}
    ensure_suspend_reasons(site)
    count = ReasonCode.objects.filter(site=site, kind="SUSPEND").count()
    assert count == len(DEFAULT_SUSPEND_REASONS)


@pytest.mark.django_db
def test_suspend_list_seeds_reasons(api_client, make_user, site):
    login(api_client, make_user("suspend-op", "operator"))
    assert not ReasonCode.objects.filter(site=site, kind="SUSPEND").exists()
    listed = api_client.get("/api/v1/reason-codes/", {"kind": "SUSPEND"})
    assert listed.status_code == 200, listed.content
    assert listed.json()["count"] == len(DEFAULT_SUSPEND_REASONS)
    assert ReasonCode.objects.filter(site=site, kind="SUSPEND").exists()


@pytest.mark.django_db
def test_suspend_accepts_free_text(api_client, make_user, job):
    from apps.jobs.models import ProductionJob

    station = Station.objects.create(site=job.site, code="ST-SUSP", name="Suspend bench")
    login(api_client, make_user("free-text-op", "operator"))
    created = ProductionJob.objects.create(
        site=job.site, product=job.product, operation=job.operation,
        station=station, job_number="FREE-SUSP", planned_quantity=5,
        quantity_mode=job.quantity_mode)
    started = post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": str(created.pk),
        "occurred_at": "2026-12-09T10:00:00Z",
    })
    assert started.status_code == 201, started.content
    session = started.json()["session"]["id"]
    suspended = post(api_client, "/api/v1/production/suspend/", {
        "session": session,
        "reason_text": "Waiting for paint to dry",
        "occurred_at": "2026-12-09T10:05:00Z",
    })
    assert suspended.status_code == 201, suspended.content
    event = suspended.json()["events"][0]
    assert event["reason_name"] == "Waiting for paint to dry"
    assert event["reason_code"] == "S-OTH"


@pytest.mark.django_db
def test_supervisor_sees_non_selectable_suspend_reasons(api_client, make_user, site):
    login(api_client, make_user("suspend-sup", "supervisor"))
    hidden = ReasonCode.objects.create(
        site=site, kind="SUSPEND", code="S-HID", name="Supervisor only",
        operator_selectable=False)
    ensure_suspend_reasons(site)
    listed = api_client.get("/api/v1/reason-codes/", {"kind": "SUSPEND"})
    assert listed.status_code == 200
    ids = {row["id"] for row in listed.json()["results"]}
    assert str(hidden.pk) in ids
