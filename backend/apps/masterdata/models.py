"""Site-independent master data.

Every record belongs to a Site, so one database can hold several sites,
departments and product catalogues without code changes. Primary keys are UUIDs
so identifiers stay stable across export, restore and future multi-device setups.
"""

import uuid
import zoneinfo

from django.core.exceptions import ValidationError
from django.db import models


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


class Site(MasterDataModel):
    code = models.SlugField(max_length=40, unique=True)
    name = models.CharField(max_length=120)
    time_zone = models.CharField(max_length=64, default="UTC", validators=[validate_time_zone],
                                 help_text="IANA time zone used for shifts and local dates.")

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return self.name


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
    class Meta(SiteScopedModel.Meta):
        constraints = [models.UniqueConstraint(fields=["site", "code"],
                                               name="uniq_department_site_code")]


class AssemblyCell(SiteScopedModel):
    department = models.ForeignKey(Department, on_delete=models.PROTECT, null=True, blank=True)

    class Meta(SiteScopedModel.Meta):
        constraints = [models.UniqueConstraint(fields=["site", "code"],
                                               name="uniq_cell_site_code")]


class Station(SiteScopedModel):
    """A workstation (or shared tablet) where production is recorded. It is the unit of
    concurrency: at most one current production session at a time (Decision 4)."""

    cell = models.ForeignKey(AssemblyCell, on_delete=models.PROTECT, null=True, blank=True,
                             help_text="Default cell for this station, if fixed.")

    class Meta(SiteScopedModel.Meta):
        verbose_name = "workstation"
        constraints = [models.UniqueConstraint(fields=["site", "code"],
                                               name="uniq_station_site_code")]


class ProductFamily(SiteScopedModel):
    class Meta(SiteScopedModel.Meta):
        verbose_name_plural = "product families"
        constraints = [models.UniqueConstraint(fields=["site", "code"],
                                               name="uniq_family_site_code")]


class Product(SiteScopedModel):
    family = models.ForeignKey(ProductFamily, on_delete=models.PROTECT, null=True, blank=True)

    class Meta(SiteScopedModel.Meta):
        constraints = [models.UniqueConstraint(fields=["site", "code"],
                                               name="uniq_product_site_code")]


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
        help_text="Pause reasons only: offered to operators. Off until an administrator "
                  "approves the reason (Decision 3).",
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
                condition=models.Q(operator_selectable=False) | models.Q(kind="PAUSE"),
                name="reason_operator_selectable_only_for_pause",
            ),
            models.CheckConstraint(
                condition=models.Q(kind__in=["DOWNTIME", "SCRAP", "REWORK", "PAUSE"]),
                name="reason_kind_valid",
            ),
        ]
