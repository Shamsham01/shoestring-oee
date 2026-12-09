"""Keep projection state aligned with the job plan, and stop state-row deletes.

``shoestring_lock_job_plan`` still refuses a plan change after the first event,
before it touches ``JobState``. The copy of ``planned_quantity`` moves to
``AFTER UPDATE``, so the new guard sees the job's new plan and a pre-start edit
still matches. The guard has no bypass: milestone 3b must add a maintenance flag
the runtime role cannot set before a revised plan may be stored.

Deleting ``jobs_jobstate`` or ``jobs_workstationstate`` is revoked from the
runtime role when that role already exists. ``apply_db_privileges`` is what
keeps the grant that way after every migration.
"""

from django.db import migrations

FORWARD = r"""
CREATE OR REPLACE FUNCTION shoestring_lock_job_plan() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.planned_quantity IS DISTINCT FROM OLD.planned_quantity
       OR NEW.quantity_mode IS DISTINCT FROM OLD.quantity_mode THEN
        IF EXISTS (SELECT 1 FROM events_productionevent WHERE job_id = OLD.id) THEN
            RAISE EXCEPTION 'job %: planned quantity and quantity mode cannot change after '
                            'production has started', OLD.job_number
                USING ERRCODE = 'integrity_constraint_violation',
                      HINT = 'Authorised planned quantity revisions arrive in milestone 3b.';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION shoestring_copy_job_plan() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    -- AFTER UPDATE, so jobs_productionjob.planned_quantity is already NEW
    -- when the JobState guard reads it. A BEFORE UPDATE copy would still see
    -- the old plan and reject a legitimate pre-start edit.
    IF NEW.planned_quantity IS DISTINCT FROM OLD.planned_quantity
       OR NEW.quantity_mode IS DISTINCT FROM OLD.quantity_mode THEN
        UPDATE jobs_jobstate SET current_planned_quantity = NEW.planned_quantity
         WHERE job_id = NEW.id;
    END IF;
    RETURN NULL;
END;
$$;

CREATE TRIGGER production_job_copy_plan
    AFTER UPDATE OF planned_quantity, quantity_mode ON jobs_productionjob
    FOR EACH ROW EXECUTE FUNCTION shoestring_copy_job_plan();

CREATE OR REPLACE FUNCTION shoestring_guard_planned_quantity() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    plan integer;
BEGIN
    IF NEW.current_planned_quantity IS DISTINCT FROM OLD.current_planned_quantity THEN
        SELECT planned_quantity INTO plan FROM jobs_productionjob WHERE id = NEW.job_id;
        IF plan IS NULL OR NEW.current_planned_quantity IS DISTINCT FROM plan THEN
            -- No SET-able bypass. Milestone 3b adds a maintenance flag the
            -- runtime role cannot turn on, and only then may a revised plan
            -- be stored. reset and the plan-lock copy write the job's own
            -- planned_quantity, which this check allows.
            RAISE EXCEPTION 'job %: current_planned_quantity must equal the job planned_quantity',
                            NEW.job_id
                USING ERRCODE = 'integrity_constraint_violation',
                      HINT = 'Milestone 3b must add a maintenance flag the runtime role cannot '
                             'set before a revised plan may be stored.';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER jobstate_guard_planned_quantity
    BEFORE UPDATE OF current_planned_quantity ON jobs_jobstate
    FOR EACH ROW EXECUTE FUNCTION shoestring_guard_planned_quantity();

REVOKE ALL ON FUNCTION shoestring_copy_job_plan() FROM PUBLIC;
REVOKE ALL ON FUNCTION shoestring_guard_planned_quantity() FROM PUBLIC;
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS jobstate_guard_planned_quantity ON jobs_jobstate;
DROP TRIGGER IF EXISTS production_job_copy_plan ON jobs_productionjob;
DROP FUNCTION IF EXISTS shoestring_guard_planned_quantity();
DROP FUNCTION IF EXISTS shoestring_copy_job_plan();

CREATE OR REPLACE FUNCTION shoestring_lock_job_plan() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.planned_quantity IS DISTINCT FROM OLD.planned_quantity
       OR NEW.quantity_mode IS DISTINCT FROM OLD.quantity_mode THEN
        IF EXISTS (SELECT 1 FROM events_productionevent WHERE job_id = OLD.id) THEN
            RAISE EXCEPTION 'job %: planned quantity and quantity mode cannot change after '
                            'production has started', OLD.job_number
                USING ERRCODE = 'integrity_constraint_violation',
                      HINT = 'Authorised planned quantity revisions arrive in milestone 3b.';
        END IF;
        UPDATE jobs_jobstate SET current_planned_quantity = NEW.planned_quantity
         WHERE job_id = NEW.id;
    END IF;
    RETURN NEW;
END;
$$;
"""


def _role_exists(cursor, role):
    cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role])
    return cursor.fetchone() is not None


def revoke_state_deletes(apps, schema_editor):
    from django.conf import settings

    role = settings.DB_APP_USER
    if not role:
        return
    connection = schema_editor.connection
    quoted = connection.ops.quote_name(role)
    with connection.cursor() as cursor:
        if not _role_exists(cursor, role):
            return
        cursor.execute(
            "REVOKE DELETE ON TABLE jobs_jobstate, jobs_workstationstate FROM " + quoted
        )


def restore_state_deletes(apps, schema_editor):
    from django.conf import settings

    role = settings.DB_APP_USER
    if not role:
        return
    connection = schema_editor.connection
    quoted = connection.ops.quote_name(role)
    with connection.cursor() as cursor:
        if not _role_exists(cursor, role):
            return
        cursor.execute(
            "GRANT DELETE ON TABLE jobs_jobstate, jobs_workstationstate TO " + quoted
        )


class Migration(migrations.Migration):

    dependencies = [
        ("jobs", "0004_creation_fingerprint"),
    ]

    operations = [
        migrations.RunSQL(FORWARD, REVERSE),
        migrations.RunPython(revoke_state_deletes, restore_state_deletes),
    ]
