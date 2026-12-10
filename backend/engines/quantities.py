"""Production quantity model (docs/04 section 7).

Units are counted once, when processed. Quality outcomes are dispositions of
those same units, never extra production:

    processed
      ├── first_pass_good        ─┐
      ├── rework_required ──┬── rework_accepted ─┴─> final_accepted
      │                     ├── rework_scrap     ─┐
      │                     └── (rework pending)  │
      ├── first_pass_scrap   ─────────────────────┴─> scrapped
      └── (awaiting disposition)

So processed = first_pass_good + rework_required + first_pass_scrap + awaiting,
and a reworked unit contributes to final_accepted but never to first_pass_good.
Inconsistent inputs are reported as data-quality flags rather than raised, so a
filtered report can still show a window that does not balance. A quality command
refuses those inputs and does not store them. Missing dispositions stay unresolved
and are not treated as good.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction


@dataclass(frozen=True)
class QuantityCounts:
    processed: int = 0
    first_pass_good: int = 0
    rework_required: int = 0
    first_pass_scrap: int = 0
    rework_accepted: int = 0
    rework_scrap: int = 0

    def __post_init__(self):
        for name, value in self.__dict__.items():
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer, got {value!r}")

    def __add__(self, other: QuantityCounts) -> QuantityCounts:
        return QuantityCounts(**{k: getattr(self, k) + getattr(other, k) for k in self.__dict__})


@dataclass(frozen=True)
class QuantitySummary:
    processed: int
    first_pass_good: int
    rework_required: int
    reworked_and_accepted: int
    scrapped: int
    final_accepted: int
    awaiting_first_disposition: int
    awaiting_rework_outcome: int
    first_pass_yield: Fraction | None
    flags: tuple[str, ...] = field(default_factory=tuple)


def summarise(counts: QuantityCounts) -> QuantitySummary:
    flags = []
    first_pass_dispositions = (
        counts.first_pass_good + counts.rework_required + counts.first_pass_scrap
    )
    awaiting = counts.processed - first_pass_dispositions
    if awaiting < 0:
        flags.append("dispositions_exceed_processed")
        awaiting = 0

    rework_outcomes = counts.rework_accepted + counts.rework_scrap
    rework_pending = counts.rework_required - rework_outcomes
    if rework_pending < 0:
        flags.append("rework_outcomes_exceed_rework_required")
        rework_pending = 0

    if awaiting > 0:
        flags.append("units_awaiting_disposition")
    if rework_pending > 0:
        flags.append("rework_outcome_pending")

    fpy = Fraction(counts.first_pass_good, counts.processed) if counts.processed else None
    if fpy is not None and "dispositions_exceed_processed" in flags:
        fpy = None

    return QuantitySummary(
        processed=counts.processed,
        first_pass_good=counts.first_pass_good,
        rework_required=counts.rework_required,
        reworked_and_accepted=counts.rework_accepted,
        scrapped=counts.first_pass_scrap + counts.rework_scrap,
        final_accepted=counts.first_pass_good + counts.rework_accepted,
        awaiting_first_disposition=awaiting,
        awaiting_rework_outcome=rework_pending,
        first_pass_yield=fpy,
        flags=tuple(flags),
    )
