from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("masterdata", "0006_product_description_and_catalogue_import"),
    ]

    operations = [
        migrations.AddField(
            model_name="product",
            name="barcode",
            field=models.CharField(
                blank=True, default="",
                help_text="Optional item barcode. A scan of this value resolves to the item. "
                          "The item number (code) resolves as well. Blank means there is no "
                          "separate barcode.",
                max_length=64,
            ),
        ),
        migrations.AddField(
            model_name="product",
            name="quantity_mode",
            field=models.CharField(
                choices=[("SINGLE_UNIT", "Single unit"), ("BATCH", "Batch")],
                default="SINGLE_UNIT",
                help_text="How an operator job for this item is planned. Single-unit jobs "
                          "start at quantity 1. Batch jobs ask for a quantity.",
                max_length=16,
            ),
        ),
        migrations.AddConstraint(
            model_name="product",
            constraint=models.CheckConstraint(
                condition=models.Q(quantity_mode__in=["SINGLE_UNIT", "BATCH"]),
                name="product_quantity_mode_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="product",
            constraint=models.UniqueConstraint(
                condition=~models.Q(barcode=""),
                fields=("site", "barcode"),
                name="uniq_product_site_barcode",
            ),
        ),
    ]
