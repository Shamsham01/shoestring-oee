"""Per-reason operator panel aggregates."""

from datetime import UTC, datetime, timedelta
from unittest import mock

import pytest

from apps.jobs.actor import Actor
from apps.masterdata.models import ReasonCode, Station
from apps.oee.operator import operator_panel

from .test_interruptions import _event, _pause, _reason, _resume, _start
from .test_oee_api import AS_OF, _days, _plan, _standard
from .test_production_api import login


@pytest.fixture
def station(site):
    return Station.objects.create(site=site, code="ST-PARETO", name="Pareto bench")


@pytest.fixture
def operator(make_user):
    return Actor(make_user("op-pareto", "operator"))


@pytest.fixture
def reasons(site):
    def make(code, name, classification, selectable=True):
        return ReasonCode.objects.create(
            site=site, kind="PAUSE", code=code, name=name, description=f"{name}.",
            category="Example", classification=classification, operator_selectable=selectable)

    return {
        "material": make("P-MAT", "Waiting for material", "UNPLANNED_DOWNTIME"),
    }


@pytest.mark.django_db
def test_operator_panel_pareto_groups_downtime_and_scrap(
        api_client, operator, job, station, reasons):
    _days(job.site)
    _plan(job, 20)
    _standard(job, operator.user, cycle_ms=120_000, effective=datetime(2026, 6, 1, tzinfo=UTC))
    login(api_client, operator.user)
    start = AS_OF - timedelta(minutes=30)
    session = _start(api_client, job, station, start)
    pausing = _pause(api_client, session, start + timedelta(minutes=5))
    assert pausing.status_code == 201, pausing.content
    pause_id = _event(pausing, "JOB_PAUSED")["id"]
    _reason(api_client, session, pause_id, reasons["material"], start + timedelta(minutes=6))
    _resume(api_client, session, start + timedelta(minutes=12))

    with mock.patch("apps.oee.operator.timezone.now", return_value=AS_OF):
        body = operator_panel(job_id=job.id, station_id=station.id, scope="run", now=AS_OF)

    pareto = body["bars"]["pareto"]
    assert pareto["downtime_totals"]["stops"] == 1
    assert pareto["downtime_totals"]["minutes"] >= 6
    assert any(row["code"] == reasons["material"].code for row in pareto["downtime_by_reason"])
    assert pareto["active_stop"] is None


@pytest.mark.django_db
def test_operator_panel_pareto_uncoded_is_distinct(api_client, operator, job, station):
    _days(job.site)
    _plan(job, 20)
    login(api_client, operator.user)
    start = AS_OF - timedelta(minutes=10)
    session = _start(api_client, job, station, start)
    _pause(api_client, session, start + timedelta(minutes=2))

    with mock.patch("apps.oee.operator.timezone.now", return_value=AS_OF):
        body = operator_panel(job_id=job.id, station_id=station.id, scope="run", now=AS_OF)

    pareto = body["bars"]["pareto"]
    assert pareto["active_stop"] is not None
    assert pareto["active_stop"]["uncoded"] is True
    uncoded_rows = [row for row in pareto["downtime_by_reason"] if row["uncoded"]]
    assert len(uncoded_rows) == 1
    assert uncoded_rows[0]["name"] == "Uncoded"
