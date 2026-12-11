"""Who was on a job, from one actual time to another.

This is not an authentication session, not a production session, and not the
job lifecycle. Login does not create a row. Logout does not close one. The
scheduled shift is the shift the operator confirmed from the workstation
calendar. A missing or conflicting calendar does not invent a shift id.
"""

import uuid

from django.conf import settings
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateTimeRangeField, RangeOperators
from django.db import models
from django.db.models import F, Func, Q


class DataQuality(models.TextChoices):
    CONFIRMED = "CONFIRMED", "Confirmed"
    UNCERTAIN = "UNCERTAIN", "Uncertain"


class TsTzRange(Func):
    """Inclusive start, exclusive end. A null end is unbounded, so an open row overlaps."""

    function = "tstzrange"
    output_field = DateTimeRangeField()


class ParticipationInterval(models.Model):
    """One operator on one shift, and on one job once they have joined.

    ``started_at`` is the actual participation start. ``recorded_at`` is when
    this row was stored. ``ended_at`` is the actual end, empty while the
    interval is open. A row with no job is time on the shift and not on a job,
    and labour totals skip it. Overlaps are rejected for the same operator and
    the same job. Two operators on one job may overlap.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    operator = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="participation_intervals")
    scheduled_shift = models.ForeignKey(
        "calendar.Shift", on_delete=models.PROTECT, related_name="participation_intervals",
        help_text="The shift the operator confirmed. Later calendar edits do not rewrite it.")
    started_at = models.DateTimeField(help_text="Actual participation start. Not the login time.")
    recorded_at = models.DateTimeField(
        auto_now_add=True, help_text="When this row was stored. Not a guessed shop-floor time.")
    workstation = models.ForeignKey(
        "masterdata.Station", on_delete=models.PROTECT, related_name="participation_intervals")
    job = models.ForeignKey(
        "jobs.ProductionJob", on_delete=models.PROTECT, null=True, blank=True,
        related_name="participation_intervals",
        help_text="Empty while the operator is on the shift and not on a job.")
    ended_at = models.DateTimeField(
        null=True, blank=True,
        help_text="Actual participation end. Empty while the interval is open.")
    data_quality = models.CharField(max_length=16, choices=DataQuality.choices)

    class Meta:
        ordering = ["started_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(data_quality__in=DataQuality.values),
                name="participation_quality_known"),
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True) | Q(ended_at__gt=F("started_at")),
                name="participation_end_after_start"),
            models.UniqueConstraint(
                fields=["operator"],
                condition=Q(job__isnull=True, ended_at__isnull=True),
                name="uniq_open_participation_without_job"),
            ExclusionConstraint(
                name="participation_no_overlap_operator_job",
                expressions=[
                    (TsTzRange("started_at", "ended_at"), RangeOperators.OVERLAPS),
                    ("operator", RangeOperators.EQUAL),
                    ("job", RangeOperators.EQUAL),
                ],
                condition=Q(job__isnull=False),
            ),
        ]
        indexes = [
            models.Index(fields=["operator", "started_at"], name="participation_operator_time"),
            models.Index(fields=["workstation", "started_at"], name="participation_station_time"),
            models.Index(fields=["job", "started_at"], name="participation_job_time"),
        ]

    def __str__(self):
        job = self.job_id or "no job"
        return f"{self.operator_id} {job} from {self.started_at}"
