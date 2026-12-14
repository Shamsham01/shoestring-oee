"""Saved Andon TV dashboard views."""

from __future__ import annotations

import re

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.text import slugify

from apps.masterdata.models import AssemblyCell, Department, MasterDataModel, Site, Station

_LAYOUT_MODES = (
    ("GRID", "Grid only"),
    ("SUMMARY_AND_GRID", "Summary and grid"),
    ("FOCUS_CAROUSEL", "Focus carousel"),
)
_SCOPE_TYPES = (
    ("SITE", "Whole site"),
    ("DEPARTMENT", "Department"),
    ("ZONE", "Zone"),
    ("WORKSTATIONS", "Workstations"),
    # Any mix of departments and zones (added in 0002). A station matches when its
    # department is selected or its zone (assembly area) is selected.
    ("SELECTION", "Departments and zones"),
)
_THEMES = (("dark", "Dark"), ("light", "Light"))

_DEFAULT_DISPLAY_OPTIONS = {
    "show_oee_breakdown": True,
    "show_eta": True,
    "show_downtime_timer": True,
    "show_kiosk_clock": True,
    "cards_per_page": 6,
    "show_reason_needed": True,
    "show_loss_ticker": True,
    "show_shift_target": True,
    "rotate_tv_pages": True,
    "page_cells": True,
    "page_oee": True,
    "page_pareto": True,
    "cells_dwell": 15,
    "oee_dwell": 15,
    "pareto_dwell": 15,
}


def default_display_options():
    return dict(_DEFAULT_DISPLAY_OPTIONS)


class AndonView(MasterDataModel):
    site = models.ForeignKey(Site, on_delete=models.PROTECT)
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=140)
    description = models.CharField(max_length=500, blank=True, default="")
    scope_type = models.CharField(max_length=16, choices=_SCOPE_TYPES, default="SITE")
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, null=True, blank=True, related_name="andon_views")
    zone = models.ForeignKey(
        AssemblyCell, on_delete=models.PROTECT, null=True, blank=True, related_name="andon_views")
    layout_mode = models.CharField(max_length=24, choices=_LAYOUT_MODES, default="SUMMARY_AND_GRID")
    theme = models.CharField(max_length=8, choices=_THEMES, default="dark")
    rotate_seconds = models.PositiveIntegerField(default=0)
    refresh_seconds = models.PositiveSmallIntegerField(default=10)
    display_options = models.JSONField(default=default_display_options)
    is_default = models.BooleanField(default=False)
    workstations = models.ManyToManyField(
        Station, through="AndonViewWorkstation", related_name="andon_views", blank=True)
    # SELECTION scope: lists of department / zone (AssemblyCell) ids as strings.
    scope_department_ids = models.JSONField(default=list, blank=True)
    scope_zone_ids = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=("site", "name"), name="andonview_unique_name_per_site"),
            models.UniqueConstraint(fields=("site", "slug"), name="andonview_unique_slug_per_site"),
            models.CheckConstraint(
                condition=models.Q(scope_type__in=[row[0] for row in _SCOPE_TYPES]),
                name="andonview_scope_type_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(layout_mode__in=[row[0] for row in _LAYOUT_MODES]),
                name="andonview_layout_mode_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(theme__in=[row[0] for row in _THEMES]),
                name="andonview_theme_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(refresh_seconds__gte=5) & models.Q(refresh_seconds__lte=120),
                name="andonview_refresh_seconds_bounds",
            ),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if self.refresh_seconds < 5 or self.refresh_seconds > 120:
            raise ValidationError({"refresh_seconds": "Must be between 5 and 120 seconds."})
        if self.scope_type == "SITE":
            if self.department_id or self.zone_id:
                raise ValidationError("Site scope cannot set a department or zone.")
        elif self.scope_type == "DEPARTMENT":
            if self.department_id is None:
                raise ValidationError({"department": "Required for department scope."})
            if self.zone_id is not None:
                raise ValidationError("Department scope cannot set a zone.")
        elif self.scope_type == "ZONE":
            if self.zone_id is None:
                raise ValidationError({"zone": "Required for zone scope."})
        elif self.scope_type == "WORKSTATIONS":
            if self.department_id or self.zone_id:
                raise ValidationError(
                    "Workstation scope cannot set a department or zone on the view row.")
        elif self.scope_type == "SELECTION":
            if self.department_id or self.zone_id:
                raise ValidationError(
                    "Selection scope stores departments and zones in its lists.")
            if not (self.scope_department_ids or self.scope_zone_ids):
                raise ValidationError(
                    {"scope_department_ids": "Choose at least one department or zone."})
        if self.scope_type != "SELECTION" and (self.scope_department_ids or self.scope_zone_ids):
            raise ValidationError("Only selection scope uses department or zone lists.")

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = self._unique_slug(slugify(self.name) or "view")
        if self.is_default:
            AndonView.objects.filter(site_id=self.site_id, is_default=True).exclude(
                pk=self.pk).update(is_default=False)
        super().save(*args, **kwargs)

    def _unique_slug(self, base: str) -> str:
        base = re.sub(r"^-+|-+$", "", base)[:120] or "view"
        candidate = base
        counter = 2
        while AndonView.objects.filter(site_id=self.site_id, slug=candidate).exclude(
                pk=self.pk).exists():
            suffix = f"-{counter}"
            candidate = f"{base[: max(1, 120 - len(suffix))]}{suffix}"
            counter += 1
        return candidate


class AndonViewWorkstation(models.Model):
    view = models.ForeignKey(AndonView, on_delete=models.CASCADE, related_name="workstation_links")
    station = models.ForeignKey(Station, on_delete=models.CASCADE, related_name="andon_view_links")
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=("view", "station"), name="andonviewworkstation_unique_station"),
        ]

    def __str__(self):
        return f"{self.view_id}:{self.station_id}"
