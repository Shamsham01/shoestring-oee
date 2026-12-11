"""Default suspend reasons for a site.

Pilot sites may exist without Django-admin configuration. Suspend must always work.
"""

from __future__ import annotations

from apps.masterdata.models import ReasonCode, Site

DEFAULT_SUSPEND_REASONS = (
    {
        "kind": "SUSPEND",
        "code": "S-CMP",
        "name": "Awaiting components",
        "description": "Parts are not here, so this job cannot continue at this workstation.",
        "category": "Material",
        "operator_selectable": True,
    },
    {
        "kind": "SUSPEND",
        "code": "S-WST",
        "name": "Workstation unavailable",
        "description": "This workstation cannot take the job.",
        "category": "Equipment",
        "operator_selectable": True,
    },
    {
        "kind": "SUSPEND",
        "code": "S-HND",
        "name": "Shift handover",
        "description": "The job stops here so it can be started again later.",
        "category": "People",
        "operator_selectable": True,
    },
    {
        "kind": "SUSPEND",
        "code": "S-RSN",
        "name": "Work reassigned",
        "description": "The job will continue somewhere else.",
        "category": "Planning",
        "operator_selectable": True,
    },
    {
        "kind": "SUSPEND",
        "code": "S-OTH",
        "name": "Other",
        "description": "None of the listed suspension reasons.",
        "category": "Other",
        "operator_selectable": True,
    },
)


def ensure_suspend_reasons(site: Site) -> None:
    """Create default suspend reasons when a site has none yet."""

    if ReasonCode.objects.filter(site=site, kind=ReasonCode.Kind.SUSPEND).exists():
        return
    for row in DEFAULT_SUSPEND_REASONS:
        ReasonCode.objects.create(
            site=site,
            kind=ReasonCode.Kind.SUSPEND,
            code=row["code"],
            name=row["name"],
            description=row["description"],
            category=row["category"],
            operator_selectable=row["operator_selectable"],
            is_active=True,
        )


def other_suspend_reason(site: Site) -> ReasonCode:
    ensure_suspend_reasons(site)
    return ReasonCode.objects.get(site=site, kind=ReasonCode.Kind.SUSPEND, code="S-OTH")
