"""Declare the reasons for idle time at a workstation (IDLE_REASON_SET).

Idle time is planned production with no production session. It is derived, not
stored. This command stores who said what happened, for one or more parts of
idle time, so one gap can be split across several reasons. A declaration does
not change Availability: idle time above the threshold is a loss with or
without a reason.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.calendar.services import CalendarError, planned_time
from apps.core.errors import ApiError
from apps.events.models import EventType, ProductionEvent
from apps.events.services import IdempotencyConflict, record_event
from apps.jobs.actor import SESSION_LOGIN
from apps.jobs.models import GapDeclaration, ProductionSession
from apps.jobs.services import (
    _check_key,
    _invalid,
    _request_fingerprint,
    _require_actor,
    _require_production,
    _uuid,
)
from apps.masterdata.models import ReasonCode, Station
from apps.oee.idle import PLANNED_KINDS, merge, subtract

MAX_PARTS = 12


def declare_idle_reasons(*, actor, idempotency_key: str, station_id, parts, now=None) -> dict:
    _require_actor(actor)
    _require_production(actor)
    key = _check_key(idempotency_key)
    station_id = _uuid(station_id, "workstation")
    parsed = _parts(parts)
    fingerprint = _request_fingerprint("idle_reason", actor, {
        "station_id": str(station_id),
        "parts": [[s.isoformat(), e.isoformat(), str(r)] for s, e, r in parsed],
    })
    replay = _replay(key, fingerprint)
    if replay is not None:
        return replay
    moment = now or timezone.now()
    operator_only = (actor.has_role("operator")
                     and not actor.has_role("supervisor", "administrator"))
    with transaction.atomic():
        station = (Station.objects.select_for_update().select_related("site")
                   .filter(pk=station_id, is_active=True).first())
        if station is None:
            raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                           details={"field": "workstation"})
        reasons = {row.pk: row for row in ReasonCode.objects.filter(
            pk__in={r for _s, _e, r in parsed}, is_active=True)}
        for _s, end, reason_id in parsed:
            reason = reasons.get(reason_id)
            if reason is None:
                raise ApiError("Unknown reason.", code="not_found", status_code=404,
                               details={"field": "reason"})
            if reason.kind != ReasonCode.Kind.PAUSE or not reason.classification:
                raise ApiError("That is not a downtime reason.", code="reason_not_permitted",
                               status_code=403, details={"field": "reason"})
            if reason.site_id != station.site_id:
                raise ApiError("The reason is not at this workstation's site.",
                               code="site_mismatch", status_code=409,
                               details={"field": "reason"})
            if operator_only and not reason.operator_selectable:
                raise ApiError("That reason is not available to operators.",
                               code="reason_not_permitted", status_code=403,
                               details={"field": "reason"})
            if end > moment:
                raise _invalid("A part ends in the future.", field="parts")
        _require_idle(station, parsed, moment)
        low, high = parsed[0][0], max(e for _s, e, _r in parsed)
        if GapDeclaration.objects.filter(station=station, started_at__lt=high,
                                         ended_at__gt=low).filter(
                _overlap_q(parsed)).exists():
            raise ApiError("A reason is already declared for part of that time.",
                           code="already_declared", status_code=409,
                           details={"field": "parts"})
        payload = {
            "actor_method": SESSION_LOGIN,
            "command_fingerprint": fingerprint,
            "parts": [{"start": s.isoformat(), "end": e.isoformat(), "reason_id": str(r)}
                      for s, e, r in parsed],
        }
        source = "OPERATOR_UI" if operator_only else "SUPERVISOR_UI"
        result = record_event(
            idempotency_key=key, id=uuid.uuid4(), event_type=EventType.IDLE_REASON_SET,
            occurred_at=moment, source=source, site_id=station.site_id,
            station_id=station.id, recorded_by=actor.user, payload=payload,
            command_id=uuid.uuid4(), command_index=1)
        event = result.event
        rows = [GapDeclaration.objects.create(
            station=station, started_at=s, ended_at=e, reason=reasons[r],
            classification=reasons[r].classification, event=event,
            declared_by=actor.user, declared_at=moment) for s, e, r in parsed]
    return _body(event, rows, created=True)


def _parts(parts):
    if not isinstance(parts, list) or not parts:
        raise _invalid("Send at least one part.", field="parts")
    if len(parts) > MAX_PARTS:
        raise _invalid(f"Send at most {MAX_PARTS} parts.", field="parts")
    parsed = []
    for part in parts:
        if not isinstance(part, dict):
            raise _invalid("Each part is an object with start, end and reason.", field="parts")
        start = _time(part.get("start"))
        end = _time(part.get("end"))
        if end <= start:
            raise _invalid("A part must end after it starts.", field="parts")
        parsed.append((start, end, _uuid(part.get("reason"), "reason")))
    parsed.sort(key=lambda row: row[0])
    for left, right in zip(parsed, parsed[1:], strict=False):
        if right[0] < left[1]:
            raise _invalid("Parts must not overlap.", field="parts")
    return parsed


def _time(value):
    moment = value if isinstance(value, datetime) else parse_datetime(str(value or ""))
    if moment is None or moment.tzinfo is None:
        raise _invalid("start and end must be timezone-aware times.", field="parts")
    return moment


def _require_idle(station, parsed, moment):
    low = parsed[0][0]
    high = max(e for _s, e, _r in parsed)
    try:
        calendar = planned_time(workstation=station, start=low, end=high)
    except CalendarError:
        calendar = {"status": "missing"}
    if calendar["status"] != "ok":
        raise ApiError("There is no planned production for that time.",
                       code="not_idle", status_code=409, details={"field": "parts"})
    planned = [(parse_datetime(row["start"]), parse_datetime(row["end"]))
               for row in calendar["segments"] if row["kind"] in PLANNED_KINDS]
    sessions = [(row.started_at, row.ended_at or moment) for row in
                ProductionSession.objects.filter(station=station, started_at__lt=high)
                .filter(Q(ended_at__isnull=True) | Q(ended_at__gt=low))]
    idle = subtract(planned, sessions)
    outside = subtract([(s, e) for s, e, _r in parsed], idle)
    if outside:
        raise ApiError("Part of that time is not idle planned production.",
                       code="not_idle", status_code=409, details={"field": "parts"})
    return merge(idle)


def _overlap_q(parsed):
    query = Q()
    for start, end, _r in parsed:
        query |= Q(started_at__lt=end, ended_at__gt=start)
    return query


def _replay(key, fingerprint):
    event = ProductionEvent.objects.filter(idempotency_key=key).first()
    if event is None:
        return None
    if (event.event_type != EventType.IDLE_REASON_SET
            or (event.payload or {}).get("command_fingerprint") != fingerprint):
        raise IdempotencyConflict(details={"event_id": str(event.id)})
    rows = list(GapDeclaration.objects.filter(event=event).select_related("reason"))
    return _body(event, rows, created=False)


def declaration_payload(row) -> dict:
    return {
        "id": str(row.id),
        "start": row.started_at.isoformat().replace("+00:00", "Z"),
        "end": row.ended_at.isoformat().replace("+00:00", "Z"),
        "reason": {"id": str(row.reason_id), "code": row.reason.code,
                   "name": row.reason.name},
        "classification": row.classification,
        "declared_at": row.declared_at.isoformat(),
    }


def _body(event, rows, *, created):
    return {
        "created": created,
        "event_id": str(event.id),
        "workstation": str(event.station_id),
        "declarations": [declaration_payload(row) for row in rows],
    }
