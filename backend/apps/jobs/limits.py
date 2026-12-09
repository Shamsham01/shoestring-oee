from django.conf import settings

from engines.production import QuantityLimits


def production_limits() -> QuantityLimits:
    """The configured quantity safeguards, in the form the production engine takes."""
    return QuantityLimits(max_per_entry=settings.PRODUCTION_MAX_QUANTITY_PER_ENTRY,
                          max_total=settings.PRODUCTION_MAX_JOB_TOTAL)
