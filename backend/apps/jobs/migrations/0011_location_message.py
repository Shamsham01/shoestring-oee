import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("jobs", "0010_operator_coded_availability"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("masterdata", "0012_product_family_text_fields"),
    ]

    operations = [
        migrations.CreateModel(
            name="LocationMessage",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("body", models.TextField(blank=True, default="")),
                ("image_path", models.CharField(blank=True, default="", max_length=512)),
                ("image_width", models.PositiveIntegerField(blank=True, null=True)),
                ("image_height", models.PositiveIntegerField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("author", models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="location_messages",
                    to=settings.AUTH_USER_MODEL)),
                ("job", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name="location_messages", to="jobs.productionjob")),
                ("workstation", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="location_messages", to="masterdata.station")),
            ],
            options={
                "ordering": ["-created_at"],
            },
        ),
        migrations.AddIndex(
            model_name="locationmessage",
            index=models.Index(
                fields=["workstation", "-created_at"],
                name="jobs_locati_worksta_4c9293_idx",
            ),
        ),
    ]
