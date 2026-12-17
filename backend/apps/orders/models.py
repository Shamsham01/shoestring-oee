"""A production order is one commercial quantity. Jobs do the work.

The original planned quantity never changes. An authorised revision appends a row
and the current plan follows the latest row. Jobs keep their own plans. An
existing job may have no order. Nothing here inserts an order for old jobs.
"""

import uuid

from django.conf import settings
from django.db import connection, models
from django.db.models import Q

from apps.masterdata.models import Product, Site

REVISION_SEQUENCE = "orders_revision_sequence"


def next_revision_sequence():
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT nextval('{REVISION_SEQUENCE}')")
        return cursor.fetchone()[0]


class OrderStatus(models.TextChoices):
    OPEN = "OPEN"
    CANCELLED = "CANCELLED"


class OrderSource(models.TextChoices):
    MANUAL = "MANUAL"
    SYSTEM = "SYSTEM"


class ProductionOrder(models.Model):
    """One commercial quantity for one product at one site."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    site = models.ForeignKey(Site, on_delete=models.PROTECT, related_name="production_orders")
    production_cell = models.ForeignKey(
        "masterdata.ProductionCell", on_delete=models.PROTECT, null=True, blank=True,
        related_name="orders")
    flow_operation = models.ForeignKey(
        "masterdata.Operation", on_delete=models.PROTECT, null=True, blank=True)
    order_number = models.CharField(max_length=64)
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="production_orders")
    planned_quantity = models.PositiveIntegerField(
        help_text="The original ordered quantity. It does not change.")
    current_planned_quantity = models.PositiveIntegerField(
        help_text="The original quantity, or the latest authorised revision. "
                  "This is not a second copy of each job's plan.")
    status = models.CharField(
        max_length=16, choices=OrderStatus.choices, default=OrderStatus.OPEN,
        help_text="OPEN, or CANCELLED when a schedule import marks the order cancelled. "
                  "Cancelling does not delete jobs.")
    source = models.CharField(max_length=16, choices=OrderSource.choices)
    external_reference = models.CharField(max_length=120, blank=True)
    due_date = models.DateField(null=True, blank=True)
    planned_start = models.DateTimeField(
        null=True, blank=True,
        help_text="Optional planned start from a schedule import. It does not start a job.")
    priority = models.IntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    creation_key = models.CharField(max_length=120, unique=True, null=True, blank=True,
                                    editable=False)
    creation_fingerprint = models.CharField(max_length=64, blank=True, default="", editable=False)

    class Meta:
        db_table = "orders_productionorder"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["site", "order_number"],
                                    name="uniq_order_site_number"),
            models.CheckConstraint(
                condition=(Q(production_cell__isnull=True, flow_operation__isnull=True)
                           | Q(production_cell__isnull=False, flow_operation__isnull=False)),
                name="order_flow_fields_consistent"),
            models.CheckConstraint(condition=Q(planned_quantity__gte=1),
                                   name="order_planned_quantity_positive"),
            models.CheckConstraint(condition=Q(current_planned_quantity__gte=1),
                                   name="order_current_quantity_positive"),
            models.CheckConstraint(condition=Q(status__in=OrderStatus.values),
                                   name="order_status_known"),
            models.CheckConstraint(condition=Q(source__in=OrderSource.values),
                                   name="order_source_known"),
        ]

    def __str__(self):
        return self.order_number


class ProductionOrderRevision(models.Model):
    """One authorised change of an order's current plan. Rows are not updated."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(ProductionOrder, on_delete=models.PROTECT, related_name="revisions")
    previous_quantity = models.PositiveIntegerField()
    quantity = models.PositiveIntegerField()
    reason = models.CharField(max_length=200)
    revised_at = models.DateTimeField(auto_now_add=True)
    revised_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                   related_name="+")
    idempotency_key = models.CharField(max_length=120, unique=True)
    request_fingerprint = models.CharField(max_length=64)
    sequence = models.BigIntegerField(unique=True, editable=False, default=next_revision_sequence)

    class Meta:
        db_table = "orders_productionorderrevision"
        ordering = ["sequence"]
        constraints = [
            models.CheckConstraint(condition=Q(previous_quantity__gte=1),
                                   name="order_revision_previous_positive"),
            models.CheckConstraint(condition=Q(quantity__gte=1),
                                   name="order_revision_quantity_positive"),
            models.CheckConstraint(condition=~Q(reason=""), name="order_revision_has_reason"),
        ]

    def __str__(self):
        return f"{self.order_id}: {self.previous_quantity} -> {self.quantity}"


class ScheduleImport(models.Model):
    """Who imported which schedule file, and how many orders changed. Not the file bytes."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    site = models.ForeignKey(Site, on_delete=models.PROTECT)
    file_name = models.CharField(max_length=255)
    checksum = models.CharField(max_length=64)
    imported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=120, unique=True)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField()
    status = models.CharField(max_length=16)
    created_count = models.PositiveIntegerField(default=0)
    updated_count = models.PositiveIntegerField(default=0)
    unchanged_count = models.PositiveIntegerField(default=0)
    jobs_created_count = models.PositiveIntegerField(default=0)
    jobs_updated_count = models.PositiveIntegerField(default=0)
    cancelled_count = models.PositiveIntegerField(default=0)
    error_count = models.PositiveIntegerField(default=0)
    warning_count = models.PositiveIntegerField(default=0)
    summary = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-started_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["completed", "rejected"]),
                name="schedule_import_status_known",
            ),
        ]

    def __str__(self):
        return f"{self.file_name} ({self.status})"
