"""Upgrade to jobs.0010: operator-recorded pause status without tripping the old check."""

import uuid
from datetime import UTC, datetime

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

AT = datetime(2026, 12, 9, 8, 0, tzinfo=UTC)
JOBS_0009 = [("jobs", "0009_manual_schedule")]
PLANNED = "PLANNED_NON_PRODUCTION"
UNPLANNED = "UNPLANNED_DOWNTIME"
UNVERIFIED = "UNVERIFIED"
OPERATOR_RECORDED = "OPERATOR_RECORDED"


def migrate(targets=None):
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    targets = targets or executor.loader.graph.leaf_nodes()
    executor.migrate(targets)
    return MigrationExecutor(connection).loader.project_state(targets).apps


def _event_model(apps):
    return apps.get_model("events", "ProductionEvent")


def _make_event(apps, *, site, job, station, event_type, reason=None):
    Event = _event_model(apps)
    return Event.objects.create(
        idempotency_key=str(uuid.uuid4()),
        request_fingerprint="fp",
        event_type=event_type,
        occurred_at=AT,
        source="OPERATOR_UI",
        site=site,
        job=job,
        station=station,
        product=job.product,
        operation=job.operation,
        cell=job.cell,
        reason=reason,
        payload={},
    )


def _make_coded_pause(apps, *, site, job, station, reason, classification):
    Session = apps.get_model("jobs", "ProductionSession")
    Pause = apps.get_model("jobs", "PauseInterval")
    started = _make_event(apps, site=site, job=job, station=station, event_type="JOB_STARTED")
    session = Session.objects.create(
        job=job,
        station=station,
        cell=job.cell,
        state="PAUSED",
        started_at=AT,
        started_event=started,
        last_event=started,
        last_event_at=AT,
    )
    pause_event = _make_event(apps, site=site, job=job, station=station, event_type="JOB_PAUSED")
    reason_event = _make_event(
        apps,
        site=site,
        job=job,
        station=station,
        event_type="PAUSE_REASON_SET",
        reason=reason,
    )
    return Pause.objects.create(
        pause_event=pause_event,
        session=session,
        started_at=AT,
        ended_at=AT,
        reason=reason,
        reason_event=reason_event,
        reason_set_at=AT,
        classification=classification,
        classification_status=UNVERIFIED,
    )


@pytest.mark.django_db(transaction=True)
def test_jobs_0010_marks_only_unplanned_coded_pauses_operator_recorded():
    try:
        apps = migrate(JOBS_0009)
        Site = apps.get_model("masterdata", "Site")
        Product = apps.get_model("masterdata", "Product")
        Operation = apps.get_model("masterdata", "Operation")
        Station = apps.get_model("masterdata", "Station")
        ReasonCode = apps.get_model("masterdata", "ReasonCode")
        Job = apps.get_model("jobs", "ProductionJob")

        site = Site.objects.create(code="mig", name="Migration site", time_zone="UTC")
        product = Product.objects.create(site=site, code="P", name="P")
        operation = Operation.objects.create(site=site, code="OP", name="OP")
        station_a = Station.objects.create(site=site, code="ST-A", name="ST A")
        station_b = Station.objects.create(site=site, code="ST-B", name="ST B")
        unplanned_reason = ReasonCode.objects.create(
            site=site,
            kind="PAUSE",
            code="P1",
            name="Breakdown",
            classification=UNPLANNED,
        )
        planned_reason = ReasonCode.objects.create(
            site=site,
            kind="PAUSE",
            code="P2",
            name="Planned maintenance",
            classification=PLANNED,
        )

        job_a = Job.objects.create(
            site=site,
            job_number="A-1",
            product=product,
            operation=operation,
            quantity_mode="BATCH",
            planned_quantity=5,
        )
        job_b = Job.objects.create(
            site=site,
            job_number="B-1",
            product=product,
            operation=operation,
            quantity_mode="BATCH",
            planned_quantity=5,
        )

        unplanned_pause_id = _make_coded_pause(
            apps,
            site=site,
            job=job_a,
            station=station_a,
            reason=unplanned_reason,
            classification=UNPLANNED,
        ).pause_event_id
        planned_pause_id = _make_coded_pause(
            apps,
            site=site,
            job=job_b,
            station=station_b,
            reason=planned_reason,
            classification=PLANNED,
        ).pause_event_id

        migrate()

        from apps.jobs.models import PauseInterval

        unplanned_pause = PauseInterval.objects.get(pause_event_id=unplanned_pause_id)
        planned_pause = PauseInterval.objects.get(pause_event_id=planned_pause_id)
        assert unplanned_pause.classification_status == OPERATOR_RECORDED
        assert planned_pause.classification_status == UNVERIFIED
        assert PauseInterval.objects.filter(classification_status=OPERATOR_RECORDED).count() == 1
    finally:
        migrate()
