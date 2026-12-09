"""Database-level append-only protection for events_productionevent.

* BEFORE INSERT: stamps ``txid`` with the inserting transaction id (64-bit, no
  wraparound), used by the reporting watermark.
* BEFORE UPDATE / DELETE (row) and BEFORE TRUNCATE (statement): rejected unless the
  current transaction has set ``shoestring_oee.allow_event_maintenance = 'on'``.

Schema migrations (ALTER TABLE, CREATE INDEX, DROP TABLE) are not row operations
and are unaffected. A data migration that must rewrite events sets the flag with
``SET LOCAL`` inside its transaction; see apps/events/maintenance.py and docs/06.
The flag is a safety interlock against accidental mutation, not a security
boundary: any role that can connect could set it.
"""

from django.db import migrations

FORWARD = r"""
CREATE OR REPLACE FUNCTION shoestring_production_event_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        NEW.txid := pg_current_xact_id()::text::bigint;
        RETURN NEW;
    END IF;
    IF coalesce(current_setting('shoestring_oee.allow_event_maintenance', true), '') = 'on' THEN
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        ELSIF TG_OP = 'UPDATE' THEN
            RETURN NEW;
        END IF;
        RETURN NULL;
    END IF;
    RAISE EXCEPTION 'events_productionevent is append-only: % is not permitted', TG_OP
        USING ERRCODE = 'integrity_constraint_violation',
              HINT = 'Record a correcting event instead.';
END;
$$;

CREATE TRIGGER production_event_guard_row
    BEFORE INSERT OR UPDATE OR DELETE ON events_productionevent
    FOR EACH ROW EXECUTE FUNCTION shoestring_production_event_guard();

CREATE TRIGGER production_event_guard_truncate
    BEFORE TRUNCATE ON events_productionevent
    FOR EACH STATEMENT EXECUTE FUNCTION shoestring_production_event_guard();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS production_event_guard_truncate ON events_productionevent;
DROP TRIGGER IF EXISTS production_event_guard_row ON events_productionevent;
DROP FUNCTION IF EXISTS shoestring_production_event_guard();
"""


class Migration(migrations.Migration):
    dependencies = [("events", "0001_initial")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
