from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("jobs", "0007_production_order"),
    ]

    operations = [
        migrations.AddField(
            model_name="productionjob",
            name="scan_identity",
            field=models.CharField(
                blank=True, default="",
                help_text="The scan text plus the resolved item or order, when an operator "
                          "created the job from a scan. A repeat of that scan selects the open job.",
                max_length=160,
            ),
        ),
        migrations.AddIndex(
            model_name="productionjob",
            index=models.Index(
                condition=~models.Q(scan_identity=""),
                fields=["scan_identity"],
                name="job_scan_identity_idx",
            ),
        ),
    ]
