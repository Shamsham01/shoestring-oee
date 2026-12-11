"""Shift calendar. Times are local wall-clock values in the site's IANA zone.

Nothing in this app stores a shift as a UTC clock time. The read model computes
UTC instants when a caller asks for a workstation and an interval. Effective
dates keep a later edit from pretending it was always the rule. Editing a row
does not rewrite production events.
"""

import uuid

from django.contrib.postgres.fields import ArrayField
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.calendar.spans import fits_inside

LEVEL_WORKSTATION = "workstation"
LEVEL_ASSEMBLY_AREA = "assembly_area"
LEVEL_DEPARTMENT = "department"
LEVEL_SITE = "site"
ISO_WEEKDAYS = [1, 2, 3, 4, 5, 6, 7]


def scope_level(row) -> str:
    """Precedence name for a row. Workstation is the most specific."""

    if row.workstation_id:
        return LEVEL_WORKSTATION
    if row.assembly_area_id:
        return LEVEL_ASSEMBLY_AREA
    if row.department_id:
        return LEVEL_DEPARTMENT
    return LEVEL_SITE


def _dates(row):
    if (row.effective_from and row.effective_to is not None
            and row.effective_to < row.effective_from):
        raise ValidationError({"effective_to": "The effective end is before the start."})


def _same_site(row, other, field):
    if other is not None and row.site_id and other.site_id != row.site_id:
        raise ValidationError({field: "This record belongs to another site."})


def _scope(row):
    chosen = [
        name for name in ("department", "assembly_area", "workstation")
        if getattr(row, f"{name}_id")
    ]
    if len(chosen) > 1:
        raise ValidationError(
            "Set only one of department, assembly area, or workstation. "
            "Leave all three empty to cover the whole site.")
    for name in ("department", "assembly_area", "workstation"):
        if getattr(row, f"{name}_id"):
            _same_site(row, getattr(row, name), name)


def _days(values, *, field, required, low, high):
    days = list(values or [])
    if not days:
        if required:
            raise ValidationError({field: "Choose at least one day."})
        return []
    if any(isinstance(day, bool) or not isinstance(day, int) or day < low or day > high
           for day in days):
        raise ValidationError({
            field: f"Use whole numbers from {low} to {high}, without duplicates."})
    if len(days) != len(set(days)):
        raise ValidationError({field: "Days must not repeat."})
    return sorted(days)


def _one_scope(name):
    empty = Q(department__isnull=True, assembly_area__isnull=True, workstation__isnull=True)
    department = Q(department__isnull=False, assembly_area__isnull=True, workstation__isnull=True)
    area = Q(department__isnull=True, assembly_area__isnull=False, workstation__isnull=True)
    station = Q(department__isnull=True, assembly_area__isnull=True, workstation__isnull=False)
    return models.CheckConstraint(condition=empty | department | area | station, name=name)


def _open_ended(name):
    return models.CheckConstraint(
        condition=Q(effective_to__isnull=True) | Q(effective_to__gte=models.F("effective_from")),
        name=name)


class CalendarRow(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    site = models.ForeignKey("masterdata.Site", on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=160)
    effective_from = models.DateField()
    effective_to = models.DateField(
        null=True, blank=True,
        help_text="Last local date this row applies, inclusive. Empty means it stays in force.")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
        ordering = ["name", "effective_from"]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        _dates(self)


class Scoped(models.Model):
    """Optional place. Empty means the whole site. At most one place is set."""

    department = models.ForeignKey(
        "masterdata.Department", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    assembly_area = models.ForeignKey(
        "masterdata.AssemblyCell", on_delete=models.PROTECT, null=True, blank=True,
        related_name="+",
        help_text="Only an assembly area that already exists. A workstation with no area "
                  "is not given one.")
    workstation = models.ForeignKey(
        "masterdata.Station", on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        abstract = True

    def clean(self):
        super().clean()
        _scope(self)


class Shift(CalendarRow):
    """One named working window, in the site's local time.

    ``local_start`` and ``local_end`` are wall-clock times. They are not UTC.
    When ``local_end`` is at or before ``local_start``, the shift finishes on
    the next local date. ``Site.time_zone`` is the IANA zone used to compute
    UTC instants; it is not copied onto the row.
    """

    local_start = models.TimeField(help_text="Local wall-clock start. Not a UTC time.")
    local_end = models.TimeField(
        help_text="Local wall-clock end. At or before the start, it falls on the next date.")
    working_days = ArrayField(
        models.PositiveSmallIntegerField(), size=7,
        help_text="ISO weekdays the shift can run. Monday is 1 and Sunday is 7.")
    rotation_anchor = models.DateField(
        null=True, blank=True,
        help_text="Local date that is day 0 of a simple rotation. Empty when the shift "
                  "follows working days only.")
    rotation_length = models.PositiveSmallIntegerField(null=True, blank=True)
    rotation_on = ArrayField(
        models.PositiveSmallIntegerField(), default=list, blank=True,
        help_text="Offsets inside the rotation cycle, starting at 0, on which the shift runs.")

    class Meta(CalendarRow.Meta):
        abstract = False
        constraints = [
            _open_ended("shift_effective_order"),
            models.CheckConstraint(
                condition=Q(working_days__contained_by=ISO_WEEKDAYS) & Q(working_days__len__gte=1),
                name="shift_working_days_iso"),
            models.CheckConstraint(
                condition=(Q(rotation_anchor__isnull=True, rotation_length__isnull=True,
                             rotation_on=[])
                           | (Q(rotation_anchor__isnull=False, rotation_length__gte=1,
                                rotation_length__lte=366) & ~Q(rotation_on=[]))),
                name="shift_rotation_complete"),
        ]

    def clean(self):
        super().clean()
        self.working_days = _days(
            self.working_days, field="working_days", required=True, low=1, high=7)
        anchor = self.rotation_anchor
        length = self.rotation_length
        on = list(self.rotation_on or [])
        if anchor is None and length is None and not on:
            self.rotation_on = []
            return
        if anchor is None or length is None or not on:
            raise ValidationError(
                "A rotation needs an anchor date, a cycle length, and the days it works.")
        if not 1 <= length <= 366:
            raise ValidationError(
                {"rotation_length": "The cycle length must be between 1 and 366 days."})
        self.rotation_on = _days(on, field="rotation_on", required=True, low=0, high=length - 1)


class CalendarAssignment(CalendarRow, Scoped):
    """Places one shift at a site, department, assembly area, or workstation.

    Precedence, from most specific to least, is workstation, assembly area,
    department, then site. A more specific assignment replaces less specific
    ones for the local dates it covers. Two assignments at the same level that
    disagree are a conflict. The read model names the assignment that won.
    """

    shift = models.ForeignKey(Shift, on_delete=models.PROTECT, related_name="assignments")

    class Meta(CalendarRow.Meta):
        abstract = False
        constraints = [
            _open_ended("assignment_effective_order"),
            _one_scope("assignment_one_scope"),
        ]

    def clean(self):
        super().clean()
        _same_site(self, self.shift, "shift")


class Break(CalendarRow):
    """A planned break inside a shift. It is not planned production time."""

    shift = models.ForeignKey(Shift, on_delete=models.PROTECT, related_name="breaks")
    local_start = models.TimeField(help_text="Local wall-clock start. Not a UTC time.")
    local_end = models.TimeField(help_text="Local wall-clock end. Not a UTC time.")

    class Meta(CalendarRow.Meta):
        abstract = False
        constraints = [_open_ended("break_effective_order")]

    def clean(self):
        super().clean()
        _same_site(self, self.shift, "shift")
        if not fits_inside(self.shift.local_start, self.shift.local_end,
                           self.local_start, self.local_end):
            raise ValidationError("A break must sit inside its shift, including across midnight.")


class Holiday(CalendarRow, Scoped):
    """Local dates with no planned production from the shift calendar."""

    class Meta(CalendarRow.Meta):
        abstract = False
        constraints = [
            _open_ended("holiday_effective_order"),
            _one_scope("holiday_one_scope"),
        ]


class Overtime(CalendarRow, Scoped):
    """Extra planned production, in local wall-clock time, outside the usual shift."""

    shift = models.ForeignKey(
        Shift, on_delete=models.PROTECT, null=True, blank=True, related_name="overtime",
        help_text="When set, the extra time applies only on a day that shift is scheduled.")
    local_start = models.TimeField(help_text="Local wall-clock start. Not a UTC time.")
    local_end = models.TimeField(help_text="Local wall-clock end. Not a UTC time.")
    working_days = ArrayField(
        models.PositiveSmallIntegerField(), default=list, blank=True, size=7,
        help_text="ISO weekdays. Empty means every date in the effective range.")

    class Meta(CalendarRow.Meta):
        abstract = False
        constraints = [
            _open_ended("overtime_effective_order"),
            _one_scope("overtime_one_scope"),
            models.CheckConstraint(
                condition=Q(working_days__contained_by=ISO_WEEKDAYS),
                name="overtime_working_days_iso"),
        ]

    def clean(self):
        super().clean()
        if self.shift_id:
            _same_site(self, self.shift, "shift")
        self.working_days = _days(
            self.working_days, field="working_days", required=False, low=1, high=7)


class PlannedNonProduction(CalendarRow, Scoped):
    """Scheduled non-production inside the calendar. It is not a pause row."""

    shift = models.ForeignKey(
        Shift, on_delete=models.PROTECT, null=True, blank=True, related_name="non_production")
    local_start = models.TimeField(help_text="Local wall-clock start. Not a UTC time.")
    local_end = models.TimeField(help_text="Local wall-clock end. Not a UTC time.")
    working_days = ArrayField(
        models.PositiveSmallIntegerField(), default=list, blank=True, size=7,
        help_text="ISO weekdays. Empty means every date in the effective range.")

    class Meta(CalendarRow.Meta):
        abstract = False
        verbose_name = "planned non-production"
        constraints = [
            _open_ended("non_production_effective_order"),
            _one_scope("non_production_one_scope"),
            models.CheckConstraint(
                condition=Q(working_days__contained_by=ISO_WEEKDAYS),
                name="non_production_working_days_iso"),
        ]

    def clean(self):
        super().clean()
        if self.shift_id:
            _same_site(self, self.shift, "shift")
            if not fits_inside(self.shift.local_start, self.shift.local_end,
                               self.local_start, self.local_end):
                raise ValidationError(
                    "Planned non-production tied to a shift must sit inside that shift.")
        self.working_days = _days(
            self.working_days, field="working_days", required=False, low=1, high=7)


class CalendarException(CalendarRow, Scoped):
    """A temporary cancel or replacement of a shift's local hours."""

    class Kind(models.TextChoices):
        CANCEL = "CANCEL", "Cancel"
        REPLACE = "REPLACE", "Replace hours"

    kind = models.CharField(max_length=16, choices=Kind.choices)
    shift = models.ForeignKey(
        Shift, on_delete=models.PROTECT, null=True, blank=True, related_name="exceptions",
        help_text="Empty with Cancel applies to every shift in the scope.")
    local_start = models.TimeField(null=True, blank=True,
                                   help_text="Replacement local start. Cancel leaves this empty.")
    local_end = models.TimeField(null=True, blank=True,
                                 help_text="Replacement local end. Cancel leaves this empty.")
    working_days = ArrayField(
        models.PositiveSmallIntegerField(), default=list, blank=True, size=7,
        help_text="ISO weekdays. Empty means every date in the effective range.")

    class Meta(CalendarRow.Meta):
        abstract = False
        constraints = [
            _open_ended("exception_effective_order"),
            _one_scope("exception_one_scope"),
            models.CheckConstraint(
                condition=Q(kind__in=["CANCEL", "REPLACE"]),
                name="exception_kind_known"),
            models.CheckConstraint(
                condition=(Q(kind="REPLACE", local_start__isnull=False, local_end__isnull=False)
                           | Q(kind="CANCEL", local_start__isnull=True, local_end__isnull=True)),
                name="exception_hours_match_kind"),
            models.CheckConstraint(
                condition=Q(working_days__contained_by=ISO_WEEKDAYS),
                name="exception_working_days_iso"),
        ]

    def clean(self):
        super().clean()
        if self.shift_id:
            _same_site(self, self.shift, "shift")
        if self.kind == self.Kind.CANCEL:
            if self.local_start is not None or self.local_end is not None:
                raise ValidationError("A cancellation does not set start or end times.")
        elif self.kind == self.Kind.REPLACE:
            if self.local_start is None or self.local_end is None:
                raise ValidationError("A replacement needs a local start and a local end.")
            if self.shift_id is None:
                raise ValidationError({"shift": "A replacement names the shift it changes."})
        else:
            raise ValidationError({"kind": "Kind must be CANCEL or REPLACE."})
        self.working_days = _days(
            self.working_days, field="working_days", required=False, low=1, high=7)
