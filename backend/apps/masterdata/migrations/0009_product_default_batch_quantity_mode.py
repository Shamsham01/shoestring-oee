from django.db import migrations, models


def single_unit_products_to_batch(apps, schema_editor):
    Product = apps.get_model("masterdata", "Product")
    Product.objects.filter(quantity_mode="SINGLE_UNIT").update(quantity_mode="BATCH")


class Migration(migrations.Migration):

    dependencies = [
        ("masterdata", "0008_optional_costs"),
    ]

    operations = [
        migrations.RunPython(single_unit_products_to_batch, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="product",
            name="quantity_mode",
            field=models.CharField(
                choices=[("SINGLE_UNIT", "Single unit"), ("BATCH", "Batch")],
                default="BATCH",
                help_text="How an operator job for this item is planned. Single-unit jobs "
                          "start at quantity 1. Batch jobs ask for a quantity.",
                max_length=16,
            ),
        ),
    ]