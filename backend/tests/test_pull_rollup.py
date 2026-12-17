from datetime import UTC, datetime, timedelta
from fractions import Fraction
from types import SimpleNamespace

from apps.oee import pull_rollup as flow
from engines.oee import Output, Scope, Span, Standard, evaluate, resolve_standard
from engines.quality import Counts

AT = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
PERIOD = Span(AT, AT + timedelta(seconds=120))


def _part(good, scrap, step=None):
    counts = Counts(processed=good + scrap, first_pass_good=good, first_pass_scrap=scrap)
    output = Output(AT, "product", "operation", good + scrap, flow_step=step)
    result = evaluate(Scope(
        calendar_status="ok", planned_production=(PERIOD,), bounds=PERIOD, pauses=(),
        outputs=(output,), standards=(Standard("v1", "product", "operation", 1000, AT),),
        quality=counts, session_spans=(PERIOD,), done=good + scrap,
        planned_quantity=good + scrap, remaining=(), as_of=PERIOD.end, future_planned=(),
    ))
    return {"result": result, "quality": counts, "outputs": (output,), "flow_active": bool(step)}


def _stations():
    cell = SimpleNamespace(id="cell", flow_mode="pull_cell")
    return [SimpleNamespace(id=step, production_cell=cell, production_cell_id=cell.id,
                            is_output_station=(step == 5)) for step in range(1, 6)]


def test_rollup_uses_one_exit_clock_and_the_bottleneck_not_sum(monkeypatch):
    stations = _stations()
    pairs = list(zip(stations, [
        _part(5, 0, 1), _part(4, 1, 2), _part(4, 0, 3), _part(4, 0, 4), _part(4, 0, 5),
    ], strict=True))
    milliseconds = [1000, 2000, 3000, 2000, 1000]
    monkeypatch.setattr(flow, "_rows", lambda _ids: [
        (station.id, "product", "operation", AT, cycle, f"v{station.id}")
        for station, cycle in zip(stations, milliseconds, strict=True)])
    assert sum(row.quantity for station, part in pairs
               for row in flow.finished_outputs(part, station)) == 4
    assert sum(row.quantity for row in flow.finished_outputs(
        pairs[0][1], pairs[0][0], individual=True)) == 5
    metrics = flow.timing_fields(pairs, AT)
    assert metrics["cell_cycle_milliseconds"] == 3000
    assert metrics["total_work_content_milliseconds"] == 9000
    result = flow.rolled_result(pairs)
    assert result.availability.operating_seconds == 120
    assert result.performance.ideal_milliseconds == 4 * 3000
    assert result.performance.value == Fraction(1, 10)
    assert result.quality.value == Fraction(4, 5)
    assert result.oee.value == Fraction(2, 25)


def test_missing_step_target_does_not_borrow_a_target(monkeypatch):
    stations = _stations()
    pairs = [(station, _part(4, 0, step)) for step, station in enumerate(stations, 1)]
    monkeypatch.setattr(flow, "_rows", lambda _ids: [
        (station.id, "product", "operation", AT, 1000, "v1")
        for station in stations[:4]])
    assert flow.timing_fields(pairs, AT)["cell_cycle_milliseconds"] is None
    assert flow.rolled_result(pairs).performance.reason == "no_approved_standard"


def test_old_standalone_events_still_show_after_a_station_is_added_to_a_line():
    station = _stations()[0]
    part = _part(2, 0)
    assert sum(row.quantity for row in flow.finished_outputs(part, station)) == 2
    result = flow.rolled_result([(station, part)])
    assert result.performance.value == part["result"].performance.value


def test_station_specific_standard_never_falls_back_to_area_or_another_station():
    area = Standard("area", "p", "o", 90, AT)
    step = Standard("step", "p", "o", 100, AT, station_id="ws1")
    standards = (area, step)
    assert resolve_standard(standards, "p", "o", AT, None, "ONE") == area
    assert resolve_standard(standards, "p", "o", AT, None, "ONE", station_id="ws1") == step
    assert resolve_standard(standards, "p", "o", AT, None, "ONE", station_id="ws2") is None
