from contextlib import contextmanager

from django.db import connections, transaction

MAINTENANCE_SETTING = "shoestring_oee.allow_event_maintenance"


@contextmanager
def event_maintenance(using="default"):
    """Allow UPDATE/DELETE/TRUNCATE of production events inside this block only.

    Intended only for audited maintenance (data migrations, approved retention
    purges). The flag is transaction-local and is switched off again when the
    block exits, so it cannot leak into the rest of an enclosing transaction or
    into later requests on a pooled connection.
    """
    with transaction.atomic(using=using):
        with connections[using].cursor() as cursor:
            cursor.execute("SELECT set_config(%s, 'on', true)", [MAINTENANCE_SETTING])
        try:
            yield
        finally:
            if not connections[using].needs_rollback:
                with connections[using].cursor() as cursor:
                    cursor.execute("SELECT set_config(%s, 'off', true)", [MAINTENANCE_SETTING])
