from django.core.management.base import BaseCommand

from apps.reporting.watermark import restamp_after_restore


class Command(BaseCommand):
    help = (
        "After a logical restore: re-stamp event transaction ids and rotate the reporting "
        "watermark epoch so consumers reload in full. Run by scripts/restore.sh."
    )

    def handle(self, *args, **options):
        count = restamp_after_restore()
        self.stdout.write(self.style.SUCCESS(
            f"Re-stamped {count} events; reporting watermark epoch rotated."
        ))
