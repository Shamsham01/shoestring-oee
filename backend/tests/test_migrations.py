"""Slice 2 migrations: fresh install, and in-place upgrade of a populated Phase 2.1 database.

The upgrade test migrates the test database back to the Phase 2.1 migration state,
writes data with the historical (Phase 2.1) models, migrates forward again and checks
that nothing was lost and that the new safeguards cover the existing data. The CI
``upgrade`` job does the same end to end with the merged Phase 2.1 commit.
"""

from datetime import UTC, datetime

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor

PHASE_2_1 = [("masterdata", "0001_initial"), ("jobs", "0001_initial"),
             ("events", "0002_append_only_guard"), ("reporting", "0002_initial_generation"),
             ("accounts", "0001_roles")]


def migrate(targets=None):
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    targets = targets or executor.loader.graph.leaf_nodes()
    executor.migrate(targets)
    return MigrationExecutor(connection).loader.project_state(targets).apps


def triggers(table):
    with connection.cursor() as cursor:
        cursor.execute("SELECT tgname FROM pg_trigger WHERE tgrelid = %s::regclass"
                       " AND NOT tgisinternal", [table])
        return {row[0] for row in cursor.fetchall()}


@pytest.mark.django_db
def test_fresh_install_has_the_slice_2_schema():
    assert triggers("events_productionevent") >= {"production_event_guard_row",
                                                  "production_event_guard_truncate"}
    assert triggers("jobs_productionjob") >= {"production_job_create_state",
                                              "production_job_lock_plan"}
    assert triggers("masterdata_station") >= {"station_create_state"}
    with connection.cursor() as cursor:
        cursor.execute("SELECT column_default, is_nullable FROM information_schema.columns"
                       " WHERE table_name = 'events_productionevent' AND column_name = 'sequence'")
        default, nullable = cursor.fetchone()
        assert "events_productionevent_sequence_seq" in default and nullable == "NO"
        cursor.execute("SELECT pg_get_userbyid(c.relowner) = pg_get_userbyid(t.relowner)"
                       " FROM pg_class c, pg_class t WHERE c.relname ="
                       " 'events_productionevent_sequence_seq' AND t.relname ="
                       " 'events_productionevent'")
        assert cursor.fetchone() == (True,)  # sequence owned by the schema owner
        cursor.execute("SELECT conname FROM pg_constraint WHERE conrelid ="
                       " 'jobs_productionjob'::regclass")
        assert "job_single_unit_quantity_is_one" not in {r[0] for r in cursor.fetchall()}


@pytest.mark.django_db(transaction=True)
def test_upgrade_from_phase_2_1_keeps_data_and_covers_it():
    try:
        old = migrate(PHASE_2_1)
        Site, Product = old.get_model("masterdata", "Site"), old.get_model("masterdata", "Product")
        Operation = old.get_model("masterdata", "Operation")
        Station = old.get_model("masterdata", "Station")
        Job = old.get_model("jobs", "ProductionJob")
        Event = old.get_model("events", "ProductionEvent")

        site = Site.objects.create(code="old", name="Old site", time_zone="UTC")
        product = Product.objects.create(site=site, code="P", name="P")
        operation = Operation.objects.create(site=site, code="OP", name="OP")
        station = Station.objects.create(site=site, code="ST", name="ST")
        batch = Job.objects.create(site=site, job_number="B-1", product=product,
                                   operation=operation, quantity_mode="BATCH",
                                   planned_quantity=5)
        single = Job.objects.create(site=site, job_number="S-1", product=product,
                                    operation=operation, quantity_mode="SINGLE_UNIT",
                                    planned_quantity=1)
        events = []
        with transaction.atomic():
            for n, hour in enumerate((9, 8)):  # same transaction, clocks out of order
                events.append(Event.objects.create(
                    idempotency_key=f"old-{n}", request_fingerprint="f",
                    event_type="QUANTITY_RECORDED", occurred_at=datetime(2026, 12, 1, hour,
                                                                          tzinfo=UTC),
                    source="OPERATOR_UI", site=site, job=batch, station=station, quantity=2,
                    quantity_category="PROCESSED", payload={"n": n}))
        events.append(Event.objects.create(
            idempotency_key="old-2", request_fingerprint="f", event_type="JOB_STARTED",
            occurred_at=datetime(2026, 12, 1, 7, tzinfo=UTC), source="OPERATOR_UI", site=site,
            job=batch, payload={"n": 2}))
        with connection.cursor() as cursor:
            cursor.execute("SELECT id, received_at, txid FROM events_productionevent")
            before = {row[0]: row[1:] for row in cursor.fetchall()}

        migrate()

        from apps.events.models import ProductionEvent
        from apps.jobs.models import JobState, ProductionJob, WorkstationState

        stored = list(ProductionEvent.objects.order_by("sequence"))
        assert [e.id for e in stored] == [e.id for e in events]  # recording order kept
        assert [e.sequence for e in stored] == [1, 2, 3]
        assert {e.id: (e.received_at, e.txid) for e in stored} == before
        assert [e.payload for e in stored] == [{"n": 0}, {"n": 1}, {"n": 2}]
        assert all(e.session_id is None and e.command_id is None and e.job_sequence is None
                   for e in stored)

        states = {s.job.job_number: s for s in JobState.objects.select_related("job")}
        assert {n: (s.status, s.current_planned_quantity) for n, s in states.items()} == {
            "B-1": ("NOT_STARTED", 5), "S-1": ("NOT_STARTED", 1)}
        assert WorkstationState.objects.filter(station_id=station.pk).exists()

        # New events continue the sequence; the upgraded jobs follow the new rules.
        upgraded_batch = ProductionJob.objects.get(pk=batch.pk)
        upgraded_single = ProductionJob.objects.get(pk=single.pk)
        upgraded_single.planned_quantity = 3  # Decision 1: allowed now, no events yet
        upgraded_single.save()
        upgraded_batch.planned_quantity = 6
        with pytest.raises(IntegrityError, match="cannot change"), transaction.atomic():
            upgraded_batch.save()
        new = ProductionEvent.objects.create(
            idempotency_key="new", request_fingerprint="f", event_type="JOB_STARTED",
            occurred_at=datetime(2026, 12, 9, tzinfo=UTC), source="OPERATOR_UI",
            site_id=site.pk, job_id=single.pk)
        new.refresh_from_db()
        assert new.sequence == 4
        with pytest.raises(IntegrityError, match="append-only"), transaction.atomic():
            ProductionEvent.objects.filter(pk=events[0].pk).update(quantity=99)
    finally:
        migrate()


@pytest.mark.django_db(transaction=True)
def test_slice_2_migrations_reverse_cleanly_on_an_empty_database():
    try:
        migrate(PHASE_2_1)
        with connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass('jobs_jobstate'),"
                           " to_regclass('events_productionevent_sequence_seq')")
            assert cursor.fetchone() == (None, None)
        migrate()
        with connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass('jobs_jobstate') IS NOT NULL")
            assert cursor.fetchone() == (True,)
    finally:
        migrate()


@pytest.mark.django_db
def test_phase_2_1_targets_are_real_migrations():
    graph = MigrationExecutor(connection).loader.graph
    assert all(target in graph.nodes for target in PHASE_2_1)
