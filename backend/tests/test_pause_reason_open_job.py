"""A completed stop stays codeable while its job is open, whatever closed its session."""

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.core.errors import ApiError
from apps.jobs.actor import Actor
from apps.jobs.models import PauseInterval, ProductionJob, ProductionSession
from apps.jobs.services import (
    complete_job,
    pause_job,
    resume_job,
    set_pause_reason,
    start_job,
    suspend_job,
)
from apps.masterdata.models import ReasonCode, Station

from .test_production_api import assert_error, login, post
from .test_production_api import key as http_key


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-OPEN", name="Open-job bench")


@pytest.fixture
def other_job(job):
    return ProductionJob.objects.create(
        site=job.site, job_number="J2", product=job.product, operation=job.operation,
        cell=job.cell, quantity_mode="BATCH", planned_quantity=5)


@pytest.fixture
def pause_reason(site):
    return ReasonCode.objects.create(
        site=site, kind="PAUSE", code="P-OPEN", name="Waiting for instructions",
        classification="UNPLANNED_DOWNTIME", operator_selectable=True)


@pytest.fixture
def suspend_reason(site):
    return ReasonCode.objects.create(
        site=site, kind="SUSPEND", code="S-OPEN", name="Awaiting components",
        classification="", operator_selectable=True)


@pytest.fixture
def operator_actor(make_user):
    return Actor(make_user("op-open", "operator"))


def _key():
    return str(uuid.uuid4())


def _stopped_session(actor, job, station, other_job):
    """Run the job, stop it, resume it, then leave by starting another job here."""
    started = start_job(actor=actor, idempotency_key=_key(), job_id=job.pk,
                        station_id=station.pk)
    session_id = started.session.pk
    pause = pause_job(actor=actor, idempotency_key=_key(), session_id=session_id)
    pause_event = next(event.id for event in pause.events if event.event_type == "JOB_PAUSED")
    resume_job(actor=actor, idempotency_key=_key(), session_id=session_id)
    # Starting another job at the workstation suspends this job's session with SWITCH.
    start_job(actor=actor, idempotency_key=_key(), job_id=other_job.pk,
              station_id=station.pk)
    return session_id, pause_event


@pytest.mark.django_db
def test_reason_for_a_stop_in_an_ended_session_of_a_suspended_job(
        operator_actor, job, other_job, station, pause_reason):
    session_id, pause_event = _stopped_session(operator_actor, job, station, other_job)
    session = ProductionSession.objects.get(pk=session_id)
    assert session.state == "ENDED"
    job.refresh_from_db()
    assert job.state.status == "SUSPENDED"

    set_pause_reason(actor=operator_actor, idempotency_key=_key(), session_id=session_id,
                     pause_event_id=pause_event, reason_id=pause_reason.pk)

    pause = PauseInterval.objects.get(pause_event_id=pause_event)
    assert pause.reason_id == pause_reason.pk
    assert pause.classification_status == "OPERATOR_RECORDED"


@pytest.mark.django_db
def test_reason_for_a_stop_in_an_ended_session_of_a_running_job(
        operator_actor, job, station, pause_reason, suspend_reason):
    """The job was suspended and started again: the old stop stays codeable."""
    started = start_job(actor=operator_actor, idempotency_key=_key(), job_id=job.pk,
                        station_id=station.pk)
    session_id = started.session.pk
    pause = pause_job(actor=operator_actor, idempotency_key=_key(), session_id=session_id)
    pause_event = next(event.id for event in pause.events if event.event_type == "JOB_PAUSED")
    resume_job(actor=operator_actor, idempotency_key=_key(), session_id=session_id)
    suspend_job(actor=operator_actor, idempotency_key=_key(), session_id=session_id,
                reason_id=suspend_reason.pk)
    restarted = start_job(actor=operator_actor, idempotency_key=_key(), job_id=job.pk,
                          station_id=station.pk)
    assert restarted.session.pk != session_id
    job.refresh_from_db()
    assert job.state.status == "IN_PROGRESS"
    assert ProductionSession.objects.get(pk=session_id).state == "ENDED"

    set_pause_reason(actor=operator_actor, idempotency_key=_key(), session_id=session_id,
                     pause_event_id=pause_event, reason_id=pause_reason.pk)

    assert PauseInterval.objects.get(pause_event_id=pause_event).reason_id == pause_reason.pk
    # Coding an older stop does not disturb the job's current session.
    job.refresh_from_db()
    assert job.state.current_session_id == restarted.session.pk


@pytest.mark.django_db
def test_reason_for_a_stop_on_a_completed_job_is_still_refused(
        operator_actor, job, station, pause_reason):
    started = start_job(actor=operator_actor, idempotency_key=_key(), job_id=job.pk,
                        station_id=station.pk)
    session_id = started.session.pk
    pause = pause_job(actor=operator_actor, idempotency_key=_key(), session_id=session_id)
    pause_event = next(event.id for event in pause.events if event.event_type == "JOB_PAUSED")
    resume_job(actor=operator_actor, idempotency_key=_key(), session_id=session_id)
    complete_job(actor=operator_actor, idempotency_key=_key(), session_id=session_id,
                 final_quantity=("ADDITIONAL", job.planned_quantity))

    with pytest.raises(ApiError) as refused:
        set_pause_reason(actor=operator_actor, idempotency_key=_key(), session_id=session_id,
                         pause_event_id=pause_event, reason_id=pause_reason.pk)
    assert refused.value.get_codes() == "job_completed"
    assert PauseInterval.objects.get(pause_event_id=pause_event).reason_id is None


@pytest.mark.django_db
def test_operator_codes_the_demo_stop_over_http_after_production_resumed(
        api_client, make_user, job, station, pause_reason):
    """The reported demo case: stop, resume, then Code the stop while the job runs."""
    operator = make_user("op-demo", "operator")
    login(api_client, operator)
    # A 3-minute stop that already finished, as the operator reported it.
    started_at = timezone.now() - timedelta(minutes=10)
    paused_at = started_at + timedelta(minutes=1)
    resumed_at = paused_at + timedelta(minutes=3)
    start = post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": str(job.pk),
        "occurred_at": started_at.isoformat(),
    }, idempotency_key=http_key())
    session = start.json()["session"]["id"]
    paused = post(api_client, "/api/v1/production/pause/", {
        "session": session, "occurred_at": paused_at.isoformat(),
    }, idempotency_key=http_key())
    pause_event = next(event["id"] for event in paused.json()["events"]
                       if event["event_type"] == "JOB_PAUSED")
    post(api_client, "/api/v1/production/resume/", {
        "session": session, "occurred_at": resumed_at.isoformat(),
    }, idempotency_key=http_key())

    # The job is still running, so the uncoded stop the Pareto card offers must save.
    panel = api_client.get(
        f"/api/v1/oee/operator-panel/?job={job.pk}&workstation={station.pk}&scope=run")
    uncoded = next(row for row in panel.json()["bars"]["pareto"]["uncoded_pauses"]
                   if row["pause_event_id"] == pause_event)
    assert uncoded["session_id"] == session

    coded = post(api_client, "/api/v1/production/pause-reason/", {
        "session": uncoded["session_id"],
        "pause_event": uncoded["pause_event_id"],
        "reason": str(pause_reason.pk),
    }, idempotency_key=http_key())
    assert coded.status_code == 201, coded.content

    after = api_client.get(
        f"/api/v1/oee/operator-panel/?job={job.pk}&workstation={station.pk}&scope=run").json()
    assert not [row for row in after["bars"]["pareto"]["downtime_by_reason"] if row["uncoded"]]


@pytest.mark.django_db
def test_closed_job_still_reports_the_refusal_the_operator_screen_shows(
        api_client, make_user, job, station, pause_reason):
    """A genuinely finished job keeps refusing, with the message the dialog renders."""
    operator = make_user("op-demo2", "operator")
    login(api_client, operator)
    start = post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": str(job.pk),
    }, idempotency_key=http_key())
    session = start.json()["session"]["id"]
    paused = post(api_client, "/api/v1/production/pause/", {"session": session},
                  idempotency_key=http_key())
    pause_event = next(event["id"] for event in paused.json()["events"]
                       if event["event_type"] == "JOB_PAUSED")
    post(api_client, "/api/v1/production/resume/", {"session": session},
         idempotency_key=http_key())
    post(api_client, "/api/v1/production/complete/", {
        "session": session,
        "final_quantity": {"method": "ADDITIONAL", "value": job.planned_quantity},
    }, idempotency_key=http_key())

    refused = post(api_client, "/api/v1/production/pause-reason/", {
        "session": session, "pause_event": pause_event, "reason": str(pause_reason.pk),
    }, idempotency_key=http_key())
    assert_error(refused, 409, "job_completed")
    # The dialog shows error.message verbatim, so it must stay operator-readable.
    assert refused.json()["error"]["message"] == "This job is already completed."
