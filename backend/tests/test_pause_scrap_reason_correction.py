"""Retroactive pause coding and supervisor scrap/pause reason corrections."""

import pytest

from apps.core.errors import ApiError
from apps.events.models import EventType, ProductionEvent
from apps.jobs.actor import Actor
from apps.jobs.models import PauseInterval
from apps.jobs.services import record_quantity, start_job
from apps.masterdata.models import ReasonCode, Station
from apps.oee.operator import operator_panel
from apps.quality.services import correct_scrap_reason, record_disposition

from .test_production_api import assert_error, key, login, post


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-CORR", name="Correction bench")


@pytest.fixture
def pause_reason(site):
    return ReasonCode.objects.create(
        site=site, kind="PAUSE", code="P-CORR", name="Waiting for material",
        classification="UNPLANNED_DOWNTIME", operator_selectable=True)


@pytest.fixture
def operator(make_user):
    return make_user("op-correction", "operator")


@pytest.fixture
def supervisor(make_user):
    return make_user("sup-correction", "supervisor")


@pytest.fixture
def operator_actor(operator):
    return Actor(operator)


@pytest.fixture
def supervisor_actor(supervisor):
    return Actor(supervisor)


@pytest.mark.django_db
def test_operator_codes_closed_uncoded_pause_after_resume(
        api_client, operator, job, station, pause_reason):
    login(api_client, operator)
    start = post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": str(job.pk),
    }, idempotency_key=key())
    session = start.json()["session"]["id"]
    paused = post(
        api_client, "/api/v1/production/pause/", {"session": session}, idempotency_key=key())
    pause_event = next(
        event["id"] for event in paused.json()["events"] if event["event_type"] == "JOB_PAUSED")
    post(api_client, "/api/v1/production/resume/", {"session": session}, idempotency_key=key())

    coded = post(api_client, "/api/v1/production/pause-reason/", {
        "session": session,
        "pause_event": pause_event,
        "reason": str(pause_reason.pk),
    }, idempotency_key=key())
    assert coded.status_code == 201, coded.content

    panel = operator_panel(job_id=job.id, station_id=station.id, scope="run")
    uncoded = [row for row in panel["bars"]["pareto"]["downtime_by_reason"] if row["uncoded"]]
    assert not uncoded


@pytest.mark.django_db
def test_operator_cannot_overwrite_pause_reason(
        api_client, operator, job, station, pause_reason, site):
    other = ReasonCode.objects.create(
        site=site, kind="PAUSE", code="P-ALT", name="Alternate", description="Alt.",
        category="Example", classification="UNPLANNED_DOWNTIME", operator_selectable=True)
    login(api_client, operator)
    start = post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": str(job.pk),
    }, idempotency_key=key())
    session = start.json()["session"]["id"]
    paused = post(
        api_client, "/api/v1/production/pause/", {"session": session}, idempotency_key=key())
    pause_event = next(
        event["id"] for event in paused.json()["events"] if event["event_type"] == "JOB_PAUSED")
    post(api_client, "/api/v1/production/pause-reason/", {
        "session": session,
        "pause_event": pause_event,
        "reason": str(pause_reason.pk),
    }, idempotency_key=key())

    blocked = post(api_client, "/api/v1/production/pause-reason/", {
        "session": session,
        "pause_event": pause_event,
        "reason": str(other.pk),
    }, idempotency_key=key())
    assert_error(blocked, "reason_already_set", 403)


@pytest.mark.django_db
def test_supervisor_corrects_pause_reason_and_audits_payload(
        api_client, supervisor, job, station, pause_reason, site):
    other = ReasonCode.objects.create(
        site=site, kind="PAUSE", code="P-SUP", name="Supervisor pick", description="Sup.",
        category="Example", classification="UNPLANNED_DOWNTIME", operator_selectable=True)
    login(api_client, supervisor)
    start = post(api_client, "/api/v1/production/start/", {
        "station": str(station.pk), "job": str(job.pk),
    }, idempotency_key=key())
    session = start.json()["session"]["id"]
    paused = post(
        api_client, "/api/v1/production/pause/", {"session": session}, idempotency_key=key())
    pause_event = next(
        event["id"] for event in paused.json()["events"] if event["event_type"] == "JOB_PAUSED")
    post(api_client, "/api/v1/production/pause-reason/", {
        "session": session,
        "pause_event": pause_event,
        "reason": str(pause_reason.pk),
    }, idempotency_key=key())

    corrected = post(api_client, "/api/v1/production/pause-reason/", {
        "session": session,
        "pause_event": pause_event,
        "reason": str(other.pk),
    }, idempotency_key=key())
    assert corrected.status_code == 201, corrected.content
    audit = next(
        event for event in corrected.json()["events"]
        if event["event_type"] == "PAUSE_REASON_SET")
    assert audit["reason"] == str(other.pk)
    assert ProductionEvent.objects.get(pk=audit["id"]).payload.get("correction") is True
    assert ProductionEvent.objects.get(pk=audit["id"]).payload.get("previous_reason_id") == str(
        pause_reason.pk)
    pause = PauseInterval.objects.get(pause_event_id=pause_event)
    assert pause.reason_id == other.pk


@pytest.mark.django_db
def test_operator_scrap_reason_correction_forbidden(
        job, station, site, operator_actor, supervisor_actor):
    scrap = ReasonCode.objects.create(
        site=site, kind="SCRAP", code="DMG2", name="Damaged", description="Damaged.",
        category="Material", operator_selectable=True,
        applies_to=["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    alt = ReasonCode.objects.create(
        site=site, kind="SCRAP", code="MAT2", name="Material", description="Material.",
        category="Material", operator_selectable=True,
        applies_to=["FIRST_PASS_SCRAP", "REWORK_SCRAP"])

    started = start_job(actor=supervisor_actor, idempotency_key=key(), job_id=job.pk,
                        station_id=station.pk)
    record_quantity(actor=supervisor_actor, idempotency_key=key(),
                    session_id=started.session.pk, method="ADDITIONAL", value=3)
    scrap_result = record_disposition(
        command="scrap", actor=supervisor_actor, idempotency_key=key(),
        job_id=job.pk, station_id=station.pk, quantity=1, reason_id=scrap.pk)
    event_id = scrap_result.events[0].pk

    with pytest.raises(ApiError) as denied:
        correct_scrap_reason(
            actor=operator_actor, idempotency_key=key(), job_id=job.pk,
            event_id=event_id, reason_id=alt.pk)
    assert denied.value.status_code == 403

    body = correct_scrap_reason(
        actor=supervisor_actor, idempotency_key=key(), job_id=job.pk,
        event_id=event_id, reason_id=alt.pk)
    assert body["corrected"] is True
    audit = ProductionEvent.objects.get(pk=body["audit_event"])
    assert audit.event_type == EventType.EVENT_CORRECTED
    assert audit.payload["previous_reason_id"] == str(scrap.pk)
    assert audit.payload["new_reason_id"] == str(alt.pk)
    assert ProductionEvent.objects.get(pk=event_id).reason_id == alt.pk
