# Generated manually for Andon TV saved views.

import uuid

import django.db.models.deletion
from django.db import migrations, models

import apps.oee.models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("masterdata", "0012_product_family_text_fields"),
    ]

    operations = [
        migrations.CreateModel(
            name="AndonView",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True,
                                        serialize=False)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("name", models.CharField(max_length=120)),
                ("slug", models.SlugField(max_length=140)),
                ("description", models.CharField(blank=True, default="", max_length=500)),
                ("scope_type", models.CharField(
                    choices=[("SITE", "Whole site"), ("DEPARTMENT", "Department"),
                             ("ZONE", "Zone"), ("WORKSTATIONS", "Workstations")],
                    default="SITE", max_length=16)),
                ("layout_mode", models.CharField(
                    choices=[("GRID", "Grid only"),
                             ("SUMMARY_AND_GRID", "Summary and grid"),
                             ("FOCUS_CAROUSEL", "Focus carousel")],
                    default="SUMMARY_AND_GRID", max_length=24)),
                ("theme", models.CharField(
                    choices=[("dark", "Dark"), ("light", "Light")], default="dark", max_length=8)),
                ("rotate_seconds", models.PositiveIntegerField(default=0)),
                ("refresh_seconds", models.PositiveSmallIntegerField(default=10)),
                ("display_options", models.JSONField(
                    default=apps.oee.models.default_display_options)),
                ("is_default", models.BooleanField(default=False)),
                ("department", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                    related_name="andon_views", to="masterdata.department")),
                ("site", models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT, to="masterdata.site")),
                ("zone", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                    related_name="andon_views", to="masterdata.assemblycell")),
            ],
            options={
                "ordering": ["name"],
            },
        ),
        migrations.CreateModel(
            name="AndonViewWorkstation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True,
                                            serialize=False, verbose_name="ID")),
                ("position", models.PositiveIntegerField(default=0)),
                ("station", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="andon_view_links",
                    to="masterdata.station")),
                ("view", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="workstation_links",
                    to="oee.andonview")),
            ],
            options={
                "ordering": ["position", "pk"],
            },
        ),
        migrations.AddField(
            model_name="andonview",
            name="workstations",
            field=models.ManyToManyField(
                blank=True, related_name="andon_views", through="oee.AndonViewWorkstation",
                to="masterdata.station"),
        ),
        migrations.AddConstraint(
            model_name="andonview",
            constraint=models.UniqueConstraint(
                fields=("site", "name"), name="andonview_unique_name_per_site"),
        ),
        migrations.AddConstraint(
            model_name="andonview",
            constraint=models.UniqueConstraint(
                fields=("site", "slug"), name="andonview_unique_slug_per_site"),
        ),
        migrations.AddConstraint(
            model_name="andonview",
            constraint=models.CheckConstraint(
                condition=models.Q(("scope_type__in", ["SITE", "DEPARTMENT", "ZONE",
                                                        "WORKSTATIONS"])),
                name="andonview_scope_type_valid"),
        ),
        migrations.AddConstraint(
            model_name="andonview",
            constraint=models.CheckConstraint(
                condition=models.Q(("layout_mode__in",
                                    ["GRID", "SUMMARY_AND_GRID", "FOCUS_CAROUSEL"])),
                name="andonview_layout_mode_valid"),
        ),
        migrations.AddConstraint(
            model_name="andonview",
            constraint=models.CheckConstraint(
                condition=models.Q(("theme__in", ["dark", "light"])),
                name="andonview_theme_valid"),
        ),
        migrations.AddConstraint(
            model_name="andonview",
            constraint=models.CheckConstraint(
                condition=models.Q(("refresh_seconds__gte", 5), ("refresh_seconds__lte", 120)),
                name="andonview_refresh_seconds_bounds"),
        ),
        migrations.AddConstraint(
            model_name="andonviewworkstation",
            constraint=models.UniqueConstraint(
                fields=("view", "station"), name="andonviewworkstation_unique_station"),
        ),
    ]