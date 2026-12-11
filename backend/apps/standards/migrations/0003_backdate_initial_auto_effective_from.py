"""Backdate v1 AUTO effective_from so mid-job outputs resolve the standard."""

from django.db import migrations

from apps.standards.activation import initial_auto_effective_from


def backdate_initial_auto_standards(apps, schema_editor):
    StandardVersion = apps.get_model("standards", "StandardVersion")
    for version in StandardVersion.objects.filter(version_number=1, policy="AUTO"):
        backdated = initial_auto_effective_from(
            product_id=version.product_id,
            operation_id=version.operation_id,
            observation_ids=list(version.observation_ids or []),
            now=version.effective_from,
        )
        if backdated < version.effective_from:
            version.effective_from = backdated
            version.save(update_fields=["effective_from"])


class Migration(migrations.Migration):

    dependencies = [
        ("standards", "0002_standard_policy_auto"),
    ]

    operations = [
        migrations.RunPython(backdate_initial_auto_standards, migrations.RunPython.noop),
    ]