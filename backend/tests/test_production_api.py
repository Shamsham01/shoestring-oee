"""Production REST API: auth, validation, commands, idempotency and history."""

import json
import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.db import close_old_connections, connection
from rest_framework.test import APIClient

from apps.accounts.roles import ALL_ROLES
from apps.events.models import ProductionEvent
from apps.events.services import rebuild_projections
from apps.jobs.models import (
    JobState,
    PauseInterval,
    ProductionJob,
    ProductionSession,
    WorkstationState,
)
from apps.masterdata.models import ReasonCode, Station
from apps.quality.models import JobQuality

from .test_api_auth import assert_error


def key():
    return uuid.uuid4().hex


def _roles():
    for role in ALL_ROLES:
        Group.objects.get_or_create(name=role.value)


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-A", name="Workstation A")


@pytest.fixture
def pause_reason(site):
    return ReasonCode.objects.create(
        site=site, kind="PAUSE", code="P-MAT", name="Waiting for material",
        classification="UNPLANNED_DOWNTIME", operator_selectable=True)


@pytest.fixture
def hidden_reason(site):
    return ReasonCode.objects.create(
        site=site, kind="PAUSE", code="P-MTG", name="Briefing",
        classification="PLANNED_NON_PRODUCTION", operator_selectable=False)


@pytest.fixture
def operator(make_user):
    return make_user("op1", "operator")


@pytest.fixture
def supervisor(make_user):
    return make_user("sup1", "supervisor")


def login(client, user):
    client.force_login(user)
    return client


def post(client, path, body, idempotency_key=None):
    return client.post(path, body, format="json",
                       HTTP_IDEMPOTENCY_KEY=idempotency_key or key())


def _create(client, site, job, station, number="API-1", planned=4, mode="BATCH"):
    return post(client, "/api/v1/jobs/", {
        "job_number": number, "product": str(job.product_id),
        "operation": str(job.operation_id), "station": str(station.pk),
        "cell": str(job.cell_id), "quantity_mode": mode, "planned_quantity": planned,
    })


@pytest.mark.django_db
def test_anonymous_cannot_read_or_write(api_client, station):
    assert_error(api_client.get("/api/v1/jobs/"), 401, "not_authenticated")
    assert_error(api_client.get(f"/api/v1/stations/{station.pk}/"), 401, "not_authenticated")
    assert_error(post(api_client, "/api/v1/production/start/", {}), 401, "not_authenticated")


@pytest.mark.django_db
def test_reporting_role_cannot_use_production(api_client, make_user):
    login(api_client, make_user("rep", "reporting"))
    assert_error(api_client.get("/api/v1/jobs/"), 403, "permission_denied")
    assert_error(post(api_client, "/api/v1/jobs/", {}), 403, "permission_denied")


@pytest.mark.django_db
def test_operator_can_create_a_job(api_client, operator, job, station):
    login(api_client, operator)
    response = _create(api_client, job.site, job, station, number="OP-CREATE")
    assert response.status_code == 201, response.content
    assert response.json()["job"]["planned_quantity"] == 4
    assert response.json()["job"]["job_number"] == "OP-CREATE"


@pytest.mark.django_db
def test_supervisor_creates_a_single_unit_job_and_a_replay_returns_it(
        api_client, supervisor, job, station):
    login(api_client, supervisor)
    shared = key()
    first = post(api_client, "/api/v1/jobs/", {
        "job_number": "SU-1", "product": str(job.product_id),
        "operation": str(job.operation_id), "station": str(station.pk),
        "quantity_mode": "SINGLE_UNIT",
    }, shared)
    assert first.status_code == 201, first.content
    body = first.json()
    assert body["events"] == []
    assert body["session"] is None
    assert body["job"]["planned_quantity"] == 1
    assert body["job"]["status"] == "NOT_STARTED"
    assert "Idempotent-Replayed" not in first
    again = post(api_client, "/api/v1/jobs/", {
        "job_number": "SU-1", "product": str(job.product_id),
        "operation": str(job.operation_id), "station": str(station.pk),
        "quantity_mode": "SINGLE_UNIT",
    }, shared)
    assert again.status_code == 200
    assert again["Idempotent-Replayed"] == "true"
    assert again.json()["job"]["id"] == body["job"]["id"]
    conflict = post(api_client, "/api/v1/jobs/", {
        "job_number": "SU-2", "product": str(job.product_id),
        "operation": str(job.operation_id), "station": str(station.pk),
        "quantity_mode": "SINGLE_UNIT",
    }, shared)
    assert_error(conflict, 409, "idempotency_conflict")


@pytest.mark.django_db
def test_batch_job_without_a_quantity_is_rejected(api_client, supervisor, job, station):
    login(api_client, supervisor)
    response = post(api_client, "/api/v1/jobs/", {
        "job_number": "BATCH-0", "product": str(job.product_id),
        "operation": str(job.operation_id), "station": str(station.pk),
        "quantity_mode": "BATCH",
    })
    assert_error(response, 400, "validation_error")


@pytest.mark.django_db
def test_commands_require_a_key_and_reject_client_controlled_fields(
        api_client, operator, job, station):
    login(api_client, operator)
    missing = api_client.post("/api/v1/production/start/",
                              {"station": str(station.pk), "job": str(job.pk)}, format="json")
    assert_error(missing, 400, "idempotency_key_required")
    short = post(api_client, "/api/v1/production/start/",
                 {"station": str(station.pk), "job": str(job.pk)}, "short")
    assert_error(short, 400, "idempotency_key_required")
    forged = post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": str(job.pk), "recorded_by": 1, "source": "API",
    })
    assert_error(forged, 400, "validation_error")
    assert "Traceback" not in forged.content.decode()
    assert "SELECT" not in forged.content.decode()


@pytest.mark.django_db
def test_operator_flow_switch_quantity_and_history(
        api_client, operator, supervisor, job, station, pause_reason):
    login(api_client, supervisor)
    created = _create(api_client, job.site, job, station, "FLOW-A", 10)
    other = _create(api_client, job.site, job, station, "FLOW-B", 10)
    assert created.status_code == 201 and other.status_code == 201
    first_id = created.json()["job"]["id"]
    second_id = other.json()["job"]["id"]
    login(api_client, operator)
    at = "2026-12-09T10:00:00Z"
    started = post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": first_id, "occurred_at": at,
    })
    assert started.status_code == 201, started.content
    session = started.json()["session"]["id"]
    assert started.json()["job"]["status"] == "IN_PROGRESS"
    assert started.json()["events"][0]["client_occurred_at"] == "2026-12-09T10:00:00+00:00"
    paused = post(api_client, "/api/v1/production/pause/", {"session": session})
    assert paused.status_code == 201
    pause_event = paused.json()["events"][0]["id"]
    reasoned = post(api_client, "/api/v1/production/pause-reason/", {
        "session": session, "pause_event": pause_event, "reason": str(pause_reason.pk),
    })
    assert reasoned.status_code == 201, reasoned.content
    assert JobState.objects.get(job_id=first_id).current_session_id is not None
    resumed = post(api_client, "/api/v1/production/resume/", {"session": session})
    assert resumed.status_code == 201
    counted = post(api_client, "/api/v1/production/quantity/", {
        "session": session, "method": "ADDITIONAL", "value": 3,
    })
    assert counted.status_code == 201
    assert counted.json()["job"]["processed_total"] == 3
    switched = post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": second_id,
    })
    assert switched.status_code == 201, switched.content
    types = [event["event_type"] for event in switched.json()["events"]]
    assert types == ["SESSION_SUSPENDED", "JOB_STARTED"]
    assert api_client.get(f"/api/v1/jobs/{first_id}/").json()["status"] == "SUSPENDED"
    assert ProductionSession.objects.filter(
        station=station, state__in=["ACTIVE", "PAUSED"]).count() == 1
    workstation = api_client.get(f"/api/v1/stations/{station.pk}/")
    assert workstation.status_code == 200
    second_session = switched.json()["session"]["id"]
    assert workstation.json()["current_session"]["job"] == second_id
    done = post(api_client, "/api/v1/production/complete/", {
        "session": second_session,
        "final_quantity": {"method": "ADDITIONAL", "value": 4},
        "short_close_reason": "Stopped for the day",
    })
    assert done.status_code == 201, done.content
    assert done.json()["job"]["status"] == "COMPLETED"
    assert done.json()["job"]["short_closed"] is True
    history = api_client.get(f"/api/v1/jobs/{first_id}/events/")
    assert history.status_code == 200
    rows = history.json()["results"]
    assert rows[0]["sequence"] > rows[-1]["sequence"]
    assert {"id", "sequence", "occurred_at", "received_at", "event_type", "quantity"} <= set(
        rows[0])
    cleared = api_client.get(f"/api/v1/stations/{station.pk}/")
    assert cleared.json()["current_session"] is None


@pytest.mark.django_db
def test_reads_filter_jobs_reasons_and_lookup(
        api_client, operator, supervisor, job, station, pause_reason, hidden_reason):
    login(api_client, supervisor)
    _create(api_client, job.site, job, station, "LOOK-1")
    login(api_client, operator)
    listed = api_client.get("/api/v1/jobs/", {"status": "open", "station": str(station.pk),
                                             "search": "LOOK"})
    assert listed.status_code == 200
    assert [row["job_number"] for row in listed.json()["results"]] == ["LOOK-1"]
    found = api_client.get("/api/v1/jobs/lookup/", {"code": "LOOK-1"})
    assert found.status_code == 200
    assert found.json()["job_number"] == "LOOK-1"
    assert_error(api_client.get("/api/v1/jobs/lookup/", {"code": "MISSING"}), 404, "not_found")
    reasons = api_client.get("/api/v1/reason-codes/", {"kind": "PAUSE"})
    codes = [row["code"] for row in reasons.json()["results"]]
    assert codes == ["P-MAT"]
    assert hidden_reason.code not in codes
    stations = api_client.get("/api/v1/stations/")
    assert station.code in [row["code"] for row in stations.json()["results"]]


@pytest.mark.django_db
def test_same_key_and_client_time_replays_and_a_new_time_conflicts(
        api_client, operator, job, station):
    login(api_client, operator)
    shared = key()
    body = {"station": str(station.pk), "job": str(job.pk),
            "occurred_at": "2026-12-09T10:00:00+00:00"}
    first = post(api_client, "/api/v1/production/start/", body, shared)
    assert first.status_code == 201, first.content
    stored = first.json()["events"][0]
    again = post(api_client, "/api/v1/production/start/", body, shared)
    assert again.status_code == 200
    assert again["Idempotent-Replayed"] == "true"
    assert again.json()["events"][0]["id"] == stored["id"]
    assert again.json()["events"][0]["occurred_at"] == stored["occurred_at"]
    event = ProductionEvent.objects.get(pk=stored["id"])
    assert event.payload["client_occurred_at"] == "2026-12-09T10:00:00+00:00"
    conflict = post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": str(job.pk),
        "occurred_at": "2026-12-09T10:05:00+00:00",
    }, shared)
    assert_error(conflict, 409, "idempotency_conflict")
    assert ProductionEvent.objects.filter(job=job, event_type="JOB_STARTED").count() == 1


@pytest.mark.django_db
def test_omitted_client_time_replays_after_the_clock_would_have_moved(
        api_client, operator, job, station):
    login(api_client, operator)
    shared = key()
    body = {"station": str(station.pk), "job": str(job.pk)}
    first = post(api_client, "/api/v1/production/start/", body, shared)
    assert first.status_code == 201, first.content
    event = ProductionEvent.objects.get(pk=first.json()["events"][0]["id"])
    assert event.payload["client_occurred_at"] is None
    original = event.occurred_at
    again = post(api_client, "/api/v1/production/start/", body, shared)
    assert again.status_code == 200
    assert again.json()["events"][0]["id"] == str(event.id)
    event.refresh_from_db()
    assert event.occurred_at == original
    assert ProductionEvent.objects.filter(job=job).count() == 1


@pytest.mark.django_db
def test_validation_and_state_errors(api_client, operator, supervisor, job, station, pause_reason):
    login(api_client, supervisor)
    created = _create(api_client, job.site, job, station, "ERR-1", 2)
    login(api_client, operator)
    job_id = created.json()["job"]["id"]
    started = post(api_client, "/api/v1/production/start/",
                   {"station": str(station.pk), "job": job_id})
    session = started.json()["session"]["id"]
    assert_error(post(api_client, "/api/v1/production/resume/", {"session": session}),
                 409, "invalid_state")
    assert_error(post(api_client, "/api/v1/production/quantity/", {
        "session": session, "method": "ADDITIONAL", "value": "3",
    }), 400, "validation_error")
    assert_error(post(api_client, "/api/v1/production/quantity/", {
        "session": session, "method": "ADDITIONAL", "value": 1.5,
    }), 400, "validation_error")
    assert_error(post(api_client, "/api/v1/production/quantity/", {
        "session": session, "method": "HANDOVER", "value": 1, "context": "HANDOVER",
        "confirm_over_production": "yes",
    }), 400, "validation_error")
    over = post(api_client, "/api/v1/production/quantity/", {
        "session": session, "method": "ADDITIONAL", "value": 3,
    })
    assert_error(over, 409, "over_production_unconfirmed")
    assert_error(post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": str(uuid.uuid4()),
    }), 404, "not_found")
    future = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
    assert_error(post(api_client, "/api/v1/production/pause/", {
        "session": session, "occurred_at": future,
    }), 400, "validation_error")
    counted = post(api_client, "/api/v1/production/quantity/", {
        "session": session, "method": "ADDITIONAL", "value": 1,
    })
    assert counted.status_code == 201, counted.content
    assert_error(post(api_client, "/api/v1/production/complete/", {"session": session}),
                 409, "short_close_reason_required")


@pytest.mark.django_db
def test_command_requires_csrf(csrf_client, operator, job, station):
    csrf_client.force_login(operator)
    assert_error(post(csrf_client, "/api/v1/production/start/",
                      {"station": str(station.pk), "job": str(job.pk)}),
                 403, "permission_denied")


@pytest.mark.django_db
def test_lock_timeout_and_unexpected_errors_stay_in_the_envelope(
        api_client, operator, job, station, monkeypatch):
    login(api_client, operator)
    from apps.core.errors import ApiError

    def timed_out(**kwargs):
        raise ApiError("This command waited too long.", code="lock_timeout", status_code=503)

    monkeypatch.setattr("apps.jobs.views.start_job", timed_out)
    response = post(api_client, "/api/v1/production/start/",
                    {"station": str(station.pk), "job": str(job.pk)})
    assert_error(response, 503, "lock_timeout")
    assert "Traceback" not in response.content.decode()

    def broken(**kwargs):
        raise RuntimeError("SELECT secret FROM pg_authid")

    monkeypatch.setattr("apps.jobs.views.start_job", broken)
    response = post(api_client, "/api/v1/production/start/",
                    {"station": str(station.pk), "job": str(job.pk)})
    assert_error(response, 500, "server_error")
    text = response.content.decode()
    assert "Traceback" not in text
    assert "pg_authid" not in text


@pytest.mark.django_db
def test_command_throttle_is_per_user(api_client, make_user, job, station, monkeypatch):
    from rest_framework.throttling import ScopedRateThrottle
    cache.clear()
    monkeypatch.setitem(ScopedRateThrottle.THROTTLE_RATES, "commands", "1/min")
    login(api_client, make_user("throttle-op", "operator"))
    body = {"station": str(station.pk), "job": str(job.pk)}
    first = post(api_client, "/api/v1/production/start/", body)
    assert first.status_code == 201, first.content
    second = post(api_client, "/api/v1/production/quantity/", {
        "session": str(uuid.uuid4()), "method": "ADDITIONAL", "value": 1,
    })
    assert_error(second, 429, "throttled")


@pytest.mark.django_db
def test_schema_lists_the_production_api(api_client, operator):
    login(api_client, operator)
    schema = api_client.get("/api/v1/schema/").json()
    for path in ("/api/v1/products/", "/api/v1/products/lookup/",
                 "/api/v1/operations/", "/api/v1/operations/lookup/",
                 "/api/v1/stations/", "/api/v1/jobs/", "/api/v1/jobs/lookup/",
                 "/api/v1/reason-codes/", "/api/v1/production/start/",
                 "/api/v1/production/pause/", "/api/v1/production/pause-reason/",
                 "/api/v1/production/resume/", "/api/v1/production/suspend/",
                 "/api/v1/production/quantity/", "/api/v1/production/complete/",
                 "/api/v1/interruptions/", "/api/v1/interruptions/summary/",
                 "/api/v1/jobs/{job_id}/time/", "/api/v1/jobs/{job_id}/split/",
                 "/api/v1/stations/{station_id}/time/",
                 "/api/v1/quality/scrap/", "/api/v1/quality/rework-required/",
                 "/api/v1/quality/rework-accepted/", "/api/v1/quality/rework-scrap/",
                 "/api/v1/quality/first-pass-accepted/", "/api/v1/quality/reasons/",
                 "/api/v1/quality/summary/", "/api/v1/jobs/{job_id}/quality/",
                 "/api/v1/jobs/{job_id}/quality/events/"):
        assert path in schema["paths"], path


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("overtake", [False, True], ids=["parallel", "later-request-locks-first"])
def test_concurrent_starts_through_the_api(site, make_user, monkeypatch, overtake):
    _roles()
    operator = make_user("race-op", "operator")
    supervisor = make_user("race-sup", "supervisor")
    station = Station.objects.create(site=site, code="RACE", name="Race")
    from apps.masterdata.models import Operation, Product
    product = Product.objects.create(site=site, code="RP", name="Part")
    operation = Operation.objects.create(site=site, code="RO", name="Op")

    def create(number):
        client = APIClient()
        client.force_login(supervisor)
        response = post(client, "/api/v1/jobs/", {
            "job_number": number, "product": str(product.pk), "operation": str(operation.pk),
            "station": str(station.pk), "quantity_mode": "BATCH", "planned_quantity": 2,
        })
        assert response.status_code == 201, response.content
        return response.json()["job"]["id"]

    first, second = create("RACE-A"), create("RACE-B")
    results = []
    first_reached_lock = threading.Event()
    second_finished = threading.Event()
    if overtake:
        from apps.jobs import services

        original_prepare = services._prepare

        def prepare_in_commit_order(station_ids, job_ids, **kwargs):
            if uuid.UUID(first) in job_ids and not second_finished.is_set():
                first_reached_lock.set()
                assert second_finished.wait(timeout=10)
            return original_prepare(station_ids, job_ids, **kwargs)

        monkeypatch.setattr(services, "_prepare", prepare_in_commit_order)

    def start(job_id):
        close_old_connections()
        client = APIClient()
        try:
            client.force_login(operator)
            results.append(post(client, "/api/v1/production/start/",
                                {"station": str(station.pk), "job": job_id}))
        finally:
            connection.close()
            if job_id == second:
                second_finished.set()

    threads = [threading.Thread(target=start, args=(job_id,)) for job_id in (first, second)]
    threads[0].start()
    try:
        if overtake:
            assert first_reached_lock.wait(timeout=10)
    finally:
        threads[1].start()
    for thread in threads:
        thread.join(timeout=30)
        assert not thread.is_alive()
    assert [response.status_code for response in results] == [201, 201], [
        response.json() for response in results]
    if overtake:
        started = list(ProductionEvent.objects.filter(station=station, event_type="JOB_STARTED")
                       .order_by("station_sequence").values_list("job_id", "occurred_at"))
        assert [str(job_id) for job_id, _at in started] == [second, first]
        assert started[0][1] <= started[1][1]
    assert ProductionSession.objects.filter(
        station=station, state__in=["ACTIVE", "PAUSED"]).count() == 1


@pytest.mark.django_db
def test_suspend_stores_the_reason_and_leaves_the_job_resumable(
        api_client, operator, supervisor, job, station, pause_reason):
    login(api_client, supervisor)
    created = _create(api_client, job.site, job, station, "SUSPEND-1", 10)
    other = _create(api_client, job.site, job, station, "SUSPEND-2", 10)
    assert created.status_code == 201 and other.status_code == 201
    suspend_reason = ReasonCode.objects.create(
        site=job.site, kind="SUSPEND", code="S-CMP", name="Awaiting components",
        operator_selectable=True)
    hidden = ReasonCode.objects.create(
        site=job.site, kind="SUSPEND", code="S-HID", name="Not for operators",
        operator_selectable=False)
    scrap = ReasonCode.objects.create(
        site=job.site, kind="SCRAP", code="DMG", name="Damaged component",
        operator_selectable=True, applies_to=["FIRST_PASS_SCRAP"])
    login(api_client, operator)
    job_id = created.json()["job"]["id"]
    other_id = other.json()["job"]["id"]
    started = post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": job_id, "occurred_at": "2026-12-09T10:00:00Z",
    })
    assert started.status_code == 201, started.content
    session = started.json()["session"]["id"]
    missing = post(api_client, "/api/v1/production/suspend/", {"session": session})
    assert_error(missing, 400, "validation_error")
    assert_error(post(api_client, "/api/v1/production/suspend/", {
        "session": session, "reason": "not-an-id",
    }), 400, "validation_error")
    assert_error(post(api_client, "/api/v1/production/suspend/", {
        "session": session, "reason": str(pause_reason.pk),
    }), 403, "reason_not_permitted")
    assert_error(post(api_client, "/api/v1/production/suspend/", {
        "session": session, "reason": str(uuid.uuid4()),
    }), 404, "not_found")
    assert_error(post(api_client, "/api/v1/production/suspend/", {
        "session": session, "reason": str(hidden.pk),
    }), 403, "reason_not_permitted")
    counted = post(api_client, "/api/v1/production/quantity/", {
        "session": session, "method": "ADDITIONAL", "value": 4,
        "occurred_at": "2026-12-09T10:05:00Z",
    })
    assert counted.status_code == 201, counted.content
    paused = post(api_client, "/api/v1/production/pause/", {
        "session": session, "occurred_at": "2026-12-09T10:06:00Z",
    })
    assert paused.status_code == 201, paused.content
    pause_event = paused.json()["events"][0]["id"]
    reasoned = post(api_client, "/api/v1/production/pause-reason/", {
        "session": session, "pause_event": pause_event, "reason": str(pause_reason.pk),
        "occurred_at": "2026-12-09T10:07:00Z",
    })
    assert reasoned.status_code == 201, reasoned.content
    resumed = post(api_client, "/api/v1/production/resume/", {
        "session": session, "occurred_at": "2026-12-09T10:08:00Z",
    })
    assert resumed.status_code == 201, resumed.content
    scrapped = post(api_client, "/api/v1/quality/scrap/", {
        "workstation": str(station.pk), "job": job_id, "quantity": 1, "reason": str(scrap.pk),
        "occurred_at": "2026-12-09T10:09:00Z",
    })
    assert scrapped.status_code == 201, scrapped.content
    shared = key()
    body = {"session": session, "reason": str(suspend_reason.pk),
            "occurred_at": "2026-12-09T10:10:00Z"}
    first = post(api_client, "/api/v1/production/suspend/", body, shared)
    assert first.status_code == 201, first.content
    again = post(api_client, "/api/v1/production/suspend/", body, shared)
    assert again.status_code == 200
    assert again["Idempotent-Replayed"] == "true"
    assert again.json()["events"][0]["id"] == first.json()["events"][0]["id"]
    assert again.json()["events"][0]["occurred_at"] == first.json()["events"][0]["occurred_at"]
    conflict = post(api_client, "/api/v1/production/suspend/", {
        "session": session, "reason": str(suspend_reason.pk),
        "occurred_at": "2026-12-09T10:11:00Z",
    }, shared)
    assert_error(conflict, 409, "idempotency_conflict")
    event = ProductionEvent.objects.get(pk=first.json()["events"][0]["id"])
    assert event.event_type == "SESSION_SUSPENDED"
    assert event.reason_id == suspend_reason.pk
    assert event.payload["reason"] == "MANUAL"
    assert event.payload["suspend_reason_id"] == str(suspend_reason.pk)
    assert "classification" not in event.payload
    assert "classification_status" not in event.payload
    assert event.payload["client_occurred_at"] == "2026-12-09T10:10:00+00:00"
    assert ProductionEvent.objects.filter(
        job_id=job_id, event_type="SESSION_SUSPENDED").count() == 1
    state = JobState.objects.get(job_id=job_id)
    assert state.status == "SUSPENDED"
    assert state.processed_total == 4
    assert state.current_session_id is None
    assert WorkstationState.objects.get(station=station).current_session_id is None
    ended = ProductionSession.objects.get(pk=session)
    assert ended.state == "ENDED"
    assert ended.end_reason == "SUSPENDED_MANUAL"
    assert PauseInterval.objects.filter(session_id=session, reason_id=pause_reason.pk).exists()
    account = api_client.get(f"/api/v1/jobs/{job_id}/time/").json()
    assert account["scheduled_non_production_seconds"] == 0
    quality = api_client.get(f"/api/v1/jobs/{job_id}/quality/").json()
    assert quality["processed"] == 4
    assert quality["scrap"] == 1
    history = api_client.get(f"/api/v1/jobs/{job_id}/events/").json()["results"]
    suspended_row = next(row for row in history if row["event_type"] == "SESSION_SUSPENDED")
    assert suspended_row["reason_name"] == "Awaiting components"
    assert any(row["event_type"] == "JOB_PAUSED" for row in history)
    assert any(row["event_type"] == "SCRAP_RECORDED" for row in history)
    restarted = post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": job_id, "occurred_at": "2026-12-09T10:20:00Z",
    })
    assert restarted.status_code == 201, restarted.content
    assert restarted.json()["job"]["id"] == job_id
    assert restarted.json()["job"]["processed_total"] == 4
    assert restarted.json()["job"]["status"] == "IN_PROGRESS"
    assert ProductionJob.objects.filter(job_number="SUSPEND-1").count() == 1
    switched = post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": other_id, "occurred_at": "2026-12-09T10:25:00Z",
    })
    assert switched.status_code == 201, switched.content
    switch_event = ProductionEvent.objects.get(pk=switched.json()["events"][0]["id"])
    assert switch_event.event_type == "SESSION_SUSPENDED"
    assert switch_event.payload["reason"] == "SWITCH"
    assert switch_event.reason_id is None
    assert "suspend_reason_id" not in switch_event.payload
    other_session = switched.json()["session"]["id"]
    done = post(api_client, "/api/v1/production/complete/", {
        "session": other_session,
        "final_quantity": {"method": "ADDITIONAL", "value": 10},
        "occurred_at": "2026-12-09T10:30:00Z",
    })
    assert done.status_code == 201, done.content
    assert_error(post(api_client, "/api/v1/production/suspend/", {
        "session": other_session, "reason": str(suspend_reason.pk),
        "occurred_at": "2026-12-09T10:31:00Z",
    }), 409, "job_completed")
    assert_error(post(api_client, "/api/v1/production/suspend/", {
        "session": session, "reason": str(suspend_reason.pk),
        "occurred_at": "2026-12-09T10:32:00Z",
    }), 409, "invalid_state")
    rebuild_projections()
    assert JobState.objects.get(job_id=job_id).status == "SUSPENDED"
    assert JobState.objects.get(job_id=job_id).processed_total == 4
    assert JobQuality.objects.get(job_id=job_id).first_pass_scrap == 1
    event.refresh_from_db()
    assert event.reason_id == suspend_reason.pk
    assert PauseInterval.objects.filter(session_id=session).exists()


def test_error_body_is_json_only():
    raw = json.dumps({"error": {"code": "lock_timeout", "message": "wait", "details": None}})
    assert "password" not in raw


@pytest.mark.django_db
def test_job_list_pages_each_status_and_a_finished_job_stays_read_only(
        api_client, operator, supervisor, job, station):
    assert_error(api_client.get("/api/v1/jobs/", {"status": "active"}), 401, "not_authenticated")
    login(api_client, supervisor)
    created = {}
    for number in ("A-WAIT", "B-RUN", "C-HOLD", "D-DONE"):
        response = _create(api_client, job.site, job, station, number)
        assert response.status_code == 201, response.content
        created[number] = response.json()["job"]["id"]
    login(api_client, operator)
    done = post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": created["D-DONE"],
    })
    assert done.status_code == 201, done.content
    done_session = done.json()["session"]["id"]
    counted = post(api_client, "/api/v1/production/quantity/", {
        "session": done_session, "method": "ADDITIONAL", "value": 4,
    })
    assert counted.status_code == 201, counted.content
    finished = post(api_client, "/api/v1/production/complete/", {"session": done_session})
    assert finished.status_code == 201, finished.content
    held = post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": created["C-HOLD"],
    })
    assert held.status_code == 201, held.content
    running = post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": created["B-RUN"],
    })
    assert running.status_code == 201, running.content
    before = ProductionEvent.objects.count()

    def numbers(params):
        response = api_client.get("/api/v1/jobs/", params)
        assert response.status_code == 200, response.content
        body = response.json()
        assert set(body) >= {"count", "next", "previous", "results"}
        return body, [row["job_number"] for row in body["results"]]

    active, active_numbers = numbers({"status": "active", "station": str(station.pk)})
    assert active_numbers == ["B-RUN", "A-WAIT"]
    assert active["count"] == 2
    first_page, first_numbers = numbers({
        "status": "active", "station": str(station.pk), "page_size": 1, "page": 1,
    })
    assert first_numbers == ["B-RUN"]
    assert first_page["next"]
    second_page, second_numbers = numbers({
        "status": "active", "station": str(station.pk), "page_size": 1, "page": 2,
    })
    assert second_numbers == ["A-WAIT"]
    assert second_page["previous"]
    _suspended, suspended_numbers = numbers({"status": "suspended", "search": "HOLD"})
    assert suspended_numbers == ["C-HOLD"]
    _completed, completed_numbers = numbers({"status": "completed", "search": "D-DONE"})
    assert completed_numbers == ["D-DONE"]
    row = completed_numbers and api_client.get(
        "/api/v1/jobs/", {"status": "completed", "search": "D-DONE"}).json()["results"][0]
    assert row["planned_quantity"] - row["processed_total"] == 0
    assert row["station_name"] == station.name
    assert row["product_name"]
    assert row["operation_name"]
    found = api_client.get("/api/v1/jobs/lookup/", {"code": "D-DONE"})
    assert found.status_code == 200
    assert found.json()["status"] == "COMPLETED"
    history = api_client.get(f"/api/v1/jobs/{created['D-DONE']}/events/")
    assert history.status_code == 200
    assert "JOB_COMPLETED" in [event["event_type"] for event in history.json()["results"]]
    assert_error(post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": created["D-DONE"],
    }), 409, "job_completed")
    assert_error(post(api_client, "/api/v1/production/pause/", {
        "session": done_session,
    }), 409, "job_completed")
    scrap = ReasonCode.objects.create(
        site=job.site, kind="SCRAP", code="DMG", name="Damaged",
        operator_selectable=True, applies_to=["FIRST_PASS_SCRAP"])
    assert_error(post(api_client, "/api/v1/quality/scrap/", {
        "workstation": str(station.pk), "job": created["D-DONE"],
        "quantity": 1, "reason": str(scrap.pk),
    }), 409, "job_completed")
    assert ProductionEvent.objects.count() == before
    assert_error(api_client.get("/api/v1/jobs/", {"status": "running"}), 400, "validation_error")


@pytest.mark.django_db
def test_active_jobs_sort_running_and_paused_ahead_of_not_started(
        api_client, operator, supervisor, job, station):
    """A paused or running job stays above not-started jobs with lower numbers."""
    login(api_client, supervisor)
    created = {}
    for number in ("A-WAIT", "M-LATER", "Z-PAUSE"):
        response = _create(api_client, job.site, job, station, number)
        assert response.status_code == 201, response.content
        created[number] = response.json()["job"]["id"]
    login(api_client, operator)
    started = post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": created["Z-PAUSE"],
    })
    assert started.status_code == 201, started.content
    session = started.json()["session"]["id"]
    paused = post(api_client, "/api/v1/production/pause/", {"session": session})
    assert paused.status_code == 201, paused.content

    listed = api_client.get("/api/v1/jobs/", {"status": "active", "station": str(station.pk)})
    assert listed.status_code == 200, listed.content
    rows = listed.json()["results"]
    numbers = [row["job_number"] for row in rows]
    assert numbers == ["Z-PAUSE", "A-WAIT", "M-LATER"]
    assert rows[0]["current_session_status"] == "PAUSED"
    assert rows[0]["status"] == "IN_PROGRESS"
    assert rows[1]["status"] == "NOT_STARTED"
    assert rows[2]["status"] == "NOT_STARTED"
