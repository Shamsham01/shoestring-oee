"""Planned staffing only. These rows never create actual participation or production."""

import uuid
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.calendar.services import _assignments, _owning, _shift_runs
from apps.calendar.spans import crosses_midnight, occurrence_bounds, wall_to_utc


class ManningPlan(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    site = models.ForeignKey("masterdata.Site", on_delete=models.PROTECT)
    date = models.DateField(help_text="Local calendar date on which the plan starts.")
    shift = models.ForeignKey(
        "calendar.Shift", null=True, blank=True, on_delete=models.PROTECT,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["site", "date", "shift"], nulls_distinct=False,
                name="manning_plan_site_date_shift_unique",
            ),
        ]
        ordering = ["-date", "shift__name", "id"]

    def __str__(self):
        return f"{self.site} / {self.date} / {self.shift or 'All day'}"

    def clean(self):
        super().clean()
        if self.shift_id and self.site_id and self.shift.site_id != self.site_id:
            raise ValidationError({"shift": "The shift belongs to another site."})
        if self.shift_id and self.date and not _shift_runs(self.shift, self.date):
            raise ValidationError({"shift": "The shift does not run on this date."})

    def bounds(self):
        zone = ZoneInfo(self.site.time_zone)
        clocks = (self.shift.local_start, self.shift.local_end) if self.shift_id else (
            time.min, time.min)
        return occurrence_bounds(self.date, *clocks, zone)[:2]

    def to_instant(self, clock, *, is_end=False):
        zone = ZoneInfo(self.site.time_zone)
        day = self.date
        if (self.shift_id and crosses_midnight(self.shift.local_start, self.shift.local_end)
                and (clock < self.shift.local_start or is_end and clock == self.shift.local_end
                     == self.shift.local_start)):
            day += timedelta(days=1)
        if not self.shift_id and is_end and clock == time.min:
            day += timedelta(days=1)
        wall = datetime.combine(day, clock)
        instant = wall_to_utc(wall, zone)
        if instant.astimezone(zone).replace(tzinfo=None) != wall:
            raise ValidationError({"start_time": "This local time is skipped by a clock change."})
        return instant


class ManningAssignment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    plan = models.ForeignKey(ManningPlan, on_delete=models.CASCADE, related_name="assignments")
    workstation = models.ForeignKey("masterdata.Station", on_delete=models.PROTECT)
    operator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    note = models.CharField(max_length=80, blank=True, default="")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ends_at__gt=models.F("starts_at")),
                name="manning_assignment_order",
            ),
        ]
        indexes = [models.Index(fields=["operator", "starts_at"], name="manning_operator_start")]
        ordering = ["starts_at", "ends_at", "id"]

    def __str__(self):
        return f"{self.operator} / {self.workstation} / {self.starts_at}"

    def clean_window(self):
        if not self.plan_id or not self.workstation_id or not self.starts_at or not self.ends_at:
            return
        if self.workstation.site_id != self.plan.site_id or not self.workstation.is_active:
            raise ValidationError({"workstation": "Choose an active workstation at this site."})
        if self.plan.shift_id:
            # When the calendar places this shift, respect that same effective
            # site/department/area/station precedence. An entirely unplaced
            # definition can still serve as a template during rollout.
            placements = self.plan.shift.assignments.filter(
                effective_from__lte=self.plan.date,
            ).filter(models.Q(effective_to=None) | models.Q(effective_to__gte=self.plan.date))
            if placements.exists():
                _, owning = _owning(_assignments(self.workstation), self.plan.date)
                if not any(row.shift_id == self.plan.shift_id for row in owning):
                    raise ValidationError({
                        "workstation": "The calendar does not assign this shift to this station.",
                    })
        if self.ends_at <= self.starts_at:
            raise ValidationError({"end_time": "End must be after start."})
        start, end = self.plan.bounds()
        if self.starts_at < start or self.ends_at > end:
            raise ValidationError({"end_time": "The block must stay inside the plan window."})

    def clean(self):
        super().clean()
        self.clean_window()
        if (self.plan_id and self.operator_id and self.starts_at and self.ends_at
                and self.overlaps().exists()):
            raise ValidationError({"operator": "This operator already has an overlapping block."})

    def overlaps(self):
        return ManningAssignment.objects.filter(
            plan__site_id=self.plan.site_id, operator_id=self.operator_id,
            starts_at__lt=self.ends_at, ends_at__gt=self.starts_at,
        ).exclude(pk=self.pk)
