"""State rows that always exist, and the planned-quantity lock.

* Every job has a JobState row and every workstation a WorkstationState row:
  AFTER INSERT triggers create them (NOT_STARTED / idle) in the same transaction,
  and this migration creates them for jobs and workstations that already exist.
  A missing row is therefore a fault (``engine_state_invalid``), never "no active
  job" (docs/09 section 3.3).
* ``planned_quantity`` and ``quantity_mode`` cannot change once the job has any
  production event (R16; revisions are audited events in milestone 3b). While the
  job has no events, a change to the planned quantity is copied to its JobState.

The functions are owned by the migrator role, which owns the schema. They run with
the privileges of the caller (no SECURITY DEFINER).
"""

from django.db import migrations

FORWARD = r"""
CREATE FUNCTION shoestring_create_job_state() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO jobs_jobstate (job_id, status, current_planned_quantity, processed_total,
                               last_job_sequence, short_closed, short_close_reason,
                               over_produced)
    VALUES (NEW.id, 'NOT_STARTED', NEW.planned_quantity, 0, 0, false, '', false);
    RETURN NULL;
END;
$$;

CREATE TRIGGER production_job_create_state
    AFTER INSERT ON jobs_productionjob
    FOR EACH ROW EXECUTE FUNCTION shoestring_create_job_state();

CREATE FUNCTION shoestring_create_workstation_state() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO jobs_workstationstate (station_id, last_station_sequence)
    VALUES (NEW.id, 0);
    RETURN NULL;
END;
$$;

CREATE TRIGGER station_create_state
    AFTER INSERT ON masterdata_station
    FOR EACH ROW EXECUTE FUNCTION shoestring_create_workstation_state();

CREATE FUNCTION shoestring_lock_job_plan() RETURNS trigger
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

CREATE TRIGGER production_job_lock_plan
    BEFORE UPDATE OF planned_quantity, quantity_mode ON jobs_productionjob
    FOR EACH ROW EXECUTE FUNCTION shoestring_lock_job_plan();

INSERT INTO jobs_jobstate (job_id, status, current_planned_quantity, processed_total,
                           last_job_sequence, short_closed, short_close_reason, over_produced)
SELECT id, 'NOT_STARTED', planned_quantity, 0, 0, false, '', false FROM jobs_productionjob
ON CONFLICT (job_id) DO NOTHING;

INSERT INTO jobs_workstationstate (station_id, last_station_sequence)
SELECT id, 0 FROM masterdata_station
ON CONFLICT (station_id) DO NOTHING;

REVOKE ALL ON FUNCTION shoestring_create_job_state() FROM PUBLIC;
REVOKE ALL ON FUNCTION shoestring_create_workstation_state() FROM PUBLIC;
REVOKE ALL ON FUNCTION shoestring_lock_job_plan() FROM PUBLIC;
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS production_job_lock_plan ON jobs_productionjob;
DROP TRIGGER IF EXISTS station_create_state ON masterdata_station;
DROP TRIGGER IF EXISTS production_job_create_state ON jobs_productionjob;
DROP FUNCTION IF EXISTS shoestring_lock_job_plan();
DROP FUNCTION IF EXISTS shoestring_create_workstation_state();
DROP FUNCTION IF EXISTS shoestring_create_job_state();
"""


class Migration(migrations.Migration):
    dependencies = [("jobs", "0002_production_state"), ("events", "0004_guard_assigns_order")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
