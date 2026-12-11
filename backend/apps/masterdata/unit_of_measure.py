"""Normalize and validate product units of measure."""

from __future__ import annotations

import re

DEFAULT_UNIT_OF_MEASURE = "pcs"
MAX_UNIT_OF_MEASURE_LENGTH = 24
_UNIT_PATTERN = re.compile(r"^[a-z][a-z0-9/_-]*$")


def normalize_unit_of_measure(value: str | None) -> str:
    """Return a trimmed, lower-case unit label, or the default when blank."""
    if value is None:
        return DEFAULT_UNIT_OF_MEASURE
    text = str(value).strip().casefold()
    if not text:
        return DEFAULT_UNIT_OF_MEASURE
    return text


def unit_of_measure_error(value: str | None, *, label: str = "Unit of measure") -> str | None:
    """Return a validation message, or None when the value is acceptable."""
    text = "" if value is None else str(value).strip()
    if not text:
        return f"{label} is required."
    normalized = text.casefold()
    if len(normalized) > MAX_UNIT_OF_MEASURE_LENGTH:
        return f"{label} must be {MAX_UNIT_OF_MEASURE_LENGTH} characters or fewer."
    if not _UNIT_PATTERN.fullmatch(normalized):
        return (
            f"{label} must start with a letter and use only letters, numbers, "
            "slashes, hyphens, or underscores.")
    return None
