"""Operator workstation panel: scoped OEE, hourly buckets, and loss bars.

Figures come from ``engines.oee`` via ``assemble`` and ``dashboard``. Nothing here
stores or accepts a write that sets an OEE value.
"""

from __future__ import annotations

from datetime import UTC, timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone

from apps.core.errors import ApiError
from apps.oee.assemble import _station, job_parts, job_period_parts, workstation_parts
from apps.oee.dashboard import _FACTORS, _evaluate, _with_label, current_shift_window
from apps.oee.hour_by_hour import build_hour_by_hour
from apps.oee.operator_pareto import job_loss_pareto

_SCOPES = frozenset({"run", "shift"})
_MAX_HOURLY = 48


def workstation_today(station_id, *, now=None) -> dict:
    """The same site-local Today factors as the dashboard, for one station only."""
    now = now or timezone.now()
    station = _station(station_id)
    public = _evaluate(station, "today", now).parts["public"]
    return {name: _with_label(public[name]) for name in _FACTORS}


def operator_panel(*, job_id, station_id, scope: str, now=None) -> dict:
    if scope not in _SCOPES:
        raise ApiError("Unknown scope.", code="validation_error", status_code=400,
                       details={"field": "scope"})
    now = now or timezone.now()
    station = _station(station_id)
    window, status = current_shift_window(station, now)
    if scope == "shift":
        panel = _shift_panel(station, now, window, status)
    else:
        panel = _run_panel(job_id, station, now)
    panel["hour_by_hour"] = build_hour_by_hour(
        station=station, job_id=job_id, shift_window=window, now=now)
    return panel


def _run_panel(job_id, station, now) -> dict:
    parts = job_parts(job_id)
    bounds = parts["bounds"]
    zone = ZoneInfo(station.site.time_zone)
    start = bounds.start
    end = min(bounds.end, now)
    hourly = _hourly_trend(
        zone, start, end,
        lambda begin, finish: job_period_parts(job_id, begin, finish),
    )
    return {
        "view": "run",
        "scope": "job_run",
        "performance": parts["public"],
        "hourly": hourly,
        "bars": _bars(parts),
        "shift_window": None,
    }


def _shift_panel(station, now, window, status) -> dict:
    if window is None:
        withheld = workstation_parts(station.id, now, now + timedelta(seconds=1))
        return {
            "view": "shift",
            "scope": "workstation_period",
            "performance": withheld["public"],
            "hourly": [],
            "bars": _bars(withheld),
            "shift_window": {
                "status": status,
                "start": None,
                "end": None,
            },
        }
    start, end = window
    parts = workstation_parts(station.id, start, now)
    zone = ZoneInfo(station.site.time_zone)
    hourly = _hourly_trend(
        zone, start, now,
        lambda begin, finish: workstation_parts(station.id, begin, finish),
    )
    return {
        "view": "shift",
        "scope": "workstation_period",
        "performance": parts["public"],
        "hourly": hourly,
        "bars": _bars(parts),
        "shift_window": {
            "status": status,
            "start": start.isoformat(),
            "end": end.isoformat(),
        },
        "job": parts["public"].get("job"),
    }


def _hourly_trend(zone: ZoneInfo, start, end, load_parts):
    if end <= start:
        return []
    cursor = start.astimezone(zone).replace(minute=0, second=0, microsecond=0)
    points = []
    while cursor < end.astimezone(zone) and len(points) < _MAX_HOURLY:
        nxt = cursor + timedelta(hours=1)
        begin = max(start, cursor.astimezone(UTC))
        finish = min(end, nxt.astimezone(UTC))
        if finish > begin:
            parts = load_parts(begin, finish)
            public = parts["public"]
            points.append({
                "label": cursor.strftime("%H:%M"),
                "start": begin.isoformat(),
                "end": finish.isoformat(),
                "oee": public["oee"],
                "availability": public["availability"],
                "performance": public["performance"],
                "quality": public["quality"],
            })
        cursor = nxt
    return points


def _bars(parts) -> dict:
    public = parts["public"]
    availability = public.get("availability") or {}
    quality = parts["quality"]
    operating_minutes = availability.get("operating_minutes")
    verified_loss_minutes = availability.get("verified_loss_minutes")
    planned_minutes = availability.get("planned_minutes")
    unverified_seconds = public.get("unverified_downtime_seconds") or 0
    recorded = parts.get("recorded_downtime_seconds")
    scrap = quality.first_pass_scrap + quality.rework_scrap
    good = quality.first_pass_good + quality.rework_accepted
    rework = quality.rework_required
    body = {
        "downtime": {
            "planned_minutes": planned_minutes,
            "operating_minutes": operating_minutes,
            "verified_loss_minutes": verified_loss_minutes,
            "unverified_seconds": unverified_seconds,
            "recorded_seconds": recorded,
        },
        "quality": {
            "processed": quality.processed,
            "good": good,
            "rework": rework,
            "scrap": scrap,
        },
    }
    if parts.get("job") is not None:
        body["pareto"] = job_loss_pareto(parts)
    return body
