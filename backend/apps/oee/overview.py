"""One live read of Site, departments, areas, and workstations.

Figures come from the same OEE engine as Home. Money is optional on the headline.
A workstation with no department or area is kept in an Unassigned bucket so
the shop floor never hides a station.
"""

from __future__ import annotations

from datetime import timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone

from apps.core.errors import ApiError
from apps.jobs.models import JobState, PauseInterval, SessionState, WorkstationState
from apps.masterdata.models import AssemblyCell, Department
from apps.masterdata.unit_of_measure import DEFAULT_UNIT_OF_MEASURE
from apps.oee.assemble import job_order_fulfillment_good
from apps.oee.dashboard import (
    _FACTORS,
    PERIODS,
    _chart_scope,
    _counts,
    _drill,
    _evaluate,
    _in_scope,
    _label,
    _period_payload,
    _quantity_count,
    _ratio_na,
    _rolled_factors,
    _shared_window,
    _site,
    _stations,
    _trend,
    _window_fact,
    _with_label,
    station_selected,
)
from apps.oee.filters import blank_filters
from apps.oee.pareto import build_paretos
from apps.oee.pull_rollup import finished_outputs, pull_cell, timing_fields
from apps.oee.read_cache import read_scope
from apps.oee.site_board import headline as build_headline
from apps.participation.models import ParticipationInterval
from engines.oee import NO_PLANNED_PRODUCTION_TIME, Output
from engines.quality import GOOD_BY_DEFAULT_VERSION, account, account_good_by_default

OVERVIEW_PERIODS = (*PERIODS, "custom")
_LIVE_STATES = ("running", "paused", "downtime", "idle")
_PAUSED = {"TEMPORARY_PAUSE", "PLANNED_NON_PRODUCTION"}
_BLOCKING_QUALITY = {
    "dispositions_exceed_processed",
    "rework_outcomes_exceed_rework_required",
    "policy_counts_do_not_match",
}
_EMPTY_GOOD = {
    "quantity": None,
    "unit_of_measure": None,
    "mixed_units": False,
    "by_unit": [],
}


def overview(*, period: str, department: str | None, area: str | None,
             start=None, end=None, now=None, scope=None, applied=None,
             catalogue_reason=None, zones=None, zone_reason=None,
             include_costs=False) -> dict:
    """The live overview. ``include_costs`` adds money to the headline when allowed."""

    with read_scope():
        return _overview(
            period=period, department=department, area=area, start=start, end=end,
            now=now, scope=scope, applied=applied, catalogue_reason=catalogue_reason,
            zones=zones, zone_reason=zone_reason, include_costs=include_costs)


def _overview(*, period, department, area, start, end, now, scope, applied,
              catalogue_reason, zones, zone_reason, include_costs) -> dict:
    now = now or timezone.now()
    site = _site()
    if site is None:
        raise ApiError("No site is configured.", code="not_found", status_code=404)
    all_stations = _stations(site)
    choices = _zone_choices(site, all_stations)
    block_stations = list(all_stations)
    if zones and not zone_reason:
        block_stations = [
            station for station in all_stations if station_selected(station, zones)
        ]
    if catalogue_reason or zone_reason:
        facts = []
        shared = (start, end) if period == "custom" else (
            None if period == "current_shift" else _shared_window(site, period, now))
        live = {} if zone_reason else {
            station.id: {"state": "idle", "session": None, "pause": None, "operators": []}
            for station in block_stations
        }
    elif period == "custom":
        facts = [_window_fact(station, start, end, scope) for station in block_stations]
        shared = (start, end)
        live = _live_index(block_stations, scope)
    else:
        facts = [_evaluate(station, period, now, scope) for station in block_stations]
        shared = None if period == "current_shift" else _shared_window(site, period, now)
        live = _live_index(block_stations, scope)
    if zone_reason:
        block_stations = []
        facts = []
        live = {}
    by_station = {fact.station.id: fact for fact in facts}
    dept, area_row, empty_reason = _drill(department, area)
    empty_reason = empty_reason or catalogue_reason or zone_reason
    if empty_reason:
        scoped = []
    else:
        scoped = [
            fact for fact in facts
            if _in_scope(fact, dept, area_row, department, area)
        ]
    zone = ZoneInfo(site.time_zone)
    chart_scope = _chart_scope(None, area_row, dept, area, department)
    if chart_scope["kind"] == "site":
        chart_scope = {"kind": "site", "id": str(site.id), "name": site.name}
    missing = catalogue_reason or zone_reason
    if zone_reason:
        departments = []
        areas = []
    else:
        departments = _department_blocks(
            site, block_stations, by_station, live, missing=missing)
        areas = _area_blocks(site, block_stations, by_station, live, missing=missing)
        if zones:
            selected = set(zones)
            areas = [row for row in areas if _area_key(row) in selected]
    return {
        "definition": "OEE_V1",
        "as_of": now.isoformat(),
        "period": _overview_period(site, period, now, facts, shared, start, end),
        "filters": applied or blank_filters(),
        "empty_reason": empty_reason,
        "empty_reason_label": _label(empty_reason),
        "zone_choices": choices,
        "headline": {} if empty_reason else build_headline(
            scoped, site=site, now=now, include_costs=include_costs),
        "site": _site_block(site, facts, live, missing=missing),
        "departments": departments,
        "areas": areas,
        "cells": _production_cells(scoped, live, now),
        "workstations": [
            _workstation_block(
                station, by_station.get(station.id), live.get(station.id), missing=missing)
            for station in block_stations
        ],
        "charts": {
            "scope": chart_scope,
            "empty_reason": empty_reason,
            "empty_reason_label": _label(empty_reason),
            "trend": [] if empty_reason else _scoped_trend(scoped, period, zone, shared),
            "paretos": build_paretos(scoped, as_of=now),
        },
    }


def _production_cells(facts, live, at):
    groups = {}
    for fact in facts:
        cell = fact.station.production_cell
        if cell is not None and cell.is_active:
            groups.setdefault(cell.id, (cell, []))[1].append(fact)
    return _ordered([{
        "id": str(cell.id), "code": cell.code, "name": cell.name,
        "area_id": str(cell.area_id), "unassigned": False,
        "station_ids": [str(row.station.id) for row in sorted(
            rows, key=lambda row: (row.station.step_sequence or 0, row.station.code))],
        **_actuals(rows, [live[row.station.id]["state"] for row in rows
                          if row.station.id in live]),
        "finished_output": _good_rollups(rows)["quantity"],
        **timing_fields([(row.station, row.parts) for row in rows], at),
    } for cell, rows in groups.values()])


def _zone_choices(site, stations) -> list:
    areas = AssemblyCell.objects.filter(site=site, is_active=True).only(
        "id", "code", "name", "department_id").order_by("code", "name")
    rows = [{
        "id": str(area.id),
        "code": area.code,
        "name": area.name,
        "unassigned": False,
        "department_id": None if area.department_id is None else str(area.department_id),
    } for area in areas]
    if any(station.cell_id is None for station in stations):
        rows.append({
            "id": None,
            "code": "",
            "name": "Unassigned",
            "unassigned": True,
            "department_id": None,
        })
    return rows


def _area_key(row):
    if row.get("unassigned"):
        return "none"
    return row["id"]


def _overview_period(site, period, now, facts, shared, start, end):
    if period == "custom":
        return {
            "key": "custom",
            "label": "Custom range",
            "start": start.isoformat(),
            "end": end.isoformat(),
            "time_zone": site.time_zone,
            "as_of": now.isoformat(),
        }
    return _period_payload(site, period, now, facts, shared)


def _scoped_trend(facts, period, zone, shared):
    if period == "current_shift":
        return _trend(facts, "current_shift", zone, None, with_output=True)
    if period == "last_7_days":
        return _trend(facts, "last_7_days", zone, shared, with_output=True)
    span = timedelta(0) if shared is None else shared[1] - shared[0]
    if span > timedelta(hours=48):
        return _trend(
            facts, "last_7_days", zone, shared, with_output=True, daily_limit=31)
    return _trend(facts, "today", zone, shared, with_output=True)


def _site_block(site, facts, live, missing=None) -> dict:
    states = [live[station_id]["state"] for station_id in live]
    if facts and not missing:
        states = [live[fact.station.id]["state"] for fact in facts if fact.station.id in live]
    return {
        "id": str(site.id),
        "code": site.code,
        "name": site.name,
        **_actuals(facts, states, missing=missing),
    }


def _department_blocks(site, stations, by_station, live, missing=None) -> list:
    rows = {
        department.id: department
        for department in Department.objects.filter(site=site, is_active=True)
    }
    for station in stations:
        department = _department(station)
        if department is not None:
            rows[department.id] = department
    grouped: dict = {key: [] for key in rows}
    unassigned = []
    for station in stations:
        department = _department(station)
        if department is None:
            unassigned.append(station)
        else:
            grouped.setdefault(department.id, []).append(station)
    blocks = [
        _group_block(
            department.id, department.code, department.name, False,
            grouped.get(department.id, []), by_station, live, missing=missing,
        )
        for department in rows.values()
    ]
    if unassigned:
        blocks.append(_group_block(
            None, "", "Unassigned", True, unassigned, by_station, live, missing=missing))
    return _ordered(blocks)


def _area_blocks(site, stations, by_station, live, missing=None) -> list:
    rows = {
        area.id: area
        for area in AssemblyCell.objects.filter(
            site=site, is_active=True).select_related("department")
    }
    for station in stations:
        if station.cell_id is not None:
            rows[station.cell_id] = station.cell
    grouped: dict = {key: [] for key in rows}
    unassigned = []
    for station in stations:
        if station.cell_id is None:
            unassigned.append(station)
        else:
            grouped.setdefault(station.cell_id, []).append(station)
    blocks = []
    for area in rows.values():
        department_id = None if area.department_id is None else str(area.department_id)
        blocks.append(_group_block(
            area.id, area.code, area.name, False,
            grouped.get(area.id, []), by_station, live, department_id=department_id,
            missing=missing,
        ))
    if unassigned:
        blocks.append(_group_block(
            None, "", "Unassigned", True, unassigned, by_station, live,
            department_id=None, missing=missing))
    return _ordered(blocks)


def _group_block(ident, code, name, unassigned, stations, by_station, live, *,
                  department_id=..., missing=None):
    facts = [by_station[station.id] for station in stations if station.id in by_station]
    states = [live[station.id]["state"] for station in stations if station.id in live]
    body = {
        "id": None if ident is None else str(ident),
        "code": code,
        "name": name,
        "unassigned": unassigned,
        **_actuals(facts, states, missing=missing),
    }
    if department_id is not ...:
        body["department_id"] = department_id
    return body


def _workstation_block(station, fact, snapshot, missing=None) -> dict:
    snapshot = snapshot or {"state": "idle", "session": None, "pause": None, "operators": []}
    state = snapshot["state"]
    session = snapshot["session"]
    department = _department(station)
    area = station.cell
    if missing:
        factors = {name: _ratio_na(missing) for name in _FACTORS}
    else:
        factors = _factors([fact] if fact is not None else [], individual=True)
    return {
        "id": str(station.id),
        "code": station.code,
        "name": station.name,
        "department_id": None if department is None else str(department.id),
        "area_id": None if area is None else str(area.id),
        "department_name": "Unassigned" if department is None else department.name,
        "area_name": "Unassigned" if area is None else area.name,
        "state": state,
        "job": None if state == "idle" else _job_payload(session),
        "operators": list(snapshot["operators"]),
        "interruption": _interruption(snapshot["pause"], state),
        **factors,
    }


def _actuals(facts, states, missing=None) -> dict:
    if missing:
        return {
            **{name: _ratio_na(missing) for name in _FACTORS},
            "counts": _missing_counts(missing),
            "status": _status(states),
        }
    return {
        **_factors(facts),
        "counts": _overview_counts(facts),
        "status": _status(states),
    }


def _missing_counts(reason) -> dict:
    return {
        "processed": None,
        "good": None,
        "scrap": None,
        "unit_of_measure": None,
        "processed_mixed_units": False,
        "good_mixed_units": False,
        "scrap_mixed_units": False,
        "processed_by_unit": [],
        "good_by_unit": [],
        "scrap_by_unit": [],
        "good_unit_of_measure": None,
        "scrap_unit_of_measure": None,
        "reason": reason,
        "reason_label": _label(reason),
    }


def _factors(facts, *, individual=False) -> dict:
    if not facts:
        return {name: _ratio_na(NO_PLANNED_PRODUCTION_TIME) for name in _FACTORS}
    if len(facts) == 1 and (individual or pull_cell(facts[0].station) is None):
        return {name: _with_label(facts[0].parts["public"][name]) for name in _FACTORS}
    return _rolled_factors(facts)


def _overview_counts(facts) -> dict:
    if not facts:
        unit = DEFAULT_UNIT_OF_MEASURE
        return {
            "processed": 0,
            "good": 0,
            "scrap": 0,
            "unit_of_measure": unit,
            "processed_mixed_units": False,
            "good_mixed_units": False,
            "scrap_mixed_units": False,
            "processed_by_unit": [],
            "good_by_unit": [],
            "scrap_by_unit": [],
            "good_unit_of_measure": unit,
            "scrap_unit_of_measure": unit,
            "reason": None,
            "reason_label": None,
        }
    base = _counts(facts)
    good = _good_rollups(facts)
    return {
        "processed": base["output"],
        "good": good["quantity"],
        "scrap": base["scrap"],
        "unit_of_measure": base["unit_of_measure"],
        "processed_mixed_units": base["output_mixed_units"],
        "good_mixed_units": good["mixed_units"],
        "scrap_mixed_units": base["scrap_mixed_units"],
        "processed_by_unit": base["output_by_unit"],
        "good_by_unit": good["by_unit"],
        "scrap_by_unit": base["scrap_by_unit"],
        "good_unit_of_measure": good["unit_of_measure"],
        "scrap_unit_of_measure": base["scrap_unit_of_measure"],
        "reason": base["reason"],
        "reason_label": base["reason_label"],
    }


def _good_rollups(facts) -> dict:
    defined = [fact for fact in facts if not fact.counts_withheld and fact.window is not None]
    if len(defined) != len(facts):
        return dict(_EMPTY_GOOD)
    totals: dict[str, int] = {}
    for fact in defined:
        by_product = fact.parts.get("finished_good_by_product")
        if by_product is not None:
            if fact.parts["finished_problems"]:
                return dict(_EMPTY_GOOD)
            for product_id, good in by_product.items():
                if good > 0:
                    totals[product_id] = totals.get(product_id, 0) + good
            continue
        good, product_id = _fact_good(fact)
        if good is None:
            return dict(_EMPTY_GOOD)
        if good <= 0 or product_id is None:
            continue
        totals[product_id] = totals.get(product_id, 0) + good
    return _quantity_count(totals)


def _fact_good(fact):
    quality = fact.parts.get("finished_quality", fact.parts["quality"])
    if fact.parts.get("finished_problems"):
        return None, None
    definition = fact.parts["result"].quality_definition
    if definition == GOOD_BY_DEFAULT_VERSION:
        reported = account_good_by_default(quality)
        good = reported.get("final_good")
    else:
        reported = account(quality)
        good = reported.get("final_accepted")
    if any(flag in _BLOCKING_QUALITY for flag in reported.get("flags") or ()):
        return None, None
    if not isinstance(good, int) or isinstance(good, bool):
        return None, None
    products = {
        output.product_id for output in finished_outputs(fact.parts, fact.station)
        if isinstance(output, Output) and output.quantity > 0
    }
    if len(products) > 1:
        return None, None
    if len(products) == 1:
        return good, next(iter(products))
    if good == 0:
        return 0, None
    return None, None


def _status(states) -> dict:
    body = {name: 0 for name in _LIVE_STATES}
    for state in states:
        if state in body:
            body[state] += 1
    return body


def _live_index(stations, scope=None) -> dict:
    ids = [station.id for station in stations]
    states = {
        row.station_id: row
        for row in WorkstationState.objects.filter(station_id__in=ids).select_related(
            "current_session__job__product",
            "current_session__job__quality",
            "current_session__job__quality_policy",
            "current_session__job__operation",
            "current_session__job__state",
        )
    }
    session_ids = [
        row.current_session_id for row in states.values() if row.current_session_id
    ]
    pauses = {}
    if session_ids:
        for pause in PauseInterval.objects.filter(
                session_id__in=session_ids, ended_at__isnull=True,
        ).select_related("reason"):
            pauses[pause.session_id] = pause
    names: dict = {}
    if ids:
        rows = (ParticipationInterval.objects.filter(workstation_id__in=ids, ended_at__isnull=True)
                .select_related("operator").order_by("started_at", "id"))
        for row in rows:
            label = _operator_name(row.operator)
            bucket = names.setdefault(row.workstation_id, [])
            if label not in bucket:
                bucket.append(label)
    index = {}
    for station in stations:
        state_row = states.get(station.id)
        session = None if state_row is None else state_row.current_session
        if session is not None and session.state not in {SessionState.ACTIVE, SessionState.PAUSED}:
            session = None
        if (scope is not None and scope.active and session is not None
                and not scope.matches_job(session.job)):
            session = None
        pause = None if session is None else pauses.get(session.id)
        index[station.id] = {
            "state": _live_state(session, pause),
            "session": session,
            "pause": pause,
            "operators": names.get(station.id, []),
        }
    return index


def _live_state(session, pause) -> str:
    if session is None:
        return "idle"
    if session.state == SessionState.ACTIVE:
        return "running"
    classification = "" if pause is None else (pause.classification or "")
    if classification in _PAUSED:
        return "paused"
    return "downtime"


def _interruption(pause, state):
    if state in {"running", "idle"} or pause is None:
        return None
    reason = pause.reason
    return {
        "classification": pause.classification,
        "reason": "No reason recorded" if reason is None else reason.name,
    }


def _job_payload(session):
    if session is None:
        return None
    job = session.job
    try:
        job_state = job.state
    except JobState.DoesNotExist:
        job_state = None
    product = job.product
    return {
        "job_number": job.job_number,
        "product_code": product.code,
        "product_name": product.name,
        "planned": (
            job.planned_quantity if job_state is None else job_state.current_planned_quantity
        ),
        "processed": 0 if job_state is None else job_state.processed_total,
        "good": (
            0 if job_state is None
            else job_order_fulfillment_good(job, job_state)
        ),
        "unit_of_measure": product.unit_of_measure,
    }


def _department(station):
    cell = station.cell
    if cell is None or cell.department_id is None:
        return None
    return cell.department


def _operator_name(user) -> str:
    full = (user.get_full_name() or "").strip()
    return full or user.get_username()


def _ordered(rows):
    return sorted(rows, key=lambda row: (row["unassigned"], row["code"], row["name"]))
