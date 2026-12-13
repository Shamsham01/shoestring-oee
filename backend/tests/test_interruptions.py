"""Downtime is the pause projection: one interruption per pause, read back through the API."""

import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from django.db import close_old_connections, connection
from django.utils import timezone
from rest_framework.test import APIClient

from apps.events.models import ProductionEvent
from apps.events.services import rebuild_projections
from apps.jobs.interruptions import (
    clip_seconds,
    counts_as_immediate_availability_loss,
    merged_seconds,
    session_time,
    status_when_operator_sets_reason,
)
from apps.jobs.models import PauseInterval, ProductionJob
from apps.masterdata.models import PauseClassification, ReasonCode, Station

from .test_api_auth import assert_error
from .test_production_api import _roles, key, login, post


def test_operator_unplanned_reason_counts_in_availability():
    assert status_when_operator_sets_reason(
        PauseClassification.UNPLANNED_DOWNTIME) == "OPERATOR_RECORDED"
    assert counts_as_immediate_availability_loss(
        reason_id=1, classification=PauseClassification.UNPLANNED_DOWNTIME)
    # R12: a pause with no reason is a loss during planned production.
    assert counts_as_immediate_availability_loss(
        reason_id=None, classification=PauseClassification.UNKNOWN_INTERRUPTION)
    assert not counts_as_immediate_availability_loss(
        reason_id=1, classification=PauseClassification.PLANNED_NON_PRODUCTION)
    assert status_when_operator_sets_reason(
        PauseClassification.PLANNED_NON_PRODUCTION) == "UNVERIFIED"


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-A", name="Workstation A")


@pytest.fixture
def operator(make_user):
    _roles()
    return make_user("op-down", "operator")


def _stamp(moment):
    return moment.isoformat()


def _start(client, job, station, when):
    response = post(client, "/api/v1/production/start/", {
        "job": str(job.pk), "station": str(station.pk), "occurred_at": _stamp(when),
    })
    assert response.status_code == 201, response.content
    return response.json()["session"]["id"]


def _pause(client, session, when, idempotency_key=None):
    response = post(client, "/api/v1/production/pause/", {
        "session": session, "occurred_at": _stamp(when),
    }, idempotency_key=idempotency_key)
    return response


def _reason(client, session, pause_id, reason, when):
    response = post(client, "/api/v1/production/pause-reason/", {
        "session": session, "pause_event": pause_id, "reason": str(reason.pk),
        "occurred_at": _stamp(when),
    })
    assert response.status_code == 201, response.content
    return response


def _resume(client, session, when, idempotency_key=None):
    return post(client, "/api/v1/production/resume/", {
        "session": session, "occurred_at": _stamp(when),
    }, idempotency_key=idempotency_key)


def _event(response, event_type):
    return next(row for row in response.json()["events"] if row["event_type"] == event_type)


def _one(client, **params):
    response = client.get("/api/v1/interruptions/", params)
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["count"] == 1
    return body["results"][0]


@pytest.fixture
def reasons(site):
    def make(code, name, classification, selectable=True):
        return ReasonCode.objects.create(
            site=site, kind="PAUSE", code=code, name=name, description=f"{name}.",
            category="Example", classification=classification, operator_selectable=selectable)

    return {
        "material": make("P-MAT", "Waiting for material", "UNPLANNED_DOWNTIME"),
        "planned": make("P-MTG", "Planned team briefing", "PLANNED_NON_PRODUCTION", False),
        "unknown": make("P-UNK", "Other / Unknown", "UNKNOWN_INTERRUPTION"),
    }


def test_a_closed_session_does_not_grow_and_overlapping_pauses_count_once():
    start = datetime(2026, 12, 9, 23, 40, tzinfo=UTC)
    session = SimpleNamespace(
        started_at=start, ended_at=start + timedelta(minutes=40), state="ENDED")
    pauses = [
        SimpleNamespace(started_at=start + timedelta(minutes=5),
                        ended_at=start + timedelta(minutes=20)),
        SimpleNamespace(started_at=start + timedelta(minutes=10),
                        ended_at=datetime(2026, 12, 10, 0, 5, tzinfo=UTC)),
    ]
    as_of = datetime(2026, 12, 10, 8, 0, tzinfo=UTC)
    account = session_time([session], pauses, as_of)
    # The second pause overlaps the first and crosses midnight. Merged, that is 20 minutes.
    assert account["production_elapsed_seconds"] == 40 * 60
    assert account["recorded_interruption_seconds"] == 20 * 60
    assert account["net_productive_seconds"] == 20 * 60
    assert account["scheduled_non_production_seconds"] == 0
    assert account["open_interruption"] is False
    later = session_time([session], pauses, as_of + timedelta(hours=3))
    assert later["production_elapsed_seconds"] == account["production_elapsed_seconds"]
    assert later["recorded_interruption_seconds"] == account["recorded_interruption_seconds"]
    assert later["net_productive_seconds"] == account["net_productive_seconds"]


def test_overlapping_spans_are_merged_once():
    start = datetime(2026, 1, 1, 10, 0, tzinfo=UTC)
    spans = [
        (start, start + timedelta(minutes=10)),
        (start + timedelta(minutes=8), start + timedelta(minutes=12)),
        (start + timedelta(minutes=12), start + timedelta(minutes=15)),
    ]
    assert merged_seconds(spans) == 15 * 60
    assert clip_seconds(start, start + timedelta(hours=2),
                        start + timedelta(hours=1), start + timedelta(hours=3)) == 3600


@pytest.mark.django_db
def test_pause_and_resume_are_one_interruption(api_client, job, station, operator, reasons):
    login(api_client, operator)
    start = timezone.now() - timedelta(minutes=12)
    paused = start + timedelta(minutes=2)
    resumed = paused + timedelta(minutes=5)
    session = _start(api_client, job, station, start)
    pausing = _pause(api_client, session, paused)
    assert pausing.status_code == 201, pausing.content
    pause_id = _event(pausing, "JOB_PAUSED")["id"]
    assert _one(api_client)["data_quality"] == "ONGOING_UNCLASSIFIED"
    _reason(api_client, session, pause_id, reasons["material"], paused + timedelta(minutes=1))
    resuming = _resume(api_client, session, resumed)
    assert resuming.status_code == 201, resuming.content

    row = _one(api_client, job=str(job.pk), workstation=str(station.pk),
               reason=str(reasons["material"].pk))
    assert row["id"] == pause_id
    assert row["ended_at"] is not None
    assert row["duration_seconds"] == 5 * 60
    assert row["reason"]["code"] == "P-MAT"
    assert row["reason"]["description"] == "Waiting for material."
    assert row["classification"] == "UNPLANNED"
    assert row["classification_status"] == "OPERATOR_RECORDED"
    assert row["counts_as_scheduled_non_production"] is False
    assert row["data_quality"] == "RECORDED"
    assert row["events"]["pause"] == pause_id
    assert row["events"]["reason"] is not None
    assert row["events"]["close"] == _event(resuming, "JOB_RESUMED")["id"]
    assert PauseInterval.objects.count() == 1
    assert ProductionEvent.objects.filter(event_type="JOB_PAUSED").count() == 1


@pytest.mark.django_db
def test_missing_reason_stays_unclassified_and_a_planned_reason_does_not_remove_time(
        api_client, job, station, operator, reasons):
    login(api_client, operator)
    start = timezone.now() - timedelta(minutes=20)
    session = _start(api_client, job, station, start)
    pausing = _pause(api_client, session, start + timedelta(minutes=2))
    assert pausing.status_code == 201, pausing.content
    _resume(api_client, session, start + timedelta(minutes=6))
    missing = _one(api_client)
    assert missing["reason"] is None
    assert missing["classification"] == "UNVERIFIED"
    assert missing["data_quality"] == "UNCLASSIFIED"
    assert missing["duration_seconds"] == 4 * 60

    planned = ReasonCode.objects.create(
        site=job.site, kind="PAUSE", code="P-PLAN", name="Planned cleaning",
        description="Arranged ahead of time.", category="Planned",
        classification="PLANNED_NON_PRODUCTION", operator_selectable=True)
    other = ProductionJob.objects.create(
        site=job.site, job_number="API-PLAN", product=job.product, operation=job.operation,
        station=station, quantity_mode="BATCH", planned_quantity=2)
    later = start + timedelta(minutes=8)
    second = _start(api_client, other, station, later)
    pausing = _pause(api_client, second, later + timedelta(minutes=1))
    pause_id = _event(pausing, "JOB_PAUSED")["id"]
    _reason(api_client, second, pause_id, planned, later + timedelta(minutes=2))
    _resume(api_client, second, later + timedelta(minutes=4))
    planned = _one(api_client, classification="PLANNED_NON_PRODUCTION")
    assert planned["classification"] == "PLANNED_NON_PRODUCTION"
    assert planned["classification_status"] == "UNVERIFIED"
    assert planned["counts_as_scheduled_non_production"] is False
    summary = api_client.get("/api/v1/interruptions/summary/",
                             {"classification": "PLANNED_NON_PRODUCTION"}).json()
    assert summary["scheduled_non_production_seconds"] == 0
    assert summary["interruption_seconds"] == 3 * 60
    assert summary["by_reason"][0]["code"] == "P-PLAN"

    third_job = ProductionJob.objects.create(
        site=job.site, job_number="API-UNK", product=job.product, operation=job.operation,
        station=station, quantity_mode="BATCH", planned_quantity=2)
    moment = later + timedelta(minutes=6)
    third = _start(api_client, third_job, station, moment)
    pausing = _pause(api_client, third, moment + timedelta(seconds=30))
    _reason(api_client, third, _event(pausing, "JOB_PAUSED")["id"], reasons["unknown"],
            moment + timedelta(seconds=40))
    unknown = _one(api_client, reason=str(reasons["unknown"].pk))
    assert unknown["classification"] == "UNVERIFIED"
    assert unknown["data_quality"] == "ONGOING"


@pytest.mark.django_db
def test_ongoing_duration_uses_the_server_clock(api_client, job, station, operator):
    login(api_client, operator)
    started = timezone.now() - timedelta(seconds=90)
    session = _start(api_client, job, station, started - timedelta(seconds=30))
    pausing = _pause(api_client, session, started)
    assert pausing.status_code == 201, pausing.content
    row = _one(api_client)
    assert row["ended_at"] is None
    assert 90 <= row["duration_seconds"] <= 110
    account = api_client.get(f"/api/v1/jobs/{job.pk}/time/").json()
    assert account["open_interruption"] is True
    assert account["recorded_interruption_seconds"] == row["duration_seconds"]
    assert account["scheduled_non_production_seconds"] == 0
    assert account["net_productive_seconds"] == (
        account["production_elapsed_seconds"] - account["recorded_interruption_seconds"])
    assert account["production_elapsed_seconds"] >= 120


@pytest.mark.django_db
def test_a_pause_that_crosses_midnight_keeps_its_duration(api_client, job, station, operator):
    login(api_client, operator)
    now = timezone.now()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if now - midnight < timedelta(minutes=25):
        midnight -= timedelta(days=1)
    start = midnight - timedelta(minutes=20)
    session = _start(api_client, job, station, start)
    pausing = _pause(api_client, session, midnight - timedelta(minutes=10))
    assert pausing.status_code == 201, pausing.content
    resuming = _resume(api_client, session, midnight + timedelta(minutes=10))
    assert resuming.status_code == 201, resuming.content
    row = _one(api_client)
    assert row["duration_seconds"] == 20 * 60
    assert row["late"] is True
    assert row["started_at"][:10] != row["ended_at"][:10]


@pytest.mark.django_db
def test_switching_jobs_closes_the_open_interruption(api_client, job, station, operator):
    login(api_client, operator)
    start = timezone.now() - timedelta(minutes=10)
    session = _start(api_client, job, station, start)
    pausing = _pause(api_client, session, start + timedelta(minutes=2))
    assert pausing.status_code == 201, pausing.content
    other = ProductionJob.objects.create(
        site=job.site, job_number="API-NEXT", product=job.product, operation=job.operation,
        station=station, quantity_mode="BATCH", planned_quantity=2)
    switched = start + timedelta(minutes=6)
    switching = post(api_client, "/api/v1/production/start/", {
        "job": str(other.pk), "station": str(station.pk), "occurred_at": _stamp(switched),
    })
    assert switching.status_code == 201, switching.content
    closed = _one(api_client, job=str(job.pk))
    assert closed["duration_seconds"] == 4 * 60
    assert closed["events"]["close"] == _event(switching, "SESSION_SUSPENDED")["id"]
    empty = api_client.get("/api/v1/interruptions/", {"job": str(other.pk)})
    assert empty.json()["count"] == 0
    station_time = api_client.get(f"/api/v1/stations/{station.pk}/time/").json()
    assert station_time["recorded_interruption_seconds"] == 4 * 60
    assert station_time["open_interruption"] is False


@pytest.mark.django_db
def test_a_gap_between_sessions_is_not_productive_or_an_interruption(
        api_client, job, station, operator):
    login(api_client, operator)
    start = timezone.now() - timedelta(minutes=40)
    session = _start(api_client, job, station, start)
    _pause(api_client, session, start + timedelta(minutes=5))
    _resume(api_client, session, start + timedelta(minutes=12))
    reason = ReasonCode.objects.create(
        site=job.site, kind="SUSPEND", code="S-CMP", name="Awaiting components",
        operator_selectable=True)
    suspending = post(api_client, "/api/v1/production/suspend/", {
        "session": session, "reason": str(reason.pk),
        "occurred_at": _stamp(start + timedelta(minutes=15)),
    })
    assert suspending.status_code == 201, suspending.content
    _start(api_client, job, station, start + timedelta(minutes=30))
    account = api_client.get(f"/api/v1/jobs/{job.pk}/time/").json()
    # 15 minutes in the first session, then the second session, which is still open.
    assert account["recorded_interruption_seconds"] == 7 * 60
    assert account["production_elapsed_seconds"] >= 15 * 60 + 10 * 60
    assert account["production_elapsed_seconds"] < 15 * 60 + 12 * 60


@pytest.mark.django_db
def test_suspended_time_matches_the_events_and_stays_still(api_client, job, station, operator):
    login(api_client, operator)
    start = timezone.now() - timedelta(minutes=20)
    session = _start(api_client, job, station, start)
    pausing = _pause(api_client, session, start + timedelta(minutes=4))
    assert pausing.status_code == 201, pausing.content
    resuming = _resume(api_client, session, start + timedelta(minutes=9))
    assert resuming.status_code == 201, resuming.content
    _pause(api_client, session, start + timedelta(minutes=11))
    _resume(api_client, session, start + timedelta(minutes=13))
    reason = ReasonCode.objects.create(
        site=job.site, kind="SUSPEND", code="S-HND", name="Shift handover",
        operator_selectable=True)
    suspending = post(api_client, "/api/v1/production/suspend/", {
        "session": session, "reason": str(reason.pk),
        "occurred_at": _stamp(start + timedelta(minutes=14)),
    })
    assert suspending.status_code == 201, suspending.content
    account = api_client.get(f"/api/v1/jobs/{job.pk}/time/").json()
    assert account["production_elapsed_seconds"] == 14 * 60
    assert account["recorded_interruption_seconds"] == 7 * 60
    assert account["net_productive_seconds"] == 7 * 60
    assert account["scheduled_non_production_seconds"] == 0
    assert account["open_interruption"] is False
    summary = api_client.get("/api/v1/interruptions/summary/", {"job": str(job.pk)}).json()
    assert summary["interruption_seconds"] == account["recorded_interruption_seconds"]
    assert summary["scheduled_non_production_seconds"] == 0
    time.sleep(1.2)
    again = api_client.get(f"/api/v1/jobs/{job.pk}/time/").json()
    assert again["production_elapsed_seconds"] == account["production_elapsed_seconds"]
    assert again["recorded_interruption_seconds"] == account["recorded_interruption_seconds"]
    assert again["net_productive_seconds"] == account["net_productive_seconds"]


@pytest.mark.django_db
def test_duplicate_pause_and_resume_do_not_add_an_interval(api_client, job, station, operator):
    login(api_client, operator)
    start = timezone.now() - timedelta(minutes=8)
    session = _start(api_client, job, station, start)
    pause_key = key()
    first = _pause(api_client, session, start + timedelta(minutes=1), pause_key)
    assert first.status_code == 201, first.content
    again = _pause(api_client, session, start + timedelta(minutes=1), pause_key)
    assert again.status_code == 200, again.content
    assert again["Idempotent-Replayed"] == "true"
    duplicate = _pause(api_client, session, start + timedelta(minutes=2))
    assert_error(duplicate, 409, "invalid_state")
    resume_key = key()
    resumed = start + timedelta(minutes=4)
    closing = _resume(api_client, session, resumed, resume_key)
    assert closing.status_code == 201, closing.content
    replay = _resume(api_client, session, resumed, resume_key)
    assert replay.status_code == 200, replay.content
    assert_error(_resume(api_client, session, resumed + timedelta(minutes=1)), 409, "invalid_state")
    assert PauseInterval.objects.count() == 1
    assert _one(api_client)["duration_seconds"] == 3 * 60


@pytest.mark.django_db(transaction=True)
def test_concurrent_pauses_leave_one_interruption(site, job, station, make_user):
    _roles()
    operator = make_user("pause-race", "operator")
    client = APIClient()
    login(client, operator)
    session = _start(client, job, station, timezone.now() - timedelta(minutes=2))
    moment = timezone.now() - timedelta(seconds=30)
    results = []

    def pause():
        close_old_connections()
        caller = APIClient()
        try:
            login(caller, operator)
            results.append(_pause(caller, session, moment))
        finally:
            connection.close()

    threads = [threading.Thread(target=pause) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
        assert not thread.is_alive()
    assert sorted(response.status_code for response in results) == [201, 409]
    assert PauseInterval.objects.filter(session_id=session).count() == 1


@pytest.mark.django_db(transaction=True)
def test_rebuild_and_a_dropped_connection_keep_the_interruption(
        api_client, job, station, operator):
    login(api_client, operator)
    start = timezone.now() - timedelta(minutes=6)
    session = _start(api_client, job, station, start)
    pausing = _pause(api_client, session, start + timedelta(minutes=1))
    _resume(api_client, session, start + timedelta(minutes=4))
    before = _one(api_client)
    connection.close()
    report = rebuild_projections()
    assert report.replayed >= 3
    assert report.trusted
    after = _one(api_client)
    assert after["id"] == before["id"]
    assert after["duration_seconds"] == before["duration_seconds"] == 3 * 60
    assert after["events"]["pause"] == _event(pausing, "JOB_PAUSED")["id"]


@pytest.mark.django_db
def test_reads_require_a_production_role_and_filters_reject_bad_input(
        api_client, job, station, operator, make_user, reasons):
    assert_error(api_client.get("/api/v1/interruptions/"), 401, "not_authenticated")
    _roles()
    reporter = make_user("reporter", "reporting")
    login(api_client, reporter)
    assert_error(api_client.get("/api/v1/interruptions/"), 403, "permission_denied")
    assert_error(api_client.get("/api/v1/interruptions/summary/"), 403, "permission_denied")
    login(api_client, operator)
    start = timezone.now() - timedelta(minutes=9)
    session = _start(api_client, job, station, start)
    pausing = _pause(api_client, session, start + timedelta(minutes=1))
    _reason(api_client, session, _event(pausing, "JOB_PAUSED")["id"], reasons["material"],
            start + timedelta(minutes=2))
    _resume(api_client, session, start + timedelta(minutes=4))
    window_from = start + timedelta(minutes=3)
    summary = api_client.get("/api/v1/interruptions/summary/", {
        "from": _stamp(window_from), "to": _stamp(start + timedelta(minutes=8)),
        "data_quality": "RECORDED",
    })
    assert summary.status_code == 200, summary.content
    # The pause runs from minute 1 to minute 4; the window starts at minute 3.
    assert summary.json()["interruption_seconds"] == 60
    listed = _one(api_client, **{"from": _stamp(window_from),
                                 "data_quality": "RECORDED"})
    assert listed["duration_seconds"] == 3 * 60
    assert_error(api_client.get("/api/v1/interruptions/", {"classification": "OEE"}),
                 400, "validation_error")
    assert_error(api_client.get("/api/v1/interruptions/", {"workstation": "not-an-id"}),
                 400, "validation_error")
    assert_error(api_client.get(f"/api/v1/jobs/{uuid.uuid4()}/time/"), 404, "not_found")
    assert_error(api_client.get(f"/api/v1/stations/{uuid.uuid4()}/time/"), 404, "not_found")
    assert post(api_client, "/api/v1/interruptions/", {}).status_code == 405
    catalogue = api_client.get("/api/v1/reason-codes/", {"kind": "PAUSE"}).json()
    listed_reason = next(row for row in catalogue["results"] if row["code"] == "P-MAT")
    assert listed_reason["description"] == "Waiting for material."
    assert listed_reason["category"] == "Example"
    assert "P-MTG" not in {row["code"] for row in catalogue["results"]}
