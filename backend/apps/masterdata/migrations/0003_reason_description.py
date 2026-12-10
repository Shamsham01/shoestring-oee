from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("masterdata", "0002_pause_reasons"),
    ]

    operations = [
        migrations.AddField(
            model_name="reasoncode",
            name="description",
            field=models.TextField(blank=True, default=""),
        ),
    ]
