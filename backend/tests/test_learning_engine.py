"""Target Learning arithmetic. No database and no standard resolution."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from engines import learning as engine

T0 = datetime(2026, 6, 2, 10, 0, tzinfo=UTC)


def at(seconds):
    return T0 + timedelta(seconds=seconds)


def span(start, end, station="station-1", cell="cell-1"):
    return engine.WorkSpan(at(start), at(end), station, cell)


def presence(start, end, operator, uncertain=False, shift="shift-1"):
    return engine.Presence(at(start), None if end is None else at(end), operator, uncertain, shift)


def test_there_is_no_standard_resolution():
    assert not hasattr(engine, "resolve")


def test_a_batch_of_twenty_is_one_observation():
    slices = engine.partition_staffing(
        [span(0, 60)], [presence(0, None, "op")], at(60))
    drafts = engine.observations_from_window(engine.Window(
        quantity=20, quantity_mode="BATCH", window_start=at(0), window_end=at(60),
        slices=tuple(slices), pause_spans=(), rework_spans=(), calendar_spans=(),
        calendar_resolved=True, shift_ids=("shift-1",), concurrent_jobs=False,
        unclosed_rework=False, min_quantity=1, unassigned_pause_seconds=0,
        unassigned_fraction=Decimal(0),
    ))
    assert len(drafts) == 1
    assert drafts[0].quantity == 20
    assert drafts[0].weight == 1
    assert drafts[0].productive_seconds == 60
    assert drafts[0].staffing == engine.ONE
    assert drafts[0].valid is True


@pytest.mark.parametrize(("first_end", "second_start", "peak"), [
    (None, 60, 2),  # overlapping operators
    (60, 60, 1),    # back-to-back handover
])
@pytest.mark.parametrize(("quantity", "mode"), [(1, "SINGLE_UNIT"), (20, "BATCH")])
def test_crew_changes_are_one_clean_confirmation(first_end, second_start, peak, quantity, mode):
    slices = engine.partition_staffing(
        [span(0, 120)], [presence(0, first_end, "op-a"),
                          presence(second_start, None, "op-b")], at(120),
    )
    drafts = engine.observations_from_window(engine.Window(
        quantity=quantity, quantity_mode=mode, window_start=at(0), window_end=at(120),
        slices=tuple(slices), pause_spans=(), rework_spans=(), calendar_spans=(),
        calendar_resolved=True, shift_ids=("shift-1",), concurrent_jobs=False,
        unclosed_rework=False, min_quantity=1, unassigned_pause_seconds=0,
        unassigned_fraction=Decimal(0),
    ))
    draft, = drafts
    assert draft.staffing == engine.STAFFED
    assert draft.operator_count == peak
    assert draft.quantity == quantity
    assert draft.weight == 1
    assert draft.productive_seconds == 120
    assert draft.valid
    assert draft.flags == ()


def test_unstaffed_productive_gap_still_blocks_a_single_unit():
    slices = engine.partition_staffing(
        [span(0, 120)], [presence(0, 50, "op-a"), presence(60, None, "op-b")], at(120))
    draft, = engine.observations_from_window(engine.Window(
        quantity=1, quantity_mode="SINGLE_UNIT", window_start=at(0), window_end=at(120),
        slices=tuple(slices), pause_spans=(), rework_spans=(), calendar_spans=(),
        calendar_resolved=True, shift_ids=("shift-1",), concurrent_jobs=False,
        unclosed_rework=False, min_quantity=1, unassigned_pause_seconds=0,
        unassigned_fraction=Decimal(0),
    ))
    assert "staffing_unknown" in draft.flags
    assert not draft.valid


def test_pause_and_rework_seconds_are_not_productive():
    kept = engine.subtract_work([span(0, 100)], [(at(20), at(30)), (at(40), at(55))])
    assert sum(engine.seconds_between(item.start, item.end) for item in kept) == 75
    slices = engine.partition_staffing(kept, [presence(0, None, "op")], at(100))
    drafts = engine.observations_from_window(engine.Window(
        quantity=5, quantity_mode="BATCH", window_start=at(0), window_end=at(100),
        slices=tuple(slices), pause_spans=((at(20), at(30)),),
        rework_spans=((at(40), at(55)),), calendar_spans=(),
        calendar_resolved=True, shift_ids=("shift-1",), concurrent_jobs=False,
        unclosed_rework=False, min_quantity=1, unassigned_pause_seconds=0,
        unassigned_fraction=Decimal(0),
    ))
    assert sum(item.productive_seconds for item in drafts) == 75
    assert sum(item.excluded_pause_seconds for item in drafts) == 10
    assert sum(item.excluded_rework_seconds for item in drafts) == 15
    flagged = [item for item in drafts if "contains_rework_time" in item.flags]
    assert flagged
    assert all(item.valid is False for item in flagged)
    assert all(item.quantity >= 1 for item in drafts)


def test_a_zero_quantity_closes_nothing():
    assert engine.observations_from_window(engine.Window(
        quantity=0, quantity_mode="BATCH", window_start=at(0), window_end=at(10),
        slices=(), pause_spans=(), rework_spans=(), calendar_spans=(),
        calendar_resolved=True, shift_ids=(), concurrent_jobs=False,
        unclosed_rework=False, min_quantity=1, unassigned_pause_seconds=0,
        unassigned_fraction=Decimal(0),
    )) == ()


def test_identical_priors_flag_a_five_times_slower_cycle_and_keep_the_value():
    prior = [1000, 1000, 1000, 1000]
    assert engine.outlier_flags(5000, prior, k=3, minimum_sample=4) == ("outlier_slow",)
    draft = engine.Draft(
        quantity=1, weight=1, productive_seconds=5, excluded_pause_seconds=0,
        excluded_rework_seconds=0, excluded_calendar_seconds=0, staffing=engine.ONE,
        operator_count=1, station_id="station-1", cell_id="cell-1",
        window_start=at(0), window_end=at(5), flags=(), valid=True, cycle_milliseconds=5000,
    )
    flagged = engine.apply_outlier(draft, prior, k=3, minimum_sample=4)
    assert flagged.cycle_milliseconds == 5000
    assert "outlier_slow" in flagged.flags
    assert flagged.valid is False


def test_info_flags_do_not_block_a_valid_observation():
    assert engine.is_valid(1, 30, ("no_calendar_exclusion", "uncertain_shift_attribution"))


def test_rolling_median_uses_the_latest_sample():
    samples = [1000, 3000, 5000, 7000, 9000]
    assert engine.rolling_milliseconds(samples, sample_size=3, statistic="median") == 7000
    assert engine.rolling_milliseconds([], sample_size=3, statistic="median") is None
