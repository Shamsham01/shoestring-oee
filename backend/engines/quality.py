"""Dispositions of units that were already processed.

The names are the quantity categories already stored on events (R6). The Phase 3c
brief uses different words for the same buckets:

* FIRST_PASS_ACCEPTED is ``FIRST_PASS_GOOD``.
* SCRAPPED is ``FIRST_PASS_SCRAP`` plus ``REWORK_SCRAP``, not one event.
* UNCLASSIFIED is units still awaiting a first disposition. It is not an event,
  and it is not treated as good.
* REWORK_IN_PROGRESS is rework required that is not yet accepted or scrapped.
  There is no third event. Moving those units out of "required" before the
  outcome would either drop them from the rework count or count them twice.

A command that asks for more units than the bucket still holds is rejected.
Rework accepted and rework scrap do not increase processed, and they are not
first-pass good. The figures are kept for a later OEE Quality calculation.
That calculation is not done here. Its approved default is first-pass yield
(``FPY_V1``). Final yield is reported beside it.

Good by Default (``GOOD_BY_DEFAULT_V1``) is a separate account of the same
counters. It does not write ``FIRST_PASS_GOOD`` for the remainder. Reported
first-pass good is processed minus scrap minus successfully reworked units.
``account`` above is the explicit-confirmation account and is unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from engines.production import Rejected
from engines.quantities import QuantityCounts, summarise

FIRST_PASS = frozenset({"FIRST_PASS_GOOD", "REWORK_REQUIRED", "FIRST_PASS_SCRAP"})
REWORK_OUTCOMES = frozenset({"REWORK_ACCEPTED", "REWORK_SCRAP"})
DISPOSITIONS = FIRST_PASS | REWORK_OUTCOMES

GOOD_BY_DEFAULT_VERSION = "GOOD_BY_DEFAULT_V1"

# Event type stored for each category. Scrap and rework reuse the types the
# event table already reserved. First-pass good is its own type so it is not a
# second production quantity event.
EVENT_TYPES = {
    "FIRST_PASS_GOOD": "FIRST_PASS_ACCEPTED",
    "REWORK_REQUIRED": "REWORK_RECORDED",
    "REWORK_ACCEPTED": "REWORK_RECORDED",
    "FIRST_PASS_SCRAP": "SCRAP_RECORDED",
    "REWORK_SCRAP": "SCRAP_RECORDED",
}


@dataclass(frozen=True)
class Counts:
    processed: int = 0
    first_pass_good: int = 0
    rework_required: int = 0
    first_pass_scrap: int = 0
    rework_accepted: int = 0
    rework_scrap: int = 0

    def __post_init__(self):
        for name, value in (
            ("processed", self.processed),
            ("first_pass_good", self.first_pass_good),
            ("rework_required", self.rework_required),
            ("first_pass_scrap", self.first_pass_scrap),
            ("rework_accepted", self.rework_accepted),
            ("rework_scrap", self.rework_scrap),
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer, got {value!r}")


def first_pass_available(counts: Counts) -> int:
    return (counts.processed - counts.first_pass_good - counts.rework_required
            - counts.first_pass_scrap)


def rework_available(counts: Counts) -> int:
    return counts.rework_required - counts.rework_accepted - counts.rework_scrap


def allocate(counts: Counts, category: str, quantity: int) -> Counts:
    """Return the counts after one disposition, or reject it.

    The same unit cannot be first-pass good and scrapped, or rework-accepted and
    rework-scrapped: each command takes from one remaining bucket only.
    """
    if category not in DISPOSITIONS:
        raise Rejected("validation_error", "Unknown quality disposition.", field="disposition")
    if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
        raise Rejected("validation_error", "Quantity must be a positive whole number.",
                       field="quantity")
    if category in FIRST_PASS:
        available = first_pass_available(counts)
        if quantity > available:
            raise Rejected(
                "disposition_exceeds_available",
                "That quantity is greater than the units still without a disposition.",
                field="quantity", available=available, processed=counts.processed)
        return replace(counts, **{category.lower(): getattr(counts, category.lower()) + quantity})
    available = rework_available(counts)
    if quantity > available:
        raise Rejected(
            "rework_exceeds_required",
            "That quantity is greater than the rework still waiting for an outcome.",
            field="quantity", available=available, rework_required=counts.rework_required)
    return replace(counts, **{category.lower(): getattr(counts, category.lower()) + quantity})


def _ratio(numerator: int, denominator: int, withhold: bool):
    if withhold or denominator <= 0:
        return None
    return {"numerator": numerator, "denominator": denominator}


def order_fulfillment_quantity(counts: Counts, *, quality_definition: str) -> int:
    """Units that count toward completing the work order plan (good parts only).

    Scrap and units still awaiting a first disposition do not count. Under Good by
    Default, recorded output counts as good until it is scrapped.
    """

    if counts.processed <= 0:
        return 0
    summary = summarise(QuantityCounts(
        processed=counts.processed,
        first_pass_good=counts.first_pass_good,
        rework_required=counts.rework_required,
        first_pass_scrap=counts.first_pass_scrap,
        rework_accepted=counts.rework_accepted,
        rework_scrap=counts.rework_scrap,
    ))
    if quality_definition == GOOD_BY_DEFAULT_VERSION:
        return max(0, counts.processed - summary.scrapped)
    return max(0, summary.final_accepted)


def account(counts: Counts) -> dict:
    """The reported figures. Rates are exact ratios, or null when they must not be shown."""
    summary = summarise(QuantityCounts(
        processed=counts.processed,
        first_pass_good=counts.first_pass_good,
        rework_required=counts.rework_required,
        first_pass_scrap=counts.first_pass_scrap,
        rework_accepted=counts.rework_accepted,
        rework_scrap=counts.rework_scrap,
    ))
    blocking = {"dispositions_exceed_processed", "rework_outcomes_exceed_rework_required"}
    exceed = [flag for flag in summary.flags if flag in blocking]
    withhold = bool(exceed)
    processed = summary.processed
    unclassified = summary.awaiting_first_disposition
    rework_unresolved = summary.awaiting_rework_outcome
    return {
        "processed": processed,
        "first_pass_good": summary.first_pass_good,
        "rework_required": summary.rework_required,
        "rework_accepted": summary.reworked_and_accepted,
        "rework_scrap": counts.rework_scrap,
        "first_pass_scrap": counts.first_pass_scrap,
        "scrap": summary.scrapped,
        "final_accepted": summary.final_accepted,
        "unclassified": unclassified,
        "rework_unresolved": rework_unresolved,
        "unresolved": unclassified + rework_unresolved,
        "first_pass_yield": _ratio(summary.first_pass_good, processed, withhold),
        "final_yield": _ratio(summary.final_accepted, processed, withhold),
        "scrap_rate": _ratio(summary.scrapped, processed, withhold),
        "rework_rate": _ratio(summary.rework_required, processed, withhold),
        "coverage": _ratio(processed - unclassified, processed, withhold),
        "flags": list(summary.flags),
        "quality_definition": "FPY_V1",
    }


def good_by_default_rework_required_from_events(
    *,
    rework_required_events: int,
    rework_accepted: int,
    rework_completed: int = 0,
) -> int:
    """Rebuild rework_required when aggregating events for Good by Default.

    One-step ``rework_completed`` records only ``REWORK_ACCEPTED`` events but moves
    both counters in the projector. Legacy two-step rework still emits
    ``REWORK_REQUIRED`` events. Mixed histories need both sources summed.
    """
    total = rework_required_events + rework_completed
    if total == 0 and rework_accepted:
        return rework_accepted
    return total


def allocate_completed_rework(counts: Counts, quantity: int) -> Counts:
    """One completed-rework record under Good by Default.

    The unit was already reworked and accepted. Both rework counters move by
    the same quantity, so the pair stays resolved. The units come out of the
    unclassified pool and do not increase processed.
    """
    if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
        raise Rejected("validation_error", "Quantity must be a positive whole number.",
                       field="quantity")
    available = first_pass_available(counts)
    if quantity > available:
        raise Rejected(
            "disposition_exceeds_available",
            "That quantity is greater than the units still without a disposition.",
            field="quantity", available=available, processed=counts.processed)
    return replace(
        counts,
        rework_required=counts.rework_required + quantity,
        rework_accepted=counts.rework_accepted + quantity,
    )


def account_good_by_default(counts: Counts) -> dict:
    """Reported outcomes under Good by Default. Stored first-pass good is not used.

    Recorded output is good unless scrap or rework is reported. A unit that
    required rework is already not first-pass good, whether it is later accepted
    or scrapped, so first-pass yield stays live while ``rework_outcome_pending``
    is set. That flag is informational. Final yield and the other rates stay
    withheld until the rework is closed. Every rate is withheld when the stored
    counters cannot support the identity.
    """
    summary = summarise(QuantityCounts(
        processed=counts.processed,
        first_pass_good=counts.first_pass_good,
        rework_required=counts.rework_required,
        first_pass_scrap=counts.first_pass_scrap,
        rework_accepted=counts.rework_accepted,
        rework_scrap=counts.rework_scrap,
    ))
    scrap = summary.scrapped
    successfully = counts.rework_accepted
    # Rework scrap is already inside rework_required; only first-pass scrap reduces
    # the good-by-default pool on the first pass.
    reported_first_pass = (
        counts.processed - counts.first_pass_scrap - counts.rework_required
    )
    reported_final = counts.processed - scrap
    pool = first_pass_available(counts)
    flags = [
        flag for flag in summary.flags
        if flag in {"dispositions_exceed_processed", "rework_outcomes_exceed_rework_required"}
    ]
    if reported_first_pass != pool or reported_first_pass < 0 or reported_final < 0:
        flags.append("policy_counts_do_not_match")
    rework_open = counts.rework_required != counts.rework_accepted + counts.rework_scrap
    if rework_open:
        flags.append("rework_outcome_pending")
    # Open rework is informational. It does not withhold first-pass yield.
    withhold = any(
        flag in {
            "dispositions_exceed_processed",
            "rework_outcomes_exceed_rework_required",
            "policy_counts_do_not_match",
        }
        for flag in flags
    )
    hold_other_rates = withhold or rework_open
    first_pass_good = reported_first_pass if reported_first_pass >= 0 else 0
    final_good = reported_final if reported_final >= 0 else 0
    return {
        "processed": counts.processed,
        "first_pass_good": first_pass_good,
        "rework_required": counts.rework_required,
        "rework_accepted": counts.rework_accepted,
        "successfully_reworked": successfully,
        "rework_scrap": counts.rework_scrap,
        "first_pass_scrap": counts.first_pass_scrap,
        "scrap": scrap,
        "final_good": final_good,
        "final_accepted": final_good,
        "unclassified": 0 if not withhold else max(pool, 0),
        "allocatable": max(pool, 0),
        "rework_unresolved": max(
            counts.rework_required - counts.rework_accepted - counts.rework_scrap, 0),
        "unresolved": 0 if not withhold else max(pool, 0),
        "first_pass_yield": _ratio(first_pass_good, counts.processed, withhold),
        "final_yield": _ratio(final_good, counts.processed, hold_other_rates),
        "scrap_rate": _ratio(scrap, counts.processed, hold_other_rates),
        "rework_rate": _ratio(successfully, counts.processed, hold_other_rates),
        "coverage": _ratio(
            counts.processed, counts.processed, hold_other_rates or counts.processed <= 0),
        "flags": flags,
        "quality_definition": "GOOD_BY_DEFAULT_V1",
    }


@dataclass(frozen=True)
class WindowQuantity:
    """One processed or quality quantity, already in time order.

    A processed quantity that shares a timestamp with a disposition must come
    first. ``in_window`` is false for quantities from before the window: they
    are only here so a later disposition can be charged to them instead of to
    this window's output.
    """

    kind: str
    quantity: int
    in_window: bool
    rework_completed: bool = False
    reason_key: str | None = None


@dataclass(frozen=True)
class WindowSlice:
    """Units of one job that this window can actually account for."""

    processed: int = 0
    explicit_good: int = 0
    first_pass_scrap: int = 0
    rework_required: int = 0
    rework_accepted: int = 0
    rework_scrap: int = 0


_PROCESSED = "PROCESSED"
_BLOCKING_RECORDS = frozenset({
    "dispositions_exceed_processed",
    "rework_outcomes_exceed_rework_required",
    "policy_counts_do_not_match",
})


def attribute_job_window(policy_code: str, events: tuple[WindowQuantity, ...]) -> WindowSlice:
    """Charge each disposition to the oldest still-open units, then keep this window's share.

    A scrap or rework record entered today for units processed yesterday reduces
    yesterday's open pool first. Only the remainder reduces today's good count.
    A one-step good-by-default rework is both the requirement and the acceptance.
    Anything that still does not fit the units already processed is left out of
    the window instead of being treated as a corrupt record.
    """

    good_by_default = policy_code == "GOOD_BY_DEFAULT"
    open_before = open_in = 0
    rework_before = rework_in = 0
    processed = explicit = scrap = required = accepted = rework_scrap = 0
    for event in events:
        qty = event.quantity
        if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
            continue
        if event.kind == _PROCESSED:
            if event.in_window:
                open_in += qty
                processed += qty
            else:
                open_before += qty
            continue
        if _one_step(event, good_by_default, rework_before, rework_in):
            open_before, open_in, _from_before, from_in = _take(
                open_before, open_in, qty, event.in_window)
            if event.in_window:
                required += from_in
                accepted += from_in
            continue
        if event.kind in {"FIRST_PASS_GOOD", "REWORK_REQUIRED", "FIRST_PASS_SCRAP"}:
            open_before, open_in, from_before, from_in = _take(
                open_before, open_in, qty, event.in_window)
            if event.kind == "REWORK_REQUIRED":
                if event.in_window:
                    required += from_in
                    rework_in += from_in
                else:
                    rework_before += from_before
            elif event.in_window and event.kind == "FIRST_PASS_SCRAP":
                scrap += from_in
            elif event.in_window:
                explicit += from_in
            continue
        if event.kind in {"REWORK_ACCEPTED", "REWORK_SCRAP"}:
            rework_before, rework_in, from_in = _close(rework_before, rework_in, qty)
            if not event.in_window:
                continue
            if event.kind == "REWORK_ACCEPTED":
                accepted += from_in
            else:
                rework_scrap += from_in
    return WindowSlice(
        processed=processed,
        explicit_good=explicit,
        first_pass_scrap=scrap,
        rework_required=required,
        rework_accepted=accepted,
        rework_scrap=rework_scrap,
    )


def window_reason_charges(
        policy_code: str, events: tuple[WindowQuantity, ...]) -> dict[str, dict[str, int]]:
    """In-window scrap and rework quantities, by reason, using the same charge as the window.

    Scrap is first-pass scrap plus rework scrap. Rework is rework required, including a
    one-step good-by-default rework. A unit that is reworked and then scrapped is in both.
    Dispositions that land on units processed before the window are left out.
    """

    good_by_default = policy_code == "GOOD_BY_DEFAULT"
    open_before = open_in = 0
    rework_before = rework_in = 0
    charges: dict[str, dict[str, int]] = {}

    def add(kind: str, amount: int, key: str | None) -> None:
        if amount <= 0:
            return
        slot = charges.setdefault(key or "", {"scrap": 0, "rework": 0})
        slot[kind] += amount

    for event in events:
        qty = event.quantity
        if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
            continue
        key = event.reason_key
        if event.kind == _PROCESSED:
            if event.in_window:
                open_in += qty
            else:
                open_before += qty
            continue
        if _one_step(event, good_by_default, rework_before, rework_in):
            open_before, open_in, _from_before, from_in = _take(
                open_before, open_in, qty, event.in_window)
            if event.in_window:
                add("rework", from_in, key)
            continue
        if event.kind in {"FIRST_PASS_GOOD", "REWORK_REQUIRED", "FIRST_PASS_SCRAP"}:
            open_before, open_in, from_before, from_in = _take(
                open_before, open_in, qty, event.in_window)
            if event.kind == "REWORK_REQUIRED":
                if event.in_window:
                    add("rework", from_in, key)
                    rework_in += from_in
                else:
                    rework_before += from_before
            elif event.in_window and event.kind == "FIRST_PASS_SCRAP":
                add("scrap", from_in, key)
            continue
        if event.kind in {"REWORK_ACCEPTED", "REWORK_SCRAP"}:
            rework_before, rework_in, from_in = _close(rework_before, rework_in, qty)
            if event.in_window and event.kind == "REWORK_SCRAP":
                add("scrap", from_in, key)
    return {
        key: value for key, value in charges.items() if value["scrap"] or value["rework"]
    }


def counts_for_definition(
        definition: str, slices: tuple[tuple[str, WindowSlice], ...]) -> Counts:
    """Pack window slices into the counters the quality definition expects.

    Good by Default keeps stored first-pass good at zero and lets scrap and
    rework explain the units that are not good. Any other definition records
    the good count directly. Either way the counters satisfy the identity, so
    a window that merely starts mid-job is not ``quality_invalid``.
    """

    processed = sum(row.processed for _code, row in slices)
    rework = sum(row.rework_required for _code, row in slices)
    accepted = min(sum(row.rework_accepted for _code, row in slices), rework)
    rework_scrap = min(
        sum(row.rework_scrap for _code, row in slices), max(0, rework - accepted))
    good = sum(_slice_good(code, row) for code, row in slices)
    if definition == GOOD_BY_DEFAULT_VERSION:
        return Counts(
            processed=processed,
            rework_required=rework,
            first_pass_scrap=max(0, processed - good - rework),
            rework_accepted=accepted,
            rework_scrap=rework_scrap,
        )
    room = processed
    good = min(good, room)
    room -= good
    rework = min(rework, room)
    room -= rework
    scrap = min(sum(row.first_pass_scrap for _code, row in slices), room)
    accepted = min(accepted, rework)
    rework_scrap = min(rework_scrap, max(0, rework - accepted))
    return Counts(
        processed=processed,
        first_pass_good=good,
        rework_required=rework,
        first_pass_scrap=scrap,
        rework_accepted=accepted,
        rework_scrap=rework_scrap,
    )


def quality_record_problem(job_number: str, counts: Counts, *, policy_code: str) -> str | None:
    """Name the job when its stored counters cannot support a quality rate.

    A window that starts after the job does not count. Only a lifetime row
    whose good, scrap, and rework cannot be reconciled with processed does.
    """

    if policy_code == "GOOD_BY_DEFAULT":
        reported = account_good_by_default(counts)
    else:
        reported = account(counts)
    if not any(flag in _BLOCKING_RECORDS for flag in reported["flags"]):
        return None
    return (
        f"Job {job_number}: {counts.processed} processed, "
        f"{counts.first_pass_good} first-pass good, "
        f"{counts.first_pass_scrap} first-pass scrap, "
        f"{counts.rework_required} rework required "
        f"({counts.rework_accepted} rework accepted, {counts.rework_scrap} rework scrap). "
        f"Those quality records do not add up. "
        f"Fix the quality records on job {job_number}."
    )


def _slice_good(policy_code: str, row: WindowSlice) -> int:
    if policy_code == "GOOD_BY_DEFAULT":
        return max(0, row.processed - row.first_pass_scrap - row.rework_required)
    return min(row.explicit_good, row.processed)


def _one_step(event: WindowQuantity, good_by_default: bool, rework_before: int,
              rework_in: int) -> bool:
    if event.kind != "REWORK_ACCEPTED":
        return False
    if event.rework_completed:
        return True
    return good_by_default and rework_before + rework_in == 0


def _take(open_before: int, open_in: int, qty: int, in_window: bool):
    from_before = min(open_before, qty)
    rest = qty - from_before
    from_in = min(open_in, rest) if in_window else 0
    return open_before - from_before, open_in - from_in, from_before, from_in


def _close(rework_before: int, rework_in: int, qty: int):
    from_before = min(rework_before, qty)
    rest = qty - from_before
    from_in = min(rework_in, rest)
    return rework_before - from_before, rework_in - from_in, from_in
