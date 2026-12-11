"""Optional money figures. A missing price is not zero and is not invented."""

from __future__ import annotations

from decimal import Decimal

NO_COST_SET = "no_cost_set"
_PLACES = Decimal("0.0001")


def price_lines(lines: list[tuple[int, Decimal | None]]) -> dict:
    """Sum quantity × price. One unpriced positive quantity withholds the total."""

    active = [(quantity, price) for quantity, price in lines if quantity > 0]
    if not active:
        return _computed(Decimal(0))
    if any(price is None or price <= 0 for _, price in active):
        return _missing()
    total = sum((Decimal(quantity) * price for quantity, price in active), Decimal(0))
    return _computed(total)


def downtime_cost(parts: list[tuple[int, Decimal | None]]) -> dict:
    """Labour cost per hour × recorded downtime hours.

    ``parts`` are ``(downtime_seconds, labour_cost_per_hour)``. A positive
    duration with no rate withholds the total. No rate anywhere is "No cost set",
    including when the duration is zero.
    """

    if any(seconds > 0 and (rate is None or rate <= 0) for seconds, rate in parts):
        return _missing()
    priced = [(seconds, rate) for seconds, rate in parts if rate is not None and rate > 0]
    if not priced:
        return _missing()
    total = sum(
        ((Decimal(seconds) / Decimal(3600)) * rate for seconds, rate in priced),
        Decimal(0),
    )
    return _computed(total)


def _computed(total: Decimal) -> dict:
    quantized = total.quantize(_PLACES)
    return {
        "available": True,
        "reason": None,
        "reason_label": None,
        "amount": f"{quantized:.4f}",
    }


def _missing() -> dict:
    return {
        "available": False,
        "reason": NO_COST_SET,
        "reason_label": "No cost set",
        "amount": None,
    }
