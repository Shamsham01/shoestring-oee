"""Database-level permission tests for the runtime and reporting roles.

Each test opens a separate connection authenticated as the role under test, so
these exercise PostgreSQL's own privilege checks, not Django's. The roles are
created for the test cluster only, with random passwords, and receive exactly
the grants production gets from ``apply_db_privileges``.
"""

import secrets
import uuid
from datetime import UTC, datetime

import psycopg
import pytest
from django.core.management import call_command
from django.db import connection
from psycopg import errors

from apps.core.db_privileges import apply_privileges, check_current_role
from apps.events.services import record_event

APP_ROLE = "oee_test_app"
REPORTING_ROLE = "oee_test_reporting"
ROLE_PASSWORDS = {APP_ROLE: secrets.token_urlsafe(24), REPORTING_ROLE: secrets.token_urlsafe(24)}


@pytest.fixture(scope="session")
def db_roles(django_db_setup, django_db_blocker):
    with django_db_blocker.unblock():
        db_name = connection.settings_dict["NAME"]
        with connection.cursor() as cursor:
            for role, password in ROLE_PASSWORDS.items():
                cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role])
                if not cursor.fetchone():
                    cursor.execute(f'CREATE ROLE "{role}"')
                cursor.execute(
                    f'ALTER ROLE "{role}" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE '
                    f"NOBYPASSRLS NOINHERIT PASSWORD %s", [password])
                cursor.execute(f'GRANT CONNECT ON DATABASE "{db_name}" TO "{role}"')
                cursor.execute(f'GRANT USAGE ON SCHEMA public TO "{role}"')
            # Mirror db/provision-roles.sh: no CREATE in public for anyone but the owner.
            cursor.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        apply_privileges(APP_ROLE, REPORTING_ROLE)
    yield


def connect(role):
    settings = connection.settings_dict
    return psycopg.connect(host=settings["HOST"], port=settings["PORT"], dbname=settings["NAME"],
                           user=role, password=ROLE_PASSWORDS[role], connect_timeout=5)


@pytest.fixture
def stored_event(transactional_db, db_roles, event_fields):
    return record_event(idempotency_key=f"perm-{uuid.uuid4()}", **event_fields()).event


def run(role, *statements):
    """Execute statements in one transaction as ``role``; return the last row, if any."""
    with connect(role) as conn, conn.cursor() as cursor:
        row = None
        for statement, *params in statements:
            cursor.execute(statement, *params)
            row = cursor.fetchone() if cursor.description else None
        return row


EVENT_TABLE = "events_productionevent"


@pytest.mark.parametrize("statement", [
    f"UPDATE {EVENT_TABLE} SET quantity = 99",
    f"DELETE FROM {EVENT_TABLE}",
    f"TRUNCATE {EVENT_TABLE}",
], ids=["update", "delete", "truncate"])
def test_runtime_cannot_modify_events(stored_event, statement):
    with pytest.raises(errors.InsufficientPrivilege):
        run(APP_ROLE, (statement,))


def test_runtime_cannot_modify_order_revisions(db_roles):
    # The flag does not grant a privilege the role does not have. UPDATE and
    # DELETE of a revision are rejected before the append-only trigger runs.
    for statement in (
        "UPDATE orders_productionorderrevision SET quantity = quantity",
        "DELETE FROM orders_productionorderrevision",
        "TRUNCATE orders_productionorderrevision",
    ):
        with pytest.raises(errors.InsufficientPrivilege):
            run(APP_ROLE,
                ("SELECT set_config('shoestring_oee.allow_event_maintenance', 'on', true)",),
                (statement,))


def test_runtime_cannot_use_the_maintenance_flag_to_bypass_the_trigger(stored_event):
    # Any role may set a custom setting, so the flag alone must not be enough:
    # the missing UPDATE/DELETE privilege stops the statement before the trigger runs.
    for statement in (f"UPDATE {EVENT_TABLE} SET quantity = 99", f"DELETE FROM {EVENT_TABLE}"):
        with pytest.raises(errors.InsufficientPrivilege):
            run(APP_ROLE,
                ("SELECT set_config('shoestring_oee.allow_event_maintenance', 'on', true)",),
                (statement,))


@pytest.mark.parametrize("statement", [
    f"ALTER TABLE {EVENT_TABLE} DISABLE TRIGGER production_event_guard_row",
    f"ALTER TABLE {EVENT_TABLE} DISABLE TRIGGER ALL",
    f"DROP TRIGGER production_event_guard_row ON {EVENT_TABLE}",
    f"DROP TABLE {EVENT_TABLE}",
    f"ALTER TABLE {EVENT_TABLE} OWNER TO {APP_ROLE}",
    "DROP FUNCTION shoestring_production_event_guard()",
    "CREATE OR REPLACE FUNCTION shoestring_production_event_guard() RETURNS trigger "
    "LANGUAGE plpgsql AS $$ BEGIN RETURN NEW; END $$",
], ids=["disable-guard", "disable-all", "drop-trigger", "drop-table", "take-ownership",
        "drop-function", "replace-function"])
def test_runtime_cannot_disable_or_replace_the_guard(stored_event, statement):
    with pytest.raises(errors.InsufficientPrivilege):
        run(APP_ROLE, (statement,))


def test_runtime_cannot_switch_off_triggers_with_replication_role(db_roles):
    with pytest.raises(errors.InsufficientPrivilege):
        run(APP_ROLE, ("SET session_replication_role = replica",))


def test_runtime_cannot_create_objects_in_the_schema(db_roles):
    with pytest.raises(errors.InsufficientPrivilege):
        run(APP_ROLE, ("CREATE TABLE sneaky (id int)",))


def test_runtime_can_append_and_read_events_and_the_trigger_still_stamps_txid(stored_event):
    event_id = uuid.uuid4()
    row = run(
        APP_ROLE,
        (f"INSERT INTO {EVENT_TABLE} (id, idempotency_key, request_fingerprint, event_type,"
         " schema_version, occurred_at, source, site_id, station_id, recorded_by_id, job_id,"
         " product_id, operation_id, cell_id, reason_id, quantity, quantity_category, payload)"
         " SELECT %s, %s, 'f', event_type, schema_version, %s, source, site_id, station_id,"
         " recorded_by_id, job_id, product_id, operation_id, cell_id, reason_id, quantity,"
         f" quantity_category, payload FROM {EVENT_TABLE} WHERE id = %s",
         [event_id, f"rt-{event_id}", datetime(2026, 12, 9, 9, tzinfo=UTC), stored_event.id]),
        (f"SELECT txid IS NOT NULL, received_at IS NOT NULL FROM {EVENT_TABLE} WHERE id = %s",
         [event_id]),
    )
    assert row == (True, True)


def test_runtime_can_maintain_ordinary_tables(stored_event):
    row = run(APP_ROLE, ("UPDATE jobs_productionjob SET planned_quantity = planned_quantity "
                         "RETURNING id",))
    assert row is not None


PROJECTION_TABLES = ("jobs_jobstate", "jobs_workstationstate", "jobs_productionsession",
                     "jobs_pauseinterval")


def test_runtime_can_write_projection_tables(stored_event):
    session_id, station_id = uuid.uuid4(), uuid.uuid4()
    row = run(
        APP_ROLE,
        # The state-row trigger runs with the runtime role's own privileges.
        ("INSERT INTO masterdata_station (id, site_id, code, name, is_active, created_at,"
         " updated_at) SELECT %s, site_id, 'RT', 'Runtime', true, now(), now()"
         f" FROM {EVENT_TABLE} WHERE id = %s", [station_id, stored_event.id]),
        ("SELECT count(*) FROM jobs_workstationstate WHERE station_id = %s", [station_id]),
        ("INSERT INTO jobs_productionsession (id, job_id, station_id, state, started_at,"
         " last_event_at, end_reason, started_event_id, last_event_id)"
         " SELECT %s, job_id, %s, 'ACTIVE', occurred_at, occurred_at, '', id, id"
         f" FROM {EVENT_TABLE} WHERE id = %s", [session_id, station_id, stored_event.id]),
        ("UPDATE jobs_jobstate SET status = 'IN_PROGRESS', current_session_id = %s,"
         " last_event_id = %s, last_event_at = now(), last_job_sequence = 1"
         " WHERE job_id = %s RETURNING status", [session_id, stored_event.id,
                                                  stored_event.job_id]),
        ("UPDATE jobs_jobstate SET status = 'NOT_STARTED', current_session_id = NULL,"
         " last_event_id = NULL, last_event_at = NULL, last_job_sequence = 0"
         " WHERE job_id = %s", [stored_event.job_id]),
        ("DELETE FROM jobs_productionsession WHERE id = %s RETURNING id", [session_id]),
    )
    assert row == (session_id,)


def test_runtime_cannot_delete_state_rows_or_retarget_the_plan(stored_event):
    with pytest.raises(errors.InsufficientPrivilege):
        run(APP_ROLE, ("DELETE FROM jobs_jobstate WHERE job_id = %s", [stored_event.job_id]))
    with pytest.raises(errors.InsufficientPrivilege):
        run(APP_ROLE, ("DELETE FROM jobs_workstationstate",))
    with pytest.raises(errors.IntegrityConstraintViolation, match="current_planned_quantity"):
        run(APP_ROLE, (
            "UPDATE jobs_jobstate SET current_planned_quantity = current_planned_quantity + 1 "
            "WHERE job_id = %s", [stored_event.job_id]))
    plan = run(APP_ROLE, (
        "SELECT planned_quantity FROM jobs_productionjob WHERE id = %s",
        [stored_event.job_id]))[0]
    row = run(APP_ROLE, (
        "UPDATE jobs_jobstate SET current_planned_quantity = current_planned_quantity "
        "WHERE job_id = %s RETURNING current_planned_quantity", [stored_event.job_id]))
    assert row[0] == plan


def test_runtime_cannot_change_a_started_jobs_plan(stored_event):
    for column, value in (("planned_quantity", "planned_quantity + 1"),
                          ("quantity_mode", "'SINGLE_UNIT'")):
        with pytest.raises(errors.IntegrityConstraintViolation, match="cannot change"):
            run(APP_ROLE, (f"UPDATE jobs_productionjob SET {column} = {value}"
                           " WHERE id = %s", [stored_event.job_id]))


@pytest.mark.parametrize("statement", [
    "ALTER TABLE jobs_productionjob DISABLE TRIGGER production_job_lock_plan",
    "DROP TRIGGER production_job_lock_plan ON jobs_productionjob",
    "DROP TRIGGER production_job_create_state ON jobs_productionjob",
    "DROP TRIGGER station_create_state ON masterdata_station",
    "DROP FUNCTION shoestring_lock_job_plan()",
    "CREATE OR REPLACE FUNCTION shoestring_lock_job_plan() RETURNS trigger "
    "LANGUAGE plpgsql AS $$ BEGIN RETURN NEW; END $$",
    "DROP TRIGGER jobstate_guard_planned_quantity ON jobs_jobstate",
    "DROP FUNCTION shoestring_guard_planned_quantity()",
    "CREATE OR REPLACE FUNCTION shoestring_guard_planned_quantity() RETURNS trigger "
    "LANGUAGE plpgsql AS $$ BEGIN RETURN NEW; END $$",
    "ALTER TABLE jobs_jobstate DROP CONSTRAINT jobstate_current_session_iff_in_progress",
    "DROP INDEX uniq_current_session_per_station",
    "SELECT setval('events_productionevent_sequence_seq', 1)",
    "ALTER SEQUENCE events_productionevent_sequence_seq RESTART",
], ids=["disable-plan-lock", "drop-plan-lock", "drop-job-state-trigger",
        "drop-station-state-trigger", "drop-lock-function", "replace-lock-function",
        "drop-plan-guard", "drop-plan-guard-function", "replace-plan-guard",
        "drop-projection-check", "drop-session-index", "setval-sequence", "restart-sequence"])
def test_runtime_cannot_weaken_slice_2_safeguards(stored_event, statement):
    with pytest.raises(errors.InsufficientPrivilege):
        run(APP_ROLE, (statement,))


def test_runtime_cannot_choose_an_events_sequence(stored_event):
    with pytest.raises(errors.IntegrityConstraintViolation, match="assigned by the database"):
        run(APP_ROLE,
            (f"INSERT INTO {EVENT_TABLE} (id, idempotency_key, request_fingerprint, event_type,"
             " schema_version, occurred_at, source, site_id, payload, sequence)"
             " SELECT gen_random_uuid(), 'forged-seq', 'f', event_type, 1, occurred_at,"
             f" source, site_id, payload, 1 FROM {EVENT_TABLE} WHERE id = %s",
             [stored_event.id]))


def test_reporting_role_reads_projections_but_cannot_write_them(stored_event):
    for table in PROJECTION_TABLES:
        assert run(REPORTING_ROLE, (f"SELECT count(*) FROM {table}",))[0] >= 0
        with pytest.raises(errors.InsufficientPrivilege):
            run(REPORTING_ROLE, (f"DELETE FROM {table}",))


def test_runtime_cannot_rewrite_migration_history(db_roles):
    assert run(APP_ROLE, ("SELECT count(*) FROM django_migrations",))[0] > 0
    with pytest.raises(errors.InsufficientPrivilege):
        run(APP_ROLE, ("DELETE FROM django_migrations",))


def test_reporting_role_reads_production_data_only(stored_event):
    assert run(REPORTING_ROLE, (f"SELECT count(*) FROM {EVENT_TABLE}",))[0] >= 1
    assert run(REPORTING_ROLE, ("SELECT count(*) FROM jobs_productionjob",))[0] >= 1
    for table in ("auth_user", "django_session", "django_admin_log", "auth_group"):
        with pytest.raises(errors.InsufficientPrivilege):
            run(REPORTING_ROLE, (f"SELECT 1 FROM {table} LIMIT 1",))


@pytest.mark.parametrize("statement", [
    f"INSERT INTO {EVENT_TABLE} (id) VALUES (gen_random_uuid())",
    f"UPDATE {EVENT_TABLE} SET quantity = 1",
    f"DELETE FROM {EVENT_TABLE}",
    "UPDATE jobs_productionjob SET planned_quantity = 1",
    "CREATE TABLE sneaky (id int)",
])
def test_reporting_role_is_read_only(stored_event, statement):
    with pytest.raises(errors.InsufficientPrivilege):
        run(REPORTING_ROLE, (statement,))


def test_privileges_cover_tables_created_later(stored_event):
    # apply_db_privileges resets grants from scratch, so it is safe to re-run
    # after every migration and leaves no stale privileges behind.
    apply_privileges(APP_ROLE, REPORTING_ROLE)
    with pytest.raises(errors.InsufficientPrivilege):
        run(APP_ROLE, (f"DELETE FROM {EVENT_TABLE}",))


def test_apply_command_refuses_missing_roles(db, settings):
    settings.DB_APP_USER = "no_such_role_" + uuid.uuid4().hex[:6]
    with pytest.raises(Exception, match="do not exist"):
        call_command("apply_db_privileges")


def test_role_check_flags_privileged_connections(db):
    # The test suite itself connects as the cluster superuser.
    result = check_current_role()
    assert result.privileged
    with pytest.raises(Exception, match="Refusing to serve"):
        call_command("check_db_role")
