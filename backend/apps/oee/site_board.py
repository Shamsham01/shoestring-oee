"""Site efficiency board for Home.

OEE percentages are the dashboard rollup, which calls ``engines.oee``. This
module does not calculate Availability, Performance, Quality, or OEE. Labour
minutes come from participation intervals. A missing price, standard, or
manning value stays blank. It is not stored as zero.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from django.db.models import Q
from django.utils.dateparse import parse_datetime

from apps.calendar.services import (
    KIND_OVERTIME,
    KIND_PRODUCTION,
    CalendarError,
    planned_time,
)
from apps.events.models import EventType, ProductionEvent, QuantityCategory
from apps.jobs.models import PauseInterval, ProductionSession
from apps.jobs.projector import SERVICE_ACTOR
from apps.masterdata.models import Product
from apps.oee.costs import price_lines
from apps.oee.dashboard import (
    NO_PLANNED_PRODUCTION_TIME,
    _group_row,
    _label,
    _output_by_product,
    _quantity_count,
    _ratio_na,
    _scrap_by_product,
    _sorted,
    _station_ref,
    _withheld_counts,
    _withheld_reason,
)
from apps.oee.hour_by_hour import _finish_tallies, target_pieces
from apps.oee.pull_rollup import is_exit, pull_cell, step_targets, timing_fields
from apps.participation.labour import totals
from apps.participation.models import ParticipationInterval
from apps.quality.policy import EXPLICIT
from apps.quality.projector import QUALITY_EVENTS
from apps.standards.models import StandardVersion
from engines.learning import ONE, TWO_OR_MORE, UNSTAFFED
from engines.oee import Standard, resolve_standard
from engines.quality import GOOD_BY_DEFAULT_VERSION, order_fulfillment_quantity

_HOUR_LIMIT = 24 * 31
_HOURLY_SPAN = timedelta(hours=18)


def attach_board(payload, *, site, facts, now):
    """Add summary, hierarchy, and pace. Existing rows and totals stay put."""

    if payload.get("empty_reason") or not facts:
        payload["summary"] = None
        payload["hierarchy"] = None
        payload["hourly"] = _empty_hourly(payload.get("empty_reason") or NO_PLANNED_PRODUCTION_TIME)
        return payload
    ctx = _Context(facts, site, now)
    hierarchy = _tree(facts, site, ctx)
    payload["hierarchy"] = hierarchy
    payload["summary"] = _summary(hierarchy, site, facts)
    payload["hourly"] = _hourly(facts, site, payload, now, ctx)
    return payload


def headline(facts, *, site, now, include_costs=False) -> dict:
    """The live overview's headline cards: OEE, good output, and manning.

    The figures are the ones the Home board already shows, from the same engine
    rollup and the same participation minutes, so the two screens cannot drift.
    ``sales_value`` is withheld from callers that may not see money; the keys are
    then absent rather than zero, so the browser hides those cards.
    """

    if not facts:
        return {}
    ctx = _Context(facts, site, now)
    row = _group_row(facts, kind="site", ident=site.id, code=site.code, name=site.name)
    body = {
        "oee": row["oee"],
        "good_output": _good_figure(facts, ctx),
        "manning": _manning(facts, ctx),
        "workstations": len(facts),
    }
    if include_costs:
        sales, margin = _profit(facts, ctx)
        body["sales_value"] = sales
        body["gross_margin"] = margin
    return body


class _Context:
    def __init__(self, facts, site, now):
        self.facts = facts
        self.site = site
        self.now = now
        self.pieces = {fact.station.id: _piece(fact) for fact in facts}
        self.station_pieces = {fact.station.id: _piece(fact, individual=True) for fact in facts}
        self.prices = _prices(self.pieces)
        self.intervals = _intervals(facts, now)


def _piece(fact, *, individual=False):
    if fact.counts_withheld or fact.window is None:
        return {
            "withheld": True,
            "good": 0,
            "by_product": None,
            "reason": _withheld_reason([fact]),
        }
    quality = (fact.parts["quality"] if individual else
               fact.parts.get("finished_quality", fact.parts["quality"]))
    good = order_fulfillment_quantity(
        quality, quality_definition=fact.parts["result"].quality_definition)
    breakdown = fact.parts.get("finished_good_by_product") if not individual else None
    if breakdown is not None and sum(breakdown.values()) == good:
        return {"withheld": False, "good": good, "by_product": breakdown, "reason": None}
    outputs = {
        pid: qty for pid, qty in _output_by_product([fact], individual=individual).items()
        if qty > 0
    }
    if good <= 0:
        return {"withheld": False, "good": 0, "by_product": {}, "reason": None}
    if len(outputs) == 1:
        product_id = next(iter(outputs))
        return {
            "withheld": False, "good": good, "by_product": {product_id: good}, "reason": None}
    if fact.parts["result"].quality_definition == GOOD_BY_DEFAULT_VERSION:
        scrap = _scrap_by_product([fact])
        by_product = {}
        for product_id in set(outputs) | set(scrap):
            qty = max(0, outputs.get(product_id, 0) - scrap.get(product_id, 0))
            if qty > 0:
                by_product[product_id] = qty
        if sum(by_product.values()) == good:
            return {"withheld": False, "good": good, "by_product": by_product, "reason": None}
    return {"withheld": False, "good": good, "by_product": None, "reason": None}


def _prices(pieces):
    product_ids = set()
    for piece in pieces.values():
        if piece["by_product"]:
            product_ids.update(piece["by_product"])
    if not product_ids:
        return {}
    rows = Product.objects.filter(id__in=product_ids)
    return {str(row.id): (row.unit_cost, row.selling_price) for row in rows}


def _intervals(facts, now):
    span = _span(facts, now)
    if span is None:
        return []
    start, _horizon, end = span
    return list(ParticipationInterval.objects.filter(
        workstation_id__in=[fact.station.id for fact in facts],
        started_at__lt=end,
    ).filter(Q(ended_at__isnull=True) | Q(ended_at__gt=start)).values(
        "operator_id", "workstation_id", "job_id", "started_at", "ended_at"))


def _tree(facts, site, ctx):
    departments: dict = {}
    for fact in facts:
        department = fact.department
        key = None if department is None else department.id
        departments.setdefault(key, {"row": department, "facts": []})["facts"].append(fact)
    children = []
    for group in departments.values():
        children.append(_department_node(group, ctx))
    return _node(
        facts, kind="site", ident=site.id, code=site.code, name=site.name,
        children=_sorted(children), ctx=ctx)


def _department_node(group, ctx):
    areas: dict = {}
    for fact in group["facts"]:
        area = fact.area
        key = None if area is None else area.id
        areas.setdefault(key, {"row": area, "facts": []})["facts"].append(fact)
    area_nodes = [_area_node(area_group, ctx) for area_group in areas.values()]
    department = group["row"]
    if department is None:
        return _node(
            group["facts"], kind="department", ident=None, code="", name="No department",
            children=_sorted(area_nodes), ctx=ctx)
    return _node(
        group["facts"], kind="department", ident=department.id, code=department.code,
        name=department.name, children=_sorted(area_nodes), ctx=ctx)


def _area_node(group, ctx):
    leaves = []
    cells = {}
    for fact in group["facts"]:
        leaf = _node(
            [fact], kind="workstation", ident=fact.station.id, code=fact.station.code,
            name=fact.station.name, children=[], ctx=ctx)
        leaf["workstation"] = _station_ref(fact.station)
        leaf["workstation"]["step_sequence"] = fact.station.step_sequence
        cell = fact.station.production_cell
        leaf["production_cell_id"] = str(cell.id) if cell is not None and cell.is_active else None
        if cell is None or not cell.is_active:
            leaves.append(leaf)
        else:
            bucket = cells.setdefault(cell.id, (cell, [], []))
            bucket[1].append(fact)
            bucket[2].append(leaf)
    for cell, facts, stations in cells.values():
        node = _node(facts, kind="cell", ident=cell.id, code=cell.code, name=cell.name,
                     children=sorted(stations, key=lambda leaf: (
                         leaf["workstation"].get("step_sequence") or 0, leaf["name"])), ctx=ctx)
        node["finished_output"] = node["good_output"]
        node.update(timing_fields([(fact.station, fact.parts) for fact in facts], ctx.now))
        leaves.append(node)
    area = group["row"]
    if area is None:
        return _node(
            group["facts"], kind="area", ident=None, code="", name="No assembly area",
            children=_cell_first(leaves), ctx=ctx)
    return _node(
        group["facts"], kind="area", ident=area.id, code=area.code, name=area.name,
        children=_cell_first(leaves), ctx=ctx)


def _cell_first(leaves):
    return sorted(_sorted(leaves), key=lambda row: row["kind"] != "cell")


def _node(facts, *, kind, ident, code, name, children, ctx):
    row = _group_row(facts, kind=kind, ident=ident, code=code, name=name)
    row["good_output"] = _good_figure(facts, ctx, individual=kind == "workstation")
    sales, margin = _profit(facts, ctx, individual=kind == "workstation")
    row["sales_value"] = sales
    row["gross_margin"] = margin
    row["manning"] = _manning(facts, ctx)
    row["children"] = children
    return row


def _good_figure(facts, ctx, *, individual=False):
    pieces = ctx.station_pieces if individual else ctx.pieces
    if any(pieces[fact.station.id]["withheld"] for fact in facts):
        return _withheld_counts(_withheld_reason(facts))
    if not individual and any(pull_cell(fact.station) for fact in facts):
        totals = {}
        for fact in facts:
            piece = pieces[fact.station.id]
            if piece["good"] and not piece["by_product"]:
                break
            for pid, qty in (piece["by_product"] or {}).items():
                if qty > 0:
                    totals[pid] = totals.get(pid, 0) + qty
        else:
            return _good_counts(_quantity_count(totals))
    total = sum(pieces[fact.station.id]["good"] for fact in facts)
    product_ids = []
    for fact in facts:
        piece = pieces[fact.station.id]
        if piece["by_product"]:
            product_ids.extend(piece["by_product"])
        elif piece["good"] > 0:
            product_ids.extend(
                pid for pid, qty in _output_by_product([fact], individual=individual).items()
                if qty > 0)
    if total <= 0:
        info = _quantity_count({})
        return _good_counts(info)
    info = _quantity_count({pid: 1 for pid in product_ids})
    if info["mixed_units"]:
        return _good_counts({
            "quantity": None,
            "unit_of_measure": None,
            "mixed_units": True,
            "by_unit": info["by_unit"],
        })
    unit = info["unit_of_measure"]
    return _good_counts({
        "quantity": total,
        "unit_of_measure": unit,
        "mixed_units": False,
        "by_unit": [{"unit": unit, "quantity": total}],
    })


def _good_counts(info):
    return {
        "output": info["quantity"],
        "scrap": None,
        "unit_of_measure": info["unit_of_measure"],
        "output_mixed_units": info["mixed_units"],
        "output_by_unit": info["by_unit"],
        "scrap_unit_of_measure": None,
        "scrap_mixed_units": False,
        "scrap_by_unit": [],
        "downtime_seconds": None,
        "downtime_minutes": None,
        "reason": None,
        "reason_label": None,
        "omitted_workstations": 0,
    }


def _profit(facts, ctx, *, individual=False):
    pieces = ctx.station_pieces if individual else ctx.pieces
    if any(pieces[fact.station.id]["withheld"] for fact in facts):
        missing = _money_missing(_withheld_reason(facts))
        return missing, missing
    priced = []
    costed = []
    for fact in facts:
        piece = pieces[fact.station.id]
        if piece["good"] <= 0:
            continue
        if not piece["by_product"]:
            missing = _money_missing("no_cost_set")
            return missing, missing
        for product_id, qty in piece["by_product"].items():
            cost, price = ctx.prices.get(product_id, (None, None))
            priced.append((qty, price))
            costed.append((qty, cost))
    sales = price_lines(priced)
    material = price_lines(costed)
    return sales, _subtract(sales, material)


def _money_missing(reason):
    return {
        "available": False,
        "reason": reason,
        "reason_label": _label(reason),
        "amount": None,
    }


def _subtract(sales, material):
    if not sales["available"] or not material["available"]:
        reason = sales["reason"] if not sales["available"] else material["reason"]
        return _money_missing(reason)
    amount = (Decimal(sales["amount"]) - Decimal(material["amount"])).quantize(Decimal("0.0001"))
    return {
        "available": True,
        "reason": None,
        "reason_label": None,
        "amount": f"{amount:.4f}",
    }


def _manning(facts, ctx):
    station_ids = {fact.station.id for fact in facts}
    rows = [row for row in ctx.intervals if row["workstation_id"] in station_ids]
    span = _span(facts, ctx.now)
    ranges = []
    active = set()
    if span is not None:
        start, horizon, _end = span
        for row in rows:
            if (row["started_at"] <= ctx.now
                    and (row["ended_at"] is None or row["ended_at"] > ctx.now)):
                active.add(row["operator_id"])
            if row["job_id"] is None:
                continue
            clipped = _clip(row["started_at"], row["ended_at"], start, horizon)
            if clipped is not None:
                ranges.append((row["operator_id"], clipped[0], clipped[1]))
    labour = totals(ranges)[1] if ranges else 0
    standard, configured = _standard_sum(facts)
    elapsed = None if span is None else int((span[1] - span[0]).total_seconds())
    actual = None
    if labour > 0 and elapsed:
        actual = f"{(Decimal(labour) / Decimal(elapsed)).quantize(Decimal('0.01')):.2f}"
    return {
        "active": None if not rows else len(active),
        "actual": actual,
        "standard": None if standard is None else f"{standard:.2f}",
        "labour_efficiency": _efficiency(facts, ctx, labour),
        "labour_seconds": labour if labour > 0 else None,
        "configured": configured,
        "stations": len(facts),
    }


def _standard_sum(facts):
    values = [
        fact.station.standard_manning for fact in facts
        if fact.station.standard_manning is not None]
    if not values:
        return None, 0
    total = sum(values, Decimal(0)).quantize(Decimal("0.01"))
    return total, len(values)


def _efficiency(facts, ctx, labour_seconds):
    configured = [fact for fact in facts if fact.station.standard_manning is not None]
    if not configured:
        return _ratio_na("no_standard_manning")
    standard_seconds = Decimal(0)
    for fact in configured:
        planned, reason = _planned_to_now(fact, ctx.now)
        if planned is None:
            return _ratio_na(reason or NO_PLANNED_PRODUCTION_TIME)
        standard_seconds += fact.station.standard_manning * Decimal(planned)
    if labour_seconds <= 0:
        return _ratio_na("no_labour")
    numerator = int(standard_seconds.to_integral_value(rounding=ROUND_HALF_UP))
    if numerator <= 0:
        return _ratio_na(NO_PLANNED_PRODUCTION_TIME)
    return {
        "available": True,
        "numerator": numerator,
        "denominator": labour_seconds,
        "reason": None,
        "reason_label": None,
    }


def _planned_to_now(fact, now):
    factor = fact.parts["result"].availability
    if not factor.available or factor.planned_seconds is None:
        return None, factor.reason or NO_PLANNED_PRODUCTION_TIME
    if fact.window is None:
        return None, NO_PLANNED_PRODUCTION_TIME
    start, end = fact.window
    if end <= start:
        return None, NO_PLANNED_PRODUCTION_TIME
    horizon = min(end, now)
    if horizon <= start:
        return 0, None
    if horizon >= end:
        return factor.planned_seconds, None
    window_seconds = int((end - start).total_seconds())
    elapsed = int((horizon - start).total_seconds())
    if window_seconds <= 0:
        return None, NO_PLANNED_PRODUCTION_TIME
    scaled = int(Decimal(factor.planned_seconds) * Decimal(elapsed) / Decimal(window_seconds))
    return scaled, None


def _span(facts, now):
    windows = [fact.window for fact in facts if fact.window]
    if not windows:
        return None
    start = min(window[0] for window in windows)
    end = max(window[1] for window in windows)
    horizon = min(end, now)
    if horizon <= start:
        return None
    return start, horizon, end


def _clip(started, ended, start, horizon):
    begin = max(started, start)
    finish = horizon if ended is None else min(ended, horizon)
    if finish <= begin:
        return None
    return begin, finish


def _summary(node, site, facts):
    products = Product.objects.filter(site=site, is_active=True)
    total = products.count()
    manning = node["manning"]
    return {
        "oee": node["oee"],
        "availability": node["availability"],
        "performance": node["performance"],
        "quality": node["quality"],
        "good_output": node["good_output"],
        "sales_value": node["sales_value"],
        "gross_margin": node["gross_margin"],
        "scrap_cost": node["costs"]["scrap_cost"],
        "manning": manning,
        "coverage": {
            "products_priced": {
                "configured": products.filter(selling_price__isnull=False).count(),
                "total": total,
            },
            "products_costed": {
                "configured": products.filter(unit_cost__isnull=False).count(),
                "total": total,
            },
            "standard_manning": {
                "configured": manning["configured"],
                "total": len(facts),
            },
        },
    }


def _hourly(facts, site, payload, now, ctx):
    anchor = _anchor(facts, site, payload, now)
    if anchor is None:
        return _empty_hourly(NO_PLANNED_PRODUCTION_TIME)
    series_end = now
    period_end = _parse(payload["period"].get("end"))
    if period_end is not None and period_end < series_end:
        series_end = period_end
    if series_end <= anchor:
        return _empty_hourly(NO_PLANNED_PRODUCTION_TIME)
    zone = ZoneInfo(site.time_zone)
    buckets = _hour_buckets(anchor, series_end)
    if not buckets:
        return _empty_hourly(NO_PLANNED_PRODUCTION_TIME)
    points = _hour_points(facts, buckets, now, ctx, zone)
    period = payload["period"]["key"]
    grain = "hour"
    if period not in {"today", "current_shift"} and series_end - anchor > _HOURLY_SPAN:
        grain = "day"
        points = _roll_days(points, zone)
    return {
        "anchor": anchor.isoformat(),
        "anchor_label": anchor.astimezone(zone).strftime("%H:%M"),
        "grain": grain,
        "reason": None,
        "reason_label": None,
        "points": points,
    }


def _empty_hourly(reason):
    return {
        "anchor": None,
        "anchor_label": None,
        "grain": "hour",
        "reason": reason,
        "reason_label": _label(reason),
        "points": [],
    }


def _anchor(facts, site, payload, now):
    if payload["period"]["key"] == "current_shift":
        starts = [fact.window[0] for fact in facts if fact.window]
        return min(starts) if starts else None
    start = _parse(payload["period"].get("start"))
    end = _parse(payload["period"].get("end")) or now
    if start is None:
        return None
    earliest = None
    seen = set()
    for fact in facts:
        station = fact.station
        if station.id in seen:
            continue
        seen.add(station.id)
        try:
            calendar = planned_time(workstation=station, start=start, end=end)
        except CalendarError:
            continue
        if calendar.get("status") != "ok":
            continue
        for segment in calendar.get("segments") or []:
            if segment.get("kind") not in {KIND_PRODUCTION, KIND_OVERTIME}:
                continue
            seg_start = parse_datetime(segment.get("start"))
            if seg_start is None or seg_start < start or seg_start >= end:
                continue
            if earliest is None or seg_start < earliest:
                earliest = seg_start
    return earliest


def _hour_buckets(anchor, end):
    buckets = []
    cursor = anchor
    while cursor < end and len(buckets) < _HOUR_LIMIT:
        nxt = cursor + timedelta(hours=1)
        buckets.append((cursor, min(nxt, end)))
        cursor = nxt
    return buckets


def _hour_points(facts, buckets, now, ctx, zone):
    origin, finish = buckets[0][0], buckets[-1][1]
    station_ids = [fact.station.id for fact in facts]
    events = list(_pace_events(station_ids, origin, finish))
    pauses = _pause_ranges(station_ids, origin, finish, now)
    sessions = list(ProductionSession.objects.filter(
        station_id__in=station_ids, started_at__lt=finish,
    ).filter(Q(ended_at__isnull=True) | Q(ended_at__gt=origin)).select_related("job"))
    standards = _load_standards(events, sessions)
    stations = {fact.station.id: fact.station for fact in facts}
    points = []
    for start, end in buckets:
        good = 0
        scrap = 0
        downtime = 0
        targets = []
        learning = False
        for station_id, station in stations.items():
            bucket_events = [
                row for row in events
                if row["station_id"] == station_id and start <= row["occurred_at"] < end]
            good_n, scrap_n = _tally(bucket_events)
            if is_exit(station):
                good += good_n
            else:
                good += _tally([row for row in bucket_events
                                if row["job__step_sequence"] is None])[0]
            scrap += scrap_n
            downtime += _overlap(pauses.get(station_id, ()), start, end)
            session = _best_session(sessions, station_id, start, end)
            if session is None and not bucket_events:
                continue
            if (not is_exit(station) and session is not None
                    and session.job.step_sequence is not None):
                continue
            product_id, operation_id, cell_id = _pace_identity(session, bucket_events, station)
            staffing = _staffing_at(ctx.intervals, station_id, start)
            version = None
            flow = session is not None and session.job.step_sequence is not None
            if flow and product_id and operation_id:
                steps = [step for step in stations.values()
                         if step.production_cell_id == station.production_cell_id]
                values = step_targets(steps, product_id, operation_id, start)
                if values:
                    elapsed = _session_elapsed(session, start, end)
                    targets.append(target_pieces(elapsed, max(cycle for cycle, _ in values)))
                else:
                    learning = True
                continue
            if product_id and operation_id:
                version = resolve_standard(
                    standards, product_id, operation_id, start, cell_id, staffing)
            if version is None:
                learning = True
                continue
            elapsed = _session_elapsed(session, start, end)
            targets.append(target_pieces(elapsed, version.cycle_milliseconds))
        if learning or not targets:
            status, target = "learning", None
        else:
            target = sum(targets)
            status = "above" if good >= target else "below"
        points.append({
            "label": start.astimezone(zone).strftime("%H:%M"),
            "start": start.isoformat(),
            "end": end.isoformat(),
            "good": good,
            "target": target,
            "scrap": scrap,
            "downtime_seconds": downtime,
            "status": status,
        })
    return points


def _pace_events(station_ids, origin, finish):
    processed = Q(
        event_type=EventType.QUANTITY_RECORDED,
        quantity_category=QuantityCategory.PROCESSED,
        session_id__isnull=False,
        payload__actor_method=SERVICE_ACTOR,
    )
    return ProductionEvent.objects.filter(
        station_id__in=station_ids,
        occurred_at__gte=origin,
        occurred_at__lt=finish,
        job_id__isnull=False,
    ).filter(processed | Q(event_type__in=QUALITY_EVENTS)).values(
        "station_id", "occurred_at", "quantity", "quantity_category", "event_type",
        "job_id", "product_id", "operation_id", "cell_id", "job__quality_policy__code",
        "job__step_sequence")


def _tally(rows):
    by_job = {}
    for row in rows:
        quantity = row["quantity"] or 0
        if quantity <= 0:
            continue
        bucket = by_job.setdefault(row["job_id"], {
            "processed": 0,
            "explicit_good": 0,
            "scrap": 0,
            "policy": row["job__quality_policy__code"] or EXPLICIT,
        })
        category = row["quantity_category"]
        if (row["event_type"] == EventType.QUANTITY_RECORDED
                and category == QuantityCategory.PROCESSED):
            bucket["processed"] += quantity
        elif category in (QuantityCategory.FIRST_PASS_SCRAP, QuantityCategory.REWORK_SCRAP):
            bucket["scrap"] += quantity
        elif category in (QuantityCategory.FIRST_PASS_GOOD, QuantityCategory.REWORK_ACCEPTED):
            bucket["explicit_good"] += quantity
    return _finish_tallies(by_job)


def _pause_ranges(station_ids, origin, finish, now):
    rows = PauseInterval.objects.filter(
        session__station_id__in=station_ids, started_at__lt=finish,
    ).filter(Q(ended_at__isnull=True) | Q(ended_at__gt=origin)).values_list(
        "session__station_id", "started_at", "ended_at")
    grouped = {}
    for station_id, started, ended in rows:
        stop = ended if ended is not None and ended < now else now
        if stop > started:
            grouped.setdefault(station_id, []).append((started, stop))
    return grouped


def _load_standards(events, sessions):
    product_ids = {str(row["product_id"]) for row in events if row["product_id"]}
    operation_ids = {str(row["operation_id"]) for row in events if row["operation_id"]}
    for session in sessions:
        product_ids.add(str(session.job.product_id))
        operation_ids.add(str(session.job.operation_id))
    if not product_ids or not operation_ids:
        return ()
    rows = StandardVersion.objects.filter(
        product_id__in=product_ids, operation_id__in=operation_ids, station_id__isnull=True)
    return tuple(
        Standard(
            version_id=str(row.id),
            product_id=str(row.product_id),
            operation_id=str(row.operation_id),
            cycle_milliseconds=row.cycle_milliseconds,
            effective_from=row.effective_from,
            cell_id=None if row.cell_id is None else str(row.cell_id),
            staffing=row.staffing_arrangement or None,
        )
        for row in rows)


def _best_session(sessions, station_id, start, end):
    best = None
    best_seconds = -1
    for session in sessions:
        if session.station_id != station_id:
            continue
        began = max(session.started_at, start)
        finished = min(session.ended_at or end, end)
        if finished <= began:
            continue
        seconds = int((finished - began).total_seconds())
        if seconds > best_seconds:
            best = session
            best_seconds = seconds
    return best


def _pace_identity(session, events, station):
    if session is not None:
        cell = station.cell_id or session.job.cell_id
        return (
            str(session.job.product_id),
            str(session.job.operation_id),
            None if cell is None else str(cell),
        )
    for row in events:
        if row["product_id"] and row["operation_id"]:
            cell = row["cell_id"] or station.cell_id
            return (
                str(row["product_id"]),
                str(row["operation_id"]),
                None if cell is None else str(cell),
            )
    return None, None, None


def _staffing_at(intervals, station_id, moment):
    operators = {
        row["operator_id"] for row in intervals
        if row["workstation_id"] == station_id
        and row["started_at"] <= moment
        and (row["ended_at"] is None or row["ended_at"] > moment)
    }
    if len(operators) >= 2:
        return TWO_OR_MORE
    if len(operators) == 1:
        return ONE
    return UNSTAFFED


def _session_elapsed(session, start, end):
    if session is None:
        if end <= start:
            return 0
        return int((end - start).total_seconds())
    began = max(start, session.started_at)
    finished = min(end, session.ended_at or end)
    if finished <= began:
        return 0
    return int((finished - began).total_seconds())


def _overlap(ranges, start, end):
    total = 0
    for began, finished in ranges:
        begin = max(began, start)
        finish = min(finished, end)
        if finish > begin:
            total += int((finish - begin).total_seconds())
    return total


def _roll_days(points, zone):
    groups = {}
    order = []
    for point in points:
        day = parse_datetime(point["start"]).astimezone(zone).date()
        if day not in groups:
            order.append(day)
            groups[day] = []
        groups[day].append(point)
    rolled = []
    for day in order:
        items = groups[day]
        good = sum(item["good"] for item in items)
        scrap = sum(item["scrap"] for item in items)
        downtime = sum(item["downtime_seconds"] for item in items)
        numbered = [item["target"] for item in items if item["target"] is not None]
        forced = any(
            item["status"] == "learning" and (item["good"] or item["scrap"]) for item in items)
        if forced or not numbered:
            status, target = "learning", None
        else:
            target = sum(numbered)
            status = "above" if good >= target else "below"
        rolled.append({
            "label": day.strftime("%d %b"),
            "start": items[0]["start"],
            "end": items[-1]["end"],
            "good": good,
            "target": target,
            "scrap": scrap,
            "downtime_seconds": downtime,
            "status": status,
        })
    return rolled


def _parse(value):
    if not value:
        return None
    return parse_datetime(value)
