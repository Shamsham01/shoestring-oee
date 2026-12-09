from django.db import migrations


def create_generation(apps, schema_editor):
    apps.get_model("reporting", "WatermarkGeneration").objects.get_or_create(id=1)


class Migration(migrations.Migration):
    dependencies = [("reporting", "0001_watermark_generation")]

    operations = [migrations.RunPython(create_generation, migrations.RunPython.noop)]
