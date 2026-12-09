from django.core.management.base import BaseCommand

from apps.events import projections
from apps.events.services import rebuild_projections


class Command(BaseCommand):
    help = "Rebuild all projection tables from the production event store in one transaction."

    def handle(self, *args, **options):
        names = [p.name for p in projections.registered()]
        count = rebuild_projections()
        self.stdout.write(self.style.SUCCESS(
            f"Replayed {count} events through {len(names)} projector(s): {names or 'none'}"
        ))
