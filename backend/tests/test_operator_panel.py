"""Operator panel reads: scoped OEE, hourly buckets, and loss bars."""

from datetime import UTC, datetime
from unittest import mock

import pytest

from apps.jobs.actor import Actor
from apps.oee.operator import operator_panel

from .test_api_auth import assert_error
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
