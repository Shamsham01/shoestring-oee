"""Availability, Performance, Quality, OEE, and ETA.

Nothing in this module imports Django. Planned production time is an input from
the calendar read model: this module does not invent it from job duration.
A missing input is not-available, with a reason code. It is not 0 and it is not 1.

Operating time is planned production time minus verified losses. A pause counts
as a loss only when ``verified`` is true and the time lies inside planned
production. ``planned_reason`` is ignored. An operator's choice of a planned
reason does not shrink planned time and does not, by itself, remove time.
Overlapping pauses are one interval (their union). Unverified pauses are
reported separately and do not reduce operating time.

Performance uses processed quantity times the approved standard version
effective at that instant. A Target Learning rolling value is not a standard.
Quality is ``FPY_V1`` from ``engines.quality``. OEE is the product of the three
factors, and only when each one is available. The two ETAs are separate
results. Neither is an OEE figure.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from fractions import Fraction

from engines.quality import (
    GOOD_BY_DEFAULT_VERSION,
    Counts,
    account,
    account_good_by_default,
    order_fulfillment_quantity,
)

DEFINITION = "OEE_V1"
QUALITY_DEFINITION = "FPY_V1"

NO_PLANNED_PRODUCTION_TIME = "no_planned_production_time"
CALENDAR_CONFLICT = "calendar_conflict"
NO_APPROVED_STANDARD = "no_approved_standard"
NO_OPERATING_TIME = "no_operating_time"
NO_PROCESSED_QUANTITY = "no_processed_quantity"
REWORK_OUTCOME_PENDING = "rework_outcome_pending"
QUALITY_INVALID = "quality_invalid"
LEARNING = "learning"
NO_OUTPUT = "no_output"
NO_PRODUCTIVE_TIME = "no_productive_time"

_BLOCKING_QUALITY = frozenset({
    "dispositions_exceed_processed",
    "rework_outcomes_exceed_rework_required",
})
_OK = "ok"
_MISSING = "missing"
_CONFLICT = "conflict"


@dataclass(frozen=True)
class Span:
    start: datetime
    end: datetime


@dataclass(frozen=True)
class Pause:
    """One recorded pause. ``planned_reason`` does not change the calculation."""

    start: datetime
    end: datetime
    verified: bool
    planned_reason: bool = False


@dataclass(frozen=True)
class Output:
    occurred_at: datetime
    product_id: str
    operation_id: str
    quantity: int
    cell_id: str | None = None
    staffing: str | None = None


@dataclass(frozen=True)
class Standard:
    version_id: str
    product_id: str
    operation_id: str
    cycle_milliseconds: int
    effective_from: datetime
    cell_id: str | None = None
    staffing: str | None = None


@dataclass(frozen=True)
class Remaining:
    product_id: str
    operation_id: str
    quantity: int
    cell_id: str | None = None
    staffing: str | None = None


@dataclass(frozen=True)
class Scope:
    """One workstation period or one job run. The same functions serve both."""

    calendar_status: str
    planned_production: tuple[Span, ...]
    bounds: Span
    pauses: tuple[Pause, ...]
    outputs: tuple[Output, ...]
    standards: tuple[Standard, ...]
    quality: Counts
    session_spans: tuple[Span, ...]
    done: int
    planned_quantity: int
    remaining: tuple[Remaining, ...]
    as_of: datetime
    future_planned: tuple[Span, ...]
    rolling_cycle_milliseconds: int | None = None
    quality_definition: str = QUALITY_DEFINITION


@dataclass(frozen=True)
class Factor:
    available: bool
    value: Fraction | None
    reason: str | None
    planned_seconds: int | None = None
    operating_seconds: int | None = None
    verified_loss_seconds: int = 0
    unverified_downtime_seconds: int = 0
    ideal_milliseconds: int | None = None
    standard_version_ids: tuple[str, ...] = ()
    coverage_numerator: int | None = None
    coverage_denominator: int | None = None
    final_yield: Fraction | None = None
    detail: str | None = None


@dataclass(frozen=True)
class Estimate:
    name: str
    available: bool
    reason: str | None
    finish_at: datetime | None
    remaining_productive_seconds: int | None
    assumes_no_further_downtime: bool


@dataclass(frozen=True)
class Progress:
    done: int
    planned: int

    @property
    def remaining(self) -> int:
        return max(0, self.planned - self.done)


@dataclass(frozen=True)
class Result:
    calendar_status: str
    availability: Factor
    performance: Factor
    quality: Factor
    oee: Factor
    unverified_downtime_seconds: int
    eta_at_standard: Estimate
    eta_at_current_pace: Estimate
    progress: Progress
    quality_definition: str = QUALITY_DEFINITION


def availability(calendar_status: str, planned: tuple[Span, ...], pauses: tuple[Pause, ...],
                 bounds: Span) -> Factor:
    """Operating time over planned production time.

    Planned spans are trusted as the calendar's planned production. This
    function does not shrink them when a pause carries a planned reason.
    """

    unverified = _overlap_seconds(_open(pauses, verified=False), (bounds,))
    if calendar_status == _CONFLICT:
        return _unavailable(CALENDAR_CONFLICT, unverified_downtime_seconds=unverified)
    if calendar_status != _OK:
        return _unavailable(
            NO_PLANNED_PRODUCTION_TIME, unverified_downtime_seconds=unverified)
    inside = _clip_spans(planned, (bounds,))
    planned_seconds = _seconds(inside)
    if planned_seconds <= 0:
        return _unavailable(
            NO_PLANNED_PRODUCTION_TIME, unverified_downtime_seconds=unverified)
    verified_loss = _overlap_seconds(_open(pauses, verified=True), inside)
    verified_loss = min(verified_loss, planned_seconds)
    operating = planned_seconds - verified_loss
    return Factor(
        available=True,
        value=Fraction(operating, planned_seconds),
        reason=None,
        planned_seconds=planned_seconds,
        operating_seconds=operating,
        verified_loss_seconds=verified_loss,
        unverified_downtime_seconds=unverified,
    )


def performance(operating: Factor, outputs: tuple[Output, ...], standards: tuple[Standard, ...],
                rolling_cycle_milliseconds: int | None = None) -> Factor:
    """Ideal time over operating time.

    ``rolling_cycle_milliseconds`` is accepted so a caller can show that a
    Target Learning value was in hand. It is never read. With no processed
    quantity there is nothing to put a standard against, so the factor is
    not-available rather than 0.
    """

    # Kept on the signature so callers can pass a rolling value and see it ignored.
    _ = rolling_cycle_milliseconds
    if not operating.available or operating.operating_seconds is None:
        return _unavailable(operating.reason or NO_OPERATING_TIME)
    if operating.operating_seconds <= 0:
        return _unavailable(NO_OPERATING_TIME)
    total = 0
    covered = 0
    ideal_ms = 0
    version_ids: list[str] = []
    missing = False
    for output in outputs:
        if output.quantity <= 0:
            continue
        total += output.quantity
        version = resolve_standard(standards, output.product_id, output.operation_id,
                                   output.occurred_at, output.cell_id, output.staffing)
        if version is None:
            missing = True
            continue
        covered += output.quantity
        ideal_ms += output.quantity * version.cycle_milliseconds
        if version.version_id not in version_ids:
            version_ids.append(version.version_id)
    if total == 0:
        return _unavailable(NO_PROCESSED_QUANTITY)
    if missing:
        return Factor(
            available=False,
            value=None,
            reason=NO_APPROVED_STANDARD,
            operating_seconds=operating.operating_seconds,
            ideal_milliseconds=None,
            standard_version_ids=tuple(version_ids),
            coverage_numerator=covered,
            coverage_denominator=total,
        )
    return Factor(
        available=True,
        value=Fraction(ideal_ms, operating.operating_seconds * 1000),
        reason=None,
        operating_seconds=operating.operating_seconds,
        ideal_milliseconds=ideal_ms,
        standard_version_ids=tuple(version_ids),
        coverage_numerator=covered,
        coverage_denominator=total,
    )


def quality_factor(counts: Counts, *, quality_definition: str = QUALITY_DEFINITION) -> Factor:
    """First-pass good over processed for the job's quality policy.

    Open rework does not hide the factor: a unit that required rework is already
    not first-pass good. ``no_processed_quantity`` is only used when processed
    quantity is genuinely zero or missing.
    """

    if quality_definition == GOOD_BY_DEFAULT_VERSION:
        reported = account_good_by_default(counts)
    else:
        reported = account(counts)
    if any(flag in _BLOCKING_QUALITY for flag in reported["flags"]):
        return _unavailable(QUALITY_INVALID)
    ratio = reported["first_pass_yield"]
    if ratio is None:
        return _unavailable(_missing_yield_reason(reported))
    final = reported["final_yield"]
    final_yield = None if final is None else Fraction(final["numerator"], final["denominator"])
    return Factor(
        available=True,
        value=Fraction(ratio["numerator"], ratio["denominator"]),
        reason=None,
        final_yield=final_yield,
    )


def official_oee(availability_factor: Factor, performance_factor: Factor,
                 quality: Factor) -> Factor:
    """The product of the three factors, only when each one is available."""

    factors = (availability_factor, performance_factor, quality)
    if any(not factor.available or factor.value is None for factor in factors):
        missing = next(
            (factor for factor in factors if not factor.available and factor.reason), None)
        if missing is None:
            return _unavailable(NO_OPERATING_TIME)
        return _unavailable(missing.reason, detail=missing.detail)
    value = Fraction(1)
    for factor in factors:
        value *= factor.value
    return Factor(available=True, value=value, reason=None)


def rollup(results: tuple[Result, ...], qualities: tuple[Counts, ...]) -> Result:
    """Combine workstation results by summing the engine's own inputs.

    A factor that is not available on any result stays not available, with that
    reason. Percentages are not averaged. Quality calls ``quality_factor`` on
    the summed counts. OEE calls ``official_oee``.
    """

    if len(results) != len(qualities):
        raise ValueError("Each result needs the quality counts it was built from.")
    avail = _rollup_availability(tuple(result.availability for result in results))
    perf = _rollup_performance(tuple(result.performance for result in results))
    quality_definition = _rollup_quality_definition(results)
    qual = _rollup_quality(
        tuple(result.quality for result in results), qualities, quality_definition)
    if any(result.calendar_status == _CONFLICT for result in results):
        calendar_status = _CONFLICT
    elif results and all(result.calendar_status == _OK for result in results):
        calendar_status = _OK
    else:
        calendar_status = _MISSING
    done = sum(result.progress.done for result in results)
    planned = sum(result.progress.planned for result in results)
    return Result(
        calendar_status=calendar_status,
        availability=avail,
        performance=perf,
        quality=qual,
        oee=official_oee(avail, perf, qual),
        unverified_downtime_seconds=sum(
            result.unverified_downtime_seconds for result in results),
        eta_at_standard=Estimate("eta_at_standard", False, None, None, None, False),
        eta_at_current_pace=Estimate(
            "eta_at_current_pace", False, None, None, None, True),
        progress=Progress(done=done, planned=planned),
        quality_definition=quality_definition,
    )


def _rollup_quality_definition(results: tuple[Result, ...]) -> str:
    versions = {result.quality_definition for result in results}
    if len(versions) == 1:
        return versions.pop()
    return QUALITY_DEFINITION


def _rollup_availability(factors: tuple[Factor, ...]) -> Factor:
    if not factors:
        return _unavailable(NO_PLANNED_PRODUCTION_TIME)
    missing = [factor for factor in factors if not factor.available or factor.value is None]
    unverified = sum(factor.unverified_downtime_seconds for factor in factors)
    if missing:
        return _unavailable(missing[0].reason or NO_PLANNED_PRODUCTION_TIME,
                            unverified_downtime_seconds=unverified)
    planned = sum(factor.planned_seconds or 0 for factor in factors)
    operating = sum(factor.operating_seconds or 0 for factor in factors)
    verified = sum(factor.verified_loss_seconds for factor in factors)
    if planned <= 0:
        return _unavailable(NO_PLANNED_PRODUCTION_TIME, unverified_downtime_seconds=unverified)
    return Factor(
        available=True,
        value=Fraction(operating, planned),
        reason=None,
        planned_seconds=planned,
        operating_seconds=operating,
        verified_loss_seconds=verified,
        unverified_downtime_seconds=unverified,
    )


def _rollup_performance(factors: tuple[Factor, ...]) -> Factor:
    if not factors:
        return _unavailable(NO_PROCESSED_QUANTITY)
    missing = [factor for factor in factors if not factor.available or factor.value is None]
    if missing:
        return _unavailable(missing[0].reason or NO_APPROVED_STANDARD)
    ideal = 0
    operating = 0
    covered = 0
    total = 0
    versions: list[str] = []
    for factor in factors:
        ideal += factor.ideal_milliseconds or 0
        operating += factor.operating_seconds or 0
        covered += factor.coverage_numerator or 0
        total += factor.coverage_denominator or 0
        for version_id in factor.standard_version_ids:
            if version_id not in versions:
                versions.append(version_id)
    if operating <= 0:
        return _unavailable(NO_OPERATING_TIME)
    if total <= 0:
        return _unavailable(NO_PROCESSED_QUANTITY)
    return Factor(
        available=True,
        value=Fraction(ideal, operating * 1000),
        reason=None,
        operating_seconds=operating,
        ideal_milliseconds=ideal,
        standard_version_ids=tuple(versions),
        coverage_numerator=covered,
        coverage_denominator=total,
    )


def _rollup_quality(
        factors: tuple[Factor, ...], qualities: tuple[Counts, ...],
        quality_definition: str) -> Factor:
    if not factors:
        return _unavailable(NO_PROCESSED_QUANTITY)
    missing = [factor for factor in factors if not factor.available or factor.value is None]
    if missing:
        return _unavailable(
            missing[0].reason or QUALITY_INVALID, detail=missing[0].detail)
    return quality_factor(
        _sum_counts(qualities), quality_definition=quality_definition)


def _sum_counts(rows: tuple[Counts, ...]) -> Counts:
    return Counts(
        processed=sum(row.processed for row in rows),
        first_pass_good=sum(row.first_pass_good for row in rows),
        rework_required=sum(row.rework_required for row in rows),
        first_pass_scrap=sum(row.first_pass_scrap for row in rows),
        rework_accepted=sum(row.rework_accepted for row in rows),
        rework_scrap=sum(row.rework_scrap for row in rows),
    )


def resolve_standard(standards: tuple[Standard, ...], product_id: str, operation_id: str,
                     at: datetime, cell_id: str | None, staffing: str | None) -> Standard | None:
    """The approved version in force at ``at`` for this product and operation.

    A later version does not apply before its ``effective_from``. A version for
    a different cell is not a fallback. A rolling average is not consulted here.

    The staffing arrangement is derived from who is signed in, so it only
    narrows the choice among approved versions and never hides one. A handover,
    a second person claiming the same shift, or an extra body on the job changes
    the label without un-learning the target: the matching version wins and the
    newest approved version is used when no version has that label.
    """

    candidates = [
        row for row in standards
        if row.product_id == product_id
        and row.operation_id == operation_id
        and row.cycle_milliseconds > 0
        and row.effective_from <= at
    ]
    candidates = _narrow(candidates, cell_id, "cell_id")
    candidates = _prefer_staffing(candidates, staffing)
    if not candidates:
        return None
    return max(candidates, key=lambda row: (row.effective_from, row.version_id))


def eta_at_standard(as_of: datetime, remaining: tuple[Remaining, ...],
                    standards: tuple[Standard, ...],
                    future_planned: tuple[Span, ...], *,
                    productive_seconds: int = 0,
                    ideal_milliseconds: int | None = None) -> Estimate:
    """When the standard baseline finishes the planned quantity.

    ``remaining_productive_seconds`` is the standard budget left on the full
    plan: total approved standard time for done plus remaining quantity, minus
    net productive time so far (the same productive elapsed the pace lane uses).
    It may be negative when that budget is already spent. The finish is
    ``as_of`` plus that remainder on the wall clock, or projected across
    ``future_planned`` spans when the remainder is positive. Absent with reason
    ``learning`` when any remaining quantity lacks an approved standard, or
    when output exists but ideal standard time is not available.
    """

    pending = tuple(row for row in remaining if row.quantity > 0)
    if not pending:
        return Estimate("eta_at_standard", True, None, as_of, 0, False)
    remaining_need_ms = 0
    for row in pending:
        version = resolve_standard(
            standards, row.product_id, row.operation_id, as_of, row.cell_id, row.staffing)
        if version is None:
            return Estimate("eta_at_standard", False, LEARNING, None, None, False)
        remaining_need_ms += row.quantity * version.cycle_milliseconds
    if ideal_milliseconds is not None:
        total_standard_ms = ideal_milliseconds + remaining_need_ms
    elif productive_seconds > 0:
        return Estimate("eta_at_standard", False, LEARNING, None, None, False)
    else:
        total_standard_ms = remaining_need_ms
    need_ms = total_standard_ms - productive_seconds * 1000
    remaining_productive_seconds = need_ms // 1000
    if need_ms <= 0:
        finish = as_of + timedelta(milliseconds=need_ms)
    else:
        finish = _project(as_of, need_ms, future_planned)
        if finish is None:
            finish = as_of + timedelta(milliseconds=need_ms)
        if finish is None:
            return Estimate(
                "eta_at_standard", False, NO_PLANNED_PRODUCTION_TIME, None, None, False)
    return Estimate(
        "eta_at_standard", True, None, finish, remaining_productive_seconds, False)


def eta_at_current_pace(as_of: datetime, remaining_quantity: int, done: int,
                        productive_seconds: int,
                        future_planned: tuple[Span, ...] = ()) -> Estimate:
    """Remaining quantity at the run's average rate. Downtime is already out.

    When ``future_planned`` spans cover the remaining run, the finish is
    projected onto that calendar the same way as ``eta_at_standard``. When they
    do not, or none are supplied, the finish is ``as_of`` plus productive wall
    time. Absent when nothing has been produced.
    """

    if done <= 0:
        return Estimate("eta_at_current_pace", False, NO_OUTPUT, None, None, True)
    if productive_seconds <= 0:
        return Estimate("eta_at_current_pace", False, NO_PRODUCTIVE_TIME, None, None, True)
    remaining_ms = remaining_quantity * productive_seconds * 1000 // done
    if future_planned:
        finish = _project(as_of, remaining_ms, future_planned)
        if finish is None:
            finish = as_of + timedelta(milliseconds=remaining_ms)
    else:
        finish = as_of + timedelta(milliseconds=remaining_ms)
    return Estimate(
        "eta_at_current_pace", True, None, finish, remaining_ms // 1000, True)


def productive_seconds(session_spans: tuple[Span, ...], pauses: tuple[Pause, ...]) -> int:
    """Session time with every recorded pause removed once (the union)."""

    elapsed = _seconds(session_spans)
    paused = _overlap_seconds(_open(pauses, verified=None), session_spans)
    return max(0, elapsed - paused)


def evaluate(scope: Scope) -> Result:
    """One OEE result and two ETAs for a period or a job run."""

    avail = availability(
        scope.calendar_status, scope.planned_production, scope.pauses, scope.bounds)
    perf = performance(
        avail, scope.outputs, scope.standards, scope.rolling_cycle_milliseconds)
    qual = quality_factor(scope.quality, quality_definition=scope.quality_definition)
    oee = official_oee(avail, perf, qual)
    pace_seconds = productive_seconds(scope.session_spans, scope.pauses)
    fulfillment_good = order_fulfillment_quantity(
        scope.quality, quality_definition=scope.quality_definition)
    remaining_good = max(0, scope.planned_quantity - fulfillment_good)
    return Result(
        calendar_status=scope.calendar_status if scope.calendar_status in {
            _OK, _MISSING, _CONFLICT} else _MISSING,
        availability=avail,
        performance=perf,
        quality=qual,
        oee=oee,
        unverified_downtime_seconds=avail.unverified_downtime_seconds,
        eta_at_standard=eta_at_standard(
            scope.as_of, scope.remaining, scope.standards, scope.future_planned,
            productive_seconds=pace_seconds,
            ideal_milliseconds=perf.ideal_milliseconds if perf.available else None),
        eta_at_current_pace=eta_at_current_pace(
            scope.as_of, remaining_good, fulfillment_good, pace_seconds, scope.future_planned),
        progress=Progress(done=fulfillment_good, planned=scope.planned_quantity),
        quality_definition=scope.quality_definition,
    )


def to_public_dict(result: Result) -> dict:
    """JSON-ready numbers. Not-available factors have null numerators, not 0 or 1."""

    return {
        "definition": DEFINITION,
        "calendar_status": result.calendar_status,
        "availability": _factor_dict(result.availability, minutes=(
            "planned_seconds", "operating_seconds")),
        "performance": _performance_dict(result.performance),
        "quality": _quality_dict(result.quality, definition=result.quality_definition),
        "oee": _ratio_dict(result.oee),
        "unverified_downtime_seconds": result.unverified_downtime_seconds,
        "unverified_downtime_minutes": result.unverified_downtime_seconds // 60,
        "eta_at_standard": _estimate_dict(result.eta_at_standard),
        "eta_at_current_pace": _estimate_dict(result.eta_at_current_pace),
        "progress": {
            "done": result.progress.done,
            "planned": result.progress.planned,
            "remaining": result.progress.remaining,
        },
    }


def _missing_yield_reason(reported: dict) -> str:
    """Why first-pass yield was withheld.

    A missing yield with units already processed is never ``no_processed_quantity``.
    Open rework keeps its own reason if some other edge still withholds the ratio.
    """

    processed = reported.get("processed")
    if not isinstance(processed, int) or isinstance(processed, bool) or processed <= 0:
        return NO_PROCESSED_QUANTITY
    if "rework_outcome_pending" in reported["flags"]:
        return REWORK_OUTCOME_PENDING
    return QUALITY_INVALID


def _unavailable(reason: str, unverified_downtime_seconds: int = 0,
                 detail: str | None = None) -> Factor:
    return Factor(
        available=False, value=None, reason=reason,
        unverified_downtime_seconds=unverified_downtime_seconds,
        detail=detail)


def _narrow(candidates: list[Standard], wanted: str | None, field: str) -> list[Standard]:
    if wanted is None:
        return [row for row in candidates if getattr(row, field) is None]
    specific = [row for row in candidates if getattr(row, field) == wanted]
    if specific:
        return specific
    return [row for row in candidates if getattr(row, field) is None]


def _prefer_staffing(candidates: list[Standard], staffing: str | None) -> list[Standard]:
    """Prefer the version approved for this staffing label, then keep the rest.

    Staffing is a label on who happened to be signed in, not part of the target's
    identity. Filtering it away would turn an approved target into Learning Mode
    the moment the crew changes, so an unmatched label falls back to the other
    approved versions for the same product, operation, and cell.
    """

    if staffing is None:
        unlabelled = [row for row in candidates if row.staffing is None]
        return unlabelled or candidates
    specific = [row for row in candidates if row.staffing == staffing]
    return specific or candidates


def _open(
    pauses: tuple[Pause, ...], verified: bool | None,
) -> tuple[tuple[datetime, datetime], ...]:
    spans = []
    for pause in pauses:
        if verified is not None and pause.verified is not verified:
            continue
        if pause.end > pause.start:
            spans.append((pause.start, pause.end))
    return tuple(spans)


def _clip_spans(spans, windows) -> tuple[tuple[datetime, datetime], ...]:
    pieces = []
    for span in spans:
        start, end = _ends(span)
        for window in windows:
            w0, w1 = _ends(window)
            clipped_start = max(start, w0)
            clipped_end = min(end, w1)
            if clipped_end > clipped_start:
                pieces.append((clipped_start, clipped_end))
    return tuple(_merge(pieces))


def _overlap_seconds(spans, windows) -> int:
    return _seconds(_clip_spans(spans, windows))


def _seconds(spans) -> int:
    return sum(_duration_seconds(start, end) for start, end in _merge(_pairs(spans)))


def _pairs(spans):
    return [_ends(span) for span in spans]


def _ends(span) -> tuple[datetime, datetime]:
    if isinstance(span, tuple):
        return span
    return span.start, span.end


def _merge(pieces: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    ordered = [(start, end) for start, end in pieces if end > start]
    ordered.sort()
    if not ordered:
        return []
    merged = [ordered[0]]
    for start, end in ordered[1:]:
        last_start, last_end = merged[-1]
        if start <= last_end:
            if end > last_end:
                merged[-1] = (last_start, end)
        else:
            merged.append((start, end))
    return merged


def _duration_seconds(start: datetime, end: datetime) -> int:
    delta = end - start
    if delta.total_seconds() <= 0:
        return 0
    return delta.days * 86400 + delta.seconds


def _project(as_of: datetime, need_ms: int, spans: tuple[Span, ...]) -> datetime | None:
    if need_ms <= 0:
        return as_of
    remaining = need_ms
    cursor = as_of
    for span in sorted(spans, key=lambda row: row.start):
        if span.end <= cursor:
            continue
        begin = max(span.start, cursor)
        room = _duration_ms(begin, span.end)
        if room <= 0:
            cursor = span.end
            continue
        if room >= remaining:
            return begin + timedelta(milliseconds=remaining)
        remaining -= room
        cursor = span.end
    return None


def _duration_ms(start: datetime, end: datetime) -> int:
    delta = end - start
    if delta.total_seconds() <= 0:
        return 0
    return (delta.days * 86400 + delta.seconds) * 1000 + delta.microseconds // 1000


def _ratio_dict(factor: Factor) -> dict:
    if not factor.available or factor.value is None:
        body = {
            "available": False, "numerator": None, "denominator": None, "reason": factor.reason}
    else:
        body = {
            "available": True,
            "numerator": factor.value.numerator,
            "denominator": factor.value.denominator,
            "reason": None,
        }
    if factor.detail:
        body["detail"] = factor.detail
    return body


def _minutes(seconds: int | None) -> int | None:
    if seconds is None:
        return None
    return seconds // 60


def _factor_dict(factor: Factor, minutes: tuple[str, str]) -> dict:
    body = _ratio_dict(factor)
    planned_name, operating_name = minutes
    body["planned_minutes"] = _minutes(getattr(factor, planned_name))
    body["operating_minutes"] = _minutes(getattr(factor, operating_name))
    body["verified_loss_minutes"] = (
        None if not factor.available else factor.verified_loss_seconds // 60)
    return body


def _performance_dict(factor: Factor) -> dict:
    body = _ratio_dict(factor)
    body["operating_minutes"] = _minutes(factor.operating_seconds if factor.available else None)
    body["ideal_minutes"] = (
        None if factor.ideal_milliseconds is None or not factor.available
        else factor.ideal_milliseconds // 60_000)
    body["standard_version_ids"] = list(factor.standard_version_ids)
    if factor.coverage_denominator is None:
        body["coverage"] = None
    else:
        body["coverage"] = {
            "numerator": factor.coverage_numerator,
            "denominator": factor.coverage_denominator,
        }
    return body


def _quality_dict(factor: Factor, *, definition: str = QUALITY_DEFINITION) -> dict:
    body = _ratio_dict(factor)
    body["definition"] = definition
    if factor.final_yield is None:
        body["final_yield"] = None
    else:
        body["final_yield"] = {
            "numerator": factor.final_yield.numerator,
            "denominator": factor.final_yield.denominator,
        }
    return body


def _estimate_dict(estimate: Estimate) -> dict:
    return {
        "available": estimate.available,
        "reason": estimate.reason,
        "finish_at": None if estimate.finish_at is None else estimate.finish_at.isoformat(),
        "remaining_productive_seconds": estimate.remaining_productive_seconds,
        "assumes_no_further_downtime": estimate.assumes_no_further_downtime,
    }
