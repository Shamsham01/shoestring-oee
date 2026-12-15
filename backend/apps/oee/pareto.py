"""Pareto series for the live overview.

Quality uses the same window charge as the OEE engine: a scrap or rework entry
is counted only for the units it actually closes inside the window. Downtime is
recorded pause time clipped to that window. Both are aggregated here so the
browser receives a short top-N list, not the underlying events.
"""

from __future__ import annotations

from django.db.models import Q

from apps.events.models import EventType, ProductionEvent, QuantityCategory
from apps.jobs.models import PauseInterval, ProductionJob
from apps.jobs.projector import SERVICE_ACTOR
from apps.masterdata.models import ReasonCode
from apps.quality.projector import QUALITY_EVENTS
from engines.quality import WindowQuantity, window_reason_charges

TOP_N = 8
_OTHER = "Other"
_NO_REASON = "No reason recorded"


def build_paretos(facts, *, as_of, combined_quality=False) -> dict:
    defined = [
        fact for fact in facts if fact.window is not None and not fact.counts_withheld
    ]
    scrap, rework = _quality_amounts(defined)
    result = {
        "scrap": pack_pareto(_named(scrap), unit="quantity"),
        "rework": pack_pareto(_named(rework), unit="quantity"),
        "downtime": pack_pareto(_downtime_rows(defined, as_of), unit="minutes"),
    }

    if combined_quality:
        combined = dict(scrap)
        for name, count in rework.items():
            combined[name] = combined.get(name, 0) + count
        result["scrap_rework"] = pack_pareto(_named(combined), unit="quantity")
    return result


def pack_pareto(rows, *, unit: str) -> dict:
    """Top ``TOP_N`` values, then one Other bar. Minutes are rounded once per bar."""

    ranked = sorted(
        (
            {"id": row["id"], "name": row["name"], "value": row["value"], "other": False}
            for row in rows if row["value"] > 0
        ),
        key=lambda row: (-row["value"], row["name"]),
    )
    shown = ranked[:TOP_N]
    rest = ranked[TOP_N:]
    if rest:
        shown.append({
            "id": "other",
            "name": _OTHER,
            "value": sum(row["value"] for row in rest),
            "other": True,
        })
    total_raw = sum(row["value"] for row in shown)
    packed = []
    running = 0
    for row in shown:
        raw = row["value"]
        running += raw
        packed.append({
            "id": row["id"],
            "name": row["name"],
            "value": _shown(raw, unit),
            "percent": _share(raw, total_raw),
            "cumulative_percent": _share(running, total_raw),
            "other": row["other"],
        })
    if packed:
        packed[-1]["cumulative_percent"] = 100.0
    return {
        "unit": unit,
        "total": _shown(total_raw, unit),
        "rows": packed,
    }


def _shown(raw, unit):
    if unit == "minutes":
        return round(raw / 60, 1)
    return raw


def _share(part, total) -> float:
    if total <= 0:
        return 0.0
    return round(100 * part / total, 1)


def _quality_amounts(facts) -> tuple[dict, dict]:
    scrap: dict[str, int] = {}
    rework: dict[str, int] = {}
    groups: dict = {}
    for fact in facts:
        groups.setdefault(fact.window, []).append(fact)
    for window, group in groups.items():
        _charge_window(window[0], window[1], group, scrap, rework)
    return scrap, rework


def _charge_window(start, end, facts, scrap, rework) -> None:
    station_ids = [fact.station.id for fact in facts]
    scope = facts[0].scope
    processed = Q(
        event_type=EventType.QUANTITY_RECORDED,
        quantity_category=QuantityCategory.PROCESSED,
        session_id__isnull=False,
        payload__actor_method=SERVICE_ACTOR,
    )
    relevant = processed | Q(event_type__in=QUALITY_EVENTS)
    touched = ProductionEvent.objects.filter(
        station_id__in=station_ids,
        occurred_at__gte=start,
        occurred_at__lt=end,
    ).filter(relevant)
    if scope is not None and scope.active:
        touched = scope.filter_events(touched)
    jobs_by_station: dict = {}
    job_ids: set = set()
    for job_id, station_id in touched.values_list("job_id", "station_id").distinct():
        if job_id is None:
            continue
        jobs_by_station.setdefault(station_id, set()).add(job_id)
        job_ids.add(job_id)
    if not job_ids:
        return
    history = list(
        ProductionEvent.objects.filter(job_id__in=job_ids, occurred_at__lt=end)
        .filter(relevant)
        .values(
            "id", "job_id", "station_id", "occurred_at", "event_type",
            "quantity_category", "quantity", "reason_id", "payload__quality_command",
        ))
    by_job: dict = {}
    for row in history:
        by_job.setdefault(row["job_id"], []).append(row)
    for rows in by_job.values():
        rows.sort(key=_event_sort)
    policies = dict(
        ProductionJob.objects.filter(pk__in=job_ids).values_list("pk", "quality_policy__code"))
    for station_id, station_jobs in jobs_by_station.items():
        for job_id in station_jobs:
            events = []
            for row in by_job.get(job_id, []):
                in_window = start <= row["occurred_at"] < end
                if in_window and row["station_id"] != station_id:
                    continue
                if not row["quantity"]:
                    continue
                events.append(WindowQuantity(
                    kind=_kind(row),
                    quantity=row["quantity"],
                    in_window=in_window,
                    rework_completed=row["payload__quality_command"] == "rework_completed",
                    reason_key="" if row["reason_id"] is None else str(row["reason_id"]),
                ))
            if not events:
                continue
            charges = window_reason_charges(policies.get(job_id) or "", tuple(events))
            for key, amounts in charges.items():
                scrap[key] = scrap.get(key, 0) + amounts["scrap"]
                rework[key] = rework.get(key, 0) + amounts["rework"]


def _downtime_rows(facts, as_of) -> list[dict]:
    if not facts:
        return []
    earliest = min(fact.window[0] for fact in facts)
    latest = max(fact.window[1] for fact in facts)
    by_station: dict = {}
    for fact in facts:
        by_station.setdefault(fact.station.id, []).append(fact)
    pauses = (
        PauseInterval.objects.filter(
            session__station_id__in=by_station,
            started_at__lt=latest,
        )
        .filter(Q(ended_at__gt=earliest) | Q(ended_at__isnull=True))
        .select_related("reason", "session")
    )
    scope = facts[0].scope
    if scope is not None and scope.active:
        pauses = scope.filter_pauses(pauses)
    buckets: dict[str, dict] = {}
    for pause in pauses:
        for fact in by_station.get(pause.session.station_id, []):
            start, end = fact.window
            pause_end = pause.ended_at or as_of
            begin = max(pause.started_at, start)
            finish = min(pause_end, end, as_of)
            if finish <= begin:
                continue
            delta = finish - begin
            seconds = delta.days * 86400 + delta.seconds
            if seconds <= 0:
                continue
            reason = pause.reason
            key = "" if reason is None else str(reason.id)
            slot = buckets.setdefault(key, {
                "id": None if reason is None else str(reason.id),
                "name": _NO_REASON if reason is None else reason.name,
                "value": 0,
            })
            slot["value"] += seconds
    return list(buckets.values())


def _named(amounts: dict[str, int]) -> list[dict]:
    ids = [key for key in amounts if key]
    found = {}
    if ids:
        found = {
            str(row.id): row.name
            for row in ReasonCode.objects.filter(pk__in=ids).only("id", "name")
        }
    rows = []
    for key, amount in amounts.items():
        if amount <= 0:
            continue
        if not key:
            rows.append({"id": None, "name": _NO_REASON, "value": amount})
        else:
            rows.append({
                "id": key,
                "name": found.get(key, _NO_REASON),
                "value": amount,
            })
    return rows


def _event_sort(row):
    processed = (
        row["event_type"] == EventType.QUANTITY_RECORDED
        and row["quantity_category"] == QuantityCategory.PROCESSED
    )
    return (row["occurred_at"], 0 if processed else 1, row["id"])


def _kind(row) -> str:
    if (row["event_type"] == EventType.QUANTITY_RECORDED
            and row["quantity_category"] == QuantityCategory.PROCESSED):
        return "PROCESSED"
    return row["quantity_category"]
