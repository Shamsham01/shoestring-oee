"""Wall-clock shift bounds.

Shift rows store a local start and a local end. They do not store UTC clock
times. These functions turn that wall clock into UTC instants with the site's
IANA zone. A shift may cross midnight: the end date is the next local date
whenever the end clock is at or before the start clock. Daylight-saving rules
come from the zone, so a spring-forward night is shorter and a fall-back night
is longer.
"""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo


def crosses_midnight(local_start: time, local_end: time) -> bool:
    """True when the end is not on the start date, including a 24-hour shift."""

    return local_end <= local_start


def _clock_seconds(value: time) -> int:
    return value.hour * 3600 + value.minute * 60 + value.second


def window_seconds(local_start: time, local_end: time) -> int:
    if crosses_midnight(local_start, local_end):
        return 24 * 3600 - _clock_seconds(local_start) + _clock_seconds(local_end)
    return _clock_seconds(local_end) - _clock_seconds(local_start)


def offset_seconds(clock: time, origin: time, origin_crosses: bool) -> int | None:
    """Seconds from ``origin`` to ``clock`` on a shift timeline.

    Returns None when ``clock`` is before ``origin`` and the shift does not
    cross midnight. A clock after midnight on a crossing shift is 24 hours ahead.
    """

    clock_s = _clock_seconds(clock)
    origin_s = _clock_seconds(origin)
    if clock_s < origin_s:
        if not origin_crosses:
            return None
        clock_s += 24 * 3600
    return clock_s - origin_s


def fits_inside(outer_start: time, outer_end: time, inner_start: time, inner_end: time) -> bool:
    """True when the inner wall-clock window lies inside the outer one."""

    crosses = crosses_midnight(outer_start, outer_end)
    length = window_seconds(outer_start, outer_end)
    start_off = offset_seconds(inner_start, outer_start, crosses)
    if start_off is None:
        return False
    if crosses_midnight(inner_start, inner_end):
        end_off = start_off + window_seconds(inner_start, inner_end)
    else:
        end_off = offset_seconds(inner_end, outer_start, crosses)
        if end_off is None or end_off <= start_off:
            return False
    return start_off >= 0 and end_off > start_off and end_off <= length


def wall_to_utc(local_naive: datetime, zone: ZoneInfo) -> datetime:
    """Convert a naive wall time to UTC using the IANA zone.

    A fall-back hour happens twice. The earlier instant is used. A
    spring-forward gap has no such wall time; the zone's mapping places it on
    the instant after the clocks jump. The result is not what a shift row stores.
    """

    naive = local_naive.replace(tzinfo=None, fold=0)
    return naive.replace(tzinfo=zone).astimezone(UTC)


def occurrence_bounds(start_date, local_start: time, local_end: time, zone: ZoneInfo):
    """UTC start and end of the shift that begins on ``start_date``.

    The end is on the next local date when the end clock is at or before the
    start clock. Callers must not assume the end falls on ``start_date``.
    """

    end_date = start_date
    if crosses_midnight(local_start, local_end):
        end_date = start_date + timedelta(days=1)
    start = wall_to_utc(datetime.combine(start_date, local_start), zone)
    end = wall_to_utc(datetime.combine(end_date, local_end), zone)
    return start, end, end_date


def subwindow_bounds(start_date, origin: time, offset_start: int, offset_end: int, zone: ZoneInfo):
    """UTC bounds of a wall-clock offset from the shift's local start."""

    origin_naive = datetime.combine(start_date, origin)
    start = wall_to_utc(origin_naive + timedelta(seconds=offset_start), zone)
    end = wall_to_utc(origin_naive + timedelta(seconds=offset_end), zone)
    return start, end
