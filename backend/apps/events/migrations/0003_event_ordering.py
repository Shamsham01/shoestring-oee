"""Deterministic event ordering (docs/09 section 3.4).

Adds the recording ``sequence`` (the replay order) and the per-command, per-job and
per-workstation ordering columns, plus the production session id.

Upgrade: existing events (Phase 2 / 2.1) are numbered in a deterministic order:
received time, then inserting transaction, then occurrence time, then id. This is
the only row rewrite and it runs under the documented maintenance flag
(``SET LOCAL shoestring_oee.allow_event_maintenance``, see apps/events/maintenance.py)
inside the migration transaction. No other event data changes. The other new
columns are nullable and stay NULL for existing events.
"""

from django.db import migrations, models

import apps.events.models

SEQUENCE = "events_productionevent_sequence_seq"

FORWARD = rf"""
CREATE SEQUENCE {SEQUENCE} AS bigint MINVALUE 1;
ALTER TABLE events_productionevent ADD COLUMN sequence bigint;
SELECT set_config('shoestring_oee.allow_event_maintenance', 'on', true);
UPDATE events_productionevent AS e SET sequence = o.position
  FROM (SELECT id, row_number() OVER (ORDER BY received_at, txid, occurred_at, id) AS position
          FROM events_productionevent) AS o
 WHERE e.id = o.id;
SELECT set_config('shoestring_oee.allow_event_maintenance', 'off', true);
SELECT setval('{SEQUENCE}', coalesce(max(sequence), 0) + 1, false) FROM events_productionevent;
ALTER SEQUENCE {SEQUENCE} OWNED BY events_productionevent.sequence;
ALTER TABLE events_productionevent
    ALTER COLUMN sequence SET DEFAULT nextval('{SEQUENCE}'),
    ALTER COLUMN sequence SET NOT NULL,
    ADD CONSTRAINT events_productionevent_sequence_key UNIQUE (sequence);
"""

REVERSE = rf"""
ALTER TABLE events_productionevent DROP COLUMN sequence;
DROP SEQUENCE IF EXISTS {SEQUENCE};
"""


class Migration(migrations.Migration):
    dependencies = [("events", "0002_append_only_guard")]

    operations = [
        migrations.AlterField(
            model_name="productionevent",
            name="event_type",
            field=models.CharField(
                choices=[
                    ("JOB_STARTED", "Job Started"), ("JOB_PAUSED", "Job Paused"),
                    ("JOB_RESUMED", "Job Resumed"), ("JOB_COMPLETED", "Job Completed"),
                    ("QUANTITY_RECORDED", "Quantity Recorded"),
                    ("DOWNTIME_STARTED", "Downtime Started"),
                    ("DOWNTIME_ENDED", "Downtime Ended"),
                    ("DOWNTIME_REASON_SET", "Downtime Reason Set"),
                    ("SCRAP_RECORDED", "Scrap Recorded"), ("REWORK_RECORDED", "Rework Recorded"),
                    ("STANDARD_PROPOSED", "Standard Proposed"),
                    ("STANDARD_APPROVED", "Standard Approved"),
                    ("STANDARD_REVISED", "Standard Revised"),
                    ("EVENT_CORRECTED", "Event Corrected"), ("EVENT_VOIDED", "Event Voided"),
                    ("SESSION_SUSPENDED", "Session Suspended"),
                    ("PAUSE_REASON_SET", "Pause Reason Set"),
                ],
                max_length=32,
            ),
        ),
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunSQL(FORWARD, REVERSE)],
            state_operations=[
                migrations.AddField(
                    model_name="productionevent",
                    name="sequence",
                    field=models.BigIntegerField(
                        db_default=apps.events.models.NextSequenceValue(), editable=False,
                        help_text="Recording order; the replay order.", unique=True),
                ),
            ],
        ),
        migrations.AddField(
            model_name="productionevent",
            name="command_id",
            field=models.UUIDField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name="productionevent",
            name="command_index",
            field=models.PositiveSmallIntegerField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name="productionevent",
            name="job_sequence",
            field=models.PositiveIntegerField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name="productionevent",
            name="station_sequence",
            field=models.PositiveIntegerField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name="productionevent",
            name="session_id",
            field=models.UUIDField(
                blank=True, editable=False, null=True,
                help_text="Production session (no foreign key: events must not depend on "
                          "projections)."),
        ),
        migrations.AlterModelOptions(name="productionevent", options={"ordering": ["sequence"]}),
        migrations.AddIndex(
            model_name="productionevent",
            index=models.Index(fields=["session_id", "sequence"], name="event_session_seq_idx"),
        ),
        migrations.AddConstraint(
            model_name="productionevent",
            constraint=models.CheckConstraint(condition=models.Q(sequence__gte=1),
                                              name="event_sequence_positive"),
        ),
        migrations.AddConstraint(
            model_name="productionevent",
            constraint=models.CheckConstraint(
                condition=(models.Q(command_id__isnull=True, command_index__isnull=True)
                           | models.Q(command_id__isnull=False, command_index__isnull=False,
                                      command_index__gte=1)),
                name="event_command_position_paired"),
        ),
        migrations.AddConstraint(
            model_name="productionevent",
            constraint=models.CheckConstraint(
                condition=(models.Q(job_sequence__isnull=True)
                           | models.Q(job__isnull=False, job_sequence__gte=1)),
                name="event_job_sequence_needs_job"),
        ),
        migrations.AddConstraint(
            model_name="productionevent",
            constraint=models.CheckConstraint(
                condition=(models.Q(station_sequence__isnull=True)
                           | models.Q(station__isnull=False, station_sequence__gte=1)),
                name="event_station_sequence_needs_station"),
        ),
        migrations.AddConstraint(
            model_name="productionevent",
            constraint=models.CheckConstraint(
                condition=(models.Q(session_id__isnull=True)
                           | models.Q(job__isnull=False, station__isnull=False,
                                      command_id__isnull=False, job_sequence__isnull=False,
                                      station_sequence__isnull=False)),
                name="event_session_event_fully_ordered"),
        ),
        migrations.AddConstraint(
            model_name="productionevent",
            constraint=models.UniqueConstraint(fields=["command_id", "command_index"],
                                               name="uniq_event_command_position"),
        ),
        migrations.AddConstraint(
            model_name="productionevent",
            constraint=models.UniqueConstraint(fields=["job", "job_sequence"],
                                               name="uniq_event_job_sequence"),
        ),
        migrations.AddConstraint(
            model_name="productionevent",
            constraint=models.UniqueConstraint(fields=["station", "station_sequence"],
                                               name="uniq_event_station_sequence"),
        ),
    ]
