"""Per-reason loss aggregates for the operator active-job panel (job run scope)."""

from __future__ import annotations

from django.utils.dateparse import parse_datetime

from apps.events.models import ProductionEvent, QuantityCategory
from apps.jobs.interruptions import interruption_end, summarise
from apps.jobs.models import PauseInterval

_UNCODED_LABEL = "Uncoded"
_SCRAP = (QuantityCategory.FIRST_PASS_SCRAP, QuantityCategory.REWORK_SCRAP)


def job_loss_pareto(parts: dict) -> dict:
    """Build downtime and scrap Pareto inputs from ``job_parts`` output."""

    job = parts["job"]
    bounds = parts["bounds"]
    quality = parts["quality"]
    public = parts["public"]
    as_of = parse_datetime(public.get("as_of") or "")
    if as_of is None:
        raise ValueError("as_of missing from panel parts")
    window_end = min(bounds.end, as_of)

    pauses = list(
        PauseInterval.objects.filter(session__job=job).select_related("reason"),
    )
    summary = summarise(pauses, as_of, bounds.start, window_end)

    downtime_rows = []
    for row in summary["by_reason"]:
        uncoded = row["id"] is None
        downtime_rows.append({
            "id": None if uncoded else str(row["id"]),
            "code": row["code"] or "",
            "name": _UNCODED_LABEL if uncoded else row["name"],
            "seconds": row["seconds"],
            "minutes": _whole_minutes(row["seconds"]),
            "count": row["count"],
            "uncoded": uncoded,
        })
    downtime_rows.sort(key=lambda item: (-item["seconds"], item["name"]))

    total_stops = sum(row["count"] for row in downtime_rows)
    scrap_rows = _scrap_by_reason(job, quality.processed or 0)
    scrap_total = sum(row["quantity"] for row in scrap_rows)
    processed = quality.processed or 0

    return {
        "downtime_by_reason": downtime_rows,
        "downtime_totals": {
            "minutes": _whole_minutes(summary["interruption_seconds"]),
            "seconds": summary["interruption_seconds"],
            "stops": total_stops,
        },
        "active_stop": _active_stop(pauses, as_of),
        "scrap_by_reason": scrap_rows,
        "scrap_totals": {
            "quantity": scrap_total,
            "percent_of_processed": _percent(scrap_total, processed),
            "processed": processed,
        },
        "rework_quantity": quality.rework_required or 0,
    }


def _active_stop(pauses, as_of):
    open_pauses = [pause for pause in pauses if pause.ended_at is None]
    if not open_pauses:
        return None
    pause = max(open_pauses, key=lambda row: row.started_at)
    end = interruption_end(pause, as_of)
    delta = end - pause.started_at
    seconds = max(0, delta.days * 86400 + delta.seconds)
    uncoded = pause.reason_id is None
    reason = pause.reason
    return {
        "pause_event_id": str(pause.pause_event_id),
        "started_at": pause.started_at.isoformat(),
        "seconds": seconds,
        "uncoded": uncoded,
        "reason": None if uncoded or reason is None else {
            "id": str(reason.id),
            "code": reason.code,
            "name": reason.name,
        },
    }


def _scrap_by_reason(job, processed: int) -> list[dict]:
    rows = {}
    events = ProductionEvent.objects.filter(
        job=job,
        quantity_category__in=_SCRAP,
    ).select_related("reason")
    for event in events:
        qty = event.quantity or 0
        if qty <= 0:
            continue
        key = event.reason_id
        slot = rows.get(key)
        if slot is None:
            uncoded = key is None
            reason = event.reason
            slot = {
                "id": None if uncoded else str(reason.id),
                "code": "" if uncoded else reason.code,
                "name": _UNCODED_LABEL if uncoded else reason.name,
                "quantity": 0,
                "uncoded": uncoded,
            }
            rows[key] = slot
        slot["quantity"] += qty
    out = list(rows.values())
    for row in out:
        row["percent_of_processed"] = _percent(row["quantity"], processed)
    out.sort(key=lambda item: (-item["quantity"], item["name"]))
    return out


def _whole_minutes(seconds: int) -> int:
    if not seconds:
        return 0
    return int(seconds // 60)


def _percent(quantity: int, processed: int):
    if not processed:
        return None
    return round((quantity / processed) * 1000) / 10
