# Adds multi department / zone scope lists to saved Andon TV views.
# Additive only: two JSON list columns with an empty-list default, and the scope_type
# choices and check constraint widened to allow the new SELECTION value. Existing views
# are unchanged.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("oee", "0001_andon_views"),
    ]

    operations = [
        migrations.AddField(
            model_name="andonview",
            name="scope_department_ids",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="andonview",
            name="scope_zone_ids",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AlterField(
            model_name="andonview",
            name="scope_type",
            field=models.CharField(
                choices=[
                    ("SITE", "Whole site"),
                    ("DEPARTMENT", "Department"),
                    ("ZONE", "Zone"),
                    ("WORKSTATIONS", "Workstations"),
                    ("SELECTION", "Departments and zones"),
                ],
                default="SITE",
                max_length=16,
            ),
        ),
        migrations.RemoveConstraint(
            model_name="andonview",
            name="andonview_scope_type_valid",
        ),
        migrations.AddConstraint(
            model_name="andonview",
            constraint=models.CheckConstraint(
                condition=models.Q(scope_type__in=[
                    "SITE", "DEPARTMENT", "ZONE", "WORKSTATIONS", "SELECTION"]),
                name="andonview_scope_type_valid",
            ),
        ),
    ]
