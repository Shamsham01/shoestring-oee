"""Slice 4 follow-up: catalogue reads, display fields, one site, projector fault."""

import uuid
from types import SimpleNamespace

import pytest

from apps.core.errors import ApiError
from apps.events.models import ProductionEvent
from apps.jobs.actor import Actor
from apps.jobs.projector import JobsProjector, ProjectionInconsistent
from apps.jobs.services import create_job, pause_job, set_pause_reason, start_job
from apps.masterdata.models import Operation, Product, ReasonCode, Site, Station

from .test_api_auth import assert_error
from .test_production_api import login, post


def _key():
    return uuid.uuid4().hex


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-A", name="Workstation A")


@pytest.fixture
def pause_reason(site):
    return ReasonCode.objects.create(
        site=site, kind="PAUSE", code="P-MAT", name="Waiting for material",
        classification="UNPLANNED_DOWNTIME", operator_selectable=True)


@pytest.mark.django_db
def test_catalogue_is_searched_and_paged(api_client, make_user, site):
    Product.objects.create(site=site, code="AAA", name="Alpha widget")
    Product.objects.create(site=site, code="BBB", name="Beta widget")
    Product.objects.create(site=site, code="CCC", name="Hidden", is_active=False)
    Operation.objects.create(site=site, code="OP-1", name="First step")
    Operation.objects.create(site=site, code="OP-2", name="Second step")
    Station.objects.create(site=site, code="ST-1", name="Bench one")
    Station.objects.create(site=site, code="ST-2", name="Bench two")
    login(api_client, make_user("op", "operator"))

    page = api_client.get("/api/v1/products/", {"page_size": 1})
    assert page.status_code == 200, page.content
    body = page.json()
    assert len(body["results"]) == 1
    assert body["count"] >= 2
    assert body["next"]
    found = api_client.get("/api/v1/products/", {"search": "beta"})
    assert [row["code"] for row in found.json()["results"]] == ["BBB"]
    assert "Hidden" not in found.content.decode()
    looked = api_client.get("/api/v1/products/lookup/", {"code": "AAA"})
    assert looked.status_code == 200
    assert looked.json()["name"] == "Alpha widget"
    assert_error(api_client.get("/api/v1/products/lookup/", {"code": "CCC"}), 404, "not_found")
    assert_error(api_client.get("/api/v1/products/lookup/", {"code": "NOPE"}), 404, "not_found")

    operations = api_client.get("/api/v1/operations/", {"search": "second"})
    assert [row["code"] for row in operations.json()["results"]] == ["OP-2"]
    named = api_client.get("/api/v1/operations/lookup/", {"code": "OP-1"})
    assert named.json()["name"] == "First step"

    stations = api_client.get("/api/v1/stations/", {"search": "bench two"})
    assert [row["name"] for row in stations.json()["results"]] == ["Bench two"]


@pytest.mark.django_db
def test_job_and_history_carry_the_screen_fields(
        api_client, make_user, site, job, station, pause_reason):
    supervisor = make_user("sup", "supervisor")
    operator = make_user("sam", "operator")
    operator.first_name = "Sam"
    operator.last_name = "Lee"
    operator.email = "sam@example.com"
    operator.save()
    login(api_client, supervisor)
    created = post(api_client, "/api/v1/jobs/", {
        "job_number": "SHOW-1", "product": str(job.product_id),
        "operation": str(job.operation_id), "station": str(station.pk),
        "quantity_mode": "BATCH", "planned_quantity": 4,
    })
    assert created.status_code == 201, created.content
    shown = created.json()["job"]
    assert shown["job_number"] == "SHOW-1"
    assert shown["product_name"] == job.product.name
    assert shown["product_code"] == job.product.code
    assert shown["operation_name"] == job.operation.name
    assert shown["station_name"] == station.name
    assert shown["planned_quantity"] == 4
    assert shown["processed_total"] == 0
    assert shown["status"] == "NOT_STARTED"
    assert shown["current_session_status"] is None
    job_id = shown["id"]

    login(api_client, operator)
    started = post(api_client, "/api/v1/production/start/",
                   {"station": str(station.pk), "job": job_id})
    assert started.status_code == 201, started.content
    assert started.json()["job"]["current_session_status"] == "ACTIVE"
    session = started.json()["session"]["id"]
    counted = post(api_client, "/api/v1/production/quantity/", {
        "session": session, "method": "ADDITIONAL", "value": 2,
    })
    assert counted.status_code == 201, counted.content
    assert counted.json()["job"]["processed_total"] == 2
    paused = post(api_client, "/api/v1/production/pause/", {"session": session})
    pause_event = paused.json()["events"][0]["id"]
    reasoned = post(api_client, "/api/v1/production/pause-reason/", {
        "session": session, "pause_event": pause_event, "reason": str(pause_reason.pk),
    })
    assert reasoned.status_code == 201, reasoned.content
    detail = api_client.get(f"/api/v1/jobs/{job_id}/").json()
    assert detail["current_session_status"] == "PAUSED"
    assert detail["open_pause"]["reason_code"] == pause_reason.code
    assert detail["open_pause"]["reason_name"] == pause_reason.name

    history = api_client.get(f"/api/v1/jobs/{job_id}/events/").json()["results"]
    text = api_client.get(f"/api/v1/jobs/{job_id}/events/").content.decode()
    assert "sam@example.com" not in text
    assert "command_fingerprint" not in text
    by_type = {row["event_type"]: row for row in history}
    quantity = by_type["QUANTITY_RECORDED"]
    assert quantity["quantity_method"] == "ADDITIONAL"
    assert quantity["quantity_entered"] == 2
    assert quantity["quantity"] == 2
    assert quantity["station_name"] == station.name
    assert quantity["operator_id"] == operator.pk
    assert quantity["operator_name"] == "Sam Lee"
    assert quantity["sequence"] >= 1
    reason = by_type["PAUSE_REASON_SET"]
    assert reason["reason"] == str(pause_reason.pk)
    assert reason["reason_code"] == pause_reason.code
    assert reason["reason_name"] == pause_reason.name
    assert reason["station"] == str(station.pk)


@pytest.mark.django_db
def test_a_second_site_refuses_production_reads_and_commands(
        api_client, make_user, site, job, station):
    Site.objects.create(code="second-site", name="Second Site", time_zone="UTC")
    login(api_client, make_user("op", "operator"))
    listed = api_client.get("/api/v1/jobs/")
    assert_error(listed, 409, "multiple_sites")
    assert "Second Site" not in listed.content.decode()
    assert "results" not in listed.json()
    assert_error(api_client.get("/api/v1/products/"), 409, "multiple_sites")
    assert_error(api_client.get("/api/v1/stations/"), 409, "multiple_sites")
    assert_error(post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": str(job.pk),
    }), 409, "multiple_sites")
    assert ProductionEvent.objects.count() == 0


@pytest.mark.django_db
def test_commands_still_reject_records_from_another_site(site, make_user):
    other = Site.objects.create(code="other-site", name="Other", time_zone="UTC")
    product = Product.objects.create(site=other, code="PX", name="Elsewhere")
    operation = Operation.objects.create(site=site, code="OP", name="Op")
    station = Station.objects.create(site=site, code="ST", name="Bench")
    supervisor = Actor(make_user("boss", "supervisor"))
    operator = Actor(make_user("op", "operator"))
    with pytest.raises(ApiError) as created:
        create_job(actor=supervisor, idempotency_key=_key(), site_id=site.pk,
                   job_number="CROSS-1", product_id=product.pk, operation_id=operation.pk,
                   station_id=station.pk, quantity_mode="BATCH", planned_quantity=2)
    assert created.value.get_codes() == "site_mismatch"

    home_product = Product.objects.create(site=site, code="PH", name="Here")
    job = create_job(actor=supervisor, idempotency_key=_key(), site_id=site.pk,
                     job_number="CROSS-2", product_id=home_product.pk,
                     operation_id=operation.pk, station_id=station.pk,
                     quantity_mode="BATCH", planned_quantity=2)
    elsewhere = Station.objects.create(site=other, code="ST-X", name="Other bench")
    with pytest.raises(ApiError) as started:
        start_job(actor=operator, idempotency_key=_key(), job_id=job.job.pk,
                  station_id=elsewhere.pk)
    assert started.value.get_codes() == "site_mismatch"

    running = start_job(actor=operator, idempotency_key=_key(), job_id=job.job.pk,
                        station_id=station.pk)
    paused = pause_job(actor=operator, idempotency_key=_key(),
                       session_id=running.session.pk)
    foreign = ReasonCode.objects.create(
        site=other, kind="PAUSE", code="P-X", name="Elsewhere",
        classification="UNPLANNED_DOWNTIME", operator_selectable=True)
    with pytest.raises(ApiError) as reasoned:
        set_pause_reason(actor=operator, idempotency_key=_key(),
                         session_id=running.session.pk,
                         pause_event_id=paused.events[0].id, reason_id=foreign.pk)
    assert reasoned.value.get_codes() == "site_mismatch"


@pytest.mark.django_db
def test_a_sequence_gap_is_projection_inconsistent(job, station):
    event = SimpleNamespace(
        payload={"actor_method": "SESSION_LOGIN"}, session_id=uuid.uuid4(),
        job_id=job.pk, station_id=station.pk, job_sequence=5, station_sequence=1,
        event_type="JOB_STARTED")
    with pytest.raises(ProjectionInconsistent) as caught:
        JobsProjector().apply(event)
    assert str(caught.value) == "The job's event history is not contiguous."
    assert caught.value.job == str(job.pk)
    assert caught.value.expected == 1
    assert caught.value.found == 5

    event.job_sequence = 1
    event.station_sequence = 3
    with pytest.raises(ProjectionInconsistent) as station_gap:
        JobsProjector().apply(event)
    assert station_gap.value.station == str(station.pk)
    assert station_gap.value.expected == 1
    assert station_gap.value.found == 3


@pytest.mark.django_db
def test_projector_fault_rolls_back_and_stays_in_the_envelope(
        api_client, make_user, job, station, monkeypatch):
    def fail(self, event):
        raise ProjectionInconsistent(
            "The job's event history is not contiguous.",
            job=str(event.job_id), station=str(event.station_id), expected=1, found=2)

    monkeypatch.setattr(JobsProjector, "apply", fail)
    login(api_client, make_user("op", "operator"))
    response = post(api_client, "/api/v1/production/start/",
                    {"station": str(station.pk), "job": str(job.pk)})
    assert_error(response, 500, "projection_inconsistent")
    text = response.content.decode()
    assert "TypeError" not in text
    assert "Traceback" not in text
    assert str(job.pk) not in text
    assert ProductionEvent.objects.filter(job=job).count() == 0
