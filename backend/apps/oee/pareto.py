"""Pareto series for the live overview.

Quality uses the same window charge as the OEE engine: a scrap or rework entry
is counted only for the units it actually closes inside the window. Downtime is
recorded pause time clipped to that window. Both are aggregated here so the
browser receives a short top-N list, not the underlying events.
"""

from __future__ import annotations

from django.db.models import Q

from apps.jobs.models import PauseInterval
from apps.masterdata.models import ReasonCode
from apps.oee.quality_history import quality_window, quantity_kind
from apps.oee.read_cache import read_scope
from engines.quality import WindowQuantity, window_reason_charges

TOP_N = 8
_OTHER = "Other"
_NO_REASON = "No reason recorded"


def build_paretos(facts, *, as_of, combined_quality=False) -> dict:
    with read_scope():
        return _paretos(facts, as_of=as_of, combined_quality=combined_quality)


def _paretos(facts, *, as_of, combined_quality) -> dict:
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
    # The same history the OEE window charge reads: one load serves both when
    # they share a window, and a bucket inside it costs no further query.
    history = quality_window(station_ids, start, end, scope)
    for _station, _job, charges in charged_quality_by_station_job(history):
        for key, amounts in charges.items():
            scrap[key] = scrap.get(key, 0) + amounts["scrap"]
            rework[key] = rework.get(key, 0) + amounts["rework"]


def charged_quality_by_station_job(history):
    """Allocate reasons exactly as the Pareto does but retain job and station identity."""

    pairs = history.station_job_pairs()
    job_ids = {job_id for job_id, _ in pairs}
    if not job_ids:
        return
    policies = history.policies(job_ids)
    by_job: dict = {}
    for event in history.events_for(job_ids):
        by_job.setdefault(event.job_id, []).append(event)
    for job_id, station_id in pairs:
        events = []
        for event in by_job.get(job_id, ()):
            in_window = history.start <= event.occurred_at < history.end
            if in_window and event.station_id != station_id:
                continue
            if not event.quantity:
                continue
            events.append(WindowQuantity(
                kind=quantity_kind(event),
                quantity=event.quantity,
                in_window=in_window,
                rework_completed=(
                    (event.payload or {}).get("quality_command") == "rework_completed"),
                reason_key="" if event.reason_id is None else str(event.reason_id),
            ))
        if events:
            charges = window_reason_charges(policies.get(job_id) or "", tuple(events))
            yield station_id, job_id, charges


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
