"""The live overview reads each station's history once, and the figures do not move.

``_trend`` used to call ``workstation_parts`` for every station in every hourly
bucket, and each of those calls re-read the station's calendar, sessions,
pauses, events, and job history. A day of hourly buckets over a small site cost
thousands of queries. Each station's rows are now read once for the whole
window and clipped per bucket, and the quality history is shared with the
Paretos.

These tests pin both halves of that: every bucket is still the engine's own
result for that slice, and the query count no longer follows the bucket count.
"""

from datetime import UTC, datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.calendar.models import CalendarAssignment, Shift
from apps.jobs.actor import Actor
from apps.jobs.models import ProductionJob
from apps.jobs.services import pause_job, record_quantity, resume_job, set_pause_reason, start_job
from apps.masterdata.models import (
    AssemblyCell,
    Department,
    Operation,
    Product,
    ReasonCode,
    Site,
    Station,
)
from apps.oee.assemble import workstation_parts
from apps.oee.dashboard import _trend, _with_label
from apps.oee.overview import overview
from apps.oee.read_cache import read_scope
from apps.quality.services import record_disposition
from apps.standards.models import StandardVersion
from engines.oee import rollup, to_public_dict

NOW = datetime(2026, 6, 10, 14, 30, tzinfo=UTC)
DAY_START = datetime(2026, 6, 10, 6, 0, tzinfo=UTC)
ZONE = ZoneInfo("UTC")
HOUR_LABELS = [f"{hour:02d}:00" for hour in range(6, 15)]


def _key(name):
    return f"perf-{name}"


@pytest.fixture
def world(make_user):
    """A site with a 06:00-22:00 shift, three stations, and a day of recorded production."""

    site = Site.objects.create(code="perf-site", name="Performance site", time_zone="UTC")
    department = Department.objects.create(site=site, code="D1", name="Moulding")
    cells = [
        AssemblyCell.objects.create(
            site=site, department=department, code=f"CELL-{index}", name=f"Cell {index}")
        for index in range(2)
    ]
    stations = [
        Station.objects.create(
            site=site, cell=cells[index % len(cells)], code=f"ST-{index + 1}",
            name=f"Station {index + 1}")
        for index in range(3)
    ]
    shift = Shift.objects.create(
        site=site, name="Days", local_start=DAY_START.time(),
        local_end=(DAY_START + timedelta(hours=16)).time(),
        working_days=[1, 2, 3, 4, 5, 6, 7], effective_from=datetime(2026, 1, 1).date())
    CalendarAssignment.objects.create(
        site=site, shift=shift, name="Site days", effective_from=datetime(2026, 1, 1).date())
    products = [
        Product.objects.create(site=site, code=f"P{index}", name=f"Product {index}")
        for index in range(2)
    ]
    operation = Operation.objects.create(site=site, code="OP10", name="Op 10")
    operator = Actor(make_user("perf-op", "operator"))
    scrap = ReasonCode.objects.create(
        site=site, kind="SCRAP", code="S1", name="Scratch", category="Material",
        operator_selectable=True, applies_to=["FIRST_PASS_SCRAP", "REWORK_SCRAP"])
    fault = ReasonCode.objects.create(
        site=site, kind="PAUSE", code="P1", name="Equipment fault", category="Machine",
        operator_selectable=True, classification="UNPLANNED_DOWNTIME")
    for product in products:
        StandardVersion.objects.create(
            product=product, operation=operation, cell=cells[0],
            staffing_arrangement="UNSTAFFED", version_number=1,
            cycle_milliseconds=30_000, effective_from=datetime(2025, 1, 1, tzinfo=UTC),
            approved_by=operator.user, approved_at=datetime(2025, 1, 1, tzinfo=UTC),
            approval_key=_key(product.code))
    for station in stations:
        for index in range(3):
            job = ProductionJob.objects.create(
                site=site, job_number=f"J-{station.code}-{index}",
                product=products[index % len(products)], operation=operation,
                cell=station.cell, quantity_mode="BATCH", planned_quantity=40)
            started = DAY_START + timedelta(hours=1 + index * 4)
            session = start_job(
                actor=operator, idempotency_key=_key(f"start-{station.code}-{index}"),
                job_id=job.id, station_id=station.id, occurred_at=started, now=started)
            for piece in range(6):
                moment = started + timedelta(minutes=5 + piece * 11)
                record_quantity(
                    actor=operator,
                    idempotency_key=_key(f"qty-{station.code}-{index}-{piece}"),
                    session_id=session.session.id, method="ADDITIONAL", value=2,
                    occurred_at=moment, now=moment)
                if piece % 2 == 0:
                    record_disposition(
                        command="scrap", actor=operator,
                        idempotency_key=_key(f"scrap-{station.code}-{index}-{piece}"),
                        job_id=job.id, station_id=station.id, quantity=1,
                        reason_id=scrap.pk, occurred_at=moment, now=moment)
            if index == 1:
                paused = pause_job(
                    actor=operator, idempotency_key=_key(f"pause-{station.code}"),
                    session_id=session.session.id,
                    occurred_at=started + timedelta(hours=1), now=NOW)
                set_pause_reason(
                    actor=operator, idempotency_key=_key(f"reason-{station.code}"),
                    session_id=session.session.id,
                    pause_event_id=paused.events[0].pk, reason_id=fault.pk,
                    occurred_at=started + timedelta(hours=1, minutes=1), now=NOW)
                resume_job(
                    actor=operator, idempotency_key=_key(f"resume-{station.code}"),
                    session_id=session.session.id,
                    occurred_at=started + timedelta(hours=1, minutes=20), now=NOW)
    return {"site": site, "stations": stations}


def _facts(stations, window):
    """Facts shaped like the ones a dashboard read builds, without rows behind them."""

    class Fact:
        pass

    facts = []
    for station in stations:
        fact = Fact()
        fact.station = station
        fact.window = window
        fact.scope = None
        fact.counts_withheld = False
        fact.shift_status = "ok"
        fact.read = None
        facts.append(fact)
    return facts


def _clock():
    return (
        mock.patch("apps.oee.overview.timezone.now", return_value=NOW),
        mock.patch("apps.oee.dashboard.timezone.now", return_value=NOW),
        mock.patch("apps.oee.assemble.timezone.now", return_value=NOW),
    )


def _trend_in_read_scope(facts, window, *, hourly_limit=48):
    """One dashboard-shaped read: shared caches open, clock pinned, queries counted."""

    first, second, third = _clock()
    with first, second, third, read_scope(), CaptureQueriesContext(connection) as captured:
        return _trend(
            facts, "today", ZONE, window, hourly_limit=hourly_limit), len(captured)


def _expected_point(stations, begin, finish):
    """What the engine says for one bucket, reading every input from scratch."""

    with mock.patch("apps.oee.assemble.timezone.now", return_value=NOW):
        parts = [workstation_parts(station.id, begin, finish) for station in stations]
    public = to_public_dict(rollup(
        tuple(part["result"] for part in parts),
        tuple(part["quality"] for part in parts),
    ))
    return _with_label(public["oee"])


@pytest.mark.django_db
def test_every_trend_bucket_is_the_engine_result_for_that_slice(world):
    facts = _facts(world["stations"], (DAY_START, NOW))
    points, _queries = _trend_in_read_scope(facts, (DAY_START, NOW))

    assert [point["label"] for point in points] == HOUR_LABELS
    for point in points:
        assert point["oee"] == _expected_point(
            world["stations"],
            datetime.fromisoformat(point["start"]),
            datetime.fromisoformat(point["end"]),
        ), point["label"]


@pytest.mark.django_db
def test_the_trend_query_count_does_not_follow_the_bucket_count(world):
    """Extra buckets cost at most a small constant each, not a station re-read.

    One bucket in this world needs at least a dozen reads (calendar, sessions,
    pauses, outputs, quality, standards, states). Eight extra buckets over three
    stations would therefore add well over a hundred queries if the rows were
    re-read per bucket; the rows are read once, so the extra cost is only the
    first touch of each job.
    """

    facts = _facts(world["stations"], (DAY_START, NOW))
    window = (DAY_START, NOW)
    whole_day, day_queries = _trend_in_read_scope(facts, window)
    single, single_queries = _trend_in_read_scope(facts, window, hourly_limit=1)

    assert len(whole_day) == len(HOUR_LABELS)
    assert len(single) == 1
    extra_buckets = len(whole_day) - len(single)
    assert day_queries - single_queries <= 3 * extra_buckets, (
        day_queries, single_queries, extra_buckets)


@pytest.mark.django_db
def test_the_overview_does_not_return_the_unused_losses_block(world):
    """``charts.losses`` was built on every overview read and never returned to a screen."""

    first, second, third = _clock()
    with first, second, third:
        body = overview(period="today", department=None, area=None)

    assert "losses" not in body["charts"]
    assert "paretos" in body["charts"]
    assert body["charts"]["trend"]
    assert body["charts"]["paretos"]["scrap"]["total"] > 0


@pytest.mark.django_db
def test_the_overview_reads_each_station_once_within_a_query_budget(world):
    """A full site overview is a bounded number of reads, not a per-bucket cost.

    The budget is deliberately loose: it fails if a future change goes back to
    re-reading the job history per station or per bucket, and leaves headroom for
    an extra lookup or two elsewhere.
    """

    first, second, third = _clock()
    with first, second, third, CaptureQueriesContext(connection) as captured:
        today = overview(period="today", department=None, area=None)
    today_queries = len(captured)

    first, second, third = _clock()
    with first, second, third, CaptureQueriesContext(connection) as captured:
        week = overview(period="last_7_days", department=None, area=None)

    assert today["charts"]["trend"]
    assert week["charts"]["trend"]
    assert today_queries < 200, today_queries
    # Seven days produce more daily buckets than a day produces hourly ones, yet
    # the reads behind them must not grow with the bucket count.
    assert len(captured) < today_queries + 40, (today_queries, len(captured))
