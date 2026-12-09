from django.core.management.base import BaseCommand, CommandError

from apps.core.db_privileges import PrivilegeError, apply_privileges


class Command(BaseCommand):
    help = (
        "Grant table privileges to the runtime and reporting PostgreSQL roles. Run as the "
        "migrator after `migrate` (the migrate Compose service does this)."
    )

    def handle(self, *args, **options):
        try:
            summary = apply_privileges()
        except PrivilegeError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(
            f"Privileges applied to {summary['tables']} tables "
            f"(append-only: {', '.join(summary['append_only']) or 'none'}; "
            f"{summary['reporting_tables']} readable by reporting)."
        ))
