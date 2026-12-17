import uuid

from django.conf import settings
from django.db import migrations, models
from django.db.models import deletion


class Migration(migrations.Migration):
    dependencies = [
        ("jobs", "0014_productionjob_step_sequence_and_more"),
        ("masterdata", "0016_station_is_output_station_station_step_sequence_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="CellMessage",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False,
                                        primary_key=True, serialize=False)),
                ("body", models.TextField(blank=True, default="")),
                ("image_path", models.CharField(blank=True, default="", max_length=512)),
                ("image_width", models.PositiveIntegerField(blank=True, null=True)),
                ("image_height", models.PositiveIntegerField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("author", models.ForeignKey(on_delete=deletion.PROTECT,
                                             related_name="cell_messages",
                                             to=settings.AUTH_USER_MODEL)),
                ("production_cell", models.ForeignKey(on_delete=deletion.CASCADE,
                                                      related_name="messages",
                                                      to="masterdata.productioncell")),
            ],
            options={"indexes": [models.Index(fields=["production_cell", "-created_at"],
                                              name="jobs_cell_message_recent")]},
        ),
    ]
