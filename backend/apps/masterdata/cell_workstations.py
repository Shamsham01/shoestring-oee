"""Transactional route editing; schedule creation takes the same cell lock."""

from django.db import transaction
from django.db.models import F

from apps.core.errors import ApiError
from apps.masterdata.models import ProductionCell, Station


def locked_cell(cell_id, *, site=None):
    rows = ProductionCell.objects.select_for_update(no_key=True).filter(pk=cell_id)
    if site is not None:
        rows = rows.filter(site=site)
    cell = rows.first()
    if cell is None:
        raise ApiError("Unknown production cell.", code="not_found", status_code=404)
    return cell


def require_editable(cell, *, require_active=True):
    if require_active and not cell.is_active:
        raise ApiError("Activate the production cell before editing its workstations.",
                       code="inactive_cell", status_code=409)
    if cell.orders.exists():
        raise ApiError(
            "This pull route has schedule history and cannot be changed.",
            code="route_locked", status_code=409)


def _ordered_rows(cell):
    return list(cell.stations.order_by("step_sequence", "code", "id"))


def _write_order(cell, rows):
    active = [row for row in rows if row.is_active]
    inactive = [row for row in rows if not row.is_active]
    highest = max((row.step_sequence or 0 for row in rows), default=0)
    # Clear the conditional unique output and avoid colliding with occupied step
    # numbers before assigning the final positions. This stays inside the lock.
    cell.stations.update(is_output_station=False, step_sequence=F("step_sequence") + highest + 1)
    exit_id = active[-1].id if active else None
    for step, row in enumerate(active + inactive, start=1):
        row.step_sequence = step
        row.is_output_station = row.id == exit_id
        row.save(update_fields={"step_sequence", "is_output_station", "updated_at"})
    return active


def require_unused_workstation(station):
    state = getattr(station, "production_state", None)
    if (station.sessions.exists() or station.assigned_jobs.exists()
            or state is not None and state.last_event_id is not None):
        raise ApiError("Only workstations without job history can move between routes.",
                       code="record_in_use", status_code=409)


@transaction.atomic
def append_workstation(cell_id, *, code=None, name=None, station_id=None, site=None):
    cell = locked_cell(cell_id, site=site)
    require_editable(cell)
    if station_id is None:
        station = Station(code=code, name=name)
    else:
        station = Station.objects.select_for_update().filter(
            pk=station_id, site=cell.site, production_cell__isnull=True, is_active=True).first()
        if station is None:
            raise ApiError("Choose an active standalone workstation from this site.",
                           code="validation_error", status_code=400)
        require_unused_workstation(station)
    station.production_cell = cell
    if station.is_pull_step:
        highest = max((row.step_sequence or 0 for row in _ordered_rows(cell)), default=0)
        station.step_sequence = highest + 1
        station.is_output_station = False
    station.full_clean()
    station.save()
    if station.is_pull_step:
        _write_order(cell, _ordered_rows(cell))
        station.refresh_from_db()
    return station


@transaction.atomic
def reorder_workstations(cell_id, station_ids, *, site=None):
    cell = locked_cell(cell_id, site=site)
    require_editable(cell)
    if cell.flow_mode != ProductionCell.FlowMode.PULL:
        raise ApiError("Only a pull cell has an ordered route.", code="validation_error",
                       status_code=400)
    rows = _ordered_rows(cell)
    active = {row.id: row for row in rows if row.is_active}
    if len(active) != len(station_ids) or set(station_ids) != set(active):
        raise ApiError("Send every active workstation in this cell exactly once.",
                       code="validation_error", status_code=400)
    return _write_order(cell, [active[ident] for ident in station_ids]
                        + [row for row in rows if not row.is_active])


@transaction.atomic
def remove_from_cell(cell_id, station_id, *, site):
    cell = locked_cell(cell_id, site=site)
    require_editable(cell, require_active=False)
    station = Station.objects.select_for_update().filter(
        pk=station_id, site=site, production_cell=cell).first()
    if station is None:
        raise ApiError("That workstation is not assigned to this cell.",
                       code="not_found", status_code=404)
    require_unused_workstation(station)
    is_step = station.is_pull_step
    station.production_cell = None
    station.step_sequence = None
    station.is_output_station = True
    station.save(update_fields={
        "production_cell", "step_sequence", "is_output_station", "updated_at",
    })
    if is_step:
        _write_order(cell, _ordered_rows(cell))


def ensure_no_dependants(row):
    """Do not let ORM cascades silently remove configuration or history."""
    for relation in row._meta.get_fields(include_hidden=True):
        if not relation.auto_created or relation.concrete:
            continue
        if not (relation.one_to_many or relation.one_to_one):
            continue
        dependants = relation.related_model._base_manager.filter(
            **{relation.field.attname: row.pk})
        if relation.related_model._meta.label_lower == "jobs.workstationstate":
            # The automatically created empty projection is disposable, not history.
            dependants = dependants.exclude(last_event__isnull=True, current_session__isnull=True)
        if dependants.exists():
            raise ApiError("This record is in use. Deactivate it instead of deleting it.",
                           code="record_in_use", status_code=409)


@transaction.atomic
def delete_workstation(station_id, *, site):
    # Same lock order as a schedule/route edit.
    row = Station.objects.filter(site=site, pk=station_id).first()
    if row is None:
        raise ApiError("Unknown workstation.", code="not_found", status_code=404)
    cell = locked_cell(row.production_cell_id, site=site) if row.production_cell_id else None
    row = Station.objects.select_for_update().get(pk=station_id, site=site)
    if row.production_cell_id != (cell.id if cell else None):
        raise ApiError("The workstation moved. Reload and try again.", code="route_changed",
                       status_code=409)
    if cell:
        require_editable(cell, require_active=False)
    ensure_no_dependants(row)
    is_step = row.is_pull_step
    row.delete()
    if is_step:
        _write_order(cell, _ordered_rows(cell))
