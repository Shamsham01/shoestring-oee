"""Operator panel reads: scoped OEE, hourly buckets, and loss bars."""

from datetime import UTC, datetime, time
from unittest import mock

import pytest

from apps.jobs.actor import Actor
from apps.jobs.services import (
    pause_job,
    record_quantity,
    resume_job,
    start_job,
    suspend_job,
)
from apps.masterdata.models import ReasonCode
from apps.oee.hour_by_hour import _finish_tallies, _rounded_minutes, _target_pieces
from apps.oee.operator import operator_panel
from apps.quality.policy import GOOD_BY_DEFAULT, select_policy
from apps.quality.services import record_disposition

from .test_api_auth import assert_error
from .test_calendar import _assign, _shift
from .test_learning import key
from .test_oee_api import AS_OF, _days, _plan, _run, _standard
from .test_production_api import login


@pytest.fixture
def station(site):
    from apps.masterdata.models import Station

    return Station.objects.create(site=site, code="ST-OP", name="Operator bench")


@pytest.fixture
def operator(make_user):
    return Actor(make_user("op-panel", "operator"))


@pytest.mark.django_db
def test_operator_panel_run_scope_returns_hourly_and_bars(api_client, operator, job, station):
    _days(job.site)
    _plan(job, 20)
    _standard(job, operator.user, cycle_ms=120_000, effective=datetime(2026, 6, 1, tzinfo=UTC))
    _run(operator, job, station)
    login(api_client, operator.user)

    with mock.patch("apps.oee.operator.timezone.now", return_value=AS_OF):
        body = operator_panel(job_id=job.id, station_id=station.id, scope="run", now=AS_OF)

    assert body["view"] == "run"
    assert body["scope"] == "job_run"
    assert body["performance"]["oee"]["available"] is True
    assert body["hourly"]
    assert body["hourly"][0]["label"]
    assert body["bars"]["downtime"]["operating_minutes"] is not None
    quality_bar = body["bars"]["quality"]
    assert quality_bar["processed"] == 10
    assert quality_bar["good"] + quality_bar["scrap"] <= quality_bar["processed"]
    q_factor = body["performance"]["quality"]
    assert q_factor["available"] is True
    assert q_factor["numerator"] <= q_factor["denominator"]
    pareto = body["bars"]["pareto"]
    assert "downtime_by_reason" in pareto
    assert "scrap_by_reason" in pareto
    assert pareto["downtime_totals"]["stops"] >= 0
    assert body["shift_window"] is None
    assert body["hour_by_hour"]
    assert body["hour_by_hour"][0]["is_current"] is True


@pytest.mark.django_db
def test_operator_panel_shift_scope_uses_the_calendar_window(api_client, operator, job, station):
    _days(job.site)
    _plan(job, 20)
    _standard(job, operator.user, cycle_ms=120_000, effective=datetime(2026, 6, 1, tzinfo=UTC))
    _run(operator, job, station, quantity=5, accept=4)
    login(api_client, operator.user)

    with mock.patch("apps.oee.operator.timezone.now", return_value=AS_OF):
        body = operator_panel(job_id=job.id, station_id=station.id, scope="shift", now=AS_OF)

    assert body["view"] == "shift"
    assert body["scope"] == "workstation_period"
    assert body["shift_window"]["status"] == "ok"
    assert body["shift_window"]["start"].startswith("2026-06-02T08:00:00")
    assert body["performance"]["progress"]["done"] == 4
    assert len(body["hourly"]) >= 1
    assert body["hour_by_hour"]
    assert body["hour_by_hour"][0]["is_current"] is True


@pytest.mark.django_db
def test_operator_panel_http_shape(api_client, operator, job, station):
    login(api_client, operator.user)
    url = "/api/v1/oee/operator-panel/"
    assert_error(api_client.get(url), 400, "validation_error")
    with mock.patch("apps.oee.assemble.timezone.now", return_value=AS_OF):
        response = api_client.get(url, {"job": job.id, "workstation": station.id, "scope": "run"})
    assert response.status_code == 200, response.content
    body = response.json()
    assert "performance" in body
    assert "hourly" in body
    assert "bars" in body
    assert isinstance(body["hour_by_hour"], list)
    assert body["hour_by_hour"][0]["is_current"] is True


def test_good_count_follows_the_quality_policy():
    explicit = {
        "processed": 10, "explicit_good": 8, "scrap": 2, "policy": "EXPLICIT_CONFIRMATION",
    }
    learned = {
        "processed": 10, "explicit_good": 0, "scrap": 3, "policy": GOOD_BY_DEFAULT,
    }
    assert _finish_tallies({"job": explicit}) == (8, 2)
    assert _finish_tallies({"job": learned}) == (7, 3)


def test_hour_target_rounds_half_up_and_downtime_rounds_to_minutes():
    assert _target_pieces(3600, 120_000) == 30
    assert _target_pieces(1500, 120_000) == 13
    assert _target_pieces(60, 120_000) == 1
    assert _target_pieces(0, 120_000) == 0
    assert _rounded_minutes(300) == 5
    assert _rounded_minutes(29) == 0
    assert _rounded_minutes(30) == 1
    assert _rounded_minutes(90) == 2


@pytest.mark.django_db
def test_hour_by_hour_counts_good_scrap_downtime_and_standard(operator, job, station):
    _days(job.site)
    _standard(job, operator.user, cycle_ms=120_000, effective=datetime(2026, 6, 1, tzinfo=UTC))
    as_of = AS_OF
    started = start_job(
        actor=operator, idempotency_key=key(), job_id=job.id, station_id=station.id,
        occurred_at=datetime(2026, 6, 2, 8, 0, tzinfo=UTC), now=as_of)
    pause_job(
        actor=operator, idempotency_key=key(), session_id=started.session.id,
        occurred_at=datetime(2026, 6, 2, 9, 10, tzinfo=UTC), now=as_of)
    resume_job(
        actor=operator, idempotency_key=key(), session_id=started.session.id,
        occurred_at=datetime(2026, 6, 2, 9, 15, tzinfo=UTC), now=as_of)
    record_quantity(
        actor=operator, idempotency_key=key(), session_id=started.session.id,
        method="ADDITIONAL", value=10,
        occurred_at=datetime(2026, 6, 2, 10, 20, tzinfo=UTC), now=as_of)
    scrap = ReasonCode.objects.create(
        site_id=job.site_id, kind=ReasonCode.Kind.SCRAP, code="HBH-SCRAP",
        name="Hour scrap", category="Material", operator_selectable=True,
        applies_to=["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    record_disposition(
        command="scrap", actor=operator, idempotency_key=key(),
        job_id=job.id, station_id=station.id, quantity=2, reason_id=scrap.pk,
        occurred_at=datetime(2026, 6, 2, 10, 22, tzinfo=UTC), now=as_of)

    body = operator_panel(job_id=job.id, station_id=station.id, scope="run", now=as_of)
    hours = body["hour_by_hour"]
    assert [row["label"] for row in hours] == ["10:00", "09:00", "08:00"]
    assert [row["is_current"] for row in hours] == [True, False, False]
    current = hours[0]
    assert current["good_qty"] == 8
    assert current["scrap_qty"] == 2
    assert current["downtime_minutes"] == 0
    assert current["target_qty"] == 13
    assert current["hour_start"].startswith("2026-06-02T10:00:00")
    assert current["hour_end"].startswith("2026-06-02T11:00:00")
    assert hours[1]["downtime_minutes"] == 5
    assert hours[1]["good_qty"] == 0
    assert hours[1]["scrap_qty"] == 0
    assert hours[1]["target_qty"] == 30
    assert hours[2]["target_qty"] == 30
    assert hours[2]["good_qty"] == 0

    shift = operator_panel(job_id=job.id, station_id=station.id, scope="shift", now=as_of)
    assert [row["label"] for row in shift["hour_by_hour"]] == ["10:00", "09:00", "08:00"]
    assert shift["hour_by_hour"][0]["good_qty"] == 8
    assert shift["hour_by_hour"][1]["downtime_minutes"] == 5


@pytest.mark.django_db
def test_hour_by_hour_target_is_null_while_learning(operator, job, station):
    _days(job.site)
    policy, _created = select_policy(GOOD_BY_DEFAULT)
    job.quality_policy = policy
    job.save(update_fields=["quality_policy"])
    _run(operator, job, station, quantity=10, accept=7)

    body = operator_panel(job_id=job.id, station_id=station.id, scope="run", now=AS_OF)
    hours = body["hour_by_hour"]
    assert hours
    assert all(row["target_qty"] is None for row in hours)
    current = next(row for row in hours if row["is_current"])
    assert current["label"] == "10:00"
    assert current["good_qty"] == 7
    assert current["scrap_qty"] == 3


@pytest.mark.django_db
def test_hour_by_hour_without_a_shift_starts_at_the_job(operator, job, station):
    _standard(job, operator.user, cycle_ms=120_000, effective=datetime(2026, 6, 1, tzinfo=UTC))
    policy, _created = select_policy(GOOD_BY_DEFAULT)
    job.quality_policy = policy
    job.save(update_fields=["quality_policy"])
    _run(operator, job, station, quantity=10, accept=7)

    body = operator_panel(job_id=job.id, station_id=station.id, scope="run", now=AS_OF)
    hours = body["hour_by_hour"]
    assert len(hours) == 1
    current = hours[0]
    assert current["is_current"] is True
    assert current["label"] == "10:00"
    assert current["hour_start"].startswith("2026-06-02T10:00:00")
    assert current["good_qty"] == 7
    assert current["scrap_qty"] == 3
    assert current["target_qty"] == 13
    assert current["downtime_minutes"] == 0


@pytest.mark.django_db
def test_a_shift_hour_is_paced_against_the_job_that_ran_it(operator, job, station):
    """An earlier job's hour keeps its own standard, not the current job's pace.

    The shift-wide hour list holds more than one job when a job was suspended for
    want of material and another was started. Pacing every hour with the job on
    screen marked the earlier hours against the wrong product.
    """

    shift = _shift(job.site, "AM", time(6, 0), time(14, 0))
    _assign(job.site, shift, "Site AM")
    _standard(job, operator.user, cycle_ms=240_000, effective=datetime(2026, 6, 1, tzinfo=UTC))
    as_of = AS_OF

    early = start_job(
        actor=operator, idempotency_key=key(), job_id=job.id, station_id=station.id,
        occurred_at=datetime(2026, 6, 2, 6, 5, tzinfo=UTC), now=as_of)
    record_quantity(
        actor=operator, idempotency_key=key(), session_id=early.session.id,
        method="ADDITIONAL", value=3,
        occurred_at=datetime(2026, 6, 2, 6, 30, tzinfo=UTC), now=as_of)
    reason = ReasonCode.objects.create(
        site_id=job.site_id, kind=ReasonCode.Kind.SUSPEND, code="HBH-SUSP",
        name="Awaiting components", category="Material", operator_selectable=True)
    suspend_job(
        actor=operator, idempotency_key=key(), session_id=early.session.id,
        reason_id=reason.pk,
        occurred_at=datetime(2026, 6, 2, 6, 45, tzinfo=UTC), now=as_of)

    other_product = type(job.product).objects.create(
        site=job.site, code="P2", name="Product 2")
    later = type(job).objects.create(
        site=job.site, job_number="J2", product=other_product, operation=job.operation,
        cell=job.cell, quantity_mode="BATCH", planned_quantity=100)
    _standard(later, operator.user, cycle_ms=60_000,
              effective=datetime(2026, 6, 1, tzinfo=UTC))
    current = start_job(
        actor=operator, idempotency_key=key(), job_id=later.id, station_id=station.id,
        occurred_at=datetime(2026, 6, 2, 9, 0, tzinfo=UTC), now=as_of)
    record_quantity(
        actor=operator, idempotency_key=key(), session_id=current.session.id,
        method="ADDITIONAL", value=2,
        occurred_at=datetime(2026, 6, 2, 9, 20, tzinfo=UTC), now=as_of)

    body = operator_panel(job_id=later.id, station_id=station.id, scope="run", now=as_of)
    hours = {row["label"]: row for row in body["hour_by_hour"]}

    # 06:00 was the suspended job at 4 min a piece: 60 minutes is 15 pieces.
    assert hours["06:00"]["good_qty"] == 3
    assert hours["06:00"]["target_qty"] == 15
    # 09:00 was the current job at 1 min a piece, for its whole 60 minutes.
    assert hours["09:00"]["good_qty"] == 2
    assert hours["09:00"]["target_qty"] == 60
