"""Ensure the example site always has a shift the calendar can suggest (24/7 E2E).

Run via ``manage.py shell -c`` from Playwright global setup or helpers. Idempotent.
"""

import json
from datetime import date, time

from apps.calendar.models import CalendarAssignment, Shift
from apps.masterdata.models import Site, Station
from apps.participation.services import suggest_shift
from django.utils import timezone

E2E_SHIFT = "E2E 24/7"
EFFECTIVE = date(2020, 1, 1)
ALL_DAYS = [1, 2, 3, 4, 5, 6, 7]


def _all_suggested(stations, moment):
    return all(suggest_shift(workstation=st, at=moment)["status"] == "ok" for st in stations)


site = Site.objects.get()
stations = list(Station.objects.filter(site=site).order_by("code"))
moment = timezone.now()
if not stations:
    print(json.dumps({"action": "error", "detail": "no_stations"}))
elif _all_suggested(stations, moment):
    print(json.dumps({"action": "none", "status": "ok"}))
else:
    shift = Shift.objects.filter(site=site, name=E2E_SHIFT).first()
    if shift is None:
        shift = Shift.objects.create(
            site=site,
            name=E2E_SHIFT,
            local_start=time(0, 0),
            local_end=time(0, 0),
            effective_from=EFFECTIVE,
            working_days=ALL_DAYS,
        )
    else:
        shift.local_start = time(0, 0)
        shift.local_end = time(0, 0)
        shift.effective_from = min(shift.effective_from, EFFECTIVE)
        shift.effective_to = None
        shift.working_days = ALL_DAYS
        shift.save()
    CalendarAssignment.objects.filter(site=site).exclude(shift=shift).delete()
    Shift.objects.filter(site=site).exclude(pk=shift.pk).delete()
    CalendarAssignment.objects.update_or_create(
        site=site,
        shift=shift,
        workstation=None,
        department=None,
        assembly_area=None,
        defaults={"name": E2E_SHIFT, "effective_from": EFFECTIVE, "effective_to": None},
    )
    ok = _all_suggested(stations, moment)
    print(json.dumps({
        "action": "ensured",
        "status": "ok" if ok else "still_blocked",
        "shift_id": str(shift.id),
    }))