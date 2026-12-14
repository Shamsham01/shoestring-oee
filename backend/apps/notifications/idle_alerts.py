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

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.masterdata.models import Site, Station
from apps.oee.timeline import workstation_timeline
from apps.oee.unexplained import MIN_UNEXPLAINED_SECONDS

from .models import Notification
from .scope import can_supervise

log = logging.getLogger(__name__)
LOOKBACK_DAYS = 31
# Stop tracking idle-gap alerts whose gap_date is this many days or more in the past.
# A shift belongs to its start day and lasts at most about 24 h, so it ends before the
# start of day + 2; four days on it has been over for more than 48 h in every case.
STALE_AFTER_DAYS = 4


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


TRACKED_FIELDS = ("gap_end", "unexplained_seconds", "escalated", "read_at", "resolved_at",
                  "title", "body")


def _desired(user, station, day, gap, escalated, existing):
    """Field values one recipient's alert for this gap should have now."""

    is_escalated = escalated or (existing is not None and existing.escalated)
    title, body = _copy(station, gap, is_escalated)
    values = {"gap_end": parse_datetime(gap["end"]),
              "unexplained_seconds": gap["unexplained_seconds"],
              "escalated": is_escalated,
              "read_at": existing.read_at if existing is not None else None,
              "resolved_at": None, "title": title, "body": body}
    if escalated and existing is not None and not existing.escalated:
        values["read_at"] = None  # an escalation shows up as unread again
    return values


def _reconcile(station, wanted, stats):
    """Create missing alerts and update only the rows whose values changed.

    wanted: {(recipient_id, dedupe_key): (user, day, gap, escalated)} for one station.
    """

    if not wanted:
        return
    keys = {key for _, key in wanted}
    existing = {(row.recipient_id, row.dedupe_key): row for row in Notification.objects.filter(
        kind=Notification.Kind.IDLE_GAP, workstation=station, dedupe_key__in=keys)}
    creates, updates = [], []
    for ident, (user, day, gap, escalated) in wanted.items():
        row = existing.get(ident)
        if row is None:
            values = _desired(user, station, day, gap, escalated, None)
            creates.append(Notification(
                recipient=user, dedupe_key=ident[1], kind=Notification.Kind.IDLE_GAP,
                link=_link(station, day, gap), workstation=station,
                gap_start=parse_datetime(gap["start"]), gap_date=day, **values))
            continue
        if row.stale_at is not None:
            continue  # closed as stale: never rewritten or reopened by detection
        values = _desired(user, station, day, gap, escalated, row)
        if any(getattr(row, field) != values[field] for field in TRACKED_FIELDS):
            for field in TRACKED_FIELDS:
                setattr(row, field, values[field])
            updates.append(row)
    if creates:
        # ignore_conflicts: a concurrent pass (loop and a job start) may have inserted it.
        Notification.objects.bulk_create(creates, ignore_conflicts=True)
        stats["created"] += len(creates)
    if updates:
        Notification.objects.bulk_update(updates, list(TRACKED_FIELDS))
        stats["updated"] += len(updates)


def _stale_before(today):
    """Latest gap_date that is certainly past the cutoff (returned value is inclusive)."""

    return today - timedelta(days=STALE_AFTER_DAYS)


def detect(*, now=None, station_ids=None, close_stale=True) -> dict:
    as_of = now or timezone.now()
    stats = {"created": 0, "updated": 0, "resolved": 0, "stale": 0, "gaps": 0}
    site = Site.objects.order_by("code").first()
    if site is None:
        return stats
    zone = ZoneInfo(site.time_zone)
    today = as_of.astimezone(zone).date()
    stale_before = _stale_before(today)
    stations = (Station.objects.filter(site=site, is_active=True)
                .select_related("site", "cell", "cell__department__manager")
                .prefetch_related("cell__supervisors__groups"))
    if station_ids is not None:
        stations = stations.filter(pk__in=list(station_ids))
    stations = list(stations)

    # Alerts whose shift ended more than about 48 h ago stop being rescanned. They are
    # closed once as stale (still unresolved: no reason was declared).
    stale = Notification.objects.filter(
        kind=Notification.Kind.IDLE_GAP, workstation__in=stations, resolved_at__isnull=True,
        stale_at__isnull=True, gap_date__lte=stale_before)
    # The EXISTS check is read-only, so a pass with nothing to close writes nothing.
    if close_stale and stale.exists():
        stats["stale"] += stale.update(stale_at=as_of)

    open_rows = list(Notification.objects.filter(
        kind=Notification.Kind.IDLE_GAP, resolved_at__isnull=True, stale_at__isnull=True,
        workstation__in=stations, gap_date__gt=stale_before,
        gap_date__gte=today - timedelta(days=LOOKBACK_DAYS)))
    extra = {}
    for row in open_rows:
        extra.setdefault(row.workstation_id, set()).add(row.gap_date)
    for station in stations:
        days = {d for d in {today, today - timedelta(days=1)} | extra.get(station.id, set())
                if d > stale_before}
        seen, scanned = set(), set()
        wanted = {}
        for day in sorted(days):
            scanned.add(day)
            body = workstation_timeline(station.id, day, now=as_of)
            for gap in body["gaps"]:
                if not gap["above_threshold"]:
                    continue
                key = _key(station.id, gap["start"])
                if gap["unexplained_seconds"] < MIN_UNEXPLAINED_SECONDS:
                    continue
                seen.add(key)
                stats["gaps"] += 1
                ended = as_of >= _shift_end(body, gap)
                for user, escalated in _recipients(station, ended):
                    ident = (user.pk, key)
                    previous = wanted.get(ident)
                    wanted[ident] = (user, day, gap,
                                     escalated or (previous[3] if previous else False))
        _reconcile(station, wanted, stats)
        gone = Notification.objects.filter(
            kind=Notification.Kind.IDLE_GAP, workstation=station, resolved_at__isnull=True,
            stale_at__isnull=True, gap_date__in=scanned).exclude(dedupe_key__in=seen)
        if gone.exists():  # read-only check: no UPDATE statement when nothing is resolved
            stats["resolved"] += gone.update(resolved_at=as_of)
    return stats


def retention_days() -> int:
    from django.conf import settings

    return int(getattr(settings, "NOTIFICATION_RETENTION_DAYS", 90))


def purge_notifications(*, now=None, days=None) -> int:
    """Delete read, resolved or stale notifications older than the retention period.

    Unread alerts that are still open are kept however old they are. 0 disables it.
    """

    from django.db.models import Q

    days = retention_days() if days is None else int(days)
    if days <= 0:
        return 0
    cutoff = (now or timezone.now()) - timedelta(days=days)
    done = Q(read_at__isnull=False) | Q(resolved_at__isnull=False) | Q(stale_at__isnull=False)
    _, per_model = Notification.objects.filter(done, created_at__lt=cutoff).delete()
    return per_model.get(Notification._meta.label, 0)


def refresh_station(station_id) -> dict | None:
    """Run detection for one workstation. Never raises: alerts must not block production."""

    try:
        # Only the periodic loop closes old alerts as stale. A request (job start,
        # declaration) uses the wall clock, and closing is not urgent there.
        return detect(station_ids=[station_id], close_stale=False)
    except Exception:  # noqa: BLE001
        log.exception("Idle alert detection failed for workstation %s", station_id)
        return None
