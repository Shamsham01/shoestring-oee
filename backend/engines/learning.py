"""Target Learning arithmetic.

A quantity confirmation closes one window. A session end does not. Productive
time already has pauses, identified rework, and resolved calendar gaps removed
before it reaches ``observations_from_window``. The same instant is not placed
in two observations: windows and slices are half-open.

This module does not resolve a standard, approve a standard, or calculate OEE
or Performance. A rolling value is a summary of observations. It is not a
performance figure.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal

ONE = "ONE"
TWO_OR_MORE = "TWO_OR_MORE"
UNSTAFFED = "UNSTAFFED"
WEIGHT = 1

EXCLUSION_FLAGS = frozenset({
    "outlier_fast",
    "outlier_slow",
    "contains_rework_time",
    "unassigned_downtime",
    "below_min_quantity",
    "multi_unit_entry",
    "mixed_staffing",
    "staffing_unknown",
    "uncertain_participation",
    "no_productive_time",
    "concurrent_jobs",
})


@dataclass(frozen=True)
class WorkSpan:
    start: datetime
    end: datetime
    station_id: str
    cell_id: str | None


@dataclass(frozen=True)
class Presence:
    start: datetime
    end: datetime | None
    operator_id: str
    uncertain: bool
    shift_id: str


@dataclass(frozen=True)
class Slice:
    start: datetime
    end: datetime
    station_id: str
    cell_id: str | None
    productive_seconds: int
    staffing: str
    operator_count: int
    participation_uncertain: bool


@dataclass(frozen=True)
class Window:
    quantity: int
    quantity_mode: str
    window_start: datetime
    window_end: datetime
    slices: tuple[Slice, ...]
    pause_spans: tuple[tuple[datetime, datetime], ...]
    rework_spans: tuple[tuple[datetime, datetime], ...]
    calendar_spans: tuple[tuple[datetime, datetime], ...]
    calendar_resolved: bool
    shift_ids: tuple[str, ...]
    concurrent_jobs: bool
    unclosed_rework: bool
    min_quantity: int
    unassigned_pause_seconds: int
    unassigned_fraction: Decimal


@dataclass(frozen=True)
class Draft:
    quantity: int
    weight: int
    productive_seconds: int
    excluded_pause_seconds: int
    excluded_rework_seconds: int
    excluded_calendar_seconds: int
    staffing: str
    operator_count: int
    station_id: str | None
    cell_id: str | None
    window_start: datetime
    window_end: datetime
    flags: tuple[str, ...]
    valid: bool
    cycle_milliseconds: int | None


def seconds_between(start: datetime, end: datetime) -> int:
    if end <= start:
        return 0
    return int((end - start).total_seconds())


def subtract_spans(base, cuts):
    """Remove ``cuts`` from ``base``. Both are half-open ``(start, end)`` pairs."""
    remaining = [(start, end) for start, end in base if end > start]
    for cut_start, cut_end in cuts:
        if cut_end <= cut_start:
            continue
        nxt = []
        for start, end in remaining:
            if cut_end <= start or cut_start >= end:
                nxt.append((start, end))
                continue
            if cut_start > start:
                nxt.append((start, cut_start))
            if cut_end < end:
                nxt.append((cut_end, end))
        remaining = nxt
    return remaining


def intersect_spans(left, right):
    result = []
    for start, end in left:
        for other_start, other_end in right:
            clipped_start = max(start, other_start)
            clipped_end = min(end, other_end)
            if clipped_end > clipped_start:
                result.append((clipped_start, clipped_end))
    return result


def overlap_seconds(spans, start: datetime, end: datetime) -> int:
    total = 0
    for span_start, span_end in spans:
        clipped_start = max(span_start, start)
        clipped_end = min(span_end, end)
        total += seconds_between(clipped_start, clipped_end)
    return total


def subtract_work(spans: list[WorkSpan], cuts) -> list[WorkSpan]:
    kept = []
    for span in spans:
        for start, end in subtract_spans([(span.start, span.end)], cuts):
            kept.append(WorkSpan(start, end, span.station_id, span.cell_id))
    return kept


def partition_staffing(spans: list[WorkSpan], presence: list[Presence],
                       window_end: datetime) -> list[Slice]:
    """Split productive spans where the staffing arrangement changes.

    Two or more operators are one arrangement. Exact head count above one is
    not a separate key.
    """
    pieces: list[Slice] = []
    for span in spans:
        if span.end <= span.start:
            continue
        bounds = {span.start, span.end}
        for person in presence:
            person_end = person.end or window_end
            if person.start < span.end and person_end > span.start:
                if span.start < person.start < span.end:
                    bounds.add(person.start)
                if span.start < person_end < span.end:
                    bounds.add(person_end)
        ordered = sorted(bounds)
        for left, right in zip(ordered, ordered[1:], strict=False):
            operators = []
            uncertain = False
            for person in presence:
                person_end = person.end or window_end
                if person.start < right and person_end > left:
                    operators.append(person.operator_id)
                    uncertain = uncertain or person.uncertain
            unique = list(dict.fromkeys(operators))
            count = len(unique)
            if count <= 0:
                staffing = UNSTAFFED
            elif count == 1:
                staffing = ONE
            else:
                staffing = TWO_OR_MORE
            pieces.append(Slice(
                start=left, end=right, station_id=span.station_id, cell_id=span.cell_id,
                productive_seconds=seconds_between(left, right), staffing=staffing,
                operator_count=count, participation_uncertain=uncertain and count > 0,
            ))
    return _merge_slices(pieces)


def _merge_slices(pieces: list[Slice]) -> list[Slice]:
    if not pieces:
        return []
    merged = [pieces[0]]
    for piece in pieces[1:]:
        prev = merged[-1]
        same = (
            prev.end == piece.start
            and prev.station_id == piece.station_id
            and prev.cell_id == piece.cell_id
            and prev.staffing == piece.staffing
            and prev.participation_uncertain == piece.participation_uncertain
        )
        if not same:
            merged.append(piece)
            continue
        merged[-1] = Slice(
            start=prev.start, end=piece.end, station_id=prev.station_id,
            cell_id=prev.cell_id,
            productive_seconds=prev.productive_seconds + piece.productive_seconds,
            staffing=prev.staffing,
            operator_count=max(prev.operator_count, piece.operator_count),
            participation_uncertain=prev.participation_uncertain,
        )
    return merged


def observations_from_window(window: Window) -> tuple[Draft, ...]:
    """Close one quantity confirmation.

    A batch quantity stays one observation when the window has one slice.
    A staffing change can yield one observation per arrangement. Their
    quantities sum to the confirmation and each has weight 1. A slice that
    would receive no whole unit is joined to a neighbour so a unit is not
    invented, and that join is flagged ``mixed_staffing`` when the
    arrangements differ. Quantity below 1 closes nothing.
    """
    if window.quantity < 1:
        return ()
    slices = [item for item in window.slices if item.productive_seconds > 0]
    shared = _window_flags(window)
    if not slices:
        flags = _ordered((*shared, "no_productive_time", "staffing_unknown"))
        return (Draft(
            quantity=window.quantity, weight=WEIGHT, productive_seconds=0,
            excluded_pause_seconds=overlap_seconds(
                window.pause_spans, window.window_start, window.window_end),
            excluded_rework_seconds=overlap_seconds(
                window.rework_spans, window.window_start, window.window_end),
            excluded_calendar_seconds=overlap_seconds(
                window.calendar_spans, window.window_start, window.window_end),
            staffing=UNSTAFFED, operator_count=0, station_id=None, cell_id=None,
            window_start=window.window_start, window_end=window.window_end,
            flags=flags, valid=False, cycle_milliseconds=None,
        ),)
    allocated = _allocate(slices, window.quantity)
    owned = _owned_ranges(allocated, window.window_start, window.window_end)
    split = len(allocated) > 1
    drafts = []
    for (sliver, quantity, mixed), (own_start, own_end) in zip(allocated, owned, strict=True):
        pause = overlap_seconds(window.pause_spans, own_start, own_end)
        rework = overlap_seconds(window.rework_spans, own_start, own_end)
        calendar = overlap_seconds(window.calendar_spans, own_start, own_end)
        flags = list(shared)
        if rework > 0:
            flags.append("contains_rework_time")
        if sliver.staffing == UNSTAFFED:
            flags.append("staffing_unknown")
        if sliver.participation_uncertain:
            flags.append("uncertain_participation")
        if mixed:
            flags.append("mixed_staffing")
        if window.quantity_mode == "SINGLE_UNIT" and quantity > 1:
            flags.append("multi_unit_entry")
        if quantity < window.min_quantity:
            flags.append("below_min_quantity")
        if sliver.productive_seconds < 1:
            flags.append("no_productive_time")
        if split:
            flags.append("staffing_split")
        ordered = _ordered(flags)
        cycle = cycle_milliseconds(sliver.productive_seconds, quantity)
        drafts.append(Draft(
            quantity=quantity, weight=WEIGHT,
            productive_seconds=sliver.productive_seconds,
            excluded_pause_seconds=pause, excluded_rework_seconds=rework,
            excluded_calendar_seconds=calendar, staffing=sliver.staffing,
            operator_count=sliver.operator_count, station_id=sliver.station_id,
            cell_id=sliver.cell_id, window_start=sliver.start, window_end=sliver.end,
            flags=ordered, valid=is_valid(quantity, sliver.productive_seconds, ordered),
            cycle_milliseconds=cycle,
        ))
    return tuple(drafts)


def apply_outlier(draft: Draft, prior_milliseconds: list[int], *, k: int,
                  minimum_sample: int) -> Draft:
    extra = outlier_flags(
        draft.cycle_milliseconds, prior_milliseconds, k=k, minimum_sample=minimum_sample)
    if not extra:
        return draft
    flags = _ordered((*draft.flags, *extra))
    return replace(
        draft, flags=flags,
        valid=is_valid(draft.quantity, draft.productive_seconds, flags))


def outlier_flags(cycle_milliseconds: int | None, prior: list[int], *, k: int,
                  minimum_sample: int) -> tuple[str, ...]:
    """Flag a fast or slow cycle. The value is kept by the caller either way."""
    if cycle_milliseconds is None or len(prior) < minimum_sample:
        return ()
    centre = median(prior)
    deviations = [abs(value - centre) for value in prior]
    mad = median(deviations)
    if mad == 0:
        if cycle_milliseconds == centre:
            return ()
        return ("outlier_fast",) if cycle_milliseconds < centre else ("outlier_slow",)
    if cycle_milliseconds > centre + (k * mad):
        return ("outlier_slow",)
    if cycle_milliseconds < centre - (k * mad):
        return ("outlier_fast",)
    return ()


def rolling_milliseconds(samples_oldest_first: list[int], *, sample_size: int,
                         statistic: str) -> int | None:
    if not samples_oldest_first:
        return None
    window = samples_oldest_first[-sample_size:]
    if statistic == "mean":
        return (sum(window) + len(window) // 2) // len(window)
    return median(window)


def median(values: list[int]) -> int:
    ordered = sorted(values)
    count = len(ordered)
    mid = count // 2
    if count % 2 == 1:
        return ordered[mid]
    total = ordered[mid - 1] + ordered[mid]
    return (total + 1) // 2


def coefficient_of_variation(values: list[int]) -> Decimal | None:
    if len(values) < 2:
        return None
    mean = Decimal(sum(values)) / Decimal(len(values))
    if mean == 0:
        return None
    variance = sum((Decimal(value) - mean) ** 2 for value in values) / Decimal(len(values) - 1)
    return variance.sqrt() / mean


def within_cv(values: list[int], maximum: Decimal | None) -> bool:
    if maximum is None:
        return True
    score = coefficient_of_variation(values)
    if score is None:
        return False
    return score <= maximum


def cycle_milliseconds(productive_seconds: int, quantity: int) -> int | None:
    if productive_seconds < 1 or quantity < 1:
        return None
    return (productive_seconds * 1000 + quantity // 2) // quantity


def is_valid(quantity: int, productive_seconds: int, flags) -> bool:
    if quantity < 1 or productive_seconds < 1:
        return False
    return not any(flag in EXCLUSION_FLAGS for flag in flags)


def _window_flags(window: Window) -> tuple[str, ...]:
    flags = []
    if not window.calendar_resolved:
        flags.append("no_calendar_exclusion")
        flags.append("uncertain_shift_attribution")
    if len(set(window.shift_ids)) > 1:
        flags.append("crosses_shift")
    if window.concurrent_jobs:
        flags.append("concurrent_jobs")
    if window.unclosed_rework:
        flags.append("unclosed_rework")
    if _unassigned(window):
        flags.append("unassigned_downtime")
    return tuple(flags)


def _unassigned(window: Window) -> bool:
    if window.unassigned_pause_seconds <= 0:
        return False
    if window.unassigned_fraction <= 0:
        return True
    span = seconds_between(window.window_start, window.window_end)
    if span <= 0:
        return True
    share = Decimal(window.unassigned_pause_seconds) / Decimal(span)
    return share > window.unassigned_fraction


def _allocate(slices: list[Slice], quantity: int):
    total = sum(item.productive_seconds for item in slices)
    given = 0
    amounts = []
    for index, sliver in enumerate(slices):
        if index == len(slices) - 1:
            qty = quantity - given
        else:
            qty = quantity * sliver.productive_seconds // total
            given += qty
        amounts.append([sliver, qty, False])
    merged = []
    pending: list[Slice] = []
    for sliver, qty, _mixed in amounts:
        if qty < 1:
            pending.append(sliver)
            continue
        if pending:
            sliver, mixed = _combine([*pending, sliver])
            pending = []
            merged.append((sliver, qty, mixed))
        else:
            merged.append((sliver, qty, False))
    if pending:
        if not merged:
            sliver, mixed = _combine(pending)
            merged.append((sliver, quantity, mixed))
        else:
            previous, qty, mixed = merged[-1]
            sliver, more = _combine([previous, *pending])
            merged[-1] = (sliver, qty, mixed or more)
    return merged


def _combine(slices: list[Slice]) -> tuple[Slice, bool]:
    staffing = {item.staffing for item in slices}
    uncertain = any(item.participation_uncertain for item in slices)
    mixed = len(staffing) > 1 or uncertain != slices[-1].participation_uncertain
    last = slices[-1]
    return Slice(
        start=slices[0].start, end=last.end, station_id=last.station_id,
        cell_id=last.cell_id if len({item.cell_id for item in slices}) == 1 else None,
        productive_seconds=sum(item.productive_seconds for item in slices),
        staffing=last.staffing,
        operator_count=max(item.operator_count for item in slices),
        participation_uncertain=any(item.participation_uncertain for item in slices),
    ), mixed or len({item.station_id for item in slices}) > 1


def _owned_ranges(allocated, window_start, window_end):
    ranges = []
    for index, (sliver, _qty, _mixed) in enumerate(allocated):
        start = window_start if index == 0 else sliver.start
        end = window_end if index == len(allocated) - 1 else allocated[index + 1][0].start
        ranges.append((start, end))
    return ranges


def _ordered(flags) -> tuple[str, ...]:
    return tuple(dict.fromkeys(flags))
