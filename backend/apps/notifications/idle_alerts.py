"""Alerts for unexplained idle gaps (docs/07 R12).

Detection is idempotent: it re-derives gaps from the timeline and upserts one
notification per recipient and gap (dedupe_key). It runs from the alerts
service loop (manage.py detect_idle_alerts --loop 60), right after a job start,
and after an operator chooses "Declare later". A gap that becomes fully declared
resolves its notifications. When the shift the gap belongs to has ended and the
gap is still unexplained, the department's manager gets an escalated alert. An
area with no supervisors alerts the manager straight away.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.masterdata.models import Site, Station
from apps.oee.timeline import workstation_timeline
from apps.oee.unexplained import MIN_UNEXPLAINED_SECONDS

from .models import Notification
from .scope import can_supervise

log = logging.getLogger(__name__)
LOOKBACK_DAYS = 31


def _key(station_id, start_iso):
    return "idle:" + str(station_id) + ":" + start_iso


def _shift_end(body, gap):
    start = parse_datetime(gap["start"])
    for shift in body["shifts"]:
        if (str(shift["id"]) == str(gap["shift_id"]) and parse_datetime(shift["start"]) <= start
                < parse_datetime(shift["end"])):
            return parse_datetime(shift["end"])
    for shift in body["shifts"]:
        if parse_datetime(shift["start"]) <= start < parse_datetime(shift["end"]):
            return parse_datetime(shift["end"])
    return parse_datetime(body["window"]["end"])


def _link(station, day, gap):
    return "/interruptions/unexplained?" + urlencode({
        "scope": "all", "workstation": str(station.id), "date": day.isoformat(),
        "gap": gap["start"]})


def _copy(station, gap, escalated):
    minutes = max(1, gap["unexplained_seconds"] // 60)
    start = gap["local_start"][11:16]
    end = gap["local_end"][11:16]
    title = (("Escalated: " if escalated else "") + station.name + ": " + str(minutes)
             + " min unexplained idle")
    body = "Planned time with no job open from " + start + " to " + end + "."
    return title, body


def _recipients(station, ended):
    """[(user, escalated)] for one gap. Only supervisors or administrators are alerted."""

    cell = station.cell
    supervisors = [u for u in (cell.supervisors.all() if cell else []) if can_supervise(u)]
    manager = cell.department.manager if cell and cell.department_id else None
    if manager is not None and not can_supervise(manager):
        manager = None
    targets = {u.pk: [u, False] for u in supervisors}
    if manager is not None and (not supervisors or ended):
        row = targets.setdefault(manager.pk, [manager, False])
        row[1] = row[1] or ended
    return [tuple(row) for row in targets.values()]


def _upsert(user, station, day, gap, escalated, as_of):
    key = _key(station.id, gap["start"])
    title, body = _copy(station, gap, escalated)
    with transaction.atomic():
        row, created = Notification.objects.select_for_update().get_or_create(
            recipient=user, dedupe_key=key,
            defaults={"kind": Notification.Kind.IDLE_GAP, "title": title, "body": body,
                      "link": _link(station, day, gap), "workstation": station,
                      "gap_start": parse_datetime(gap["start"]),
                      "gap_end": parse_datetime(gap["end"]), "gap_date": day,
                      "unexplained_seconds": gap["unexplained_seconds"],
                      "escalated": escalated})
        if created:
            return True
        changed = {"gap_end": parse_datetime(gap["end"]),
                   "unexplained_seconds": gap["unexplained_seconds"]}
        if escalated and not row.escalated:
            changed.update(escalated=True, read_at=None)
        if row.resolved_at is not None:
            changed["resolved_at"] = None
        title, body = _copy(station, gap, row.escalated or escalated)
        changed.update(title=title, body=body)
        Notification.objects.filter(pk=row.pk).update(**changed)
    return False


def detect(*, now=None, station_ids=None) -> dict:
    as_of = now or timezone.now()
    stats = {"created": 0, "resolved": 0, "gaps": 0}
    site = Site.objects.order_by("code").first()
    if site is None:
        return stats
    zone = ZoneInfo(site.time_zone)
    today = as_of.astimezone(zone).date()
    stations = (Station.objects.filter(site=site, is_active=True)
                .select_related("site", "cell", "cell__department__manager")
                .prefetch_related("cell__supervisors__groups"))
    if station_ids is not None:
        stations = stations.filter(pk__in=list(station_ids))
    stations = list(stations)
    open_rows = list(Notification.objects.filter(
        kind=Notification.Kind.IDLE_GAP, resolved_at__isnull=True,
        workstation__in=stations, gap_date__gte=today - timedelta(days=LOOKBACK_DAYS)))
    extra = {}
    for row in open_rows:
        extra.setdefault(row.workstation_id, set()).add(row.gap_date)
    for station in stations:
        days = {today, today - timedelta(days=1)} | extra.get(station.id, set())
        seen, cleared, scanned = set(), set(), set()
        for day in sorted(days):
            scanned.add(day)
            body = workstation_timeline(station.id, day, now=as_of)
            for gap in body["gaps"]:
                if not gap["above_threshold"]:
                    continue
                key = _key(station.id, gap["start"])
                if gap["unexplained_seconds"] < MIN_UNEXPLAINED_SECONDS:
                    cleared.add(key)
                    continue
                seen.add(key)
                stats["gaps"] += 1
                ended = as_of >= _shift_end(body, gap)
                for user, escalated in _recipients(station, ended):
                    if _upsert(user, station, day, gap, escalated, as_of):
                        stats["created"] += 1
        stale = Notification.objects.filter(
            kind=Notification.Kind.IDLE_GAP, workstation=station, resolved_at__isnull=True,
            gap_date__in=scanned).exclude(dedupe_key__in=seen)
        stats["resolved"] += stale.update(resolved_at=as_of)
    return stats


def refresh_station(station_id) -> dict | None:
    """Run detection for one workstation. Never raises: alerts must not block production."""

    try:
        return detect(station_ids=[station_id])
    except Exception:  # noqa: BLE001
        log.exception("Idle alert detection failed for workstation %s", station_id)
        return None
