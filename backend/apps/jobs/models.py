"""Production jobs and their projected production state.

A job is what should be produced (product, operation, planned quantity). What has
happened to it is recorded only as production events. The projection tables below
(job state, workstation state, sessions, pauses) hold the current state derived
from those events: the state the production engine needs (docs/09 section 3.3).
They are written only by the jobs projector, in the same transaction as the
events they derive from, and can be rebuilt from the events in `sequence`
order. They hold nothing that is not in the event store.

Every job and every workstation always has its state row (created by database
triggers, migration jobs 0003), so a missing row is a fault, never "no history".
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.masterdata.models import (
    AssemblyCell,
    Operation,
    PauseClassification,
    Product,
    Site,
    Station,
)

# The original plan. An authorised revision does not write these columns.
PLAN_FIELDS = ("planned_quantity", "quantity_mode")


def default_quality_policy_id():
    """Policy in force for a job created outside the command service."""
    from apps.quality.policy import policy_for_new_job
    return policy_for_new_job().pk


class ProductionJob(models.Model):
    class QuantityMode(models.TextChoices):
        SINGLE_UNIT = "SINGLE_UNIT", "Single unit"
        BATCH = "BATCH", "Batch"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    site = models.ForeignKey(Site, on_delete=models.PROTECT)
    job_number = models.CharField(max_length=64)
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    operation = models.ForeignKey(Operation, on_delete=models.PROTECT)
    cell = models.ForeignKey(AssemblyCell, on_delete=models.PROTECT, null=True, blank=True,
                             help_text="Planned cell; the cell actually used is on each event.")
    station = models.ForeignKey(
        Station, on_delete=models.PROTECT, null=True, blank=True, related_name="assigned_jobs",
        verbose_name="assigned workstation",
        help_text="Operators see the jobs assigned to their workstation. The job can still "
                  "be started at another workstation.")
    quantity_mode = models.CharField(max_length=16, choices=QuantityMode.choices)
    planned_quantity = models.PositiveIntegerField(
        default=1,
        help_text="The original planned quantity (R16). Single-unit jobs default to 1. "
                  "It cannot be changed once the job has any production event. An "
                  "authorised revision is a PLAN_REVISED event and changes only the "
                  "current plan on the job's state row.")
    order = models.ForeignKey(
        "orders.ProductionOrder", on_delete=models.PROTECT, null=True, blank=True,
        related_name="jobs",
        help_text="Set when the job is created. Existing jobs stay unassigned, and the "
                  "link cannot be changed afterwards. A later split of remaining plan "
                  "would be another job on the same order.")
    step_sequence = models.PositiveIntegerField(null=True, blank=True, editable=False)
    external_reference = models.CharField(
        max_length=120, blank=True,
        help_text="Free-text note. It is not the production order.")
    creation_key = models.CharField(
        max_length=120, unique=True, null=True, blank=True, editable=False,
        help_text="Idempotency key of the request that created the job, if created by the "
                  "command service.")
    creation_fingerprint = models.CharField(
        max_length=64, blank=True, default="", editable=False,
        help_text="SHA-256 of that request. The same key with a different fingerprint is rejected.")
    scan_identity = models.CharField(
        max_length=160, blank=True, default="",
        help_text="The scan text plus the resolved item or order, when an operator created "
                  "the job from a scan. A repeat of that scan selects the open job.")
    quality_policy = models.ForeignKey(
        "quality.QualityPolicy",
        on_delete=models.PROTECT,
        related_name="jobs",
        default=default_quality_policy_id,
        help_text="The quality policy in force when this job was created. It does not change "
                  "when a later policy is selected.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["site", "job_number"], name="uniq_job_site_number"),
            models.UniqueConstraint(
                fields=["order", "step_sequence"], condition=Q(step_sequence__isnull=False),
                name="uniq_job_order_pull_step"),
            models.CheckConstraint(
                condition=Q(step_sequence__isnull=True)
                | Q(step_sequence__gte=1, order__isnull=False, station__isnull=False),
                name="job_pull_step_fields_consistent"),
            models.CheckConstraint(condition=Q(planned_quantity__gte=1),
                                   name="job_planned_quantity_positive"),
            models.CheckConstraint(condition=Q(quantity_mode__in=["SINGLE_UNIT", "BATCH"]),
                                   name="job_quantity_mode_valid"),
        ]
        indexes = [
            models.Index(
                fields=["scan_identity"],
                name="job_scan_identity_idx",
                condition=~Q(scan_identity=""),
            ),
        ]

    def __str__(self):
        return self.job_number

    @property
    def plan_locked(self) -> bool:
        """True once the job has any production event: planned quantity and quantity mode
        are then fixed (the database trigger from migration jobs 0003 enforces it)."""
        return self.pk is not None and self.productionevent_set.exists()


class JobStatus(models.TextChoices):
    NOT_STARTED = "NOT_STARTED"
    IN_PROGRESS = "IN_PROGRESS"
    SUSPENDED = "SUSPENDED"
    COMPLETED = "COMPLETED"


class SessionState(models.TextChoices):
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    ENDED = "ENDED"


class EndReason(models.TextChoices):
    SUSPENDED_SWITCH = "SUSPENDED_SWITCH"
    SUSPENDED_MANUAL = "SUSPENDED_MANUAL"
    COMPLETED = "COMPLETED"


class ClassificationStatus(models.TextChoices):
    UNVERIFIED = "UNVERIFIED", "Unverified"
    OPERATOR_RECORDED = "OPERATOR_RECORDED", "Operator recorded"


CURRENT_STATES = [SessionState.ACTIVE, SessionState.PAUSED]


class ProductionSession(models.Model):
    """One job being worked at one workstation, from start to suspension or completion."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.ForeignKey(ProductionJob, on_delete=models.PROTECT, related_name="sessions")
    station = models.ForeignKey(Station, on_delete=models.PROTECT, related_name="sessions")
    cell = models.ForeignKey(AssemblyCell, on_delete=models.PROTECT, null=True, blank=True)
    state = models.CharField(max_length=16, choices=SessionState.choices)
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    end_reason = models.CharField(max_length=24, choices=EndReason.choices, blank=True)
    started_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                   null=True, blank=True, related_name="+")
    started_event = models.OneToOneField("events.ProductionEvent", on_delete=models.PROTECT,
                                         related_name="+")
    last_event = models.ForeignKey("events.ProductionEvent", on_delete=models.PROTECT,
                                   related_name="+")
    last_event_at = models.DateTimeField()

    class Meta:
        ordering = ["-started_at"]
        constraints = [
            models.CheckConstraint(condition=Q(state__in=SessionState.values),
                                   name="session_state_valid"),
            models.CheckConstraint(condition=Q(end_reason__in=["", *EndReason.values]),
                                   name="session_end_reason_valid"),
            models.CheckConstraint(
                condition=(Q(state__in=CURRENT_STATES, ended_at__isnull=True, end_reason="")
                           | (Q(state=SessionState.ENDED, ended_at__isnull=False)
                              & ~Q(end_reason=""))),
                name="session_end_matches_state"),
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True) | Q(ended_at__gte=F("started_at")),
                name="session_ends_after_start"),
            models.CheckConstraint(condition=Q(last_event_at__gte=F("started_at")),
                                   name="session_last_event_after_start"),
            # Decision 4: one current session per workstation, and per job.
            models.UniqueConstraint(fields=["station"], condition=Q(state__in=CURRENT_STATES),
                                    name="uniq_current_session_per_station"),
            models.UniqueConstraint(fields=["job"], condition=Q(state__in=CURRENT_STATES),
                                    name="uniq_current_session_per_job"),
        ]
        indexes = [models.Index(fields=["job", "started_at"], name="session_job_time_idx"),
                   models.Index(fields=["station", "started_at"],
                                name="session_station_time_idx")]

    def __str__(self):
        return f"{self.job} at {self.station} ({self.state})"


class JobState(models.Model):
    """Current production state of one job. One row per job, always."""

    job = models.OneToOneField(ProductionJob, on_delete=models.CASCADE, primary_key=True,
                               related_name="state")
    status = models.CharField(max_length=16, choices=JobStatus.choices,
                              default=JobStatus.NOT_STARTED)
    current_planned_quantity = models.PositiveIntegerField(
        help_text="The original planned quantity, or the latest PLAN_REVISED event.")
    processed_total = models.PositiveIntegerField(default=0)
    current_session = models.OneToOneField(ProductionSession, on_delete=models.PROTECT,
                                           null=True, blank=True, related_name="+")
    first_started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    last_event = models.ForeignKey("events.ProductionEvent", on_delete=models.PROTECT,
                                   null=True, blank=True, related_name="+")
    last_event_at = models.DateTimeField(null=True, blank=True)
    last_job_sequence = models.PositiveIntegerField(
        default=0, help_text="job_sequence of the latest event of this job (0: none).")
    short_closed = models.BooleanField(default=False)
    short_close_reason = models.CharField(max_length=200, blank=True)
    over_produced = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(status__in=JobStatus.values),
                                   name="jobstate_status_valid"),
            models.CheckConstraint(condition=Q(current_planned_quantity__gte=1),
                                   name="jobstate_planned_quantity_positive"),
            models.CheckConstraint(
                condition=(Q(status=JobStatus.IN_PROGRESS, current_session__isnull=False)
                           | (~Q(status=JobStatus.IN_PROGRESS)
                              & Q(current_session__isnull=True))),
                name="jobstate_current_session_iff_in_progress"),
            models.CheckConstraint(
                condition=(Q(last_event__isnull=True, last_event_at__isnull=True,
                             last_job_sequence=0)
                           | Q(last_event__isnull=False, last_event_at__isnull=False,
                               last_job_sequence__gte=1)),
                name="jobstate_last_event_fields_together"),
            models.CheckConstraint(
                condition=Q(status=JobStatus.NOT_STARTED) | Q(last_event_at__isnull=False),
                name="jobstate_started_job_has_last_event"),
            models.CheckConstraint(
                condition=(Q(status=JobStatus.COMPLETED, completed_at__isnull=False)
                           | (~Q(status=JobStatus.COMPLETED) & Q(completed_at__isnull=True))),
                name="jobstate_completed_at_iff_completed"),
            # over_produced is set as soon as a confirmed quantity passes the plan.
            models.CheckConstraint(
                condition=Q(short_closed=False) | Q(status=JobStatus.COMPLETED),
                name="jobstate_short_close_only_when_completed"),
            models.CheckConstraint(condition=~Q(short_closed=True, over_produced=True),
                                   name="jobstate_not_both_short_and_over"),
            models.CheckConstraint(
                condition=~Q(status=JobStatus.COMPLETED) | Q(processed_total__gte=1),
                name="jobstate_completed_job_processed_something"),
            models.CheckConstraint(
                condition=(Q(short_closed=True) & ~Q(short_close_reason=""))
                | Q(short_closed=False, short_close_reason=""),
                name="jobstate_short_close_has_reason"),
        ]

    def __str__(self):
        return f"{self.job_id}: {self.status}"


class WorkstationState(models.Model):
    """Current production state of one workstation. One row per workstation, always."""

    station = models.OneToOneField(Station, on_delete=models.CASCADE, primary_key=True,
                                   related_name="production_state")
    current_session = models.OneToOneField(ProductionSession, on_delete=models.PROTECT,
                                           null=True, blank=True, related_name="+")
    last_event = models.ForeignKey("events.ProductionEvent", on_delete=models.PROTECT,
                                   null=True, blank=True, related_name="+")
    last_event_at = models.DateTimeField(null=True, blank=True)
    last_station_sequence = models.PositiveIntegerField(
        default=0, help_text="station_sequence of the latest event here (0: none).")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(Q(last_event__isnull=True, last_event_at__isnull=True,
                             last_station_sequence=0)
                           | Q(last_event__isnull=False, last_event_at__isnull=False,
                               last_station_sequence__gte=1)),
                name="workstationstate_last_event_fields_together"),
            models.CheckConstraint(
                condition=Q(current_session__isnull=True) | Q(last_event__isnull=False),
                name="workstationstate_current_session_has_history"),
        ]

    def __str__(self):
        return f"{self.station_id}: {self.current_session_id or 'idle'}"


class PauseInterval(models.Model):
    """One pause of a session, identified by its JOB_PAUSED event."""

    pause_event = models.OneToOneField("events.ProductionEvent", on_delete=models.PROTECT,
                                       primary_key=True, related_name="+")
    session = models.ForeignKey(ProductionSession, on_delete=models.PROTECT,
                                related_name="pauses")
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    reason = models.ForeignKey("masterdata.ReasonCode", on_delete=models.PROTECT, null=True,
                               blank=True, related_name="+")
    classification = models.CharField(max_length=32, choices=PauseClassification.choices,
                                      default=PauseClassification.UNKNOWN_INTERRUPTION)
    classification_status = models.CharField(max_length=24,
                                             choices=ClassificationStatus.choices,
                                             default=ClassificationStatus.UNVERIFIED)
    reason_event = models.OneToOneField("events.ProductionEvent", on_delete=models.PROTECT,
                                        null=True, blank=True, related_name="+")
    reason_set_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                      null=True, blank=True, related_name="+")
    reason_set_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["started_at"]
        constraints = [
            models.CheckConstraint(condition=Q(classification__in=PauseClassification.values),
                                   name="pause_classification_valid"),
            models.CheckConstraint(
                condition=Q(classification_status__in=ClassificationStatus.values),
                name="pause_classification_status_valid"),
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True) | Q(ended_at__gte=F("started_at")),
                name="pause_ends_after_start"),
            models.CheckConstraint(
                condition=(Q(reason__isnull=True, reason_event__isnull=True,
                             reason_set_at__isnull=True,
                             classification=PauseClassification.UNKNOWN_INTERRUPTION)
                           | Q(reason__isnull=False, reason_event__isnull=False,
                               reason_set_at__isnull=False)),
                name="pause_reason_fields_together"),
            models.UniqueConstraint(fields=["session"], condition=Q(ended_at__isnull=True),
                                    name="uniq_open_pause_per_session"),
        ]

    def __str__(self):
        return f"Pause {self.pause_event_id} ({self.classification})"


class ManualSchedule(models.Model):
    """An operator's own job order for one workstation and one local day.

    The day is the site's local date. When the operator has confirmed a shift,
    that day is the local date the shift started, so a shift that crosses
    midnight keeps one list. The list is manual. Nothing here starts, suspends,
    or completes a job, and nothing reorders the jobs except the operator.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workstation = models.ForeignKey(
        Station, on_delete=models.PROTECT, related_name="manual_schedules")
    local_date = models.DateField(
        help_text="The site-local day this list belongs to. A confirmed shift uses "
                  "the local date that shift started.")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-local_date", "workstation"]
        constraints = [
            models.UniqueConstraint(
                fields=["workstation", "local_date"],
                name="uniq_manual_schedule_station_day"),
        ]

    def __str__(self):
        return f"{self.workstation_id} {self.local_date}"


class ManualScheduleEntry(models.Model):
    """One job on a manual schedule. The row does not store a job status."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    schedule = models.ForeignKey(
        ManualSchedule, on_delete=models.CASCADE, related_name="entries")
    job = models.ForeignKey(
        ProductionJob, on_delete=models.PROTECT, related_name="schedule_entries")
    position = models.PositiveIntegerField()
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["schedule", "job"], name="uniq_manual_schedule_entry_job"),
            models.UniqueConstraint(
                fields=["schedule", "position"], name="uniq_manual_schedule_entry_pos"),
            models.CheckConstraint(
                condition=Q(position__gte=1), name="manual_schedule_position_positive"),
        ]

    def __str__(self):
        return f"{self.schedule_id} #{self.position}"


class LocationMessage(models.Model):
    """Shop-floor notes and handover messages scoped to one workstation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workstation = models.ForeignKey(
        Station, on_delete=models.CASCADE, related_name="location_messages")
    job = models.ForeignKey(
        ProductionJob, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="location_messages")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="location_messages")
    body = models.TextField(blank=True, default="")
    image_path = models.CharField(max_length=512, blank=True, default="")
    image_width = models.PositiveIntegerField(null=True, blank=True)
    image_height = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    # Structured @mentions: the users named with @username in the body.
    mentions = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True,
                                      related_name="location_mentions")
    edited_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["workstation", "-created_at"],
                name="jobs_locati_worksta_4c9293_idx",
            ),
        ]

    def __str__(self):
        return f"{self.workstation_id} @ {self.created_at:%Y-%m-%d %H:%M}"


class GapDeclaration(models.Model):
    """The reason for one part of an idle gap at a workstation.

    An idle gap is planned production with no production session. Gaps are
    derived on every read and are not stored. Only the operator's or
    supervisor's declaration is stored, one row per part, with the
    IDLE_REASON_SET event that recorded it. A declaration does not change
    Availability: idle time above the threshold is a loss whether or not it has
    a reason.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    station = models.ForeignKey(Station, on_delete=models.PROTECT,
                                related_name="gap_declarations")
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField()
    reason = models.ForeignKey("masterdata.ReasonCode", on_delete=models.PROTECT,
                               related_name="+")
    classification = models.CharField(max_length=32, choices=PauseClassification.choices)
    event = models.ForeignKey("events.ProductionEvent", on_delete=models.PROTECT,
                              related_name="+")
    declared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                    null=True, blank=True, related_name="+")
    declared_at = models.DateTimeField()

    class Meta:
        ordering = ["station", "started_at"]
        constraints = [
            models.CheckConstraint(condition=Q(ended_at__gt=F("started_at")),
                                   name="gap_declaration_ends_after_start"),
            models.CheckConstraint(condition=Q(classification__in=PauseClassification.values),
                                   name="gap_declaration_classification_valid"),
        ]
        indexes = [models.Index(fields=["station", "started_at"],
                                name="gap_declaration_station_time")]

    def __str__(self):
        return f"{self.station_id} {self.started_at}-{self.ended_at}"


class CellMessage(models.Model):
    """A shared message owned by the production cell, not a workstation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    production_cell = models.ForeignKey(
        "masterdata.ProductionCell", on_delete=models.CASCADE, related_name="messages")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="cell_messages")
    body = models.TextField(blank=True, default="")
    image_path = models.CharField(max_length=512, blank=True, default="")
    image_width = models.PositiveIntegerField(null=True, blank=True)
    image_height = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["production_cell", "-created_at"],
                         name="jobs_cell_message_recent"),
        ]

    def __str__(self):
        return f"{self.production_cell_id}: {self.created_at}"
