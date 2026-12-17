"""Rework-time markers and Target Learning capture.

A quantity confirmation closes one window. A pause or a completed session with
no new quantity does not. Ten valid observations propose a standard and
automatically activate the first version. Later recalibration stays on manual
supervisor approval.
"""

import json
import uuid
from datetime import UTC, datetime, time, timedelta

import pytest
from django.utils import timezone

from apps.calendar.models import Shift
from apps.events.models import ProductionEvent
from apps.events.services import rebuild_projections
from apps.jobs.actor import Actor
from apps.jobs.models import JobState, ProductionJob
from apps.jobs.services import complete_job, pause_job, record_quantity, resume_job, start_job
from apps.masterdata.models import AssemblyCell, ProductFamily, Station
from apps.participation.models import ParticipationInterval
from apps.quality.models import JobQuality
from apps.standards.models import (
    CycleTimeObservation,
    ProposedStandard,
    ReworkInterval,
    StandardVersion,
)
from apps.standards.reads import job_status, review_board
from apps.standards.services import approve_proposal, end_rework_time, start_rework_time
from apps.standards.validity import valid_count
from engines import learning as learning_engine

from .test_production_api import login, post

DAY = [1, 2, 3, 4, 5, 6, 7]


def key():
    return uuid.uuid4().hex


def assert_no_rates(payload):
    text = json.dumps(payload).lower()
    assert "oee" not in text
    assert "performance" not in text
    assert "availability" not in text


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-A", name="Bench")


@pytest.fixture
def actor(make_user):
    return Actor(make_user("learn-op", "operator"))


@pytest.fixture
def reviewer(make_user):
    return Actor(make_user("learn-sup", "supervisor"))


def _plan(job, quantity=50):
    job.planned_quantity = quantity
    job.save(update_fields=["planned_quantity"])


def _staff(job, user, station, start):
    shift = Shift.objects.create(
        site=job.site, name=f"Shift {key()[:6]}", local_start=time(0, 0), local_end=time(0, 0),
        effective_from=datetime(2026, 1, 1, tzinfo=UTC).date(), working_days=DAY)
    return ParticipationInterval.objects.create(
        operator=user, scheduled_shift=shift, started_at=start, workstation=station,
        job=job, data_quality="CONFIRMED")


def _begin(actor, job, station, start, now):
    result = start_job(
        actor=actor, idempotency_key=key(), job_id=job.id, station_id=station.id,
        occurred_at=start, now=now)
    return result.session


def _quantity(actor, session, value, at, now):
    return record_quantity(
        actor=actor, idempotency_key=key(), session_id=session.id,
        method="ADDITIONAL", value=value, occurred_at=at, now=now)


def _calendar(site):
    from apps.calendar.models import CalendarAssignment
    shift = Shift.objects.create(
        site=site, name="Days", local_start=time(0, 0), local_end=time(0, 0),
        effective_from=datetime(2026, 1, 1, tzinfo=UTC).date(), working_days=DAY)
    CalendarAssignment.objects.create(
        site=site, name="Days", shift=shift, effective_from=shift.effective_from)
    return shift


@pytest.mark.django_db
def test_a_quantity_without_participation_is_not_counted(job, station, actor):
    now = timezone.now()
    start = now - timedelta(seconds=90)
    session = _begin(actor, job, station, start, now)
    _quantity(actor, session, 1, start + timedelta(seconds=40), now)
    row = CycleTimeObservation.objects.get()
    assert row.staffing_arrangement == "UNSTAFFED"
    assert "staffing_unknown" in row.flags
    assert row.engine_valid is False
    status = job_status(job)
    assert status["valid_observations"] == 0
    assert status.get("excluded_observations", 0) >= 1
    assert "staffing_unknown" in status.get("latest_exclusion_flags", [])


@pytest.mark.django_db
def test_a_joined_shift_makes_the_observation_count(job, station, actor):
    """The operator starts the shift, starts the job, then the join arrives.

    The join is a few seconds after the session. Staffing is still known, so
    the learning count can move.
    """
    from apps.participation.services import join_job, start_shift, suggest_shift

    now = timezone.now()
    shift_at = now - timedelta(seconds=180)
    session_at = shift_at + timedelta(seconds=20)
    join_at = session_at + timedelta(seconds=8)
    quantity_at = session_at + timedelta(seconds=80)
    _calendar(job.site)
    _plan(job, 10)
    suggested = suggest_shift(workstation=station, at=shift_at)
    assert suggested["status"] == "ok"
    assert suggested["shift"]["name"] == "Days"
    start_shift(
        operator=actor.user, workstation=station, shift_id=suggested["shift"]["id"], at=shift_at)
    session = _begin(actor, job, station, session_at, now)
    joined = join_job(operator=actor.user, job=job, workstation=station, at=join_at)
    assert joined.started_at == session.started_at
    assert joined.job_id == job.id
    _quantity(actor, session, 1, quantity_at, now)
    row = CycleTimeObservation.objects.get()
    assert row.staffing_arrangement == "ONE"
    assert row.operator_count == 1
    assert row.productive_seconds == 80
    assert "staffing_unknown" not in row.flags
    assert "mixed_staffing" not in row.flags
    assert row.engine_valid is True
    status = job_status(job)
    assert status["learning_mode"] is True
    assert status["valid_observations"] == 1
    assert status["staffing_arrangement"] == "ONE"
    assert status["min_observations"] == 10
    assert_no_rates(status)


@pytest.mark.django_db
def test_supervisor_shift_and_join_before_quantity_counts_learning(job, station, make_user):
    """Supervisors/admins must be on shift and on the job for observations to count."""
    from apps.participation.services import join_job, start_shift, suggest_shift

    supervisor = Actor(make_user("learn-admin", "administrator"))
    now = timezone.now()
    shift_at = now - timedelta(seconds=200)
    session_at = shift_at + timedelta(seconds=30)
    quantity_at = session_at + timedelta(seconds=90)
    _calendar(job.site)
    _plan(job, 10)
    suggested = suggest_shift(workstation=station, at=shift_at)
    start_shift(
        operator=supervisor.user, workstation=station, shift_id=suggested["shift"]["id"],
        at=shift_at)
    session = _begin(supervisor, job, station, session_at, now)
    join_job(
        operator=supervisor.user, job=job, workstation=station,
        at=session_at + timedelta(seconds=5))
    _quantity(supervisor, session, 1, quantity_at, now)
    row = CycleTimeObservation.objects.get()
    assert row.staffing_arrangement == "ONE"
    assert row.engine_valid is True
    assert job_status(job)["valid_observations"] == 1


@pytest.mark.django_db
def test_pause_and_completion_without_quantity_store_no_observation(job, station, actor):
    now = timezone.now()
    start = now - timedelta(seconds=180)
    session = _begin(actor, job, station, start, now)
    pause_job(actor=actor, idempotency_key=key(), session_id=session.id,
              occurred_at=start + timedelta(seconds=30), now=now)
    assert CycleTimeObservation.objects.count() == 0
    resume_job(actor=actor, idempotency_key=key(), session_id=session.id,
               occurred_at=start + timedelta(seconds=40), now=now)
    _quantity(actor, session, 1, start + timedelta(seconds=70), now)
    assert CycleTimeObservation.objects.count() == 1
    complete_job(
        actor=actor, idempotency_key=key(), session_id=session.id,
        short_close_reason="Stopped", occurred_at=start + timedelta(seconds=80), now=now)
    assert CycleTimeObservation.objects.count() == 1
    assert ProductionEvent.objects.filter(event_type="JOB_COMPLETED").exists()


@pytest.mark.django_db
def test_one_confirmation_of_twenty_is_one_observation(job, station, actor):
    now = timezone.now()
    start = now - timedelta(seconds=120)
    _plan(job, 20)
    family = ProductFamily.objects.create(site=job.site, code="FAM", name="Family")
    job.product.family = family
    job.product.save(update_fields=["family"])
    _staff(job, actor.user, station, start)
    session = _begin(actor, job, station, start, now)
    _quantity(actor, session, 20, start + timedelta(seconds=60), now)
    rows = list(CycleTimeObservation.objects.all())
    assert len(rows) == 1
    row = rows[0]
    assert row.completed_quantity == 20
    assert row.weight == 1
    assert row.productive_seconds == 60
    assert row.product_id == job.product_id
    assert row.family_id == family.id
    assert row.operation_id == job.operation_id
    assert row.station_id == station.id
    assert row.cell_id == job.cell_id
    assert row.staffing_arrangement == "ONE"
    assert row.engine_valid is True
    assert "no_calendar_exclusion" in row.flags
    status = job_status(job)
    assert status["learning_mode"] is True
    assert status["valid_observations"] == 1
    assert status["min_observations"] == 10
    assert_no_rates(status)


@pytest.mark.django_db
def test_two_confirmations_do_not_share_a_second(job, station, actor):
    now = timezone.now()
    start = now - timedelta(seconds=200)
    _plan(job)
    _staff(job, actor.user, station, start)
    session = _begin(actor, job, station, start, now)
    _quantity(actor, session, 1, start + timedelta(seconds=60), now)
    pause_job(actor=actor, idempotency_key=key(), session_id=session.id,
              occurred_at=start + timedelta(seconds=80), now=now)
    resume_job(actor=actor, idempotency_key=key(), session_id=session.id,
               occurred_at=start + timedelta(seconds=100), now=now)
    _quantity(actor, session, 1, start + timedelta(seconds=160), now)
    rows = list(CycleTimeObservation.objects.order_by("occurred_at"))
    assert len(rows) == 2
    assert rows[0].window_ended_at == rows[1].window_started_at
    assert rows[0].productive_seconds == 60
    assert rows[1].productive_seconds == 80
    assert rows[0].productive_seconds + rows[1].productive_seconds == 140
    assert sum(row.excluded_pause_seconds for row in rows) == 20


@pytest.mark.django_db
def test_rework_time_changes_neither_processed_quantity_nor_quality(job, station, actor):
    now = timezone.now()
    start = now - timedelta(seconds=180)
    _plan(job)
    _staff(job, actor.user, station, start)
    session = _begin(actor, job, station, start, now)
    before = JobState.objects.get(job=job).processed_total
    start_rework_time(
        actor=actor, idempotency_key=key(), session_id=session.id,
        occurred_at=start + timedelta(seconds=10), now=now)
    end_rework_time(
        actor=actor, idempotency_key=key(), session_id=session.id,
        occurred_at=start + timedelta(seconds=25), now=now)
    assert JobState.objects.get(job=job).processed_total == before
    quality = JobQuality.objects.filter(job=job).first()
    assert quality is None or quality.rework_required == 0
    marker = ProductionEvent.objects.get(event_type="REWORK_TIME_STARTED")
    assert marker.session_id is None
    assert marker.payload["session_id"] == str(session.id)
    _quantity(actor, session, 4, start + timedelta(seconds=60), now)
    row = CycleTimeObservation.objects.get()
    assert row.productive_seconds == 45
    assert row.excluded_rework_seconds == 15
    assert "contains_rework_time" in row.flags
    assert row.engine_valid is False
    assert JobState.objects.get(job=job).processed_total == 4
    quality = JobQuality.objects.get(job=job)
    assert quality.processed_total == 4
    assert quality.rework_required == 0
    assert quality.first_pass_scrap == 0


@pytest.mark.django_db
def test_a_missing_area_is_not_taken_from_the_workstation(site, job, station, actor):
    now = timezone.now()
    start = now - timedelta(seconds=90)
    other = AssemblyCell.objects.create(site=site, code="C2", name="Other")
    station.cell = other
    station.save(update_fields=["cell"])
    job.cell = None
    job.save(update_fields=["cell"])
    _staff(job, actor.user, station, start)
    session = _begin(actor, job, station, start, now)
    _quantity(actor, session, 1, start + timedelta(seconds=30), now)
    row = CycleTimeObservation.objects.get()
    assert row.cell_id is None
    assert row.station_id == station.id


@pytest.mark.django_db
def test_an_outlier_is_kept(job, station, actor):
    now = timezone.now()
    start = now - timedelta(seconds=30)
    _plan(job)
    _staff(job, actor.user, station, start)
    session = _begin(actor, job, station, start, now)
    for second in (1, 2, 3, 4):
        _quantity(actor, session, 1, start + timedelta(seconds=second), now)
    _quantity(actor, session, 1, start + timedelta(seconds=9), now)
    rows = list(CycleTimeObservation.objects.order_by("occurred_at"))
    assert len(rows) == 5
    assert rows[-1].cycle_milliseconds == 5000
    assert "outlier_slow" in rows[-1].flags
    assert rows[-1].engine_valid is False
    assert CycleTimeObservation.objects.filter(engine_valid=True).count() == 4


@pytest.mark.django_db
def test_observations_before_ten_stay_in_learning_mode(job, station, actor):
    now = timezone.now()
    start = now - timedelta(seconds=600)
    _plan(job)
    _staff(job, actor.user, station, start)
    session = _begin(actor, job, station, start, now)
    for index in range(9):
        _quantity(actor, session, 1, start + timedelta(seconds=60 * (index + 1)), now)
    assert CycleTimeObservation.objects.filter(engine_valid=True).count() == 9
    assert ProposedStandard.objects.filter(status=ProposedStandard.Status.PROPOSED).count() == 0
    assert StandardVersion.objects.count() == 0
    status = job_status(job)
    assert status["learning_mode"] is True
    assert status["valid_observations"] == 9
    assert_no_rates(status)


@pytest.mark.django_db
def test_ten_observations_auto_activate_standard_and_oee(job, station, actor, reviewer):
    now = timezone.now()
    start = now - timedelta(seconds=700)
    _plan(job)
    _staff(job, actor.user, station, start)
    session = _begin(actor, job, station, start, now)
    for index in range(10):
        _quantity(actor, session, 1, start + timedelta(seconds=60 * (index + 1)), now)
    assert CycleTimeObservation.objects.filter(engine_valid=True).count() == 10
    assert ProposedStandard.objects.filter(status=ProposedStandard.Status.PROPOSED).count() == 0
    assert StandardVersion.objects.count() == 1
    status = job_status(job)
    assert status["learning_mode"] is False
    assert status["valid_observations"] == 10
    version = StandardVersion.objects.get()
    assert version.version_number == 1
    assert version.policy == "AUTO"
    assert version.cycle_milliseconds == learning_engine.rolling_milliseconds(
        [row.cycle_milliseconds for row in CycleTimeObservation.objects.order_by("occurred_at")],
        sample_size=20, statistic="median")
    first_value = version.cycle_milliseconds
    assert version.proposal.status == ProposedStandard.Status.SUPERSEDED
    later = timezone.now()
    _quantity(actor, session, 1, later, later)
    assert ProposedStandard.objects.filter(status=ProposedStandard.Status.PROPOSED).count() == 1
    second, _created = approve_proposal(
        actor=reviewer, idempotency_key=key(),
        proposal_id=ProposedStandard.objects.get(status=ProposedStandard.Status.PROPOSED).id)
    assert _created is True
    assert second.policy == "MANUAL"
    assert second.version_number == 2
    version.refresh_from_db()
    assert version.cycle_milliseconds == first_value
    other = AssemblyCell.objects.create(site=job.site, code="C9", name="Other area")
    elsewhere = ProductionJob.objects.create(
        site=job.site, job_number="J-OTHER", product=job.product, operation=job.operation,
        cell=other, quantity_mode="BATCH", planned_quantity=5)
    assert job_status(elsewhere)["learning_mode"] is True
    board = review_board()
    assert_no_rates(board)
    assert any(row["approved_version"] == 2 for row in board["standards"])
    assert any(row["rolling_cycle_seconds"] for row in board["standards"])


@pytest.mark.django_db
def test_mid_job_auto_activation_makes_job_run_performance_available(job, station, actor):
    """The tenth valid observation can land while earlier units are still on the job."""
    from apps.oee.assemble import job_run

    now = timezone.now()
    start = now - timedelta(seconds=700)
    _calendar(job.site)
    _plan(job, 25)
    _staff(job, actor.user, station, start)
    session = _begin(actor, job, station, start, now)
    first_quantity_at = start + timedelta(seconds=60)
    for index in range(10):
        _quantity(actor, session, 1, start + timedelta(seconds=60 * (index + 1)), now)
    version = StandardVersion.objects.get()
    assert version.version_number == 1
    assert version.policy == "AUTO"
    assert version.effective_from <= first_quantity_at
    report = job_run(job.id)
    assert report["performance"]["available"] is True
    assert report["performance"]["reason"] is None
    assert report["oee"]["available"] is True
    assert report["oee"]["reason"] is None


@pytest.mark.django_db
def test_manual_recalibration_effective_from_is_forward_only(job, station, actor, reviewer):
    from apps.oee.assemble import job_run

    now = timezone.now()
    start = now - timedelta(seconds=700)
    _calendar(job.site)
    _plan(job, 25)
    _staff(job, actor.user, station, start)
    session = _begin(actor, job, station, start, now)
    for index in range(10):
        _quantity(actor, session, 1, start + timedelta(seconds=60 * (index + 1)), now)
    first = StandardVersion.objects.get()
    first_effective = first.effective_from
    _quantity(
        actor, session, 1, first.approved_at + timedelta(seconds=1), timezone.now())
    before_manual = timezone.now()
    second, created = approve_proposal(
        actor=reviewer, idempotency_key=key(),
        proposal_id=ProposedStandard.objects.get(status=ProposedStandard.Status.PROPOSED).id)
    assert created is True
    assert second.version_number == 2
    assert second.policy == "MANUAL"
    assert second.effective_from >= before_manual
    assert second.effective_from > first.approved_at
    assert first_effective < first.approved_at
    report = job_run(job.id)
    assert report["performance"]["available"] is True
    assert report["performance"]["coverage"] == {"numerator": 11, "denominator": 11}


@pytest.mark.django_db
def test_auto_activation_is_idempotent_after_ten(job, station, actor):
    now = timezone.now()
    start = now - timedelta(seconds=800)
    _plan(job)
    _staff(job, actor.user, station, start)
    session = _begin(actor, job, station, start, now)
    for index in range(12):
        _quantity(actor, session, 1, start + timedelta(seconds=60 * (index + 1)), now)
    assert StandardVersion.objects.filter(version_number=1).count() == 1
    report = rebuild_projections()
    assert report.trusted is True
    assert StandardVersion.objects.filter(version_number=1).count() == 1
    assert job_status(job)["learning_mode"] is False


@pytest.mark.django_db
def test_rebuild_keeps_observation_ids_and_does_not_approve(job, station, actor):
    now = timezone.now()
    start = now - timedelta(seconds=90)
    _staff(job, actor.user, station, start)
    session = _begin(actor, job, station, start, now)
    start_rework_time(
        actor=actor, idempotency_key=key(), session_id=session.id,
        occurred_at=start + timedelta(seconds=5), now=now)
    end_rework_time(
        actor=actor, idempotency_key=key(), session_id=session.id,
        occurred_at=start + timedelta(seconds=10), now=now)
    _quantity(actor, session, 2, start + timedelta(seconds=40), now)
    before = list(CycleTimeObservation.objects.order_by("slice_index").values_list("id", flat=True))
    report = rebuild_projections()
    assert report.trusted is True
    after = list(CycleTimeObservation.objects.order_by("slice_index").values_list("id", flat=True))
    assert after == before
    assert ReworkInterval.objects.filter(ended_at__isnull=False).count() == 1
    assert StandardVersion.objects.count() == 0


@pytest.mark.django_db
def test_learning_api_is_for_production_users_and_approval_is_manual(
        job, station, actor, reviewer, make_user, api_client):
    now = timezone.now()
    start = now - timedelta(seconds=60)
    session = _begin(actor, job, station, start, now)
    login(api_client, actor.user)
    idem = key()
    started = post(
        api_client, "/api/v1/learning/rework-time/start/", {"session": str(session.id)}, idem)
    assert started.status_code == 201
    assert started.json()["rework_time"]["ended_at"] is None
    replay = post(
        api_client, "/api/v1/learning/rework-time/start/", {"session": str(session.id)}, idem)
    assert replay.status_code == 200
    assert replay["Idempotent-Replayed"] == "true"
    ended = post(api_client, "/api/v1/learning/rework-time/end/", {"session": str(session.id)})
    assert ended.status_code == 201
    reporting = make_user("learn-report", "reporting")
    login(api_client, reporting)
    refused = api_client.get(f"/api/v1/learning/jobs/{job.id}/")
    assert refused.status_code == 403
    login(api_client, actor.user)
    status = api_client.get(f"/api/v1/learning/jobs/{job.id}/")
    assert status.status_code == 200
    assert status.json()["learning_mode"] is True
    assert status.json()["open_rework"] is False
    assert_no_rates(status.json())
    login(api_client, reviewer.user)
    board = api_client.get("/api/v1/learning/review/")
    assert board.status_code == 200
    assert_no_rates(board.json())
    login(api_client, actor.user)
    denied = post(api_client, f"/api/v1/learning/proposals/{uuid.uuid4()}/approve/", {})
    assert denied.status_code == 403


@pytest.mark.django_db
def test_an_approved_target_survives_a_handover_to_another_admin(
        job, station, make_user):
    """A target is learned once. It belongs to product, operation, and area.

    Admin A establishes it. Admin B signs in, claims the same shift, and joins
    the job. Admin A comes back. The approved target keeps applying throughout,
    and B's output is recorded as production rather than as a new target.
    """
    from apps.oee.assemble import job_run
    from apps.participation.services import join_job, start_shift, suggest_shift

    now = timezone.now()
    shift_at = now - timedelta(seconds=1500)
    _calendar(job.site)
    _plan(job, 25)
    admin_a = Actor(make_user("learn-admin-a", "administrator"))
    admin_b = Actor(make_user("learn-admin-b", "administrator"))
    suggested = suggest_shift(workstation=station, at=shift_at)
    assert suggested["status"] == "ok"
    shift_id = suggested["shift"]["id"]

    start_shift(operator=admin_a.user, workstation=station, shift_id=shift_id, at=shift_at)
    session_at = shift_at + timedelta(seconds=20)
    session = _begin(admin_a, job, station, session_at, now)
    join_job(operator=admin_a.user, job=job, workstation=station,
             at=session_at + timedelta(seconds=5))
    for index in range(10):
        _quantity(admin_a, session, 1, shift_at + timedelta(seconds=60 * (index + 1)), now)
    version = StandardVersion.objects.get()
    assert version.policy == "AUTO"
    assert job_status(job)["learning_mode"] is False
    assert job_run(job.id)["performance"]["available"] is True

    # B claims the same shift at the same workstation and joins the job, so two
    # admins are on the job and the staffing label changes from ONE to TWO_OR_MORE.
    claim_at = shift_at + timedelta(seconds=660)
    start_shift(operator=admin_b.user, workstation=station, shift_id=shift_id, at=claim_at)
    join_job(operator=admin_b.user, job=job, workstation=station, at=claim_at)
    during = job_status(job)
    assert during["staffing_arrangement"] == "TWO_OR_MORE"
    assert during["learning_mode"] is False

    # B records output. It counts as production against the approved target.
    _quantity(admin_b, session, 1, claim_at + timedelta(seconds=60), now)
    after_b = job_run(job.id)
    assert after_b["performance"]["available"] is True
    assert after_b["performance"]["reason"] is None
    assert after_b["oee"]["available"] is True

    # A comes back. Nothing was reset, and only one target exists for the scope.
    assert job_status(job)["learning_mode"] is False
    assert StandardVersion.objects.filter(version_number=1).count() == 1
    assert StandardVersion.objects.count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize("handover", [False, True], ids=["overlap", "handover"])
def test_the_tenth_confirmation_activates_one_target_across_crew_changes(
        job, station, make_user, actor, handover):
    from apps.oee.assemble import job_run
    from apps.participation.services import join_job, leave_job, start_shift, suggest_shift

    now = timezone.now()
    start = now - timedelta(seconds=900)
    _calendar(job.site)
    _plan(job, 30)
    other = make_user("learn-other-operator", "operator")
    shift_id = suggest_shift(workstation=station, at=start)["shift"]["id"]
    start_shift(operator=actor.user, workstation=station, shift_id=shift_id, at=start)
    session = _begin(actor, job, station, start, now)
    join_job(operator=actor.user, job=job, workstation=station, at=start)
    for index in range(1, 10):
        _quantity(actor, session, 1, start + timedelta(seconds=60 * index), now)
    assert job_status(job)["valid_observations"] == 9
    assert not StandardVersion.objects.exists()

    join_at = start + timedelta(seconds=565)
    start_shift(operator=other, workstation=station, shift_id=shift_id, at=join_at)
    if handover:
        leave_job(operator=actor.user, job=job, at=join_at)
    join_job(operator=other, job=job, workstation=station, at=join_at)
    assert job_status(job)["valid_observations"] == 9

    confirm_at = start + timedelta(seconds=600)
    _quantity(Actor(other), session, 1, confirm_at, now)
    row = CycleTimeObservation.objects.get(occurred_at=confirm_at)
    assert row.engine_valid
    assert row.staffing_arrangement == learning_engine.STAFFED
    assert row.operator_count == (1 if handover else 2)
    assert row.productive_seconds == 60
    assert job_status(job)["valid_observations"] == 10
    assert job_status(job)["learning_mode"] is False
    assert job_run(job.id)["performance"]["available"]
    standard = StandardVersion.objects.get()
    assert standard.version_number == 1
    assert standard.cycle_milliseconds == 60_000
    assert str(row.id) in standard.observation_ids
    assert len(review_board()["standards"]) == 1


@pytest.mark.django_db
def test_legacy_observations_and_proposal_join_one_stream(job, station, actor):
    now = timezone.now()
    start = now - timedelta(seconds=900)
    _calendar(job.site)
    _plan(job, 20)
    _staff(job, actor.user, station, start)
    session = _begin(actor, job, station, start, now)
    for index in range(1, 10):
        _quantity(actor, session, 1, start + timedelta(seconds=60 * index), now)
    first = CycleTimeObservation.objects.order_by("occurred_at").first()
    CycleTimeObservation.objects.exclude(id=first.id).update(staffing_arrangement="TWO_OR_MORE")
    # Older batch captures could record split slices for the same event.
    first.id = uuid.uuid4()
    first.slice_index = 1
    first.staffing_arrangement = "TWO_OR_MORE"
    first.save(force_insert=True)
    scope = dict(product_id=job.product_id, operation_id=job.operation_id, cell_id=job.cell_id)
    legacy = ProposedStandard.objects.create(
        **scope, id=uuid.uuid4(), staffing_arrangement="TWO_OR_MORE", opened_at=start)
    assert valid_count(**scope) == 9
    assert len(review_board()["standards"]) == 1

    _quantity(actor, session, 1, start + timedelta(seconds=600), now)
    standard = StandardVersion.objects.get()
    assert standard.proposal_id == legacy.id
    assert standard.staffing_arrangement == learning_engine.STAFFED
    assert len(standard.observation_ids) == 10
    assert ProposedStandard.objects.count() == 1
    assert job_status(job)["learning_mode"] is False


@pytest.mark.django_db
def test_legacy_approved_targets_remain_shared_on_upgrade(job, station, actor, reviewer):
    from apps.oee.assemble import job_run

    now = timezone.now()
    start = now - timedelta(seconds=900)
    _calendar(job.site)
    _plan(job, 20)
    _staff(job, actor.user, station, start)
    session = _begin(actor, job, station, start, now)
    scope = dict(product_id=job.product_id, operation_id=job.operation_id, cell_id=job.cell_id)
    for index, label, cycle in [(1, "ONE", 30_000), (2, "TWO_OR_MORE", 90_000)]:
        approved_at = start - timedelta(minutes=3-index)
        StandardVersion.objects.create(
            **scope, staffing_arrangement=label, version_number=1, cycle_milliseconds=cycle,
            effective_from=approved_at, approved_at=approved_at, approved_by=reviewer.user,
            approval_key=key())
    for index in range(1, 11):
        _quantity(actor, session, 1, start + timedelta(seconds=60 * index), now)

    assert job_status(job)["staffing_arrangement"] == "ONE"
    assert job_status(job)["learning_mode"] is False
    assert job_run(job.id)["performance"]["available"]
    board_row, = review_board()["standards"]
    assert board_row["approved_cycle_seconds"] == "90.000"
    assert StandardVersion.objects.count() == 2  # no competing auto-approval

    proposal = ProposedStandard.objects.get()
    duplicate = ProposedStandard.objects.create(
        **scope, id=uuid.uuid4(), staffing_arrangement="TWO_OR_MORE", opened_at=now)
    version, created = approve_proposal(
        actor=reviewer, idempotency_key=key(), proposal_id=proposal.id)
    assert created
    assert version.version_number == 2
    duplicate.refresh_from_db()
    assert duplicate.status == ProposedStandard.Status.SUPERSEDED
    assert StandardVersion.objects.filter(version_number=1).count() == 2


@pytest.mark.django_db
def test_pull_steps_learn_independent_targets_in_the_same_area(job, actor, make_user, event_fields):
    from apps.jobs.models import ProductionSession
    from apps.masterdata.models import ProductionCell
    from apps.orders.models import ProductionOrder
    from apps.standards.capture import capture_quantity

    started_at = timezone.now() - timedelta(seconds=1500)
    _calendar(job.site)
    cell = ProductionCell.objects.create(site=job.site, area=job.cell, code="FLOW",
                                         name="Flow", flow_mode="pull_cell")
    order = ProductionOrder.objects.create(
        site=job.site, product=job.product, production_cell=cell, flow_operation=job.operation,
        order_number="FLOW-ORDER", planned_quantity=20, current_planned_quantity=20,
        source="MANUAL", created_by=actor.user)
    sessions = []
    for step in (1, 2):
        station = Station.objects.create(
            site=job.site, cell=job.cell, production_cell=cell, code=f"WS-{step}",
            name=f"Step {step}", step_sequence=step, is_output_station=step == 2)
        step_job = ProductionJob.objects.create(
            product=job.product, operation=job.operation, site=job.site, cell=job.cell,
            order=order, station=station, step_sequence=step, quantity_mode="BATCH",
            planned_quantity=20, job_number=f"FLOW-{step}")
        start_event = ProductionEvent.objects.create(
            **event_fields(job=step_job, station=station, occurred_at=started_at,
                           event_type="JOB_STARTED", quantity=None, quantity_category=None),
            idempotency_key=key(), request_fingerprint=key())
        session = ProductionSession.objects.create(
            job=step_job, station=station, cell=job.cell, state="ACTIVE", started_at=started_at,
            last_event_at=started_at, started_event=start_event, last_event=start_event)
        operator = make_user(f"flow-learning-{step}", "operator")
        _staff(step_job, operator, station, started_at)
        sessions.append(session)
    # Replay quantity confirmations through the capture entry point. Both jobs'
    # sessions overlap for every confirmation; WIP commands are tested separately.
    for index in range(1, 11):
        for session, seconds in zip(sessions, (30, 60), strict=True):
            at = started_at + timedelta(seconds=seconds * index)
            event = ProductionEvent.objects.create(
                **event_fields(job=session.job, station=session.station, occurred_at=at,
                               quantity=1, session_id=session.id, command_id=uuid.uuid4(),
                               command_index=1, job_sequence=index, station_sequence=index,
                               payload={"actor_method": "SESSION_LOGIN"}),
                idempotency_key=key(), request_fingerprint=key())
            capture_quantity(event)
    for session, cycle in zip(sessions, (30_000, 60_000), strict=True):
        rows = CycleTimeObservation.objects.filter(job=session.job)
        assert rows.count() == 10
        assert all("concurrent_jobs" not in row.flags for row in rows)
        assert all(row.learning_station_id == session.station_id for row in rows)
        assert job_status(session.job)["valid_observations"] == 10
        assert job_status(session.job)["learning_mode"] is False
        standard = StandardVersion.objects.get(station=session.station)
        assert standard.cycle_milliseconds == cycle
        assert standard.version_number == 1
    assert {row["workstation_code"] for row in review_board()["standards"]} == {"WS-1", "WS-2"}
