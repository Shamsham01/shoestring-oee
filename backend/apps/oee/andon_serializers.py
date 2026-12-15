"""Serializers for saved Andon TV views."""

from __future__ import annotations

import uuid

from django.core.exceptions import ValidationError
from django.utils.text import slugify

from apps.core.errors import ApiError
from apps.masterdata.models import AssemblyCell, Department, Station
from apps.oee.models import AndonView, AndonViewWorkstation, default_display_options

_WRITABLE = (
    "name", "description", "scope_type", "department", "zone", "workstation_ids",
    "layout_mode", "theme", "rotate_seconds", "refresh_seconds", "display_options",
    "is_default", "scope_department_ids", "scope_zone_ids",
)
_MAX_SCOPE_IDS = 40


def serialize_view(view: AndonView) -> dict:
    links = list(view.workstation_links.select_related("station").order_by("position", "pk"))
    return {
        "id": str(view.id),
        "name": view.name,
        "slug": view.slug,
        "description": view.description,
        "scope_type": view.scope_type,
        "department": _ref(view.department),
        "zone": _ref(view.zone),
        "workstation_ids": [str(link.station_id) for link in links],
        "scope_department_ids": [str(item) for item in (view.scope_department_ids or [])],
        "scope_zone_ids": [str(item) for item in (view.scope_zone_ids or [])],
        "scope_departments": _refs(Department, view.scope_department_ids),
        "scope_zones": _refs(AssemblyCell, view.scope_zone_ids),
        "layout_mode": view.layout_mode,
        "theme": view.theme,
        "rotate_seconds": view.rotate_seconds,
        "refresh_seconds": view.refresh_seconds,
        "display_options": view.display_options,
        "is_default": view.is_default,
        "created_at": view.created_at.isoformat(),
        "updated_at": view.updated_at.isoformat(),
    }


def _refs(model, ids):
    ids = [str(item) for item in (ids or [])]
    if not ids:
        return []
    rows = {str(row.id): row for row in model.objects.filter(pk__in=ids)}
    return [_ref(rows[item]) for item in ids if item in rows]


def _scope_ids(model, value, site, field):
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise ApiError(f"{field} must be a list of ids.", code="validation_error",
                       status_code=400, details={"field": field})
    ids: list[str] = []
    for raw in value:
        try:
            pk = str(uuid.UUID(str(raw)))
        except (ValueError, TypeError, AttributeError):
            raise ApiError(f"{field} must be a list of ids.", code="validation_error",
                           status_code=400, details={"field": field}) from None
        if pk not in ids:
            ids.append(pk)
    if len(ids) > _MAX_SCOPE_IDS:
        raise ApiError(f"{field} can hold at most {_MAX_SCOPE_IDS} ids.",
                       code="validation_error", status_code=400, details={"field": field})
    known = {str(pk) for pk in model.objects.filter(pk__in=ids, site=site)
             .values_list("pk", flat=True)}
    if any(pk not in known for pk in ids):
        raise ApiError(f"Unknown {field}.", code="not_found", status_code=404,
                       details={"field": field})
    return ids


def _ref(row):
    if row is None:
        return None
    return {"id": str(row.id), "code": row.code, "name": row.name}


def parse_write(body: dict, *, site, instance: AndonView | None = None) -> AndonView:
    if not isinstance(body, dict):
        raise ApiError("The request body must be a JSON object.", code="validation_error",
                       status_code=400)
    unknown = sorted(set(body) - set(_WRITABLE))
    if unknown:
        raise ApiError("The request contains fields the server does not accept.",
                       code="validation_error", status_code=400, details={"fields": unknown})
    view = instance or AndonView(site=site)
    if "name" in body:
        name = str(body["name"] or "").strip()
        if not name:
            raise ApiError("name is required.", code="validation_error", status_code=400,
                           details={"field": "name"})
        view.name = name
    elif instance is None:
        raise ApiError("name is required.", code="validation_error", status_code=400,
                       details={"field": "name"})
    for field in ("description", "scope_type", "layout_mode", "theme"):
        if field in body:
            setattr(view, field, body[field])
    if "rotate_seconds" in body:
        view.rotate_seconds = _int_field(body["rotate_seconds"], "rotate_seconds", minimum=0)
    if "refresh_seconds" in body:
        view.refresh_seconds = _int_field(
            body["refresh_seconds"], "refresh_seconds", minimum=5, maximum=120)
    if "is_default" in body:
        view.is_default = bool(body["is_default"])
    if "display_options" in body:
        view.display_options = _display_options(body["display_options"], instance)
    if "department" in body:
        view.department = _load_scoped(Department, body["department"], site, "department")
    if "zone" in body:
        view.zone = _load_scoped(AssemblyCell, body["zone"], site, "zone")
    if "scope_department_ids" in body:
        view.scope_department_ids = _scope_ids(
            Department, body["scope_department_ids"], site, "scope_department_ids")
    if "scope_zone_ids" in body:
        view.scope_zone_ids = _scope_ids(
            AssemblyCell, body["scope_zone_ids"], site, "scope_zone_ids")
    if view.scope_type != "SELECTION":
        # Switching back to site, one department, one zone or workstations clears the lists.
        view.scope_department_ids = []
        view.scope_zone_ids = []
    workstation_ids = body.get("workstation_ids")
    if instance is None and "workstation_ids" not in body:
        workstation_ids = []
    if view.scope_type == "DEPARTMENT" and view.department_id is None and "department" not in body:
        raise ApiError("department is required for department scope.", code="validation_error",
                       status_code=400, details={"field": "department"})
    if view.scope_type == "ZONE" and view.zone_id is None and "zone" not in body:
        raise ApiError("zone is required for zone scope.", code="validation_error",
                       status_code=400, details={"field": "zone"})
    if not view.slug and view.name:
        view.slug = view._unique_slug(slugify(view.name) or "view")
    try:
        view.full_clean()
    except ValidationError as exc:
        details = exc.message_dict if hasattr(exc, "message_dict") else {"messages": exc.messages}
        raise ApiError("The record is not valid.", code="validation_error", status_code=400,
                       details=details) from exc
    return view, workstation_ids if workstation_ids is not None else None


def _display_options(value, instance=None) -> dict:
    base = default_display_options()
    if instance is not None:
        for flag in ("show_reason_needed", "show_loss_ticker",
                     "show_shift_target", "rotate_tv_pages"):
            base[flag] = False
        base.update(instance.display_options)
    if value is None:
        return base
    if not isinstance(value, dict):
        raise ApiError("display_options must be an object.", code="validation_error",
                       status_code=400, details={"field": "display_options"})
    allowed = set(base)
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise ApiError("Unknown display_options keys.", code="validation_error", status_code=400,
                       details={"fields": unknown})
    merged = dict(base)
    for key, raw in value.items():
        if key == "cards_per_page":
            merged[key] = _int_field(raw, "cards_per_page", minimum=1, maximum=24)
        elif key in {"cells_dwell", "oee_dwell", "pareto_dwell"}:
            merged[key] = _int_field(raw, key, minimum=5, maximum=120)
        elif key in {"show_reason_needed", "show_loss_ticker", "rotate_tv_pages",
                     "page_cells", "page_oee", "page_pareto", "show_shift_target"}:
            if not isinstance(raw, bool):
                raise ApiError("Expected a boolean.", code="validation_error",
                               status_code=400, details={"field": key})
            merged[key] = raw
        else:
            merged[key] = bool(raw)
    if merged["rotate_tv_pages"] and not any(
        merged[key] for key in ("page_cells", "page_oee", "page_pareto")
    ):
        raise ApiError("Choose at least one rotating page.", code="validation_error",
                       status_code=400, details={"field": "display_options"})
    return merged


def _int_field(value, field, *, minimum=None, maximum=None):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ApiError(f"{field} must be a whole number.", code="validation_error",
                       status_code=400, details={"field": field}) from None
    if minimum is not None and number < minimum:
        raise ApiError(f"{field} must be at least {minimum}.", code="validation_error",
                       status_code=400, details={"field": field})
    if maximum is not None and number > maximum:
        raise ApiError(f"{field} must be at most {maximum}.", code="validation_error",
                       status_code=400, details={"field": field})
    return number


def _load_scoped(model, value, site, field):
    if value in (None, ""):
        return None
    try:
        pk = uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise ApiError(f"Unknown {field}.", code="validation_error", status_code=400,
                       details={"field": field}) from None
    row = model.objects.filter(pk=pk, site=site).first()
    if row is None:
        raise ApiError(
            f"Unknown {field}.", code="not_found", status_code=404, details={"field": field})
    return row


def save_workstations(view: AndonView, workstation_ids: list | None):
    if workstation_ids is None:
        return
    if view.scope_type != "WORKSTATIONS":
        AndonViewWorkstation.objects.filter(view=view).delete()
        return
    stations = []
    for position, raw in enumerate(workstation_ids):
        try:
            pk = uuid.UUID(str(raw))
        except (ValueError, TypeError, AttributeError):
            raise ApiError("Unknown workstation.", code="validation_error", status_code=400,
                           details={"field": "workstation_ids"}) from None
        row = Station.objects.filter(pk=pk, site=view.site, is_active=True).first()
        if row is None:
            raise ApiError("Unknown workstation.", code="not_found", status_code=404,
                           details={"field": "workstation_ids"})
        stations.append((position, row))
    AndonViewWorkstation.objects.filter(view=view).delete()
    AndonViewWorkstation.objects.bulk_create([
        AndonViewWorkstation(view=view, station=station, position=position)
        for position, station in stations
    ])
