"""Parse a schedule CSV. This module does not touch the database.

Required columns: order_number, item_number, planned_quantity.
Optional columns: operation, workstation, planned_start, due_date, priority, cancelled.
Headers are exact. CSV files are read as UTF-8 (with optional BOM) or, when that
fails, Windows-1252. Excel is not part of this release.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from apps.masterdata.item_codes import item_code_error, normalize_item_code

MAX_QUANTITY = 2_147_483_647
MAX_PRIORITY = 1_000_000
REQUIRED = ("order_number", "item_number", "planned_quantity")
OPTIONAL = (
    "operation",
    "workstation",
    "planned_start",
    "due_date",
    "priority",
    "cancelled",
)
ALLOWED = REQUIRED + OPTIONAL
TRUE_VALUES = {"true", "yes", "y", "1"}
FALSE_VALUES = {"false", "no", "n", "0"}
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}$")

TEMPLATE = (
    "order_number,item_number,planned_quantity,operation,workstation,"
    "planned_start,due_date,priority,cancelled\n"
    "SYN-ORD-100,SYN-WIDGET-100,40,OP20,ST-01,2026-12-15T06:00:00Z,2026-12-20,1,false\n"
    "SYN-ORD-101,SYN-WIDGET-101,10,,,,,0,\n"
)


@dataclass
class ParsedRow:
    line: int
    order_number: str = ""
    item_number: str = ""
    planned_quantity: int | None = None
    operation: str = ""
    workstation: str = ""
    planned_start: str = ""
    due_date: date | None = None
    due_specified: bool = False
    priority: int | None = None
    priority_specified: bool = False
    cancelled: bool | None = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def plans_job(self) -> bool:
        return bool(self.operation or self.workstation)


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
        return "schedule.csv"
    return name[:255]


def _cell(row, header, name):
    if name not in header:
        return "", False
    index = header[name]
    if index >= len(row):
        return "", True
    return row[index].strip(), True


def _code(raw, label):
    if not raw:
        return "", ""
    error = item_code_error(raw, label)
    return normalize_item_code(raw), error


def _quantity(raw):
    if not raw:
        return None, "Planned quantity is required."
    if not raw.isdigit():
        return None, "Planned quantity must be a whole number of at least 1."
    value = int(raw)
    if not 1 <= value <= MAX_QUANTITY:
        return None, "Planned quantity must be a whole number of at least 1."
    return value, ""


def _priority(raw):
    if not raw:
        return None, ""
    sign = 1
    body = raw
    if raw[0] in "+-":
        sign = -1 if raw[0] == "-" else 1
        body = raw[1:]
    if not body.isdigit():
        return None, "Priority must be a whole number."
    value = sign * int(body)
    if not -MAX_PRIORITY <= value <= MAX_PRIORITY:
        return None, "Priority must be a whole number between -1000000 and 1000000."
    return value, ""


def _due(raw):
    if not raw:
        return None, False, ""
    if not _DATE.match(raw):
        return None, True, "Due date must be YYYY-MM-DD."
    try:
        return date.fromisoformat(raw), True, ""
    except ValueError:
        return None, True, "Due date must be YYYY-MM-DD."


def _start(raw):
    if not raw:
        return ""
    if _DATE.match(raw):
        try:
            date.fromisoformat(raw)
        except ValueError:
            return "Planned start must be a date (YYYY-MM-DD) or an ISO-8601 time."
        return ""
    try:
        datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return "Planned start must be a date (YYYY-MM-DD) or an ISO-8601 time."
    return ""


def _cancelled(raw):
    if not raw:
        return None, ""
    token = raw.casefold()
    if token in TRUE_VALUES:
        return True, ""
    if token in FALSE_VALUES:
        return False, ""
    return None, "Cancelled must be true, false, yes, no, y, n, 1, 0, or blank."


def _decode(raw):
    if not raw.strip():
        return None, "The file is empty."
    if raw[:2] == b"PK":
        return None, "This import accepts a CSV file. Excel is not part of this release."
    try:
        return raw.decode("utf-8-sig"), None
    except UnicodeDecodeError:
        try:
            return raw.decode("cp1252"), None
        except UnicodeDecodeError:
            return None, "The file is not readable as UTF-8 or Windows CSV text."


def parse_schedule(raw, file_name):
    checksum = hashlib.sha256(raw).hexdigest()
    parsed = ParsedFile(checksum=checksum, file_name=file_name)
    if file_name.lower().endswith(".xlsx"):
        parsed.file_errors.append(
            "This import accepts a CSV file. Excel is not part of this release.")
        return parsed
    text, error = _decode(raw)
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
    seen = {}
    data_rows = 0
    for offset, cells in enumerate(reader, start=2):
        if not any(cell.strip() for cell in cells):
            continue
        data_rows += 1
        row = ParsedRow(line=offset)
        order_number, present = _cell(cells, indexes, "order_number")
        item_number, _item_present = _cell(cells, indexes, "item_number")
        quantity_text, _qty_present = _cell(cells, indexes, "planned_quantity")
        row.order_number, order_error = _code(order_number, "Order number")
        if order_error:
            row.errors.append(order_error)
        elif not present:
            row.errors.append("Order number is required.")
        row.item_number, item_error = _code(item_number, "Item number")
        if item_error:
            row.errors.append(item_error)
        quantity, quantity_error = _quantity(quantity_text)
        if quantity_error:
            row.errors.append(quantity_error)
        else:
            row.planned_quantity = quantity

        operation, _op_present = _cell(cells, indexes, "operation")
        workstation, _station_present = _cell(cells, indexes, "workstation")
        row.operation, operation_error = _code(operation, "Operation")
        if operation_error:
            row.errors.append(operation_error)
        row.workstation, station_error = _code(workstation, "Workstation")
        if station_error:
            row.errors.append(station_error)
        if bool(row.operation) != bool(row.workstation):
            row.errors.append(
                "Name both operation and workstation to plan a job, or leave both blank.")

        start, _start_present = _cell(cells, indexes, "planned_start")
        start_error = _start(start)
        if start_error:
            row.errors.append(start_error)
        else:
            row.planned_start = start
        due, due_specified, due_error = _due(_cell(cells, indexes, "due_date")[0])
        if due_error:
            row.errors.append(due_error)
        else:
            row.due_date = due
            row.due_specified = due_specified
        priority, priority_error = _priority(_cell(cells, indexes, "priority")[0])
        if priority_error:
            row.errors.append(priority_error)
        else:
            row.priority = priority
            row.priority_specified = priority is not None
        cancelled, cancelled_error = _cancelled(_cell(cells, indexes, "cancelled")[0])
        if cancelled_error:
            row.errors.append(cancelled_error)
        else:
            row.cancelled = cancelled

        if row.order_number and not order_error:
            seen.setdefault(row.order_number, []).append(row)
        parsed.rows.append(row)

    if data_rows == 0 and not parsed.file_errors:
        parsed.file_errors.append("The file has no schedule rows.")
    for number, group in seen.items():
        if len(group) < 2:
            continue
        lines = ", ".join(str(row.line) for row in group)
        for row in group:
            row.errors.append(f"Order number {number} is repeated on rows {lines}.")
    return parsed
