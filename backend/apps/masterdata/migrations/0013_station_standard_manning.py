from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("masterdata", "0012_product_family_text_fields"),
    ]

    operations = [
        migrations.AddField(
            model_name="station",
            name="standard_manning",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text=(
                    "Optional standard number of people at this workstation. "
                    "Use 0.5 when one person tends more than one machine. "
                    "Leave blank when it is not known. Do not enter 0."
                ),
                max_digits=5,
                null=True,
            ),
        ),
        migrations.AddConstraint(
            model_name="station",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("standard_manning__isnull", True),
                    ("standard_manning__gt", 0),
                    _connector="OR",
                ),
                name="station_standard_manning_positive_or_blank",
            ),
        ),
    ]
