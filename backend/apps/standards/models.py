"""Rework-time markers, cycle-time observations, and standard versions.

Observations are derived from quantity confirmations and can be rebuilt.
Reviews and approved versions are source records. An approved version is
inserted and is not updated. Nothing here resolves a standard for a job.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.jobs.models import ProductionJob


class ReworkInterval(models.Model):
    """Identified rework time on one production session.

    The interval does not add processed quantity and does not change quality
    counts. An open row has no end yet and is not subtracted from learning
    time. A closed row is excluded from the learning duration.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    start_event = models.OneToOneField(
        "events.ProductionEvent", on_delete=models.PROTECT, related_name="+")
    end_event = models.OneToOneField(
        "events.ProductionEvent", on_delete=models.PROTECT, null=True, blank=True,
        related_name="+")
    job = models.ForeignKey(
        ProductionJob, on_delete=models.PROTECT, related_name="rework_intervals")
    session_id = models.UUIDField()
    station = models.ForeignKey(
        "masterdata.Station", on_delete=models.PROTECT, related_name="+")
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="+")

    class Meta:
        ordering = ["started_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True) | Q(ended_at__gt=F("started_at")),
                name="rework_interval_end_after_start"),
            models.UniqueConstraint(
                fields=["session_id"], condition=Q(ended_at__isnull=True),
                name="uniq_open_rework_per_session"),
        ]

    def __str__(self):
        return f"Rework {self.job_id} from {self.started_at}"


class CycleTimeObservation(models.Model):
    """One quantity confirmation, or one context slice of that confirmation.

    ``weight`` is always 1. A batch of 20 is one row with quantity 20 when the
    window was not split. The row is rebuilt from events. The id is derived
    from the closing event and the slice, so a rebuild finds the same row.
    """

    id = models.UUIDField(primary_key=True, editable=False)
    closing_event = models.ForeignKey(
        "events.ProductionEvent", on_delete=models.PROTECT, related_name="+")
    slice_index = models.PositiveSmallIntegerField()
    job = models.ForeignKey(ProductionJob, on_delete=models.PROTECT, related_name="observations")
    product = models.ForeignKey("masterdata.Product", on_delete=models.PROTECT, related_name="+")
    family = models.ForeignKey(
        "masterdata.ProductFamily", on_delete=models.PROTECT, null=True, blank=True,
        related_name="+",
        help_text="The family on the product when the observation was captured.")
    operation = models.ForeignKey(
        "masterdata.Operation", on_delete=models.PROTECT, related_name="+")
    station = models.ForeignKey(
        "masterdata.Station", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    cell = models.ForeignKey(
        "masterdata.AssemblyCell", on_delete=models.PROTECT, null=True, blank=True,
        related_name="+",
        help_text="Set only when the job or the session had an assembly area.")
    learning_station = models.ForeignKey(
        "masterdata.Station", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    staffing_arrangement = models.CharField(max_length=16)
    operator_count = models.PositiveIntegerField(default=0)
    productive_seconds = models.PositiveIntegerField()
    excluded_pause_seconds = models.PositiveIntegerField(default=0)
    excluded_rework_seconds = models.PositiveIntegerField(default=0)
    excluded_calendar_seconds = models.PositiveIntegerField(default=0)
    completed_quantity = models.PositiveIntegerField()
    weight = models.PositiveSmallIntegerField(default=1)
    occurred_at = models.DateTimeField()
    window_started_at = models.DateTimeField()
    window_ended_at = models.DateTimeField()
    cycle_milliseconds = models.PositiveIntegerField(null=True, blank=True)
    flags = models.JSONField(default=list)
    engine_valid = models.BooleanField(default=False)

    class Meta:
        ordering = ["occurred_at", "slice_index"]
        constraints = [
            models.UniqueConstraint(
                fields=["closing_event", "slice_index"], name="uniq_observation_slice"),
            models.CheckConstraint(condition=Q(weight=1), name="observation_weight_is_one"),
            models.CheckConstraint(
                condition=Q(completed_quantity__gte=1), name="observation_quantity_positive"),
            models.CheckConstraint(
                condition=Q(staffing_arrangement__in=["ONE", "TWO_OR_MORE", "UNSTAFFED"]),
                name="observation_staffing_known_label"),
        ]
        indexes = [
            models.Index(
                fields=["product", "operation", "cell", "learning_station",
                        "staffing_arrangement", "occurred_at"],
                name="observation_learning_key"),
        ]

    def __str__(self):
        return f"{self.completed_quantity} at {self.occurred_at}"


class ObservationReview(models.Model):
    """A person's decision on one flag. The observation row stays."""

    class Decision(models.TextChoices):
        ACCEPTED = "ACCEPTED"
        REJECTED = "REJECTED"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    observation_id = models.UUIDField()
    flag = models.CharField(max_length=40)
    decision = models.CharField(max_length=16, choices=Decision.choices)
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reason = models.CharField(max_length=200, blank=True)
    approval_key = models.CharField(max_length=128, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["observation_id", "flag"], name="uniq_observation_flag_review"),
            models.CheckConstraint(
                condition=Q(decision__in=["ACCEPTED", "REJECTED"]),
                name="observation_review_decision_known"),
        ]

    def __str__(self):
        return f"{self.decision} {self.flag}"


class ProposedStandard(models.Model):
    """A standard waiting for a person. Creating this row does not approve it."""

    class Status(models.TextChoices):
        PROPOSED = "PROPOSED"
        SUPERSEDED = "SUPERSEDED"

    id = models.UUIDField(primary_key=True, editable=False)
    product = models.ForeignKey("masterdata.Product", on_delete=models.PROTECT, related_name="+")
    operation = models.ForeignKey(
        "masterdata.Operation", on_delete=models.PROTECT, related_name="+")
    cell = models.ForeignKey(
        "masterdata.AssemblyCell", on_delete=models.PROTECT, null=True, blank=True,
        related_name="+")
    station = models.ForeignKey(
        "masterdata.Station", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    staffing_arrangement = models.CharField(max_length=16)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PROPOSED)
    opened_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["product", "operation", "cell", "station", "staffing_arrangement"],
                condition=Q(status="PROPOSED"),
                name="uniq_open_proposal",
                nulls_distinct=False,
            ),
            models.CheckConstraint(
                condition=Q(status__in=["PROPOSED", "SUPERSEDED"]),
                name="proposal_status_known"),
            models.CheckConstraint(
                condition=Q(staffing_arrangement__in=["ONE", "TWO_OR_MORE", "UNSTAFFED"]),
                name="proposal_staffing_known_label"),
        ]

    def __str__(self):
        return f"{self.status} {self.product_id}"


class StandardVersion(models.Model):
    """An approved cycle time. The value is written once.

    This row is not applied to a job. Resolution stays off.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    product = models.ForeignKey("masterdata.Product", on_delete=models.PROTECT, related_name="+")
    operation = models.ForeignKey(
        "masterdata.Operation", on_delete=models.PROTECT, related_name="+")
    cell = models.ForeignKey(
        "masterdata.AssemblyCell", on_delete=models.PROTECT, null=True, blank=True,
        related_name="+")
    station = models.ForeignKey(
        "masterdata.Station", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    staffing_arrangement = models.CharField(max_length=16)
    version_number = models.PositiveIntegerField()
    cycle_milliseconds = models.PositiveIntegerField()
    effective_from = models.DateTimeField()
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    approved_at = models.DateTimeField()
    policy = models.CharField(max_length=16, default="MANUAL")
    observation_ids = models.JSONField(default=list)
    proposal = models.ForeignKey(
        ProposedStandard, on_delete=models.PROTECT, null=True, blank=True, related_name="versions")
    approval_key = models.CharField(max_length=128, unique=True)

    class Meta:
        ordering = ["version_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["product", "operation", "cell", "station", "staffing_arrangement",
                        "version_number"],
                name="uniq_standard_version",
                nulls_distinct=False,
            ),
            models.CheckConstraint(
                condition=Q(policy__in=["MANUAL", "AUTO"]),
                name="standard_policy_known"),
            models.CheckConstraint(
                condition=Q(version_number__gte=1), name="standard_version_positive"),
            models.CheckConstraint(
                condition=Q(staffing_arrangement__in=["ONE", "TWO_OR_MORE", "UNSTAFFED"]),
                name="standard_staffing_known_label"),
        ]

    def __str__(self):
        return f"v{self.version_number} {self.cycle_milliseconds} ms"
