"""Parse a product-catalogue upload (.csv or .xlsx). This module does not touch the database.

Columns, in order they may appear: item_number and description are required.
product_family, product_family_description and active are optional. A file that
has only the two required columns is valid. Headers are exact. CSV files are
read as UTF-8 (with optional BOM) or, when that fails, Windows-1252 (cp1252).
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field

MAX_BYTES = 32 * 1024 * 1024
SAMPLE_LIMIT = 20
ERROR_SAMPLE_LIMIT = 100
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
_XLSX_MAGIC = b"PK\x03\x04"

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


def _normalize_spaces(value):
    return re.sub(r"\s+", " ", value.strip())


def _family_label(value, label):
    if not value:
        return "", ""
    normalized = _normalize_spaces(value)
    if not normalized:
        return "", ""
    if _control(normalized):
        return normalized, (
            f"{label} cannot contain a line break or other control character.")
    if len(normalized) > CODE_MAX:
        return normalized, f"{label} must be {CODE_MAX} characters or fewer."
    return normalized, ""


def _cell(row, header, name):
    if name not in header:
        return "", False
    index = header[name]
    if index >= len(row):
        return "", True
    return row[index].strip(), True


def _parse_active_value(raw):
    """Parse active from a string cell or an Excel-native value."""
    if raw is None:
        return None, None
    if isinstance(raw, bool):
        return raw, None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        if raw in (0, 0.0):
            return False, None
        if raw in (1, 1.0):
            return True, None
    text = str(raw).strip()
    if not text:
        return None, None
    token = text.casefold()
    if token in TRUE_VALUES:
        return True, None
    if token in FALSE_VALUES:
        return False, None
    return None, "Active must be true, false, yes, no, y, n, 1, 0, or blank."


def _cell_string(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isfinite(value) and value == int(value):
            return str(int(value))
        return str(value)
    return str(value).strip()


def _decode_csv_text(raw):
    if not raw.strip():
        return None, "The file is empty."
    try:
        return raw.decode("utf-8-sig"), None
    except UnicodeDecodeError:
        try:
            return raw.decode("cp1252"), None
        except UnicodeDecodeError:
            return None, (
                "The file is not readable as UTF-8 or Windows CSV text. "
                "Save the spreadsheet as CSV UTF-8 or upload an .xlsx workbook."
            )


def _is_xlsx(raw, file_name):
    if file_name.lower().endswith(".xlsx"):
        return True
    return raw[:4] == _XLSX_MAGIC


def parse_catalogue(raw, file_name):
    """Parse a catalogue upload as CSV or Excel (.xlsx)."""
    if _is_xlsx(raw, file_name):
        return parse_xlsx(raw, file_name)
    return parse_csv(raw, file_name)


def parse_csv(raw, file_name):
    checksum = hashlib.sha256(raw).hexdigest()
    parsed = ParsedFile(checksum=checksum, file_name=file_name)
    text, error = _decode_csv_text(raw)
    if error:
        parsed.file_errors.append(error)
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
    return _parse_sheet(parsed, header_row, _csv_rows(reader, start_line=2))


def parse_xlsx(raw, file_name):
    checksum = hashlib.sha256(raw).hexdigest()
    parsed = ParsedFile(checksum=checksum, file_name=file_name)
    try:
        from openpyxl import load_workbook
        from openpyxl.utils.exceptions import InvalidFileException
    except ImportError:
        parsed.file_errors.append("Excel import is not available on this server.")
        return parsed

    if not raw:
        parsed.file_errors.append("The file is empty.")
        return parsed
    if raw[:4] != _XLSX_MAGIC:
        parsed.file_errors.append("The file is not a valid .xlsx workbook.")
        return parsed

    try:
        workbook = load_workbook(
            filename=io.BytesIO(raw),
            read_only=True,
            data_only=True,
        )
    except (InvalidFileException, zipfile.BadZipFile, KeyError, OSError):
        parsed.file_errors.append(
            "The file is not a valid .xlsx workbook. "
            "If it is password-protected, remove the password and try again.")
        return parsed

    try:
        sheet = workbook.active
        row_iter = sheet.iter_rows(values_only=True)
        try:
            header_row = next(row_iter)
        except StopIteration:
            parsed.file_errors.append("The file has no header row.")
            return parsed
        header = [_cell_string(cell) for cell in header_row]
        active_index = header.index("active") if "active" in header else None
        return _parse_sheet(
            parsed,
            header,
            _xlsx_rows(row_iter, start_line=2, active_index=active_index),
        )
    finally:
        workbook.close()


def _csv_rows(reader, start_line):
    for offset, cells in enumerate(reader, start=start_line):
        yield offset, list(cells), {}


def _xlsx_rows(row_iter, start_line, active_index):
    line = start_line
    for cells in row_iter:
        if not any(cell is not None and str(cell).strip() for cell in cells):
            continue
        if active_index is not None and active_index < len(cells):
            raw_active = cells[active_index]
        else:
            raw_active = None
        str_cells = [_cell_string(cell) for cell in cells]
        yield line, str_cells, {"active_raw": raw_active}
        line += 1


def _parse_sheet(parsed, header_row, rows: Iterator):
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
    for offset, cells, extras in rows:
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
            normalized, family_error = _family_label(family, "Product family")
            row.family = normalized
            if family_error:
                row.errors.append(family_error)
        if "product_family_description" in indexes:
            family_description, specified = _cell(cells, indexes, "product_family_description")
            row.family_description_specified = specified
            if family_description:
                row.family_description = _normalize_spaces(family_description)
            else:
                row.family_description = ""
            if family_description and not row.family:
                row.warnings.append(
                    "The family description was ignored because the row names no family.")
            elif len(row.family_description) > FAMILY_NAME_MAX:
                row.errors.append(
                    f"Product family description must be {FAMILY_NAME_MAX} characters or fewer.")
        if "active" in indexes:
            active_text, _specified = _cell(cells, indexes, "active")
            raw_active = extras["active_raw"] if "active_raw" in extras else active_text
            active, active_error = _parse_active_value(raw_active)
            if active_error:
                row.errors.append(active_error)
            else:
                row.active = active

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
