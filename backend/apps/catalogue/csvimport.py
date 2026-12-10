"""Parse a product-catalogue CSV. This module does not touch the database.

Columns, in order they may appear: item_number and description are required.
product_family, product_family_description and active are optional. A file that
has only the two required columns is valid. Headers are exact. The file is
UTF-8. A leading byte-order mark is accepted.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field

MAX_BYTES = 32 * 1024 * 1024
SAMPLE_LIMIT = 20
CODE_MAX = 64
DESCRIPTION_MAX = 500
SHORT_NAME = 160
FAMILY_NAME_MAX = 160
REQUIRED = ("item_number", "description")
OPTIONAL = ("product_family", "product_family_description", "active")
ALLOWED = REQUIRED + OPTIONAL
CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,63}$")
TRUE_VALUES = {"true", "yes", "y", "1"}
FALSE_VALUES = {"false", "no", "n", "0"}

TEMPLATE = (
    "item_number,description,product_family,product_family_description,active\n"
    "SYN-WIDGET-100,Synthetic widget 100,SYN-FAM,Synthetic family,true\n"
    "SYN-WIDGET-101,Synthetic widget 101,,,true\n"
)


@dataclass
class ParsedRow:
    line: int
    item_number: str = ""
    description: str = ""
    family: str = ""
    family_specified: bool = False
    family_description: str = ""
    family_description_specified: bool = False
    active: bool | None = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class ParsedFile:
    checksum: str
    file_name: str
    file_errors: list[str] = field(default_factory=list)
    rows: list[ParsedRow] = field(default_factory=list)

    @property
    def error_count(self):
        return len(self.file_errors) + sum(1 for row in self.rows if row.errors)


def file_name_of(uploaded):
    raw = getattr(uploaded, "name", "") or ""
    name = raw.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not name or name in {".", ".."}:
        return "catalogue.csv"
    return name[:255]


def read_upload(uploaded):
    """Return the raw bytes and their SHA-256, or raise ApiError when too large."""
    from apps.core.errors import ApiError

    hasher = hashlib.sha256()
    parts = []
    total = 0
    for chunk in uploaded.chunks():
        total += len(chunk)
        if total > MAX_BYTES:
            raise ApiError(
                "The file is larger than 32 MB.",
                code="validation_error", status_code=400, details={"field": "file"})
        hasher.update(chunk)
        parts.append(chunk)
    return b"".join(parts), hasher.hexdigest()


def _control(value):
    return any(ord(char) < 32 for char in value)


def _code(value, label):
    if not value:
        return f"{label} is required."
    if _control(value) or not CODE_RE.fullmatch(value):
        return (
            f"{label} must be 1–64 letters, digits, or . _ - /, "
            "and must start with a letter or digit."
        )
    return ""


def _cell(row, header, name):
    if name not in header:
        return "", False
    index = header[name]
    if index >= len(row):
        return "", True
    return row[index].strip(), True


def parse_csv(raw, file_name):
    checksum = hashlib.sha256(raw).hexdigest()
    parsed = ParsedFile(checksum=checksum, file_name=file_name)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        parsed.file_errors.append("The file must be UTF-8.")
        return parsed
    if "\x00" in text:
        parsed.file_errors.append("The file must be a CSV, not a binary file.")
        return parsed

    reader = csv.reader(io.StringIO(text))
    try:
        header_row = next(reader)
    except StopIteration:
        parsed.file_errors.append("The file has no header row.")
        return parsed
    header = [cell.strip() for cell in header_row]
    if any(not cell for cell in header):
        parsed.file_errors.append("The header has an empty column name.")
        return parsed
    if len(header) != len(set(header)):
        parsed.file_errors.append("The header repeats a column name.")
        return parsed
    missing = [name for name in REQUIRED if name not in header]
    unknown = [name for name in header if name not in ALLOWED]
    if missing:
        parsed.file_errors.append(
            "The file is missing required columns: " + ", ".join(missing) + ".")
    if unknown:
        parsed.file_errors.append(
            "The file has columns this import does not accept: " + ", ".join(unknown) + ".")
    if parsed.file_errors:
        return parsed

    indexes = {name: header.index(name) for name in header}
    family_texts = {}
    seen = {}
    data_rows = 0
    for offset, cells in enumerate(reader, start=2):
        if not any(cell.strip() for cell in cells):
            continue
        data_rows += 1
        row = ParsedRow(line=offset)
        item, _present = _cell(cells, indexes, "item_number")
        description, _present = _cell(cells, indexes, "description")
        row.item_number = item
        row.description = description
        item_error = _code(item, "Item number")
        if item_error:
            row.errors.append(item_error)
        if not description:
            row.errors.append("Description is required.")
        elif _control(description):
            row.errors.append("Description cannot contain a line break or other control character.")
        elif len(description) > DESCRIPTION_MAX:
            row.errors.append(f"Description must be {DESCRIPTION_MAX} characters or fewer.")
        elif len(description) > SHORT_NAME:
            row.warnings.append(
                "The short name keeps the first 160 characters of the description.")

        if "product_family" in indexes:
            family, specified = _cell(cells, indexes, "product_family")
            row.family_specified = specified
            row.family = family
            if family:
                family_error = _code(family, "Product family")
                if family_error:
                    row.errors.append(family_error)
        if "product_family_description" in indexes:
            family_description, specified = _cell(cells, indexes, "product_family_description")
            row.family_description_specified = specified
            row.family_description = family_description
            if family_description and not row.family:
                row.warnings.append(
                    "The family description was ignored because the row names no family.")
            elif len(family_description) > FAMILY_NAME_MAX:
                row.errors.append(
                    f"Product family description must be {FAMILY_NAME_MAX} characters or fewer.")
        if "active" in indexes:
            active_text, _specified = _cell(cells, indexes, "active")
            if active_text:
                token = active_text.casefold()
                if token in TRUE_VALUES:
                    row.active = True
                elif token in FALSE_VALUES:
                    row.active = False
                else:
                    row.errors.append(
                        "Active must be true, false, yes, no, y, n, 1, 0, or blank.")

        if row.family and not row.errors:
            texts = family_texts.setdefault(row.family, set())
            if row.family_description:
                texts.add(row.family_description)
        if row.item_number and not item_error:
            seen.setdefault(row.item_number, []).append(row)
        parsed.rows.append(row)

    if data_rows == 0 and not parsed.file_errors:
        parsed.file_errors.append("The file has no product rows.")
    for item, group in seen.items():
        if len(group) < 2:
            continue
        lines = ", ".join(str(row.line) for row in group)
        for row in group:
            row.errors.append(f"Item number {item} is repeated on rows {lines}.")
    for code, texts in family_texts.items():
        if len(texts) < 2:
            continue
        for row in parsed.rows:
            if row.family == code:
                row.errors.append(
                    f"Family {code} is given more than one description in this file.")
    return parsed


def short_name(description):
    return description[:SHORT_NAME]
