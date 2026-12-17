"""Serialised site → department → assembly area → workstation context."""

from __future__ import annotations

from apps.masterdata.models import AssemblyCell, Site, Station


def _ref(row):
    if row is None:
        return None
    return {"id": row.id, "code": row.code, "name": row.name}


def area_payload(cell: AssemblyCell | None) -> dict | None:
    if cell is None:
        return None
    department = None if cell.department_id is None else cell.department
    return {
        "id": cell.id,
        "code": cell.code,
        "name": cell.name,
        "department": _ref(department),
    }


def workstation_payload(
    station: Station,
    *,
    site: Site | None = None,
    cell: AssemblyCell | None = None,
) -> dict:
    site = site if site is not None else station.site
    cell = cell if cell is not None else station.cell
    department = None
    if cell is not None and cell.department_id is not None:
        department = cell.department
    return {
        "id": station.id,
        "code": station.code,
        "name": station.name,
        "site": station.site_id,
        "cell": station.cell_id,
        "area": station.cell_id,
        "is_active": station.is_active,
        "production_cell": (
            None if not station.production_cell_id else
            {**_ref(station.production_cell), "flow_mode": station.production_cell.flow_mode}),
        "step_sequence": station.step_sequence,
        "is_output_station": station.is_output_station,
        "site_detail": _ref(site),
        "department": _ref(department),
        "area_detail": area_payload(cell),
        "standard_manning": _manning(station.standard_manning),
    }


def _manning(value):
    if value is None:
        return None
    return f"{value:.2f}"
