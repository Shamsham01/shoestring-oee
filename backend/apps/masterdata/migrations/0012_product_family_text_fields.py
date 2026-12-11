from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("masterdata", "0011_product_unit_of_measure"),
    ]

    operations = [
        migrations.AlterField(
            model_name="productfamily",
            name="code",
            field=models.TextField(),
        ),
        migrations.AlterField(
            model_name="productfamily",
            name="name",
            field=models.TextField(),
        ),
    ]