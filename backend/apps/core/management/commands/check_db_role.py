from django.core.management.base import BaseCommand, CommandError

from apps.core.db_privileges import check_current_role


class Command(BaseCommand):
    help = (
        "Fail if the configured database connection is a PostgreSQL superuser or owns the "
        "event table. The backend container runs this before starting gunicorn."
    )

    def handle(self, *args, **options):
        result = check_current_role()
        if result.privileged:
            reasons = []
            if result.superuser:
                reasons.append("is a superuser")
            if result.owns_event_table:
                reasons.append("owns events_productionevent")
            raise CommandError(
                f"Refusing to serve: database role {result.role!r} {' and '.join(reasons)}. "
                "Configure the runtime role (DB_APP_USER) for the backend; see docs/10."
            )
        self.stdout.write(f"Database role {result.role!r} is unprivileged.")
