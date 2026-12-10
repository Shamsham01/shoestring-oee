"""Which quality policy a new job receives.

The original explicit-confirmation row is the installation default. Selecting a
policy inserts another row with a later effective time. Jobs already stamped
keep their foreign key. A flush in tests removes the seeded row, so the lookup
creates that original row again with the same id.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.errors import ApiError
from apps.quality.models import QualityPolicy

ORIGINAL_POLICY_ID = UUID("4f9c0e61-0001-4000-8000-000000000001")
ORIGINAL_EFFECTIVE_AT = datetime(1970, 1, 1, tzinfo=UTC)

EXPLICIT = QualityPolicy.Code.EXPLICIT_CONFIRMATION
GOOD_BY_DEFAULT = QualityPolicy.Code.GOOD_BY_DEFAULT
EXPLICIT_VERSION = "FPY_V1"
GOOD_BY_DEFAULT_VERSION = "GOOD_BY_DEFAULT_V1"

VERSIONS = {
    EXPLICIT: EXPLICIT_VERSION,
    GOOD_BY_DEFAULT: GOOD_BY_DEFAULT_VERSION,
}


def ensure_original_policy() -> QualityPolicy:
    row, _created = QualityPolicy.objects.get_or_create(
        id=ORIGINAL_POLICY_ID,
        defaults={
            "code": EXPLICIT,
            "version": EXPLICIT_VERSION,
            "effective_at": ORIGINAL_EFFECTIVE_AT,
        },
    )
    return row


def policy_for_new_job(at=None) -> QualityPolicy:
    """The policy a job created at ``at`` (or now) is stamped with."""
    ensure_original_policy()
    moment = timezone.now() if at is None else at
    row = (QualityPolicy.objects.filter(effective_at__lte=moment)
           .order_by("-effective_at")
           .first())
    return row or ensure_original_policy()


def select_policy(code: str) -> tuple[QualityPolicy, bool]:
    """Record ``code`` for jobs created from now. The same code is not inserted again.

    Returns the row and whether this call inserted it. An existing job is not
    updated. The effective time is the server clock. A client cannot backdate it.
    """
    if code not in VERSIONS:
        raise ApiError("Unknown quality policy.", code="validation_error", status_code=400,
                       details={"field": "code"})
    current = policy_for_new_job()
    if current.code == code:
        return current, False
    try:
        with transaction.atomic():
            row = QualityPolicy.objects.create(
                code=code, version=VERSIONS[code], effective_at=timezone.now())
    except IntegrityError as exc:
        current = policy_for_new_job()
        if current.code == code:
            return current, False
        raise ApiError(
            "A quality policy was recorded at that same moment.",
            code="quality_policy_conflict", status_code=409) from exc
    return row, True


def policy_data(row: QualityPolicy) -> dict:
    return {
        "id": row.id,
        "code": row.code,
        "version": row.version,
        "effective_at": row.effective_at,
    }
