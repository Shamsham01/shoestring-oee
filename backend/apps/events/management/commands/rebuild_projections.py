from django.core.management.base import BaseCommand, CommandError

from apps.events import projections
from apps.events.services import rebuild_projections


class Command(BaseCommand):
    help = "Rebuild all projection tables from the production event store in one transaction."

    def handle(self, *args, **options):
        names = [p.name for p in projections.registered()]
        report = rebuild_projections()
        self.stdout.write(
            f"Replayed {report.replayed} events in sequence order through "
            f"{len(names)} projector(s): {names or 'none'}. "
            f"Folded {report.folded} into job state. "
            f"Skipped {len(report.skipped)}. "
            f"Incompatible {len(report.incompatible)}."
        )
        if report.incompatible:
            self.stdout.write(self.style.ERROR(
                "These events were not reconstructed and the jobs they touch are not trusted: "
                + ", ".join(report.incompatible)
            ))
            raise CommandError(
                "Projection rebuild left production history that cannot be trusted. "
                "The original events were not changed."
            )
        self.stdout.write(self.style.SUCCESS(
            "Job state was rebuilt from service events. No incompatible history was found."
        ))
