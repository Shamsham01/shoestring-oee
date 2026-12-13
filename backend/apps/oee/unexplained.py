"""Supervisor queue: idle time above the threshold that has no declared reason.

Read only. It is the timeline gaps (apps.oee.timeline) for each workstation and day,
filtered to the part that is still unexplained. Declaring goes through the same
command as the operator prompt (POST /production/idle-reason/).
"""

from __future__ import annotations

from datetime import date, timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone

from apps.core.errors import ApiError
from apps.masterdata.models import Site, Station
from apps.oee.timeline import workstation_timeline

MAX_DAYS = 31
MAX_STATION_DAYS = 200
MIN_UNEXPLAINED_SECONDS = 60


def _day(value, field, default):
    if value in (None, ""):
        return default
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise ApiError(field + " must be YYYY-MM-DD.", code="validation_error",
                       status_code=400, details={"field": field}) from exc


def unexplained_queue(*, station_id=None, day=None, date_from=None, date_to=None,
                      now=None, station_ids=None) -> dict:
    """Unexplained idle gaps, newest first. The day argument is shorthand for one date."""

    as_of = now or timezone.now()
    site = Site.objects.order_by("code").first()
    if site is None:
        return _empty(None, None)
    zone = ZoneInfo(site.time_zone)
    today = as_of.astimezone(zone).date()
    if day not in (None, ""):
        if date_from or date_to:
            raise ApiError("Use date or date_from and date_to, not both.",
                           code="validation_error", status_code=400,
                           details={"field": "date"})
        date_from = date_to = day
    first = _day(date_from, "date_from", today)
    last = _day(date_to, "date_to", first if date_from else today)
    if last < first:
        raise ApiError("date_to is before date_from.", code="validation_error",
                       status_code=400, details={"field": "date_to"})
    if (last - first).days + 1 > MAX_DAYS:
        raise ApiError("The range is longer than " + str(MAX_DAYS) + " days.",
                       code="validation_error", status_code=400,
                       details={"field": "date_to"})

    stations = Station.objects.filter(site=site, is_active=True).order_by("code")
    if station_ids is not None:
        stations = stations.filter(pk__in=list(station_ids))
    if station_id:
        stations = stations.filter(pk=station_id)
        if not stations.exists():
            raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                           details={"field": "workstation"})
    stations = list(stations)
    days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    if len(stations) * len(days) > MAX_STATION_DAYS:
        raise ApiError("Choose a workstation or a shorter range.",
                       code="validation_error", status_code=400,
                       details={"field": "date_to"})

    rows = []
    for station in stations:
        for current in days:
            if current > today:
                continue
            body = workstation_timeline(station.id, current, now=as_of)
            for gap in body["gaps"]:
                if not gap["above_threshold"]:
                    continue
                if gap["unexplained_seconds"] < MIN_UNEXPLAINED_SECONDS:
                    continue
                rows.append({
                    "id": str(station.id) + ":" + gap["start"],
                    "workstation": body["workstation"],
                    "date": body["date"],
                    "time_zone": body["time_zone"],
                    **gap,
                })
    rows.sort(key=lambda row: row["start"], reverse=True)
    result = _empty(first, last)
    result["results"] = rows
    result["count"] = len(rows)
    result["unexplained_seconds"] = sum(row["unexplained_seconds"] for row in rows)
    result["declared_seconds"] = sum(row["declared_seconds"] for row in rows)
    return result


def _empty(first, last):
    return {
        "date_from": None if first is None else first.isoformat(),
        "date_to": None if last is None else last.isoformat(),
        "count": 0, "unexplained_seconds": 0, "declared_seconds": 0, "results": [],
    }
