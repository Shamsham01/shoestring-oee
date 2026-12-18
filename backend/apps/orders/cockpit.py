"""A single scoped snapshot for the cell-first Operator cockpit."""

from collections import defaultdict
from datetime import UTC, timedelta
from fractions import Fraction
from zoneinfo import ZoneInfo

from django.utils import timezone

from apps.calendar.services import planned_time, prime_calendar_rows
from apps.events.models import ProductionEvent
from apps.jobs.models import GapDeclaration, JobStatus, ProductionJob
from apps.masterdata.models import ProductionCell, ReasonCode
from apps.oee.assemble import (
    _calendar,
    _clip_to,
    _quality_definition_for_sessions,
    _quality_from_history,
    _session_span,
    cell_station_reads,
)
from apps.oee.dashboard import current_shift_window
from apps.oee.overview import _live_index
from apps.oee.pareto import charged_quality_by_station_job
from apps.oee.pull_rollup import _rows as step_standard_rows
from apps.oee.pull_rollup import is_exit, rolled_result, step_targets
from apps.oee.quality_history import quality_window
from apps.oee.read_cache import read_scope
from apps.oee.timeline import _calendar_rows, _merge, _pieces, _segment_payload, _shift_runs
from apps.orders.cell_chat import cell_messages
from apps.orders.models import OrderStatus
from apps.orders.pull_flow import _available, _order_ref, quantities, scheduled_orders
from apps.participation.services import suggest_shift
from engines.oee import to_public_dict
from engines.quality import order_fulfillment_quantity

_FEED_LIMIT = 50


def station_ref(station):
    return {
        "id": station.pk, "code": station.code, "name": station.name,
        "step_sequence": station.step_sequence, "is_output_station": station.is_output_station,
    }


def cockpit(cell, stations, *, now=None):
    now = now or timezone.now()
    live = _live_index(stations)
    suspended = _suspended_by_station(cell, live)
    tiles = [_tile(row, live[row.pk], suspended.get(row.pk)) for row in stations]
    orders, wip = _flow(cell, stations)
    exit_stations = [station for station in stations if is_exit(station)]
    anchor = (exit_stations or stations or [None])[0]
    with read_scope():
        prime_calendar_rows(stations)
        window, status = (
            current_shift_window(anchor, now, include_breaks=True) if anchor else (None, "missing")
        )
        if window is None or now <= window[0]:
            performance = {
                "shift": None, "shift_status": status, "hourly": [],
                "timeline": [], "downtime": [], "scrap": [],
                "metrics": {
                    "oee": None, "oee_reason": status, "planned_quantity": None,
                    "good_quantity": None,
                    "scrap_quantity": None, "downtime_seconds": None,
                    "unit": None, "scrap_unit": None, "mixed_units": False,
                },
            }
        else:
            performance = _shift(stations, exit_stations, anchor, window, now)
    return {
        **performance, "stations": tiles, "orders": orders, "wip": wip,
        "events": _events(cell, stations), "messages": cell_messages(cell, stations),
    }


def _suspended_by_station(cell, live):
    if cell.flow_mode != ProductionCell.FlowMode.PULL:
        return {}
    idle = [station_id for station_id, snapshot in live.items() if snapshot["session"] is None]
    if not idle:
        return {}
    jobs = (ProductionJob.objects.filter(
        station_id__in=idle, step_sequence__isnull=False, order__production_cell=cell,
        order__status=OrderStatus.OPEN, state__status=JobStatus.SUSPENDED,
    ).select_related("state", "quality", "quality_policy", "product")
        .order_by("station_id", "-state__last_event_at", "id").distinct("station_id"))
    return {job.station_id: job for job in jobs}


def _tile(station, snapshot, suspended=None):
    state = snapshot["state"]
    operators = snapshot["operators"]
    session = snapshot["session"]
    job = None
    row = session.job if session else suspended
    if row is not None:
        processed, good, scrap = quantities(row)
        job = {
            "id": row.pk, "product_code": row.product.code, "product_name": row.product.name,
            "planned_quantity": row.state.current_planned_quantity,
            "processed_quantity": processed, "good_quantity": good, "scrap_quantity": scrap,
            "unit": row.product.unit_of_measure,
        }
    status = ("suspended" if session is None and suspended is not None
              else "down" if state in {"downtime", "paused"}
              else "unstaffed" if state == "running" and not operators else state)
    pause = snapshot["pause"]
    return {
        **station_ref(station), "status": status, "operators": operators, "job": job,
        "downtime_reason": pause.reason.name if pause and pause.reason_id else None,
    }


def _flow(cell, stations):
    configured = (
        cell.flow_mode == ProductionCell.FlowMode.PULL
        and [row.step_sequence for row in stations] == list(range(1, len(stations) + 1))
        and [row.is_output_station for row in stations] == [False] * (len(stations) - 1) + [True]
    )
    if not configured:
        return [], []
    orders, by_order = scheduled_orders(cell, stations)
    links = [
        {"from_station_id": left.pk, "to_station_id": right.pk, "available": 0}
        for left, right in zip(stations, stations[1:], strict=False)
    ]
    items = []
    for order in orders:
        jobs = by_order[order.pk]
        # A queued order with no first pull is shown in Cell Schedule, not as active work.
        if not jobs:
            continue
        steps = []
        for row in stations:
            job = jobs.get(row.step_sequence)
            processed, good, scrap = quantities(job)
            steps.append({
                "station_id": row.pk, "processed_quantity": processed,
                "good_quantity": good, "scrap_quantity": scrap,
            })
        for link, row in zip(links, stations[1:], strict=True):
            link["available"] += _available(order, row.step_sequence, jobs)
        items.append({
            **_order_ref(order), "good_quantity": steps[-1]["good_quantity"], "steps": steps,
            "unit": order.product.unit_of_measure,
        })
    return items, links


def _shift(stations, exits, anchor, window, now):
    start, end = window
    horizon = min(now, end)
    zone = ZoneInfo(anchor.site.time_zone)
    reads = cell_station_reads(stations, start, horizon, as_of=now)
    parts = [
        (station, reads[station.pk].parts(start, horizon, shift_target=not station.is_pull_step))
        for station in stations
    ]
    public = to_public_dict(rolled_result(parts))
    oee = public["oee"]
    percent = round(100 * oee["numerator"] / oee["denominator"], 1) if oee["available"] else None
    by_station = {station.pk: part for station, part in parts}
    targets = [
        _cell_target(stations, reads[station.pk], start, horizon)
        if station.is_pull_step else
        (by_station[station.pk].get("shift_target") or {}).get("planned")
        for station in exits
    ]
    downtime = _downtime(reads, start, horizon)
    history = quality_window(reads, start, horizon)
    touched = set(history.station_job_pairs())
    exit_ids = {row.pk for row in exits}
    pairs = touched | {
        (session.job_id, row.pk)
        for row in exits for session in reads[row.pk].sessions_between(start, horizon)
    }
    units = dict(ProductionJob.objects.filter(pk__in={job for job, _ in pairs})
                 .values_list("id", "product__unit_of_measure"))
    exit_units = {units[job] for job, station in pairs if station in exit_ids}
    scrap, scrap_units = _scrap(history, units)
    mixed_units = len(exit_units) > 1
    planned_total = (
        sum(targets) if not mixed_units and targets and all(v is not None for v in targets)
        else None
    )
    shift = suggest_shift(workstation=anchor, at=now)["shift"] or {}
    return {
        "shift": {"name": shift.get("name") or "Current shift", "starts_at": start, "ends_at": end,
                  "time_zone": anchor.site.time_zone},
        "shift_status": "ok",
        "metrics": {
            "oee": percent, "oee_reason": public["oee"]["reason"],
            "planned_quantity": planned_total,
            "good_quantity": (
                sum(_good(by_station[station.pk]["quality"],
                          by_station[station.pk]["result"].quality_definition) for station in exits)
                if exits and not mixed_units else None
            ),
            "scrap_quantity": sum(row["quantity"] for row in scrap) if len(scrap_units) <= 1
            else None,
            "unit": next(iter(exit_units)) if len(exit_units) == 1 else None,
            "scrap_unit": next(iter(scrap_units)) if len(scrap_units) == 1 else None,
            "mixed_units": mixed_units,
            "downtime_seconds": sum(row["seconds"] for row in downtime),
        },
        "timeline": _timeline(reads, start, end, horizon, zone),
        "hourly": [] if mixed_units else _hourly_good(exits, reads, start, horizon, zone),
        "downtime": downtime, "scrap": scrap,
    }


def _cell_target(stations, read, start, end):
    planned = _calendar(read.station, start, end)
    if planned["status"] != "ok":
        return None
    target = Fraction()
    covered = []
    units = set()
    changes = defaultdict(set)
    for _station, product, operation, at, _cycle, _version in step_standard_rows(
            [station.pk for station in stations]):
        changes[product, operation].add(at)
    for session in read.sessions_between(start, end):
        window = _session_span(session, end, start, end)
        if window is None:
            continue
        spans = _clip_to(planned["spans"], [window])
        if not spans:
            continue
        if any(a.start < b.end and b.start < a.end for a in spans for b in covered):
            return None
        covered.extend(spans)
        job = session.job
        units.add(job.product.unit_of_measure)
        for span in spans:
            boundaries = sorted(
                at for at in changes[job.product_id, job.operation_id] if span.start < at < span.end
            )
            points = [span.start, *boundaries, span.end]
            for begin, finish in zip(points, points[1:], strict=False):
                targets = step_targets(stations, job.product_id, job.operation_id, begin)
                if not targets:
                    return None
                target += Fraction(
                    (finish - begin) // timedelta(milliseconds=1),
                    max(cycle for cycle, _ in targets),
                )
    return int(target) if len(units) == 1 else None


def _good(quality, definition):
    return order_fulfillment_quantity(quality, quality_definition=definition)


def _hourly_good(exits, reads, start, end, zone):
    if not exits:
        return []
    hourly = []
    # Iterate actual hours after anchoring to the site's clock. A repeated
    # local hour is two separate buckets; a skipped clock hour is absent.
    cursor = start.astimezone(zone).replace(minute=0, second=0, microsecond=0).astimezone(UTC)
    while cursor < end and len(hourly) < 48:
        nxt = cursor + timedelta(hours=1)
        begin, finish = max(start, cursor), min(end, nxt)
        cursor = nxt
        if begin >= finish:
            continue
        good = 0
        for station in exits:
            read = reads[station.pk]
            definition = _quality_definition_for_sessions(read.sessions_between(begin, finish))
            history = read.quality_history(begin, finish)
            quality, _problems = _quality_from_history(
                history, station.pk, begin, finish, definition)
            good += _good(quality, definition)
        hourly.append({"starts_at": begin, "ends_at": finish, "good_quantity": good})
    return hourly


def _loss_rows(buckets, measure):
    results = [{
        "reason": name, measure: sum(totals.values()),
        "stations": [{"station_id": station, measure: count} for station, count in totals.items()],
        **({"unit": key[1]} if measure == "quantity" else {}),
    } for (name, key), totals in buckets.items()]
    return sorted(results, key=lambda row: (-row[measure], row["reason"]))


def _downtime(reads, start, end):
    totals = defaultdict(lambda: defaultdict(int))
    for ident, read in reads.items():
        for pause in read.pauses_between(read.sessions_between(start, end)):
            seconds = int((min(pause.ended_at or end, end) - max(pause.started_at, start))
                          .total_seconds())
            if seconds > 0:
                reason = pause.reason.name if pause.reason_id else "No reason recorded"
                totals[reason, pause.reason_id][ident] += seconds
    return _loss_rows(totals, "seconds")


def _scrap(history, units):
    totals = defaultdict(lambda: defaultdict(int))
    for station_id, job_id, charges in charged_quality_by_station_job(history):
        for reason, amounts in charges.items():
            if amounts["scrap"]:
                totals[reason, units[job_id]][station_id] += amounts["scrap"]
    names = {
        str(pk): name for pk, name in ReasonCode.objects.filter(
            pk__in={reason for reason, _unit in totals if reason},
        ).values_list("pk", "name")
    }
    buckets = {
        (names.get(reason, "No reason recorded"), (reason, unit)): counts
        for (reason, unit), counts in totals.items()
    }
    results = _loss_rows(buckets, "quantity")
    return results, {unit for _reason, unit in totals}


def _events(cell, stations):
    names = {row.pk: row.name for row in stations}
    rows = (ProductionEvent.objects.filter(site=cell.site, station_id__in=names)
            .select_related("reason").order_by("-sequence")[:_FEED_LIMIT])
    return [{
        "id": row.pk, "station_id": row.station_id, "station_name": names[row.station_id],
        "type": row.event_type, "occurred_at": row.occurred_at,
        "description": " · ".join(filter(None, [
            row.get_event_type_display(),
            str(row.quantity) if row.quantity is not None else "",
            row.reason.name if row.reason_id else "",
        ])),
    } for row in rows]


def _timeline(reads, start, end, as_of, zone):
    """Use the existing segment classifier with already-batched shift rows."""

    timeline = []
    declarations = defaultdict(list)
    for row in GapDeclaration.objects.filter(
        station_id__in=reads, started_at__lt=as_of, ended_at__gt=start,
    ).select_related("reason"):
        declarations[row.station_id].append(row)
    for station_id, read in reads.items():
        calendar = _calendar_rows(planned_time(workstation=read.station, start=start, end=end))
        sessions = read.sessions_between(start, as_of)
        pieces = _pieces(
            start, end, as_of, calendar, sessions, read.pauses_between(sessions),
            _shift_runs(calendar, zone), declarations[station_id],
        )
        timeline.append({
            "station_id": station_id,
            "segments": [_segment_payload(part, zone) for part in _merge(pieces)],
        })
    return timeline
