from django.db import migrations, models

UNVERIFIED = "UNVERIFIED"
OPERATOR_RECORDED = "OPERATOR_RECORDED"
PLANNED = "PLANNED_NON_PRODUCTION"


def mark_operator_coded_pauses(apps, schema_editor):
    pause_model = apps.get_model("jobs", "PauseInterval")
    pause_model.objects.filter(
        reason__isnull=False,
        classification_status=UNVERIFIED,
    ).exclude(
        classification=PLANNED,
    ).update(classification_status=OPERATOR_RECORDED)


class Migration(migrations.Migration):

    dependencies = [
        ("jobs", "0009_manual_schedule"),
    ]

    operations = [
        migrations.AlterField(
            model_name="pauseinterval",
            name="classification_status",
            field=models.CharField(
                choices=[
                    (UNVERIFIED, "Unverified"),
                    (OPERATOR_RECORDED, "Operator recorded"),
                ],
                default=UNVERIFIED,
                max_length=24,
            ),
        ),
        migrations.RemoveConstraint(
            model_name="pauseinterval",
            name="pause_classification_status_valid",
        ),
        migrations.RunPython(mark_operator_coded_pauses, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="pauseinterval",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("classification_status__in", [UNVERIFIED, OPERATOR_RECORDED])),
                name="pause_classification_status_valid",
            ),
        ),
    ]