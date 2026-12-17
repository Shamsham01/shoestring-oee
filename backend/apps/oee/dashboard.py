"""Site performance for Home and the dashboard.

Every percentage comes from ``engines.oee``. Recorded output, scrap, and
downtime are counts. A missing price is "No cost set". A missing engine input
is not-available. Neither is replaced with 0.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.calendar.services import (
    KIND_BREAK,
    KIND_OVERTIME,
    KIND_PRODUCTION,
    CalendarError,
    planned_time,
)
from apps.events.models import ProductionEvent, QuantityCategory
from apps.jobs.models import JobState, PauseInterval, WorkstationState
from apps.masterdata.models import AssemblyCell, Department, Product, Site, Station
from apps.masterdata.unit_of_measure import DEFAULT_UNIT_OF_MEASURE
from apps.oee.assemble import station_read
from apps.oee.costs import downtime_cost, price_lines
from apps.oee.filters import blank_filters
from apps.oee.pull_rollup import finished_outputs, is_exit, rolled_result
from apps.oee.read_cache import memo, read_scope
from engines.oee import (
    NO_PLANNED_PRODUCTION_TIME,
    NO_PROCESSED_QUANTITY,
    Output,
    Scope,
    Span,
    evaluate,
    to_public_dict,
)
from engines.quality import Counts

PERIODS = ("today", "current_shift", "last_7_days", "last_30_days")
PERIOD_LABELS = {
    "today": "Today",
    "current_shift": "Current shift",
    "last_7_days": "Last 7 days",
    "last_30_days": "Last 30 days",
    "custom": "Custom range",
}
NONE = "none"
_FACTORS = ("availability", "performance", "quality", "oee")
_LOSS_NOTE = (
    "Downtime by reason is recorded interruption time. It is not an Availability loss."
)
_LABELS = {
    "no_planned_production_time": "No planned production time",
    "calendar_conflict": "Calendar conflict",
    "no_approved_standard": "No approved standard",
    "no_operating_time": "No operating time",
    "no_processed_quantity": "No processed quantity",
    "rework_outcome_pending": "Rework outcome pending",
    "quality_invalid": "Quality records do not add up",
    "learning": "Still in learning",
    "no_output": "No output recorded",
    "no_productive_time": "No productive time",
    "no_cost_set": "No cost set",
    "no_labour": "No labour time",
    "no_standard_manning": "No standard manning",
    "unknown_department": "Unknown department",
    "unknown_area": "Unknown assembly area",
    "unknown_workstation": "Unknown workstation",
    "unknown_product": "Unknown product",
    "unknown_product_family": "Unknown product family",
    "unknown_operation": "Unknown operation",
}


def home(*, period: str, department: str | None, area: str | None, now=None,
         scope=None, bounds=None, applied=None, catalogue_reason=None,
         zones=None, zone_reason=None) -> dict:
    with read_scope():
        return _home(
            period=period, department=department, area=area, now=now, scope=scope,
            bounds=bounds, applied=applied, catalogue_reason=catalogue_reason,
            zones=zones, zone_reason=zone_reason)


def _home(*, period, department, area, now, scope, bounds, applied, catalogue_reason,
          zones, zone_reason) -> dict:
    now = now or timezone.now()
    site = _site()
    stations = _stations(site)
    if zones and not zone_reason:
        stations = [station for station in stations if station_selected(station, zones)]
    dept, area_row, empty_reason = _drill(department, area)
    empty_reason = empty_reason or catalogue_reason or zone_reason
    window = period
    if bounds is not None:
        window = "custom"
    if empty_reason:
        payload = _shell(
            site, window, now, None, None, empty_reason, [], None, dept, area_row,
            bounds=bounds, applied=applied)
        return _with_board(payload, site, None, now)
    if bounds is not None:
        facts = [_window_fact(station, bounds[0], bounds[1], scope) for station in stations]
    else:
        facts = [_evaluate(station, period, now, scope) for station in stations]
    visible = [fact for fact in facts if _in_scope(fact, dept, area_row, department, area)]
    level = _level(department, area)
    if level == "department":
        rows = _department_rows(facts)
        totals = _group_row(facts, kind="site", ident=site.id, code=site.code, name=site.name)
    elif level == "area":
        rows = _area_rows(visible)
        totals = _group_row(visible, kind="group", ident=None, code="", name="This department")
    else:
        rows = [_station_row(fact) for fact in visible]
        totals = _group_row(visible, kind="group", ident=None, code="", name="This assembly area")
    payload = _shell(
        site, window, now, facts, visible, None, rows, totals, dept, area_row, level,
        bounds=bounds, applied=applied)
    board_facts = facts if level == "department" else visible
    return _with_board(payload, site, board_facts, now)


def _with_board(payload, site, facts, now):
    from apps.oee.site_board import attach_board

    return attach_board(payload, site=site, facts=facts, now=now)


def charts(*, period: str, department: str | None, area: str | None,
           workstation: str | None, now=None, scope=None, bounds=None, applied=None,
           catalogue_reason=None, zones=None, zone_reason=None) -> dict:
    with read_scope():
        return _charts(
            period=period, department=department, area=area, workstation=workstation,
            now=now, scope=scope, bounds=bounds, applied=applied,
            catalogue_reason=catalogue_reason, zones=zones, zone_reason=zone_reason)


def _charts(*, period, department, area, workstation, now, scope, bounds, applied,
            catalogue_reason, zones, zone_reason) -> dict:
    now = now or timezone.now()
    site = _site()
    all_stations = _stations(site)
    stations = all_stations
    if zones and not zone_reason:
        stations = [station for station in all_stations if station_selected(station, zones)]
    dept, area_row, empty_reason = _drill(department, area)
    station = None
    if empty_reason is None and workstation:
        station, empty_reason = _workstation(workstation, all_stations)
    empty_reason = empty_reason or catalogue_reason or zone_reason
    window = "custom" if bounds is not None else period
    if empty_reason:
        scoped = []
    else:
        if station is not None and not station_selected(station, zones):
            chosen = []
        elif station is not None:
            chosen = [station]
        else:
            chosen = stations
        if bounds is not None:
            evaluated = (
                _window_fact(row, bounds[0], bounds[1], scope) for row in chosen)
        else:
            evaluated = (_evaluate(row, period, now, scope) for row in chosen)
        scoped = [
            fact for fact in evaluated
            if _in_scope(fact, dept, area_row, department, area)
        ]
    zone = ZoneInfo(site.time_zone)
    if bounds is not None:
        shared = bounds
    elif window == "current_shift":
        shared = None
    else:
        shared = _shared_window(site, window, now)
    points = _trend(scoped, window, zone, shared, individual=station is not None)
    losses = _losses(scoped)
    chart_scope = _chart_scope(station, area_row, dept, area, department)
    return {
        "definition": "OEE_V1",
        "period": _period_payload(site, window, now, scoped, shared),
        "scope": chart_scope,
        "filters": applied or blank_filters(),
        "empty_reason": empty_reason,
        "empty_reason_label": _label(empty_reason),
        "trend": points,
        "losses": losses,
    }


def live(*, scope=None, catalogue_reason=None) -> dict:
    """Recorded job and interruption state. No OEE figure is calculated here."""

    rows = []
    stations = Station.objects.filter(is_active=True).select_related("cell").order_by("code")
    for station in stations:
        state = (WorkstationState.objects.filter(station=station)
                 .select_related("current_session__job__product").first())
        session = None if state is None else state.current_session
        job = None if session is None else session.job
        if catalogue_reason or (
                scope is not None and scope.active and job is not None
                and not scope.matches_job(job)):
            session = None
            job = None
        job_state = None if job is None else JobState.objects.filter(job_id=job.id).first()
        pause = None
        if session is not None:
            open_pause = (session.pauses.select_related("reason")
                          .filter(ended_at__isnull=True).first())
            if open_pause is not None:
                reason = open_pause.reason
                pause = {
                    "started_at": open_pause.started_at.isoformat(),
                    "reason_name": None if reason is None else reason.name,
                    "classification_status": open_pause.classification_status,
                }
        rows.append({
            "workstation": _station_ref(station),
            "job_number": None if job is None else job.job_number,
            "job_status": None if job_state is None else job_state.status,
            "session_state": None if session is None else session.state,
            "processed": None if job_state is None else job_state.processed_total,
            "unit_of_measure": None if job is None else job.product.unit_of_measure,
            "open_interruption": pause,
        })
    return {"rows": rows}


class _Fact:
    def __init__(self, station, window, parts, withheld, shift_status, scope=None,
                 read=None):
        self.station = station
        self.window = window
        self.parts = parts
        self.counts_withheld = withheld
        self.shift_status = shift_status
        self.scope = scope
        # The rows this fact was built from, kept so a later read of a narrower
        # window reuses them instead of loading the same history again.
        self.read = read

    @property
    def department(self):
        cell = self.station.cell
        if cell is None or cell.department_id is None:
            return None
        return cell.department

    @property
    def area(self):
        return self.station.cell


def _site():
    return Site.objects.order_by("code").first()


def _stations(site):
    return list(
        Station.objects.filter(is_active=True, site=site)
        .select_related("site", "cell", "cell__department", "production_cell")
        .order_by("code"))


def _evaluate(station, period, now, scope=None, *, shift_target=False) -> _Fact:
    if period == "current_shift":
        window, status = current_shift_window(station, now)
        if window is None:
            return _Fact(
                station, None, _withheld_parts(station, now, status), True, status, scope)
        read = station_read(station.id, window[0], window[1], scope)
        parts = read.parts(window[0], window[1], shift_target=shift_target)
        return _Fact(station, window, parts, False, status, scope, read=read)
    start, end = _shared_window(station.site, period, now)
    return _window_fact(station, start, end, scope)


def _window_fact(station, start, end, scope=None) -> _Fact:
    read = station_read(station.id, start, end, scope)
    parts = read.parts(start, end)
    return _Fact(
        station, (start, end), parts, False, parts["result"].calendar_status, scope, read=read)


def current_shift_window(station, now, *, include_breaks=False):
    probe_start = now - timedelta(hours=36)
    probe_end = now + timedelta(hours=36)
    try:
        calendar = planned_time(workstation=station, start=probe_start, end=probe_end)
    except CalendarError:
        return None, "missing"
    if calendar["status"] == "conflict":
        return None, "conflict"
    if calendar["status"] != "ok":
        return None, "missing"
    parsed = []
    for segment in calendar["segments"]:
        start = parse_datetime(segment["start"])
        end = parse_datetime(segment["end"])
        shift = segment.get("shift") or {}
        if start is None or end is None or end <= start:
            continue
        parsed.append((segment["kind"], start, end, shift.get("id")))
    containing = None
    allowed = {KIND_PRODUCTION, KIND_OVERTIME}
    if include_breaks:
        allowed.add(KIND_BREAK)
    for kind, start, end, shift_id in parsed:
        if kind in allowed and start <= now < end:
            containing = (start, end, shift_id)
            break
    if containing is None:
        return None, "missing"
    _start, _end, shift_id = containing
    pieces = sorted(
        (start, end) for kind, start, end, sid in parsed
        if sid == shift_id and kind in {KIND_PRODUCTION, KIND_OVERTIME, KIND_BREAK})
    window_start, window_end = _start, _end
    changed = True
    while changed:
        changed = False
        for start, end in pieces:
            if start <= window_end and end >= window_start:
                if start < window_start or end > window_end:
                    window_start = min(window_start, start)
                    window_end = max(window_end, end)
                    changed = True
    return (window_start, window_end), "ok"


def _shared_window(site, period, now):
    zone = ZoneInfo(site.time_zone)
    if period == "last_7_days":
        return now - timedelta(days=7), now
    if period == "last_30_days":
        return now - timedelta(days=30), now
    local = now.astimezone(zone)
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    end = now
    if end <= start:
        end = start + timedelta(seconds=1)
    return start.astimezone(UTC), end.astimezone(UTC)


def _withheld_parts(station, now, status):
    """A real engine result for a shift the calendar cannot name. Counts stay withheld."""

    calendar_status = "conflict" if status == "conflict" else "missing"
    quality = Counts()
    result = evaluate(Scope(
        calendar_status=calendar_status,
        planned_production=(),
        bounds=Span(now, now + timedelta(seconds=1)),
        pauses=(),
        outputs=(),
        standards=(),
        quality=quality,
        session_spans=(),
        done=0,
        planned_quantity=0,
        remaining=(),
        as_of=now,
        future_planned=(),
    ))
    public = to_public_dict(result)
    public["scope"] = "workstation_period"
    public["workstation"] = {
        "id": str(station.id), "code": station.code, "name": station.name}
    public["job"] = None
    return {
        "public": public,
        "result": result,
        "quality": quality,
        "outputs": (),
        "recorded_downtime_seconds": None,
        "station": station,
    }


def _drill(department, area):
    dept = None
    if department not in (None, ""):
        if department == NONE:
            dept = NONE
        else:
            found = _lookup(Department, department)
            if found is None:
                return None, None, "unknown_department"
            dept = found
    area_row = None
    if area not in (None, ""):
        if area == NONE:
            area_row = NONE
        else:
            found = _lookup(AssemblyCell, area)
            if found is None:
                return dept, None, "unknown_area"
            if dept not in (None, NONE) and found.department_id != dept.id:
                return dept, None, "unknown_area"
            if dept == NONE and found.department_id is not None:
                return dept, None, "unknown_area"
            area_row = found
    return dept, area_row, None


def _workstation(value, stations):
    found = _lookup(Station, value)
    if found is None or all(row.id != found.id for row in stations):
        return None, "unknown_workstation"
    return found, None


def _lookup(model, value):
    try:
        pk = uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None
    return model.objects.filter(pk=pk).first()


def station_selected(station, zones) -> bool:
    """True when ``zones`` is unset or this workstation's area is one of the chosen ids.

    ``none`` selects workstations that have no assembly area.
    """

    if not zones:
        return True
    if station.cell_id is None:
        return "none" in zones
    return str(station.cell_id) in zones


def _in_scope(fact, dept, area_row, department_raw, area_raw) -> bool:
    if department_raw in (None, "") and area_raw in (None, ""):
        return True
    if not isinstance(fact, _Fact):
        return False
    actual_dept = fact.department
    if department_raw not in (None, ""):
        if dept == NONE:
            if actual_dept is not None:
                return False
        elif actual_dept is None or actual_dept.id != dept.id:
            return False
    if area_raw not in (None, ""):
        if area_row == NONE:
            if fact.station.cell_id is not None:
                return False
        elif fact.station.cell_id != area_row.id:
            return False
    return True


def _level(department, area) -> str:
    if area not in (None, ""):
        return "workstation"
    if department not in (None, ""):
        return "area"
    return "department"


def _department_rows(facts):
    groups: dict = {}
    for fact in facts:
        department = fact.department
        key = None if department is None else department.id
        groups.setdefault(key, {"department": department, "facts": []})
        groups[key]["facts"].append(fact)
    rows = []
    for _key, group in groups.items():
        department = group["department"]
        if department is None:
            rows.append(_group_row(
                group["facts"], kind="department", ident=None, code="", name="No department"))
        else:
            rows.append(_group_row(
                group["facts"], kind="department", ident=department.id,
                code=department.code, name=department.name))
    return _sorted(rows)


def _area_rows(facts):
    groups: dict = {}
    for fact in facts:
        area = fact.area
        key = None if area is None else area.id
        groups.setdefault(key, {"area": area, "facts": []})
        groups[key]["facts"].append(fact)
    rows = []
    for group in groups.values():
        area = group["area"]
        if area is None:
            rows.append(_group_row(
                group["facts"], kind="area", ident=None, code="", name="No assembly area"))
        else:
            rows.append(_group_row(
                group["facts"], kind="area", ident=area.id, code=area.code, name=area.name))
    return _sorted(rows)


def _station_row(fact: _Fact) -> dict:
    station = fact.station
    row = _group_row(
        [fact], kind="workstation", ident=station.id, code=station.code, name=station.name)
    row["workstation"] = _station_ref(station)
    public = fact.parts["public"]
    for name in _FACTORS:
        row[name] = _with_label(public[name])
    return row


def _group_row(facts, *, kind, ident, code, name) -> dict:
    if not facts:
        return {
            "kind": kind,
            "id": None if ident is None else str(ident),
            "code": code,
            "name": name,
            "unassigned": ident is None and kind in {"department", "area"},
            "workstations": 0,
            "counts": _withheld_counts(NO_PLANNED_PRODUCTION_TIME),
            **{factor: _ratio_na(NO_PLANNED_PRODUCTION_TIME) for factor in _FACTORS},
            "scrap_percent": _ratio_na(NO_PROCESSED_QUANTITY),
            "costs": _withheld_costs(NO_PLANNED_PRODUCTION_TIME),
        }
    if len(facts) == 1 and kind == "workstation":
        factors = {
            name: _with_label(facts[0].parts["public"][name]) for name in _FACTORS}
    else:
        factors = _rolled_factors(facts)
    return {
        "kind": kind,
        "id": None if ident is None else str(ident),
        "code": code,
        "name": name,
        "unassigned": ident is None and kind in {"department", "area"},
        "workstations": len(facts),
        "counts": _counts(facts, individual=kind == "workstation"),
        **factors,
        "scrap_percent": _scrap_percent(facts, individual=kind == "workstation"),
        "costs": _costs(facts, individual=kind == "workstation"),
    }


def _rolled_factors(facts) -> dict:
    public = to_public_dict(rolled_result([(fact.station, fact.parts) for fact in facts]))
    return {name: _with_label(public[name]) for name in _FACTORS}


def _counts(facts, *, individual=False) -> dict:
    defined = [fact for fact in facts if not fact.counts_withheld]
    if not defined:
        reason = _withheld_reason(facts)
        return _withheld_counts(reason)
    output_by_product: dict[str, int] = {}
    scrap_by_product: dict[str, int] = {}
    downtime = 0
    for fact in defined:
        for product_id, quantity in _output_by_product([fact], individual=individual).items():
            output_by_product[product_id] = output_by_product.get(product_id, 0) + quantity
        for product_id, quantity in _scrap_by_product([fact]).items():
            scrap_by_product[product_id] = scrap_by_product.get(product_id, 0) + quantity
        downtime += fact.parts["recorded_downtime_seconds"] or 0
    output_info = _quantity_count(output_by_product)
    scrap_info = _quantity_count(scrap_by_product)
    body = {
        "output": output_info["quantity"],
        "scrap": scrap_info["quantity"],
        "unit_of_measure": output_info["unit_of_measure"],
        "output_mixed_units": output_info["mixed_units"],
        "output_by_unit": output_info["by_unit"],
        "scrap_unit_of_measure": scrap_info["unit_of_measure"],
        "scrap_mixed_units": scrap_info["mixed_units"],
        "scrap_by_unit": scrap_info["by_unit"],
        "downtime_seconds": downtime,
        "downtime_minutes": downtime // 60,
        "reason": None,
        "reason_label": None,
        "omitted_workstations": len(facts) - len(defined),
    }
    return body


def _product_uoms(product_ids):
    if not product_ids:
        return {}
    wanted = tuple(sorted(str(pk) for pk in product_ids))
    return memo(
        ("uoms", wanted),
        lambda: {
            str(pk): unit
            for pk, unit in Product.objects.filter(id__in=product_ids)
            .values_list("id", "unit_of_measure")
        },
    )


def _sum_by_uom(product_quantities: dict[str, int], uoms: dict[str, str]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for product_id, quantity in product_quantities.items():
        if quantity <= 0:
            continue
        unit = uoms.get(product_id, DEFAULT_UNIT_OF_MEASURE)
        totals[unit] = totals.get(unit, 0) + quantity
    return totals


def _quantity_count(product_quantities: dict[str, int]) -> dict:
    if not product_quantities:
        return {
            "quantity": 0,
            "unit_of_measure": DEFAULT_UNIT_OF_MEASURE,
            "mixed_units": False,
            "by_unit": [],
        }
    uoms = _product_uoms(product_quantities.keys())
    by_unit_map = _sum_by_uom(product_quantities, uoms)
    by_unit = [{"unit": unit, "quantity": qty} for unit, qty in sorted(by_unit_map.items())]
    if len(by_unit_map) == 1:
        only = by_unit[0]
        return {
            "quantity": only["quantity"],
            "unit_of_measure": only["unit"],
            "mixed_units": False,
            "by_unit": by_unit,
        }
    return {
        "quantity": None,
        "unit_of_measure": None,
        "mixed_units": True,
        "by_unit": by_unit,
    }


def _withheld_counts(reason) -> dict:
    return {
        "output": None,
        "scrap": None,
        "unit_of_measure": None,
        "output_mixed_units": False,
        "output_by_unit": [],
        "scrap_unit_of_measure": None,
        "scrap_mixed_units": False,
        "scrap_by_unit": [],
        "downtime_seconds": None,
        "downtime_minutes": None,
        "reason": reason,
        "reason_label": _label(reason),
        "omitted_workstations": 0,
    }


def _scrap_percent(facts, *, individual=False) -> dict:
    defined = [fact for fact in facts if not fact.counts_withheld]
    if not defined:
        return _ratio_na(_withheld_reason(facts))
    processed = sum(
        (fact.parts["quality"] if individual or is_exit(fact.station) else
         fact.parts.get("finished_quality", Counts())).processed for fact in defined)
    if not individual:
        # Exit-stage processed already includes exit scrap; add only in-process
        # scrap, excluding legacy standalone scrap already in the denominator.
        processed += sum(
            (fact.parts["quality"].first_pass_scrap + fact.parts["quality"].rework_scrap)
            - (fact.parts["finished_quality"].first_pass_scrap
               + fact.parts["finished_quality"].rework_scrap)
            for fact in defined if not is_exit(fact.station))

    scrap = sum(
        fact.parts["quality"].first_pass_scrap + fact.parts["quality"].rework_scrap
        for fact in defined)
    if len(defined) != len(facts):
        return _ratio_na(_withheld_reason(facts))
    if processed <= 0:
        return _ratio_na(NO_PROCESSED_QUANTITY)
    return {
        "available": True,
        "numerator": scrap,
        "denominator": processed,
        "reason": None,
        "reason_label": None,
    }


def _costs(facts, *, individual=False) -> dict:
    defined = [fact for fact in facts if not fact.counts_withheld]
    if len(defined) != len(facts) or not defined:
        return _withheld_costs(_withheld_reason(facts))
    prices = _prices(defined)
    output_lines = []
    scrap_lines = []
    sales_lines = []
    for product_id, quantity in _output_by_product(defined, individual=individual).items():
        unit_cost, selling = prices.get(product_id, (None, None))
        output_lines.append((quantity, unit_cost))
        sales_lines.append((quantity, selling))
    for product_id, quantity in _scrap_by_product(defined).items():
        unit_cost, _selling = prices.get(product_id, (None, None))
        scrap_lines.append((quantity, unit_cost))
    labour = [
        (fact.parts["recorded_downtime_seconds"] or 0, _labour_rate(fact.station))
        for fact in defined
    ]
    return {
        "output_value": price_lines(output_lines),
        "scrap_cost": price_lines(scrap_lines),
        "downtime_cost": downtime_cost(labour),
        "potential_sales": price_lines(sales_lines),
    }


def _withheld_costs(reason) -> dict:
    figure = {
        "available": False,
        "reason": reason,
        "reason_label": _label(reason),
        "amount": None,
    }
    return {
        "output_value": dict(figure),
        "scrap_cost": dict(figure),
        "downtime_cost": dict(figure),
        "potential_sales": dict(figure),
    }


def _prices(facts):
    product_ids = set(_output_by_product(facts)) | set(_scrap_by_product(facts))
    if not product_ids:
        return {}
    rows = Product.objects.filter(id__in=product_ids)
    return {str(row.id): (row.unit_cost, row.selling_price) for row in rows}


def _output_by_product(facts, *, individual=False) -> dict:
    totals: dict[str, int] = {}
    for fact in facts:
        for output in finished_outputs(fact.parts, fact.station, individual=individual):
            if not isinstance(output, Output) or output.quantity <= 0:
                continue
            totals[output.product_id] = totals.get(output.product_id, 0) + output.quantity
    return totals


def _scrap_by_product(facts) -> dict:
    totals: dict[str, int] = {}
    for fact in facts:
        for event in _scrap_events(fact):
            if not event.quantity or event.product_id is None:
                continue
            key = str(event.product_id)
            totals[key] = totals.get(key, 0) + event.quantity
    return totals


def _scrap_events(fact):
    """Scrap and rework events of one fact's window. Read once per window in a read."""

    if fact.window is None:
        return ()
    start, end = fact.window
    scope = fact.scope
    scope_key = None if scope is None or not scope.active else (
        str(scope.product_id), str(scope.family_id), str(scope.operation_id),
        None if scope.product_ids is None else tuple(sorted(str(row) for row in scope.product_ids)))
    return memo(
        ("scrap", str(fact.station.id), start, end, scope_key),
        lambda: tuple(_load_scrap_events(fact.station.id, start, end, scope)),
    )


def _load_scrap_events(station_id, start, end, scope):
    events = ProductionEvent.objects.filter(
        station_id=station_id,
        quantity_category__in=(
            QuantityCategory.FIRST_PASS_SCRAP, QuantityCategory.REWORK_SCRAP),
        occurred_at__gte=start,
        occurred_at__lt=end,
    ).select_related("reason")
    if scope is not None and scope.active:
        events = scope.filter_events(events)
    return events


def _labour_rate(station):
    if station.labour_cost_per_hour is not None:
        return station.labour_cost_per_hour
    return station.site.labour_cost_per_hour


def _withheld_reason(facts) -> str:
    if any(fact.shift_status == "conflict" for fact in facts):
        return "calendar_conflict"
    return NO_PLANNED_PRODUCTION_TIME


def _trend(facts, period, zone, shared, *, with_output=False, daily_limit=8, hourly_limit=48,
           individual=False):
    """OEE per hour or per day, from one read of each station's rows.

    A bucket clips every station's window to the bucket and asks the engine for
    that slice. The station's sessions, pauses, outputs, and quality history are
    read once for the whole window and clipped in memory, so a long period costs
    one read per station, not one per station per bucket.
    """

    with read_scope():
        return _trend_points(
            facts, period, zone, shared, with_output=with_output,
            daily_limit=daily_limit, hourly_limit=hourly_limit, individual=individual)


def _trend_points(facts, period, zone, shared, *, with_output, daily_limit, hourly_limit,
                  individual=False):
    windows = [fact.window for fact in facts if fact.window is not None]
    if period == "current_shift":
        if not windows:
            return []
        start = min(window[0] for window in windows)
        end = max(window[1] for window in windows)
    else:
        start, end = shared
    span = end - start
    if period in {"last_7_days", "last_30_days"} or (
            period == "custom" and span > timedelta(hours=48)):
        limit = daily_limit if period == "last_7_days" else max(daily_limit, 31)
        buckets = _daily(start, end, zone, limit=limit)
    else:
        buckets = _hourly(start, end, zone, limit=hourly_limit)
    station_reads = [
        (fact, fact.read or station_read(
            fact.station.id, fact.window[0], fact.window[1], fact.scope))
        for fact in facts if fact.window is not None
    ]
    points = []
    for bucket_start, bucket_end, text in buckets:
        included = []
        for fact, read in station_reads:
            if fact.window[1] <= bucket_start or fact.window[0] >= bucket_end:
                continue
            begin = max(fact.window[0], bucket_start)
            finish = min(fact.window[1], bucket_end)
            if finish <= begin:
                continue
            included.append((fact.station, read.parts(begin, finish)))
        if not included:
            oee = _ratio_na(NO_PLANNED_PRODUCTION_TIME)
        else:
            public = to_public_dict(rolled_result(included, individual=individual))
            oee = _with_label(public["oee"])
        point = {
            "label": text,
            "start": bucket_start.isoformat(),
            "end": bucket_end.isoformat(),
            "oee": oee,
        }
        if with_output:
            point["output"] = _bucket_output(included, individual=individual)
        points.append(point)
    return points


def _bucket_output(parts, *, individual=False) -> dict:
    totals: dict[str, int] = {}
    for station, part in parts:
        for output in finished_outputs(part, station, individual=individual):
            if not isinstance(output, Output) or output.quantity <= 0:
                continue
            totals[output.product_id] = totals.get(output.product_id, 0) + output.quantity
    info = _quantity_count(totals)
    return {
        "quantity": info["quantity"],
        "unit_of_measure": info["unit_of_measure"],
        "mixed_units": info["mixed_units"],
        "by_unit": info["by_unit"],
    }


def _hourly(start, end, zone, limit=48):
    cursor = start.astimezone(zone).replace(minute=0, second=0, microsecond=0)
    points = []
    while cursor < end.astimezone(zone) and len(points) < limit:
        nxt = cursor + timedelta(hours=1)
        begin = max(start, cursor.astimezone(UTC))
        finish = min(end, nxt.astimezone(UTC))
        if finish > begin:
            points.append((begin, finish, cursor.strftime("%H:%M")))
        cursor = nxt
    return points


def _daily(start, end, zone, limit=8):
    day = start.astimezone(zone).date()
    last = (end - timedelta(microseconds=1)).astimezone(zone).date()
    points = []
    while day <= last and len(points) < limit:
        local_start = datetime.combine(day, time.min, tzinfo=zone)
        local_end = local_start + timedelta(days=1)
        begin = max(start, local_start.astimezone(UTC))
        finish = min(end, local_end.astimezone(UTC))
        if finish > begin:
            points.append((begin, finish, day.strftime("%a")))
        day += timedelta(days=1)
    return points


def _losses(facts) -> dict:
    with read_scope():
        return _losses_for(facts)


def _losses_for(facts) -> dict:
    defined = [fact for fact in facts if fact.window is not None and not fact.counts_withheld]
    by_reason: dict = {}
    scrap_reasons: dict = {}
    recorded = 0
    for fact in defined:
        start, end = fact.window
        recorded += fact.parts["recorded_downtime_seconds"] or 0
        for pause in _pauses_for(fact):
            as_of = parse_datetime(fact.parts["public"]["as_of"])
            pause_end = pause.ended_at or as_of or end
            begin = max(pause.started_at, start)
            finish = min(pause_end, end)
            if finish <= begin:
                continue
            seconds = (finish - begin).days * 86400 + (finish - begin).seconds
            reason = pause.reason
            key = None if reason is None else reason.id
            slot = by_reason.setdefault(key, {
                "id": None if reason is None else str(reason.id),
                "code": "" if reason is None else reason.code,
                "name": "No reason recorded" if reason is None else reason.name,
                "seconds": 0,
                "count": 0,
            })
            slot["seconds"] += seconds
            slot["count"] += 1
        for event in _scrap_events(fact):
            if not event.quantity:
                continue
            reason = event.reason
            key = None if reason is None else reason.id
            slot = scrap_reasons.setdefault(key, {
                "id": None if reason is None else str(reason.id),
                "code": "" if reason is None else reason.code,
                "name": "No reason recorded" if reason is None else reason.name,
                "quantity": 0,
            })
            slot["quantity"] += event.quantity
    if defined:
        public = to_public_dict(rolled_result(
            [(fact.station, fact.parts) for fact in defined]))
        verified = public["availability"].get("verified_loss_minutes")
        unverified = public["unverified_downtime_minutes"]
    else:
        verified = None
        unverified = None
    return {
        "note": _LOSS_NOTE,
        "recorded_downtime_seconds": None if not defined else recorded,
        "verified_loss_minutes": verified,
        "unverified_downtime_minutes": unverified,
        "downtime_by_reason": sorted(by_reason.values(), key=lambda row: row["name"]),
        "scrap_by_reason": sorted(scrap_reasons.values(), key=lambda row: row["name"]),
    }


def _pauses_for(fact):
    """Recorded pauses of one fact's station, read once per read scope."""

    scope = fact.scope
    scope_key = None if scope is None or not scope.active else (
        str(scope.product_id), str(scope.family_id), str(scope.operation_id),
        None if scope.product_ids is None else tuple(sorted(str(row) for row in scope.product_ids)))
    return memo(
        ("loss-pauses", str(fact.station.id), scope_key),
        lambda: tuple(_load_pauses(fact.station, scope)),
    )


def _load_pauses(station, scope):
    pauses = (
        PauseInterval.objects.filter(session__station=station).select_related("reason"))
    if scope is not None and scope.active:
        pauses = scope.filter_pauses(pauses)
    return pauses


def _chart_scope(station, area_row, dept, area_raw, department_raw):
    if station is not None:
        return {"kind": "workstation", "id": str(station.id), "name": station.name}
    if area_raw == NONE:
        return {"kind": "area", "id": None, "name": "No assembly area"}
    if area_row not in (None, NONE) and area_row is not None:
        return {"kind": "area", "id": str(area_row.id), "name": area_row.name}
    if department_raw == NONE:
        return {"kind": "department", "id": None, "name": "No department"}
    if dept not in (None, NONE) and dept is not None:
        return {"kind": "department", "id": str(dept.id), "name": dept.name}
    return {"kind": "site", "id": None, "name": "Site"}


def _shell(site, period, now, facts, visible, empty_reason, rows, totals, dept, area_row,
           level=None, bounds=None, applied=None):
    if empty_reason:
        rows = []
        totals = None
        level = _level(
            NONE if dept == NONE else (None if dept is None else str(dept.id)),
            NONE if area_row == NONE else (None if area_row is None else str(area_row.id)),
        )
    if bounds is not None:
        shared = bounds
        period = "custom"
    elif period == "current_shift":
        shared = None
    else:
        shared = _shared_window(site, period, now)
    return {
        "definition": "OEE_V1",
        "period": _period_payload(site, period, now, facts or [], shared),
        "filters": applied or blank_filters(),
        "level": level or "department",
        "drill": {
            "department": _place(dept, "No department"),
            "area": _place(area_row, "No assembly area"),
        },
        "empty_reason": empty_reason,
        "empty_reason_label": _label(empty_reason),
        "rows": rows,
        "totals": totals,
    }


def _period_payload(site, period, now, facts, shared):
    if period == "current_shift":
        windows = [fact.window for fact in facts if getattr(fact, "window", None)]
        if windows:
            start = min(window[0] for window in windows)
            end = max(window[1] for window in windows)
        else:
            start = end = None
    else:
        start, end = shared
    return {
        "key": period,
        "label": PERIOD_LABELS[period],
        "start": None if start is None else start.isoformat(),
        "end": None if end is None else end.isoformat(),
        "time_zone": site.time_zone,
        "as_of": now.isoformat(),
    }


def _place(value, unassigned_name):
    if value is None:
        return None
    if value == NONE:
        return {"id": None, "code": "", "name": unassigned_name, "unassigned": True}
    return {"id": str(value.id), "code": value.code, "name": value.name, "unassigned": False}


def _station_ref(station):
    return {
        "id": str(station.id),
        "code": station.code,
        "name": station.name,
        "cell": None if station.cell_id is None else str(station.cell_id),
    }


def _sorted(rows):
    return sorted(rows, key=lambda row: (row["unassigned"], row["code"], row["name"]))


def _ratio_na(reason) -> dict:
    return {
        "available": False,
        "numerator": None,
        "denominator": None,
        "reason": reason,
        "reason_label": _label(reason),
    }


def _with_label(body) -> dict:
    labelled = dict(body)
    labelled["reason_label"] = body.get("detail") or _label(body.get("reason"))
    return labelled


def _label(reason):
    if not reason:
        return None
    return _LABELS.get(reason, reason)
