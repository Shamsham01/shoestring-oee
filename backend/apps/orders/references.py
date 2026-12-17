"""Readable references for new pull-cell work; UUIDs still identify records internally."""

import hashlib
from itertools import count

from django.db import connection
from django.db.models import Q


def next_reference(model, field, site_id, stem, *, numbered=False):
    """Allocate a site-unique label inside the caller's write transaction.

    Concurrent generated references for the same prefix wait for its lock.
    The model's unique constraint also guards against manually assigned labels.
    """
    digest = hashlib.blake2b(
        f"pull-ref:{model._meta.label_lower}:{site_id}:{stem}".encode(), digest_size=8,
    ).digest()
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)",
                       [int.from_bytes(digest, "big", signed=True)])

    matches = Q(**{f"{field}__startswith": f"{stem}-"})
    if not numbered:
        matches |= Q(**{field: stem})
    taken = set(model.objects.filter(site_id=site_id).filter(matches).order_by()
                .values_list(field, flat=True))

    if not numbered and stem not in taken:
        return stem
    for index in count(1 if numbered else 2):
        suffix = f"{index:03d}" if numbered else str(index)
        candidate = f"{stem}-{suffix}"
        if candidate not in taken:
            return candidate
