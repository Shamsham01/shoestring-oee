"""Allow AUTO standard policy and activate ready open proposals."""

from django.db import migrations, models
from django.db.models import Q


def activate_ready_proposals(apps, schema_editor):
    ProposedStandard = apps.get_model("standards", "ProposedStandard")
    StandardVersion = apps.get_model("standards", "StandardVersion")
    from apps.standards.activation import try_auto_activate_initial_standard

    for proposal in ProposedStandard.objects.filter(status="PROPOSED"):
        if StandardVersion.objects.filter(
                product_id=proposal.product_id,
                operation_id=proposal.operation_id,
                cell_id=proposal.cell_id,
                staffing_arrangement=proposal.staffing_arrangement,
        ).exists():
            continue
        try_auto_activate_initial_standard(
            product_id=proposal.product_id,
            operation_id=proposal.operation_id,
            cell_id=proposal.cell_id,
            staffing=proposal.staffing_arrangement,
        )


class Migration(migrations.Migration):

    dependencies = [
        ("standards", "0001_initial"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="standardversion",
            name="standard_policy_manual",
        ),
        migrations.AddConstraint(
            model_name="standardversion",
            constraint=models.CheckConstraint(
                condition=Q(policy__in=["MANUAL", "AUTO"]),
                name="standard_policy_known",
            ),
        ),
        migrations.RunPython(activate_ready_proposals, migrations.RunPython.noop),
    ]