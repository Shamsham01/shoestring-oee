"""Make Good by Default the policy for jobs created after the pilot change."""

from django.db import migrations


def activate_good_by_default(apps, schema_editor):
    from apps.quality.policy import GOOD_BY_DEFAULT, select_policy

    current, _created = select_policy(GOOD_BY_DEFAULT)
    if current.code != GOOD_BY_DEFAULT:
        raise RuntimeError("Good by Default policy was not activated.")


class Migration(migrations.Migration):

    dependencies = [
        ("quality", "0002_quality_policy"),
    ]

    operations = [
        migrations.RunPython(activate_good_by_default, migrations.RunPython.noop),
    ]