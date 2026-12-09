"""The append-only guard also protects the recording order.

On INSERT the guard now rejects a row whose ``sequence`` is not the value the
column default has just drawn from the sequence, so the recording order is always
assigned by the database and cannot be supplied by the application. Everything
else in the guard (txid stamping, UPDATE/DELETE/TRUNCATE rejection, maintenance
flag) is unchanged from migration 0002.
"""

from django.db import migrations

GUARD = r"""
CREATE OR REPLACE FUNCTION shoestring_production_event_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    drawn bigint;
BEGIN
    IF TG_OP = 'INSERT' THEN
        NEW.txid := pg_current_xact_id()::text::bigint;
        -- SEQUENCE CHECK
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
REVOKE ALL ON FUNCTION shoestring_production_event_guard() FROM PUBLIC;
"""

SEQUENCE_CHECK = r"""
        -- currval is the value the column default drew for this row. It is undefined
        -- if the default was bypassed and nothing was drawn in this session.
        BEGIN
            drawn := currval('events_productionevent_sequence_seq');
        EXCEPTION WHEN object_not_in_prerequisite_state THEN
            drawn := NULL;
        END;
        IF NEW.sequence IS DISTINCT FROM drawn THEN
            RAISE EXCEPTION 'events_productionevent.sequence is assigned by the database'
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;"""

FORWARD = GUARD.replace("        -- SEQUENCE CHECK", SEQUENCE_CHECK)
REVERSE = GUARD.replace("        -- SEQUENCE CHECK\n", "")


class Migration(migrations.Migration):
    dependencies = [("events", "0003_event_ordering")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
