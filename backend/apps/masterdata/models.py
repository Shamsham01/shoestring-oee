"""Site-independent master data.

Every record belongs to a Site, so one database can hold several sites,
departments and product catalogues without code changes. Primary keys are UUIDs
so identifiers stay stable across export, restore and future multi-device setups.
"""

import uuid
import zoneinfo

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.core.exceptions import ValidationError
from django.db import models

from apps.masterdata.unit_of_measure import (
    DEFAULT_UNIT_OF_MEASURE,
    MAX_UNIT_OF_MEASURE_LENGTH,
    normalize_unit_of_measure,
    unit_of_measure_error,
)


def validate_time_zone(value):
    if value not in zoneinfo.available_timezones():
        raise ValidationError(f"{value!r} is not an IANA time zone name")


class MasterDataModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


def reject_non_positive_money(instance, fields):
    """Blank is unknown. Zero is not a cost."""

    errors = {}
    for name in fields:
        value = getattr(instance, name)
        if value is not None and value <= 0:
            errors[name] = "Leave this blank when the cost is not known. Do not enter 0."
    if errors:
        raise ValidationError(errors)


def reject_non_positive_manning(instance):
    """Blank is unknown. Zero is not a crew size. 0.5 is one person on two machines."""

    value = instance.standard_manning
    if value is not None and value <= 0:
        raise ValidationError({
            "standard_manning": (
                "Leave this blank when standard manning is not known. "
                "Do not enter 0. Use 0.5 when one person tends more than one machine."
            ),
        })


class Site(MasterDataModel):
    code = models.SlugField(max_length=40, unique=True)
    name = models.CharField(max_length=120)
    idle_gap_threshold_minutes = models.PositiveSmallIntegerField(
        default=5, db_default=5,
        help_text="Planned time with no job open for longer than this many minutes is an "
                  "idle gap. It counts against Availability and the operator is asked "
                  "for a reason. A workstation may override it.")
    time_zone = models.CharField(max_length=64, default="UTC", validators=[validate_time_zone],
                                 help_text="IANA time zone used for shifts and local dates.")
    labour_cost_per_hour = models.DecimalField(
        max_digits=12, decimal_places=4, null=True, blank=True,
        help_text="Optional labour cost per hour for the whole site. Leave blank when it "
                  "is not known. Do not enter 0. A workstation cost, when set, is used "
                  "instead of this one.")

    class Meta:
        ordering = ["code"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(labour_cost_per_hour__isnull=True)
                | models.Q(labour_cost_per_hour__gt=0),
                name="site_labour_cost_positive_or_blank",
            ),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        reject_non_positive_money(self, ("labour_cost_per_hour",))


class SiteScopedModel(MasterDataModel):
    site = models.ForeignKey(Site, on_delete=models.PROTECT)
    code = models.CharField(max_length=64)
    name = models.CharField(max_length=160)

    class Meta:
        abstract = True
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} – {self.name}"


class Department(SiteScopedModel):
    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="managed_departments", verbose_name="department manager",
        help_text="Gets unexplained idle-time alerts for every area in this department "
                  "when the area has no supervisor, and escalations at the end of the shift.")

    class Meta(SiteScopedModel.Meta):
        verbose_name = "department"
        constraints = [models.UniqueConstraint(fields=["site", "code"],
                                               name="uniq_department_site_code")]


class AssemblyCell(SiteScopedModel):
    department = models.ForeignKey(Department, on_delete=models.PROTECT, null=True, blank=True)
    supervisors = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="supervised_areas",
        verbose_name="area supervisors",
        help_text="Get in-app alerts for unexplained idle time at this area's workstations.")

    class Meta(SiteScopedModel.Meta):
        verbose_name = "assembly area"
        verbose_name_plural = "assembly areas"
        constraints = [models.UniqueConstraint(fields=["site", "code"],
                                               name="uniq_cell_site_code")]

    def clean(self):
        super().clean()
        if self.department_id is not None and self.department.site_id != self.site_id:
            raise ValidationError({"department": "The department belongs to another site."})


class ProductionCell(SiteScopedModel):
    """A production unit below the existing assembly area."""

    class FlowMode(models.TextChoices):
        STANDALONE = "standalone", "Standalone"
        PULL = "pull_cell", "Pull cell"

    area = models.ForeignKey(
        AssemblyCell, on_delete=models.PROTECT, related_name="production_cells")
    flow_mode = models.CharField(max_length=16, choices=FlowMode.choices,
                                 default=FlowMode.STANDALONE)

    class Meta(SiteScopedModel.Meta):
        constraints = [
            models.UniqueConstraint(fields=["site", "code"], name="uniq_production_cell_site_code"),
            models.CheckConstraint(condition=models.Q(flow_mode__in=["standalone", "pull_cell"]),
                                   name="production_cell_flow_mode_known"),
        ]

    @property
    def department(self):
        return self.area.department

    def clean(self):
        super().clean()
        if self.area_id and self.area.site_id != self.site_id:
            raise ValidationError({"area": "The assembly area belongs to another site."})
        original = ProductionCell.objects.filter(pk=self.pk).first()
        if original and self.stations.exists() and any(
            getattr(original, field) != getattr(self, field)
            for field in ("site_id", "area_id", "flow_mode")
        ):
            raise ValidationError("Remove the cell's stations before changing its area or mode.")
        if original and original.is_active != self.is_active and self.orders.exists():
            raise ValidationError("A cell with schedule history cannot be deactivated or reset.")


class Station(SiteScopedModel):
    """A workstation (or shared tablet) where production is recorded. It is the unit of
    concurrency: at most one current production session at a time (Decision 4)."""

    idle_gap_threshold_minutes = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="Idle-gap threshold in minutes for this workstation. Blank uses the "
                  "site value.")
    cell = models.ForeignKey(
        AssemblyCell, on_delete=models.PROTECT, null=True, blank=True,
        verbose_name="assembly area",
        help_text="Assembly area (line) where this workstation is located, when fixed.",
    )
    production_cell = models.ForeignKey(
        ProductionCell, on_delete=models.PROTECT, null=True, blank=True, related_name="stations")
    step_sequence = models.PositiveIntegerField(null=True, blank=True)
    is_output_station = models.BooleanField(default=True, db_default=True)

    labour_cost_per_hour = models.DecimalField(
        max_digits=12, decimal_places=4, null=True, blank=True,
        help_text="Optional labour cost per hour at this workstation. Leave blank to use "
                  "the site cost, or leave both blank when the cost is not known. "
                  "Do not enter 0.")
    standard_manning = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True,
        help_text="Optional standard number of people at this workstation. "
                  "Use 0.5 when one person tends more than one machine. "
                  "Leave blank when it is not known. Do not enter 0.")

    class Meta(SiteScopedModel.Meta):
        verbose_name = "workstation"
        constraints = [
            models.UniqueConstraint(fields=["site", "code"], name="uniq_station_site_code"),
            models.UniqueConstraint(fields=["production_cell", "step_sequence"],
                                    name="uniq_production_cell_step"),
            models.UniqueConstraint(
                fields=["production_cell"],
                condition=models.Q(step_sequence__isnull=False, is_output_station=True),
                name="uniq_production_cell_output"),
            models.CheckConstraint(
                condition=models.Q(step_sequence__isnull=True, is_output_station=True)
                | models.Q(production_cell__isnull=False, step_sequence__isnull=False,
                           step_sequence__gte=1),
                name="station_flow_fields_consistent"),
            models.CheckConstraint(
                condition=models.Q(labour_cost_per_hour__isnull=True)
                | models.Q(labour_cost_per_hour__gt=0),
                name="station_labour_cost_positive_or_blank",
            ),
            models.CheckConstraint(
                condition=models.Q(standard_manning__isnull=True)
                | models.Q(standard_manning__gt=0),
                name="station_standard_manning_positive_or_blank",
            ),
        ]

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        if update_fields is None:
            self._inherit_cell_location()
        else:
            update_fields = set(update_fields)
            parents = {"production_cell", "production_cell_id"}
            location = {"site", "site_id", "cell", "cell_id"}
            if update_fields & location and not update_fields & parents and not self._state.adding:
                # A partial location write cannot implicitly move a workstation to a
                # different cell that was changed only on this Python instance.
                self.production_cell_id = type(self)._base_manager.using(
                    kwargs.get("using") or self._state.db
                ).values_list("production_cell_id", flat=True).get(pk=self.pk)
            self._inherit_cell_location()
            if self.production_cell_id and update_fields & (parents | location):
                kwargs["update_fields"] = update_fields | {"site", "cell"}
        return super().save(*args, **kwargs)

    @property
    def is_pull_step(self):
        return bool(self.production_cell_id
                    and self.production_cell.flow_mode == ProductionCell.FlowMode.PULL)

    def _inherit_cell_location(self):
        if self.production_cell_id:
            self.site_id = self.production_cell.site_id
            self.cell_id = self.production_cell.area_id

    def full_clean(self, *args, **kwargs):
        # Field-level validation runs before clean(), including required site.
        self._inherit_cell_location()
        return super().full_clean(*args, **kwargs)

    def clean(self):
        super().clean()
        self._inherit_cell_location()
        reject_non_positive_money(self, ("labour_cost_per_hour",))
        reject_non_positive_manning(self)
        if self.cell_id is not None and self.cell.site_id != self.site_id:
            raise ValidationError({"cell": "The assembly area belongs to another site."})
        if self.is_pull_step and not self.step_sequence:
            raise ValidationError({"step_sequence": "A pull-cell step must be a positive integer."})
        if not self.is_pull_step and (self.step_sequence is not None or not self.is_output_station):
            raise ValidationError("Standalone workstations always count as output workstations.")
        old = Station.objects.filter(pk=self.pk).select_related("production_cell").first()
        if old and old.is_active != self.is_active and (old.is_pull_step or self.is_pull_step):
            raise ValidationError({
                "is_active": "Delete an unused step or deactivate the entire production cell.",
            })
        if old and self.is_pull_step and not old.is_pull_step and (
            old.sessions.exists() or old.assigned_jobs.exists()
        ):
            raise ValidationError("Use a workstation without job history for a new pull route.")
        route_fields = ("production_cell_id", "step_sequence", "is_output_station",
                        "cell_id", "site_id", "is_active")
        if old and any(getattr(old, field) != getattr(self, field) for field in route_fields):
            cells = [row for row in (old.production_cell, self.production_cell) if row]
            if any(cell.orders.exists() for cell in cells):
                raise ValidationError("This pull route has schedule history and cannot be changed.")
        elif not old and self.is_pull_step and self.production_cell.orders.exists():
            raise ValidationError("This pull route has schedule history and cannot be changed.")


class ProductFamily(SiteScopedModel):
    code = models.TextField()
    name = models.TextField()

    class Meta(SiteScopedModel.Meta):
        verbose_name_plural = "product families"
        constraints = [models.UniqueConstraint(fields=["site", "code"],
                                               name="uniq_family_site_code")]


class Product(SiteScopedModel):
    family = models.ForeignKey(
        ProductFamily, on_delete=models.PROTECT, null=True, blank=True,
        help_text="Optional commercial grouping. It is not a Target Learning group, and a "
                  "product without a family can still have its own standard later.")
    description = models.TextField(
        blank=True, default="",
        help_text="Catalogue description. The short name is the first 160 characters. "
                  "Import updates this text, the family and the active flag. It does not "
                  "change the code.")
    barcode = models.CharField(
        max_length=64, blank=True, default="",
        help_text="Optional item barcode. A scan of this value resolves to the item. "
                  "The item number (code) resolves as well. Blank means there is no "
                  "separate barcode.")
    quantity_mode = models.CharField(
        max_length=16,
        choices=[("SINGLE_UNIT", "Single unit"), ("BATCH", "Batch")],
        default="BATCH",
        help_text="How an operator job for this item is planned. Single-unit jobs start at "
                  "quantity 1. Batch jobs ask for a quantity.")
    unit_of_measure = models.CharField(
        max_length=MAX_UNIT_OF_MEASURE_LENGTH,
        default=DEFAULT_UNIT_OF_MEASURE,
        db_default=DEFAULT_UNIT_OF_MEASURE,
        help_text="Unit for planned and recorded quantities on the floor (e.g. pcs, kg, m).",
    )
    unit_cost = models.DecimalField(
        max_digits=12, decimal_places=4, null=True, blank=True,
        help_text="Optional cost of one unit. Leave blank when it is not known. "
                  "Do not enter 0. Blank is shown as \"No cost set\".")
    selling_price = models.DecimalField(
        max_digits=12, decimal_places=4, null=True, blank=True,
        help_text="Optional selling price of one unit. Leave blank when it is not known. "
                  "Do not enter 0. Blank is shown as \"No cost set\".")

    class Meta(SiteScopedModel.Meta):
        constraints = [
            models.UniqueConstraint(fields=["site", "code"], name="uniq_product_site_code"),
            models.UniqueConstraint(
                fields=["site", "barcode"],
                condition=~models.Q(barcode=""),
                name="uniq_product_site_barcode",
            ),
            models.CheckConstraint(
                condition=models.Q(quantity_mode__in=["SINGLE_UNIT", "BATCH"]),
                name="product_quantity_mode_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(unit_cost__isnull=True) | models.Q(unit_cost__gt=0),
                name="product_unit_cost_positive_or_blank",
            ),
            models.CheckConstraint(
                condition=models.Q(selling_price__isnull=True) | models.Q(selling_price__gt=0),
                name="product_selling_price_positive_or_blank",
            ),
        ]

    def clean(self):
        super().clean()
        reject_non_positive_money(self, ("unit_cost", "selling_price"))
        message = unit_of_measure_error(self.unit_of_measure)
        if message:
            raise ValidationError({"unit_of_measure": message})
        self.unit_of_measure = normalize_unit_of_measure(self.unit_of_measure)


class Operation(SiteScopedModel):
    class Meta(SiteScopedModel.Meta):
        constraints = [models.UniqueConstraint(fields=["site", "code"],
                                               name="uniq_operation_site_code")]


class PauseClassification(models.TextChoices):
    """Fixed in code (R12); values match engines.production.PauseClassification."""

    PLANNED_NON_PRODUCTION = "PLANNED_NON_PRODUCTION", "Planned non-production"
    UNPLANNED_DOWNTIME = "UNPLANNED_DOWNTIME", "Unplanned downtime"
    TEMPORARY_PAUSE = "TEMPORARY_PAUSE", "Temporary pause"
    UNKNOWN_INTERRUPTION = "UNKNOWN_INTERRUPTION", "Unknown interruption"


class ReasonCode(SiteScopedModel):
    class Kind(models.TextChoices):
        DOWNTIME = "DOWNTIME", "Downtime"
        SCRAP = "SCRAP", "Scrap"
        REWORK = "REWORK", "Rework"
        PAUSE = "PAUSE", "Pause"
        SUSPEND = "SUSPEND", "Suspend"

    kind = models.CharField(max_length=16, choices=Kind.choices)
    description = models.TextField(blank=True, default="")
    category = models.CharField(max_length=64, blank=True)
    is_planned_stop = models.BooleanField(
        default=False,
        help_text="Downtime only: planned stops are excluded from Planned Production Time.",
    )
    classification = models.CharField(
        max_length=32, choices=PauseClassification.choices, blank=True,
        help_text="Pause reasons only: how the pause is classified (required for pauses).",
    )
    operator_selectable = models.BooleanField(
        default=False,
        help_text="Offered to operators when true. Pause reasons stay off until an "
                  "administrator approves them (Decision 3). Scrap, rework and "
                  "suspend reasons use the same flag.",
    )
    applies_to = ArrayField(
        models.CharField(max_length=24), default=list, blank=True,
        help_text="Quality only: disposition categories this reason may record. "
                  "Empty for pause, downtime and suspend reasons.",
    )
    parent = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="children",
        help_text="Optional parent for a later reason hierarchy. Not used by recording.",
    )

    class Meta(SiteScopedModel.Meta):
        constraints = [
            models.UniqueConstraint(fields=["site", "kind", "code"],
                                   name="uniq_reason_site_kind_code"),
            models.CheckConstraint(
                condition=models.Q(is_planned_stop=False) | models.Q(kind="DOWNTIME"),
                name="reason_planned_stop_only_for_downtime",
            ),
            models.CheckConstraint(
                condition=(models.Q(kind="PAUSE", classification__in=PauseClassification.values)
                           | (~models.Q(kind="PAUSE") & models.Q(classification=""))),
                name="reason_pause_has_valid_classification",
            ),
            models.CheckConstraint(
                condition=(models.Q(operator_selectable=False)
                           | models.Q(kind__in=["PAUSE", "SCRAP", "REWORK", "SUSPEND"])),
                name="reason_operator_selectable_for_known_kinds",
            ),
            models.CheckConstraint(
                condition=models.Q(kind__in=["DOWNTIME", "SCRAP", "REWORK", "PAUSE", "SUSPEND"]),
                name="reason_kind_valid",
            ),
            models.CheckConstraint(
                condition=(models.Q(kind__in=["SCRAP", "REWORK"]) & ~models.Q(applies_to=[]))
                | ~models.Q(kind__in=["SCRAP", "REWORK"]),
                name="reason_quality_declares_dispositions",
            ),
            models.CheckConstraint(
                condition=models.Q(kind__in=["SCRAP", "REWORK"]) | models.Q(applies_to=[]),
                name="reason_dispositions_only_for_quality",
            ),
            models.CheckConstraint(
                condition=models.Q(applies_to__contained_by=[
                    "FIRST_PASS_GOOD", "REWORK_REQUIRED", "FIRST_PASS_SCRAP",
                    "REWORK_ACCEPTED", "REWORK_SCRAP"]),
                name="reason_applies_to_known_dispositions",
            ),
            models.CheckConstraint(
                condition=models.Q(parent__isnull=True) | ~models.Q(parent=models.F("id")),
                name="reason_parent_is_not_self",
            ),
        ]

    def clean(self):
        super().clean()
        if self.parent_id is None:
            return
        if self.parent_id == self.id:
            raise ValidationError({"parent": "A reason cannot be its own parent."})
        if self.parent.site_id != self.site_id:
            raise ValidationError({"parent": "The parent reason is at another site."})
