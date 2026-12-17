"""Scope resolution, locked plan writes, and the no-cost TV read model."""

from collections import defaultdict
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.roles import Role
from apps.calendar.models import Shift
from apps.calendar.services import _shift_runs
from apps.calendar.spans import wall_to_utc
from apps.core.errors import ApiError
from apps.masterdata.models import AssemblyCell, Department, ProductionCell, Site, Station

from .models import ManningAssignment, ManningPlan


def validate(row):
    try:
        row.full_clean()
    except ValidationError as exc:
        raise ApiError(
            "Check the manning details.", code="validation_error", details=exc.message_dict,
        ) from exc


def lock_site(site):
    # One lock order for create/update/delete/copy/split, including overlapping plans
    # from different dates or calendar shifts. The planner is the only write path.
    Site.objects.select_for_update().only("id").get(pk=site.pk)


def operators():
    return get_user_model().objects.filter(
        is_active=True, groups__name=Role.OPERATOR,
    ).order_by("first_name", "last_name", "username")


def operator_ref(row):
    return {"id": row.pk, "name": row.get_full_name() or row.get_username()}


def ref(row):
    return {"id": str(row.pk), "name": row.name, "code": row.code}


def station_ref(row):
    area = row.cell if row.cell_id else None
    return {
        **ref(row),
        "department": ref(area.department) if area and area.department_id else None,
        "area": ref(area) if area else None,
        "production_cell": ref(row.production_cell) if row.production_cell_id else None,
        "step_sequence": row.step_sequence,
        "is_output_station": row.is_output_station,
    }


def shift_ref(row):
    if row is None:
        return None
    return {
        "id": str(row.pk), "name": row.name, "start_time": str(row.local_start),
        "end_time": str(row.local_end),
    }


def site_ref(site):
    return {"id": str(site.pk), "name": site.name, "time_zone": site.time_zone}


def plan_ref(plan):
    return {"id": str(plan.pk), "date": plan.date.isoformat(), "shift": shift_ref(plan.shift)}


def assignment_ref(row, zone):
    return {
        "id": str(row.pk), "plan": str(row.plan_id), "workstation": ref(row.workstation),
        "operator": operator_ref(row.operator), "note": row.note,
        "start_time": row.starts_at.astimezone(zone).time().isoformat(),
        "end_time": row.ends_at.astimezone(zone).time().isoformat(),
        "starts_at": row.starts_at.isoformat(), "ends_at": row.ends_at.isoformat(),
    }


def today(site, now=None):
    return (now or timezone.now()).astimezone(ZoneInfo(site.time_zone)).date()


def _one(rows, pk, label):
    row = rows.filter(pk=pk).first()
    if row is None:
        raise ApiError(f"Unknown {label} at this site.", code="not_found", status_code=404)
    return row


def stations(site, scope, *, include_inactive=False):
    rows = Station.objects.filter(site=site)
    if not include_inactive:
        rows = rows.filter(is_active=True)
    rows = rows.select_related("cell__department", "production_cell").only(
        "id", "name", "code", "is_active", "site_id", "cell_id",
        "step_sequence", "is_output_station", "production_cell_id",
        "production_cell__id", "production_cell__name", "production_cell__code",
        "cell__id", "cell__name", "cell__code", "cell__department_id",
        "cell__department__id", "cell__department__name", "cell__department__code",
    ).order_by("code", "id")
    if "department" in scope:
        department = _one(
            Department.objects.filter(site=site), scope["department"], "department")
        rows = rows.filter(cell__department=department)
    if "area" in scope:
        area = _one(AssemblyCell.objects.filter(site=site), scope["area"], "assembly area")
        rows = rows.filter(cell=area)
    if "workstation" in scope:
        station = _one(Station.objects.filter(site=site), scope["workstation"], "workstation")
        rows = rows.filter(pk=station.pk)
    return rows


def options(site, day):
    shifts = Shift.objects.filter(site=site, effective_from__lte=day).filter(
        Q(effective_to=None) | Q(effective_to__gte=day),
    )
    return {
        "site": site_ref(site), "date": day.isoformat(),
        "operators": [operator_ref(user) for user in operators()],
        "shifts": [shift_ref(shift) for shift in shifts if _shift_runs(shift, day)],
        "production_cells": [
            {
                **ref(cell),
                "area": ref(cell.area),
                "department": ref(cell.area.department) if cell.area.department_id else None,
            }
            for cell in ProductionCell.objects.filter(site=site, is_active=True)
            .select_related("area__department").order_by("code", "id")
        ],
        "workstations": [station_ref(station) for station in stations(site, {})],
    }


def plans(site):
    return ManningPlan.objects.filter(site=site).select_related("site", "shift")


def assignments(site):
    return ManningAssignment.objects.filter(plan__site=site).select_related(
        "plan__site", "plan__shift", "operator", "workstation__cell",
    )


def plan_for(site, pk):
    return _one(plans(site), pk, "manning plan")


def assignment_for(site, pk):
    return _one(assignments(site), pk, "manning assignment")


def get_shift(site, pk):
    return None if pk is None else _one(Shift.objects.filter(site=site), pk, "shift")


def _set_clocks(row, start, end):
    if start == end:
        raise ApiError("Start and end must be different.", code="validation_error")
    try:
        row.starts_at = row.plan.to_instant(start)
        row.ends_at = row.plan.to_instant(end, is_end=True)
    except ValidationError as exc:
        raise ApiError(
            "This time does not exist in the site's timezone.", code="validation_error",
            details=exc.message_dict,
        ) from exc


def _clocks(row, zone):
    return row.starts_at.astimezone(zone).time(), row.ends_at.astimezone(zone).time()


def _check_overlap(row, *, exclude_plan_id=None, pending=()):
    collisions = row.overlaps()
    if exclude_plan_id:
        collisions = collisions.exclude(plan_id=exclude_plan_id)
    collision = collisions.select_related("workstation").first()
    if collision is None:
        collision = next((
            other for other in pending if other.operator_id == row.operator_id
            and other.starts_at < row.ends_at and other.ends_at > row.starts_at
        ), None)
    if collision:
        raise ApiError(
            f"{operator_ref(row.operator)['name']} already has a block at "
            f"{collision.workstation.name} during this time.",
            code="manning_overlap", status_code=409,
            details={"assignment": str(collision.pk)},
        )


def _check_block(row, **kwargs):
    # Report malformed windows before querying overlap. Check the authoritative
    # half-open windows under the site lock, even across different plan IDs.
    try:
        row.clean_window()
        if not row.operator.is_active:
            raise ValidationError({"operator": "Choose an active operator."})
    except ValidationError as exc:
        raise ApiError(
            "Check the assignment times and workstation.", code="validation_error",
            details=exc.message_dict,
        ) from exc
    _check_overlap(row, **kwargs)


def _ensure_unique(plan):
    if plans(plan.site).filter(date=plan.date, shift=plan.shift).exclude(pk=plan.pk).exists():
        raise ApiError(
            "There is already a manning plan for this date and shift.",
            code="manning_plan_exists", status_code=409,
        )


@transaction.atomic
def save_plan(site, data, pk=None):
    lock_site(site)
    plan = plan_for(site, pk) if pk else ManningPlan(site=site)
    existing = list(assignments(site).filter(plan=plan)) if pk else []
    if "date" in data:
        plan.date = data["date"]
    if "shift" in data:
        plan.shift = get_shift(site, data["shift"])
    _ensure_unique(plan)
    validate(plan)
    staged = []
    zone = ZoneInfo(site.time_zone)
    for row in existing:
        start, end = _clocks(row, zone)
        row.plan = plan
        _set_clocks(row, start, end)
        _check_block(row, exclude_plan_id=plan.pk, pending=staged)
        staged.append(row)
    plan.save()
    for row in staged:
        row.save(update_fields=["starts_at", "ends_at"])
    return plan


@transaction.atomic
def delete_plan(site, pk):
    lock_site(site)
    plan_for(site, pk).delete()


@transaction.atomic
def save_assignment(site, data, pk=None):
    lock_site(site)
    row = assignment_for(site, pk) if pk else ManningAssignment()
    start, end = _clocks(row, ZoneInfo(site.time_zone)) if pk else (None, None)
    if "plan" in data:
        row.plan = plan_for(site, data["plan"])
    if "workstation" in data:
        row.workstation = _one(stations(site, {}), data["workstation"], "active workstation")
    if "operator" in data:
        row.operator = _one(operators(), data["operator"], "active operator")
    if "note" in data:
        row.note = data["note"]
    _set_clocks(row, data.get("start_time", start), data.get("end_time", end))
    _check_block(row)
    row.save()
    return row


@transaction.atomic
def delete_assignment(site, pk):
    lock_site(site)
    assignment_for(site, pk).delete()


@transaction.atomic
def split_assignment(site, pk, data):
    lock_site(site)
    row = assignment_for(site, pk)
    station = _one(stations(site, {}), data["workstation"], "active workstation")
    if station.pk == row.workstation_id:
        raise ApiError("Choose a different workstation for the move.", code="validation_error")
    try:
        point = row.plan.to_instant(data["start_time"])
    except ValidationError as exc:
        raise ApiError(
            "This time does not exist in the site's timezone.", code="validation_error",
            details=exc.message_dict,
        ) from exc
    if not row.starts_at < point < row.ends_at:
        raise ApiError("Choose a move time inside the block.", code="validation_error")
    tail = ManningAssignment(
        plan=row.plan, operator=row.operator, workstation=station,
        starts_at=point, ends_at=row.ends_at, note=row.note,
    )
    row.ends_at = point
    row.save(update_fields=["ends_at"])
    _check_block(tail)
    tail.save()
    return tail


@transaction.atomic
def copy_plan(site, data):
    lock_site(site)
    day = data["date"]
    shift = get_shift(site, data.get("shift"))
    source_shift = get_shift(site, data["source_shift"]) if "source_shift" in data else shift
    source_rows = plans(site).filter(shift=source_shift, assignments__isnull=False)
    if "source_date" in data:
        source_rows = source_rows.filter(date=data["source_date"])
    else:
        source_rows = source_rows.filter(date__lt=day)
    source = source_rows.first()
    if source is None:
        raise ApiError(
            "No earlier populated plan was found for that shift.", code="not_found",
            status_code=404,
        )
    target = plans(site).filter(date=day, shift=shift).first()
    if target is not None and target.assignments.exists():
        raise ApiError(
            "The destination already has assignments. Nothing was copied.",
            code="manning_plan_exists", status_code=409,
        )
    target = target or ManningPlan(site=site, date=day, shift=shift)
    validate(target)
    if source.bounds()[1] > target.bounds()[0]:
        raise ApiError(
            "The source shift must finish before the destination starts.",
            code="validation_error",
        )
    target.save()
    staged = []
    zone = ZoneInfo(site.time_zone)
    source_origin = datetime.combine(
        source.date, source.shift.local_start if source.shift_id else time.min)
    target_origin = datetime.combine(day, target.shift.local_start if target.shift_id else time.min)

    def shifted(instant):
        local = instant.astimezone(zone).replace(tzinfo=None)
        wall = target_origin + (local - source_origin)
        new = wall_to_utc(wall, zone)
        if new.astimezone(zone).replace(tzinfo=None) != wall:
            raise ApiError(
                "The copied block falls in a skipped local hour. Nothing was copied.",
                code="validation_error",
            )
        return new

    for original in assignments(site).filter(plan=source):
        row = ManningAssignment(
            plan=target, workstation=original.workstation, operator=original.operator,
            note=original.note, starts_at=shifted(original.starts_at),
            ends_at=shifted(original.ends_at),
        )
        _check_block(row, pending=staged)
        staged.append(row)
    ManningAssignment.objects.bulk_create(staged)
    return target


def live(site, query, now=None):
    now = now or timezone.now()
    zone = ZoneInfo(site.time_zone)
    local_day = today(site, now)
    chosen_day = query.get("date", local_day)
    visible = list(stations(site, query, include_inactive=True))
    station_ids = {row.pk for row in visible}
    candidate_plans = plans(site).filter(assignments__workstation_id__in=station_ids).distinct()
    if "date" in query:
        candidate_plans = candidate_plans.filter(date=chosen_day)
    else:
        candidate_plans = candidate_plans.filter(
            date__in=[local_day - timedelta(days=1), local_day],
        )
    if "shift" in query:
        selected_shift = get_shift(site, query["shift"])
        candidate_plans = candidate_plans.filter(shift=selected_shift)
    else:
        selected_shift = None
    candidates = list(candidate_plans)
    active = [plan for plan in candidates if plan.bounds()[0] <= now < plan.bounds()[1]]
    # Prefer a named active shift over an unlinked daily plan. At an overnight
    # handover don't select yesterday's expired plan just because it has entries.
    active.sort(key=lambda plan: (plan.shift_id is None, -plan.bounds()[0].timestamp()))
    upcoming = sorted(
        (plan for plan in candidates if plan.date == chosen_day and plan.bounds()[0] > now),
        key=lambda plan: plan.bounds()[0],
    )
    plan = next(iter(active or upcoming or [p for p in candidates if p.date == chosen_day]), None)
    if plan is None:
        plan = ManningPlan(site=site, date=chosen_day, shift=selected_shift)
        blocks = []
    else:
        blocks = list(assignments(site).filter(plan=plan))
    starts, ends = plan.bounds()
    timelines = defaultdict(list)
    per_operator = defaultdict(list)
    for block in blocks:
        timelines[block.workstation_id].append(block)
        per_operator[block.operator_id].append(block)
    moves = [
        {
            "operator": operator_ref(after.operator), "from": ref(before.workstation),
            "to": ref(after.workstation), "at": after.starts_at.isoformat(),
        }
        for rows in per_operator.values() for before, after in zip(rows, rows[1:], strict=False)
        if before.ends_at == after.starts_at and now < after.starts_at
        and before.workstation_id != after.workstation_id
        and (before.workstation_id in station_ids or after.workstation_id in station_ids)
    ]
    if "workstation" in query and visible:
        label = visible[0].name
    elif "area" in query:
        label = AssemblyCell.objects.get(pk=query["area"]).name
    elif "department" in query:
        label = Department.objects.get(pk=query["department"]).name
    else:
        label = site.name
    return {
        "site": site_ref(site), "scope_label": label,
        "date": plan.date.isoformat(), "as_of": now.isoformat(), "shift": shift_ref(plan.shift),
        "window": {"starts_at": starts.isoformat(), "ends_at": ends.isoformat()},
        "moves": sorted(moves, key=lambda row: (row["at"], row["operator"]["name"])),
        "stations": [
            {
                "workstation": station_ref(station),
                "active": [
                    assignment_ref(row, zone) for row in timelines[station.pk]
                    if row.starts_at <= now < row.ends_at
                ],
                "timeline": [assignment_ref(row, zone) for row in timelines[station.pk]],
            }
            for station in visible if station.is_active or timelines[station.pk]
        ],
    }
