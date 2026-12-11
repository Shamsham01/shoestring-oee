"""Table-level PostgreSQL privileges for the runtime and reporting roles.

Roles themselves are created by db/provision-roles.sh (run as the bootstrap
administrator). This module runs as the migrator, which owns every table, right
after ``migrate``, so tables added by new migrations are covered immediately.

Privilege model:

* runtime (``DB_APP_USER``): SELECT/INSERT/UPDATE/DELETE on ordinary application
  tables. ``jobs_jobstate`` and ``jobs_workstationstate`` are SELECT/INSERT/UPDATE
  only: deleting either row would let a later command treat a real job or
  workstation as missing. Sessions and pause intervals keep DELETE so a rebuild
  can clear them. Append-only tables are SELECT/INSERT, and ``django_migrations``
  is SELECT. The role owns nothing, so it cannot ALTER, DROP or disable
  triggers, and it cannot TRUNCATE. The append-only trigger is therefore a
  second line of defence rather than the only one.
* reporting (``DB_REPORTING_USER``): SELECT on production-data tables only. It
  cannot read accounts, password hashes, sessions or the admin log.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.apps import apps
from django.conf import settings
from django.db import connection

# Tables the runtime may only read and append to.
APPEND_ONLY_TABLES = frozenset({
    "events_productionevent", "quality_policy", "orders_productionorderrevision",
    # An approved standard version is inserted. Its value is never updated.
    # A review of an observation flag is inserted. It is not rewritten.
    "standards_standardversion", "standards_observationreview",
})
# Tables the runtime may only read.
READ_ONLY_TABLES = frozenset({"django_migrations"})
# Projection rows that must survive for the life of the job or workstation.
# UPDATE stays, so a rebuild can still reset them. DELETE does not.
# Participation intervals are source records, not a projection of events, so
# the runtime role cannot delete them either.
NO_DELETE_TABLES = frozenset({
    "jobs_jobstate", "jobs_workstationstate", "participation_participationinterval",
})
# Apps whose tables hold production data that reporting tools may read.
REPORTING_APP_LABELS = ("masterdata", "calendar", "orders", "jobs", "participation",
                        "events", "downtime", "quality", "standards", "reporting")


class PrivilegeError(Exception):
    pass


@dataclass(frozen=True)
class RoleCheck:
    role: str
    superuser: bool
    owns_event_table: bool

    @property
    def privileged(self) -> bool:
        return self.superuser or self.owns_event_table


def reporting_tables() -> set[str]:
    tables = set()
    for label in REPORTING_APP_LABELS:
        for model in apps.get_app_config(label).get_models(include_auto_created=True):
            tables.add(model._meta.db_table)
    return tables


def _existing_roles(cursor, names):
    cursor.execute("SELECT rolname FROM pg_roles WHERE rolname = ANY(%s)", [list(names)])
    return {row[0] for row in cursor.fetchall()}


def apply_privileges(app_role: str | None = None, reporting_role: str | None = None) -> dict:
    """Reset and re-grant table privileges. Returns a summary for logging."""
    app_role = app_role or settings.DB_APP_USER
    reporting_role = reporting_role or settings.DB_REPORTING_USER
    qn = connection.ops.quote_name

    with connection.cursor() as cursor:
        missing = {app_role, reporting_role} - _existing_roles(cursor, {app_role, reporting_role})
        if missing:
            raise PrivilegeError(
                f"Role(s) {', '.join(sorted(missing))} do not exist; run db/provision-roles.sh "
                "(the db-init Compose service) first."
            )
        cursor.execute("SELECT current_user")
        if cursor.fetchone()[0] in {app_role, reporting_role}:
            raise PrivilegeError("apply_db_privileges must run as the migrator, not the runtime "
                                 "or reporting role.")

        tables = set(connection.introspection.table_names(cursor))
        readable = reporting_tables() & tables
        app, rep = qn(app_role), qn(reporting_role)

        statements = [
            f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {app}, {rep}",
            f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {app}, {rep}",
            # Trigger functions fire without EXECUTE; nobody needs to call them directly.
            f"REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC, {app}, {rep}",
        ]
        for table in sorted(tables):
            if table in APPEND_ONLY_TABLES:
                grant = "SELECT, INSERT"
            elif table in READ_ONLY_TABLES:
                grant = "SELECT"
            elif table in NO_DELETE_TABLES:
                grant = "SELECT, INSERT, UPDATE"
            else:
                grant = "SELECT, INSERT, UPDATE, DELETE"
            statements.append(f"GRANT {grant} ON TABLE {qn(table)} TO {app}")
        statements.append(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {app}")
        for table in sorted(readable):
            statements.append(f"GRANT SELECT ON TABLE {qn(table)} TO {rep}")

        for statement in statements:
            cursor.execute(statement)

    return {"tables": len(tables), "append_only": sorted(APPEND_ONLY_TABLES & tables),
            "no_delete": sorted(NO_DELETE_TABLES & tables), "reporting_tables": len(readable)}


def check_current_role() -> RoleCheck:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT current_user, r.rolsuper,"
            " coalesce((SELECT pg_get_userbyid(relowner) = current_user FROM pg_class"
            "           WHERE oid = to_regclass('events_productionevent')), false)"
            " FROM pg_roles r WHERE r.rolname = current_user"
        )
        role, superuser, owns = cursor.fetchone()
    return RoleCheck(role=role, superuser=superuser, owns_event_table=owns)
