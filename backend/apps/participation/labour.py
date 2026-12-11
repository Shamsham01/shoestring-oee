"""Labour minutes from stored participation intervals.

Elapsed time is the union of the intervals. Labour time is the sum of each
operator's own union, so one person's overlaps are counted once and two people
on the same stretch are both counted. This is not OEE Performance, and it is
not Availability. Nothing here reads a calendar or a production session.
"""


def totals(ranges):
    """Return ``(elapsed_seconds, labour_seconds)`` for ``(operator_id, start, end)``."""

    by_operator = {}
    combined = []
    for operator_id, start, end in ranges:
        combined.append((start, end))
        by_operator.setdefault(operator_id, []).append((start, end))
    elapsed = _union_seconds(combined)
    labour = sum(_union_seconds(items) for items in by_operator.values())
    return elapsed, labour


def _union_seconds(ranges):
    ordered = sorted(ranges)
    total = 0
    current_end = None
    current_start = None
    for start, end in ordered:
        if current_end is None:
            current_start, current_end = start, end
            continue
        if start <= current_end:
            if end > current_end:
                current_end = end
            continue
        total += int((current_end - current_start).total_seconds())
        current_start, current_end = start, end
    if current_end is not None:
        total += int((current_end - current_start).total_seconds())
    return total
