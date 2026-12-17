"""Live Andon TV payloads: scoped workstation tiles with shift OEE and downtime detail."""

from __future__ import annotations

from collections import Counter
from datetime import timedelta
from hashlib import sha256
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.utils import timezone

from apps.core.errors import ApiError
from apps.jobs.models import JobState, SessionState
from apps.masterdata.models import AssemblyCell, Department
from apps.oee.assemble import job_order_fulfillment_good, job_parts, workstation_parts
from apps.oee.dashboard import (
    _FACTORS,
    _counts,
    _evaluate,
    _Fact,
    _losses,
    _rolled_factors,
    _shared_window,
    _site,
    _stations,
    _trend,
    _with_label,
    current_shift_window,
)
from apps.oee.models import AndonView
from apps.oee.operator_pareto import job_loss_pareto
from apps.oee.overview import _department, _good_rollups, _interruption, _job_payload, _live_index
from apps.oee.pareto import build_paretos
from apps.oee.pull_rollup import is_exit
from apps.oee.read_cache import read_scope

_ANDON_STATES = ("RUNNING", "DOWNTIME", "SUSPENDED", "IDLE")
# Hours of hourly OEE the TV trend page carries. The shift window can span the
# whole 36-hour calendar probe on a 24/7 calendar; charting that is far too slow.
_TREND_HOURS = 12
_OVERVIEW_TO_ANDON = {
    "running": "RUNNING",
    "downtime": "DOWNTIME",
    "paused": "SUSPENDED",
    "idle": "IDLE",
}


@read_scope()
def live_for_view(view: AndonView | None = None, *, now=None) -> dict:
    now = now or timezone.now()
    site = _site()
    if site is None:
        raise ApiError("No site is configured.", code="not_found", status_code=404)
    all_stations = _stations(site)
    stations = _resolve_stations(view, all_stations, site.id)
    show_target = view is not None and view.display_options.get("show_shift_target") is True
    facts = [_evaluate(station, "current_shift", now, shift_target=show_target)
             for station in stations]
    by_station = {fact.station.id: fact for fact in facts}
    live = _live_index(stations)
    tiles = [
        _tile(station, by_station.get(station.id), live.get(station.id), now)
        for station in stations
    ]
    scoped_facts = [fact for fact in facts if fact is not None]
    output_tiles = [tile for station, tile in zip(stations, tiles, strict=True)
                    if is_exit(station)]
    summary = _summary(scoped_facts, tiles, output_tiles)
    if show_target:
        targets = [fact.parts.get("shift_target") for fact in facts]
        for tile, target in zip(tiles, targets, strict=True):
            tile["shift_target"] = target
        comparable = [target for station, target in zip(stations, targets, strict=True)
                      if target is not None and is_exit(station)]
        if comparable and len({target["unit"] for target in comparable}) == 1:
            summary["shift_target"] = {
                "planned": sum(target["planned"] for target in comparable),
                "produced": sum(target["produced"] for target in comparable),
                "unit": comparable[0]["unit"],
                "covered": len(comparable),
                "locations": len(output_tiles),
            }
    shift = _shift_banner(stations, now)
    losses = _losses(scoped_facts) if scoped_facts else _losses([])
    return {
        **_demo_metrics(view, stations, facts, site, now),
        "definition": "ANDON_LIVE_V1",
        "as_of": now.isoformat(),
        "view": None if view is None else _view_ref(view),
        "shift": shift,
        "summary": summary,
        "losses": losses,
        "tiles": tiles,
        "locations": _locations(all_stations, scoped_facts, tiles),
    }


def _locations(all_stations, facts, tiles):
    """Group the scoped tiles without reaching outside the saved view."""
    total_by_cell = Counter(row.production_cell_id for row in all_stations)
    locations = {}
    for fact, tile in zip(facts, tiles, strict=True):
        station = fact.station
        parent = station.production_cell
        if parent is None or not parent.is_active:
            locations[station.id] = {
                "id": str(station.id), "kind": "workstation",
            }
        else:
            locations.setdefault(parent.id, {
                "id": str(parent.id), "kind": "cell", "name": parent.name, "code": parent.code,
                "department_name": tile["workstation"]["department_name"],
                "zone_name": tile["workstation"]["zone_name"],
                "flow_mode": parent.flow_mode, "total_workstations": total_by_cell[parent.id],
                "benches": [],
            })["benches"].append((station.step_sequence or 0, fact, tile))
    for location in locations.values():
        if location["kind"] != "cell":
            continue
        benches = sorted(
            location["benches"], key=lambda row: (row[0], row[2]["workstation"]["code"]))
        complete = len(benches) == location["total_workstations"]
        cell_facts = [fact for _, fact, _tile in benches]
        location["benches"] = [
            {
                "workstation": tile["workstation"], "status": tile["status"],
                "job": tile["job"], "downtime": tile["downtime"],
                "step_sequence": step or None,
            } for step, _fact, tile in benches
        ]
        location["partial"] = not complete
        location["oee"] = _rolled_factors(cell_facts)["oee"] if complete else None
        location["finished_output"] = _good_rollups(cell_facts) if complete else None
        targets = [tile["shift_target"] for _, fact, tile in benches
                   if is_exit(fact.station) and tile.get("shift_target")]
        location["shift_target"] = {
            "planned": sum(row["planned"] for row in targets),
            "produced": sum(row["produced"] for row in targets),
            "unit": targets[0]["unit"],
        } if complete and targets and len({row["unit"] for row in targets}) == 1 else None
    return list(locations.values())


def _demo_metrics(view, stations, facts, site, now):
    options = view.display_options if view is not None else {}
    ticker = options.get("show_loss_ticker") is True
    rotate = options.get("rotate_tv_pages") is True
    pareto = rotate and options.get("page_pareto", True)
    trend = rotate and options.get("page_oee", True)
    if not (ticker or pareto or trend):
        return {}
    # Scope is resolved before this call. Include the exact membership and
    # current shift boundaries in cache keys, not just the view identifier.
    scope = sha256("|".join(str(station.pk) for station in stations).encode()).hexdigest()
    result = {}
    if ticker or pareto:
        start, end = _shared_window(site, "today", now)
        key = f"andon:loss:{site.pk}:{scope}:{start.isoformat()}"
        def losses():
            today = [_Fact(station, (start, end), None, False, None) for station in stations]
            return build_paretos(today, as_of=now, combined_quality=True)
        rows = cache.get_or_set(key, losses, 20)
        if ticker:
            result["loss_ticker"] = {
                part: rows[part]["rows"][:3] for part in ("downtime", "scrap_rework")
            }
        if pareto:
            result["demo_paretos"] = {k: rows[k] for k in ("downtime", "scrap", "rework")}
    if trend:
        # A 24/7 calendar hands back one contiguous production segment, so the
        # current shift can cover the whole 36-hour calendar probe. Charting all
        # of it means dozens of hourly buckets times every tile, which took over
        # ten seconds per request. The TV page only carries the recent hours.
        horizon = now - timedelta(hours=_TREND_HOURS - 1)
        active = []
        for fact in facts:
            if fact.window is None or fact.window[0] >= now:
                continue
            start = max(fact.window[0], horizon)
            active.append(_Fact(fact.station, (start, min(now, fact.window[1])),
                                fact.parts, fact.counts_withheld, fact.shift_status))
        # The window start follows the calendar probe and carries sub-second
        # drift, so it must not be hashed as-is: the key would never repeat and
        # every refresh would recompute the whole trend instead of reusing it.
        windows = "|".join(f"{fact.station.pk}:{int(fact.window[0].timestamp()) // 3600}"
                           for fact in active)
        shift = sha256(windows.encode()).hexdigest()
        key = f"andon:trend:{site.pk}:{scope}:{shift}"
        result["shift_trend"] = cache.get_or_set(
            key,
            lambda: _trend(active, "current_shift", ZoneInfo(site.time_zone), None,
                           hourly_limit=_TREND_HOURS),
            60)
    return result


def _resolve_stations(view: AndonView | None, all_stations: list, site_id) -> list:
    if view is None:
        return all_stations
    if view.scope_type == "SITE":
        return all_stations
    if view.scope_type == "DEPARTMENT":
        dept_id = view.department_id
        return [row for row in all_stations if _department(row) and _department(row).id == dept_id]
    if view.scope_type == "ZONE":
        zone_id = view.zone_id
        return [row for row in all_stations if row.cell_id == zone_id]
    if view.scope_type == "SELECTION":
        dept_ids = {str(item) for item in (view.scope_department_ids or [])}
        zone_ids = {str(item) for item in (view.scope_zone_ids or [])}
        rows = []
        for row in all_stations:
            department = _department(row)
            if row.cell_id is not None and str(row.cell_id) in zone_ids:
                rows.append(row)
            elif department is not None and str(department.id) in dept_ids:
                rows.append(row)
        return rows
    ordered = list(view.workstation_links.order_by("position", "pk").values_list(
        "station_id", flat=True))
    available = {row.id: row for row in all_stations}
    if ordered:
        return [available[ident] for ident in ordered if ident in available]
    return []


def _view_ref(view: AndonView) -> dict:
    return {
        "id": str(view.id),
        "name": view.name,
        "slug": view.slug,
        "scope_type": view.scope_type,
        "layout_mode": view.layout_mode,
        "theme": view.theme,
        "rotate_seconds": view.rotate_seconds,
        "refresh_seconds": view.refresh_seconds,
        "display_options": view.display_options,
        "scope_label": scope_label(view),
    }


def scope_label(view: AndonView) -> str:
    """Human label for the screen header, e.g. "Department: Assembly"."""

    if view.scope_type == "SITE":
        return "Whole site"
    if view.scope_type == "DEPARTMENT":
        name = view.department.name if view.department_id else "Unknown"
        return f"Department: {name}"
    if view.scope_type == "ZONE":
        name = view.zone.name if view.zone_id else "Unknown"
        return f"Zone: {name}"
    if view.scope_type == "WORKSTATIONS":
        return "Selected workstations"
    if view.scope_type == "SELECTION":
        parts = []
        dept_ids = [str(item) for item in (view.scope_department_ids or [])]
        zone_ids = [str(item) for item in (view.scope_zone_ids or [])]
        if dept_ids:
            names = {str(pk): name for pk, name in Department.objects.filter(
                pk__in=dept_ids).values_list("pk", "name")}
            label = "Department" if len(dept_ids) == 1 else "Departments"
            parts.append(f"{label}: " + ", ".join(names.get(i, "Unknown") for i in dept_ids))
        if zone_ids:
            names = {str(pk): name for pk, name in AssemblyCell.objects.filter(
                pk__in=zone_ids).values_list("pk", "name")}
            label = "Zone" if len(zone_ids) == 1 else "Zones"
            parts.append(f"{label}: " + ", ".join(names.get(i, "Unknown") for i in zone_ids))
        return " · ".join(parts) or "No departments or zones"
    return "Whole site"


def _shift_banner(stations, now):
    window = None
    status = "missing"
    for station in stations:
        candidate, stat = current_shift_window(station, now)
        if candidate is not None:
            window = candidate
            status = stat
            break
    site = _site()
    return {
        "status": status,
        "start": None if window is None else window[0].isoformat(),
        "end": None if window is None else window[1].isoformat(),
        "time_zone": None if site is None else site.time_zone,
    }


def _summary(facts: list[_Fact], tiles: list, output_tiles: list) -> dict:
    states = [tile["status"] for tile in tiles]
    status = {
        "RUNNING": states.count("RUNNING"),
        "DOWNTIME": states.count("DOWNTIME"),
        "SUSPENDED": states.count("SUSPENDED"),
        "IDLE": states.count("IDLE"),
    }
    factors = _rolled_factors(facts) if facts else {
        name: _with_label({"available": False, "numerator": None, "denominator": None,
                           "reason": "no_planned_production_time"})
        for name in _FACTORS
    }
    counts = _counts(facts) if facts else None
    processed = None if counts is None else counts.get("output")
    planned = _planned_from_tiles(output_tiles)
    active_stops = status["DOWNTIME"]
    return {
        "oee": factors["oee"],
        "availability": factors["availability"],
        "performance": factors["performance"],
        "quality": factors["quality"],
        "status": status,
        "processed": processed,
        "planned": planned,
        "unit_of_measure": None if counts is None else counts.get("unit_of_measure"),
        "active_stops": active_stops,
    }


def _planned_from_tiles(tiles) -> int | None:
    total = 0
    any_planned = False
    for tile in tiles:
        job = tile.get("job")
        if not job:
            continue
        planned = job.get("planned")
        if planned is None:
            return None
        total += int(planned)
        any_planned = True
    return total if any_planned else 0


def _tile(station, fact, snapshot, now) -> dict:
    snapshot = snapshot or {"state": "idle", "session": None, "pause": None, "operators": []}
    overview_state = snapshot["state"]
    status = _OVERVIEW_TO_ANDON.get(overview_state, "IDLE")
    session = snapshot["session"]
    pause = snapshot["pause"]
    performance = _tile_performance(station, session, fact, now)
    job = _tile_job(session, status)
    interruption = _interruption(pause, overview_state)
    downtime = None
    if status == "DOWNTIME" and pause is not None:
        reason = pause.reason
        downtime = {
            "reason": "UNCODED STOP" if reason is None else reason.name,
            "reason_missing": reason is None,
            "started_at": pause.started_at.isoformat(),
            "classification": pause.classification,
        }
    elif interruption is not None and status == "SUSPENDED":
        downtime = {
            "reason": interruption["reason"],
            "started_at": pause.started_at.isoformat() if pause is not None else None,
            "classification": interruption.get("classification"),
        }
    top_losses = _top_losses(performance, session)
    run_performance = performance
    department = _department(station)
    area = station.cell
    oee_public = run_performance or {}
    factors = {
        name: _with_label(oee_public.get(name) or {
            "available": False, "numerator": None, "denominator": None, "reason": None,
        })
        for name in _FACTORS
    }
    return {
        "workstation": {
            "id": str(station.id),
            "code": station.code,
            "name": station.name,
            "department_id": None if department is None else str(department.id),
            "department_name": "Unassigned" if department is None else department.name,
            "zone_id": None if area is None else str(area.id),
            "zone_name": "Unassigned" if area is None else area.name,
        },
        "status": status,
        "job": job,
        "operators": list(snapshot.get("operators") or []),
        "downtime": downtime,
        "run_performance": performance,
        **factors,
        "top_losses": top_losses,
    }


def _tile_job(session, status):
    if status == "IDLE" or session is None:
        return None
    payload = _job_payload(session)
    if payload is None:
        return None
    try:
        state = session.job.state
    except JobState.DoesNotExist:
        state = None
    operation = session.job.operation
    payload["operation_name"] = operation.name if operation else ""
    payload["operation_code"] = operation.code if operation else ""
    if status == "SUSPENDED" and state is not None:
        payload["remaining"] = max(
            0,
            state.current_planned_quantity - job_order_fulfillment_good(session.job, state),
        )
    return payload


def _tile_performance(station, session, fact, now):
    try:
        if session is not None and session.state in {SessionState.ACTIVE, SessionState.PAUSED}:
            return job_parts(str(session.job_id))["public"]
        if fact is not None and fact.window is not None:
            start, _end = fact.window
            return workstation_parts(station.id, start, now)["public"]
    except ApiError:
        return None
    return None


def _top_losses(performance, session) -> list:
    if performance is None or session is None:
        return []
    try:
        parts = job_parts(str(session.job_id))
        pareto = job_loss_pareto(parts)
    except ApiError:
        return []
    rows = pareto.get("rows") or []
    return rows[:3]
