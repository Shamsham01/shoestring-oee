"""ERP item numbers: ``Product.code`` and catalogue ``item_number``."""

from __future__ import annotations

ITEM_CODE_MAX = 64


def has_control_characters(value: str) -> bool:
    return any(ord(char) < 32 or ord(char) == 127 for char in value)


def normalize_item_code(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def item_code_error(value, label: str) -> str:
    """Return an error message, or an empty string when the value is valid."""
    text = normalize_item_code(value)
    if not text:
        return f"{label} is required."
    if len(text) > ITEM_CODE_MAX:
        return f"{label} must be {ITEM_CODE_MAX} characters or fewer."
    if has_control_characters(text):
        return (
            f"{label} must be 1–{ITEM_CODE_MAX} printable characters "
            "without line breaks or other control characters."
        )
    return ""


def require_item_code(value, *, field: str = "code") -> str:
    """Return a normalised item code or raise :class:`apps.core.errors.ApiError`."""
    from apps.core.errors import ApiError

    if not isinstance(value, str):
        raise ApiError(
            "code is required.", code="validation_error", status_code=400, details={"field": field})
    text = normalize_item_code(value)
    if not text:
        raise ApiError(
            "code is required.", code="validation_error", status_code=400, details={"field": field})
    if len(text) > ITEM_CODE_MAX:
        raise ApiError(
            "code is required.", code="validation_error", status_code=400, details={"field": field})
    if has_control_characters(text):
        raise ApiError(
            f"Item code must be 1–{ITEM_CODE_MAX} printable characters without line breaks.",
            code="validation_error",
            status_code=400,
            details={"field": field},
        )
    return text
