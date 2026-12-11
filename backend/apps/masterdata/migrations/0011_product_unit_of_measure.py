from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("masterdata", "0010_alter_assemblycell_options_alter_department_options_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="product",
            name="unit_of_measure",
            field=models.CharField(
                db_default="pcs",
                default="pcs",
                help_text="Unit for planned and recorded quantities on the floor (e.g. pcs, kg, m).",
                max_length=24,
            ),
        ),
    ]