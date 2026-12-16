"""Pure OEE and ETA. No database and no Django import."""

import ast
import inspect
from datetime import UTC, datetime, timedelta
from fractions import Fraction

from engines.oee import (
    CALENDAR_CONFLICT,
    LEARNING,
    NO_APPROVED_STANDARD,
    NO_OUTPUT,
    NO_PLANNED_PRODUCTION_TIME,
    NO_PROCESSED_QUANTITY,
    QUALITY_INVALID,
    REWORK_OUTCOME_PENDING,
    Estimate,
    Factor,
    Output,
    Pause,
    Progress,
    Remaining,
    Result,
    Scope,
    Span,
    Standard,
    availability,
    eta_at_current_pace,
    eta_at_standard,
    evaluate,
    official_oee,
    performance,
    quality_factor,
    resolve_standard,
    rollup,
    to_public_dict,
)
from engines.quality import (
    Counts,
    WindowQuantity,
    attribute_job_window,
    counts_for_definition,
    quality_record_problem,
)

ORIGIN = datetime(2026, 1, 14, 8, 0, tzinfo=UTC)


def span(start_minute, length):
    return Span(ORIGIN + timedelta(minutes=start_minute),
                ORIGIN + timedelta(minutes=start_minute + length))


def window(length):
    return Span(ORIGIN, ORIGIN + timedelta(minutes=length))


def running(seconds):
    """An availability factor whose operating time is already known."""

    return availability("ok", (span(0, seconds // 60),), (), window(seconds // 60))


def test_four_hundred_planned_and_three_hundred_operating_is_availability_300_over_400():
    factor = availability(
        "ok", (span(0, 400),),
        (Pause(span(0, 100).start, span(0, 100).end, verified=True),),
        window(400))
    assert factor.available is True
    assert factor.value == Fraction(300, 400)
    assert factor.planned_seconds == 400 * 60
    assert factor.operating_seconds == 300 * 60
    assert factor.reason is None


def test_missing_calendar_is_not_available_and_is_not_zero_or_one():
    factor = availability("missing", (), (), window(400))
    assert factor.available is False
    assert factor.reason == NO_PLANNED_PRODUCTION_TIME
    assert factor.value is None
    public = to_public_dict(_result(factor))
    assert public["availability"]["numerator"] is None
    assert public["availability"]["denominator"] is None


def test_a_calendar_conflict_is_not_available():
    factor = availability("conflict", (span(0, 400),), (), window(400))
    assert factor.available is False
    assert factor.reason == CALENDAR_CONFLICT
    assert factor.value is None


def test_overlapping_verified_pauses_are_one_loss():
    # 30 minutes and another 30 that overlap by 15. The union is 45, not 60.
    factor = availability(
        "ok", (span(0, 400),),
        (
            Pause(span(0, 30).start, span(0, 30).end, verified=True),
            Pause(span(15, 30).start, span(15, 30).end, verified=True),
        ),
        window(400))
    assert factor.verified_loss_seconds == 45 * 60
    assert factor.value == Fraction(355, 400)


def test_a_planned_reason_without_a_confirming_calendar_does_not_increase_availability():
    verified = Pause(span(0, 100).start, span(0, 100).end, verified=True)
    planned_reason = Pause(
        span(100, 30).start, span(100, 30).end, verified=False, planned_reason=True)
    baseline = availability("ok", (span(0, 400),), (verified,), window(400))
    with_pause = availability(
        "ok", (span(0, 400),), (verified, planned_reason), window(400))
    assert baseline.value == Fraction(300, 400)
    assert with_pause.value == baseline.value
    assert with_pause.planned_seconds == 400 * 60
    assert with_pause.unverified_downtime_seconds == 30 * 60
    # Treating that pause as a planned stop would keep 300 operating minutes
    # and shrink the 400 minute denominator. That ratio is higher. This one is not.
    assert with_pause.value < Fraction(300, 370)
    assert to_public_dict(_result(with_pause))["unverified_downtime_minutes"] == 30


def test_an_unverified_pause_does_not_reduce_operating_time():
    factor = availability(
        "ok", (span(0, 400),),
        (Pause(span(0, 30).start, span(0, 30).end, verified=False),),
        window(400))
    assert factor.value == Fraction(1)
    assert factor.operating_seconds == 400 * 60
    assert factor.unverified_downtime_seconds == 30 * 60


def test_ten_units_at_two_minutes_in_twenty_five_operating_minutes_is_20_over_25():
    factor = performance(
        running(25 * 60),
        (Output(ORIGIN, "widget", "op", 10),),
        (_standard("v1", "widget", 2 * 60 * 1000, ORIGIN - timedelta(days=1)),),
    )
    assert factor.available is True
    assert factor.value == Fraction(20, 25)
    assert factor.ideal_milliseconds == 20 * 60 * 1000
    assert factor.standard_version_ids == ("v1",)


def test_no_approved_standard_is_not_available_even_when_a_rolling_average_exists():
    factor = performance(
        running(25 * 60),
        (Output(ORIGIN, "widget", "op", 10),),
        (),
        rolling_cycle_milliseconds=90_000,
    )
    assert factor.available is False
    assert factor.reason == NO_APPROVED_STANDARD
    assert factor.value is None
    assert factor.coverage_numerator == 0
    assert factor.coverage_denominator == 10


def test_mixed_products_use_each_products_own_standard():
    standards = (
        _standard("a", "alpha", 2 * 60 * 1000, ORIGIN),
        _standard("b", "beta", 4 * 60 * 1000, ORIGIN),
    )
    outputs = (
        Output(ORIGIN, "alpha", "op", 10),
        Output(ORIGIN + timedelta(minutes=1), "beta", "op", 5),
    )
    factor = performance(running(50 * 60), outputs, standards)
    assert factor.value == Fraction(40, 50)
    assert factor.standard_version_ids == ("a", "b")
    missing = performance(running(50 * 60), outputs, standards[:1])
    assert missing.available is False
    assert missing.reason == NO_APPROVED_STANDARD
    assert missing.value is None
    assert (missing.coverage_numerator, missing.coverage_denominator) == (10, 15)


def test_a_later_standard_does_not_change_a_result_that_cited_the_previous_version():
    produced = Output(datetime(2026, 3, 1, 9, 0, tzinfo=UTC), "widget", "op", 10)
    operating = running(25 * 60)
    v1 = _standard("v1", "widget", 2 * 60 * 1000, datetime(2026, 1, 1, tzinfo=UTC))
    first = performance(operating, (produced,), (v1,))
    v2 = _standard("v2", "widget", 3 * 60 * 1000, datetime(2026, 6, 1, tzinfo=UTC))
    again = performance(operating, (produced,), (v1, v2))
    assert first.value == Fraction(20, 25)
    assert again.value == first.value
    assert again.standard_version_ids == ("v1",)
    later = Output(datetime(2026, 7, 1, 9, 0, tzinfo=UTC), "widget", "op", 10)
    revised = performance(operating, (later,), (v1, v2))
    assert revised.standard_version_ids == ("v2",)
    assert revised.value == Fraction(30, 25)


def test_a_standard_for_another_cell_is_not_used():
    produced = Output(ORIGIN, "widget", "op", 10, cell_id="bench-2")
    other = _standard("v1", "widget", 2 * 60 * 1000, ORIGIN, cell_id="bench-1")
    factor = performance(running(25 * 60), (produced,), (other,))
    assert factor.available is False
    assert factor.reason == NO_APPROVED_STANDARD
    assert factor.value is None


def test_good_by_default_counts_recorded_output_as_good_until_scrap_or_rework():
    factor = quality_factor(
        Counts(processed=10, first_pass_scrap=1, rework_required=2, rework_accepted=2),
        quality_definition="GOOD_BY_DEFAULT_V1",
    )
    assert factor.available is True
    assert factor.value == Fraction(7, 10)
    public = to_public_dict(_result(quality=factor, quality_definition="GOOD_BY_DEFAULT_V1"))
    assert public["quality"]["definition"] == "GOOD_BY_DEFAULT_V1"
    assert public["quality"]["numerator"] == 7


def test_seven_first_pass_good_of_ten_is_quality_7_over_10_and_unclassified_stay_in():
    factor = quality_factor(Counts(processed=10, first_pass_good=7))
    assert factor.available is True
    assert factor.value == Fraction(7, 10)
    assert factor.reason is None
    public = to_public_dict(_result(quality=factor))
    assert public["quality"]["definition"] == "FPY_V1"
    assert public["quality"]["numerator"] == 7
    assert public["quality"]["denominator"] == 10


def test_invalid_quality_is_not_available():
    factor = quality_factor(Counts(processed=5, first_pass_good=6))
    assert factor.available is False
    assert factor.reason == QUALITY_INVALID
    assert factor.value is None


def test_no_processed_units_has_no_quality_and_no_performance():
    assert quality_factor(Counts()).reason == NO_PROCESSED_QUANTITY
    assert quality_factor(Counts()).value is None
    assert quality_factor(
        Counts(), quality_definition="GOOD_BY_DEFAULT_V1").reason == NO_PROCESSED_QUANTITY
    assert performance(running(25 * 60), (), ()).reason == NO_PROCESSED_QUANTITY


def test_explicit_policy_keeps_quality_while_rework_is_open():
    factor = quality_factor(Counts(
        processed=109, first_pass_good=106, first_pass_scrap=1, rework_required=2))
    assert factor.available is True
    assert factor.reason is None
    assert factor.value == Fraction(106, 109)


def test_open_rework_keeps_quality_and_oee_for_109_processed():
    """109 processed, 1 scrap, 2 rework still open: 106/109 and a live OEE."""

    counts = Counts(processed=109, first_pass_scrap=1, rework_required=2)
    factor = quality_factor(counts, quality_definition="GOOD_BY_DEFAULT_V1")
    assert factor.available is True
    assert factor.reason is None
    assert factor.value == Fraction(106, 109)
    avail = running(25 * 60)
    perf = performance(
        avail,
        (Output(ORIGIN, "widget", "op", 109),),
        (_standard("v1", "widget", 60 * 1000, ORIGIN - timedelta(days=1)),),
    )
    oee = official_oee(avail, perf, factor)
    assert perf.available is True
    assert oee.available is True
    assert oee.reason is None
    assert oee.value == avail.value * perf.value * Fraction(106, 109)
    public = to_public_dict(Result(
        calendar_status="ok",
        availability=avail,
        performance=perf,
        quality=factor,
        oee=oee,
        unverified_downtime_seconds=0,
        eta_at_standard=Estimate("eta_at_standard", False, None, None, None, False),
        eta_at_current_pace=Estimate("eta_at_current_pace", False, None, None, None, True),
        progress=Progress(109, 150),
        quality_definition="GOOD_BY_DEFAULT_V1",
    ))
    assert public["quality"]["numerator"] == 106
    assert public["quality"]["denominator"] == 109
    assert public["quality"]["reason"] is None
    assert public["oee"]["available"] is True
    assert public["oee"]["reason"] is None


def test_withheld_yield_with_processed_units_is_not_labelled_no_processed_quantity():
    pending = quality_factor(
        Counts(processed=10, first_pass_good=3, rework_required=2),
        quality_definition="GOOD_BY_DEFAULT_V1",
    )
    assert pending.available is False
    assert pending.reason == REWORK_OUTCOME_PENDING
    mismatched = quality_factor(
        Counts(processed=10, first_pass_good=3, rework_required=2, rework_accepted=2),
        quality_definition="GOOD_BY_DEFAULT_V1",
    )
    assert mismatched.available is False
    assert mismatched.reason == QUALITY_INVALID
    assert mismatched.reason != NO_PROCESSED_QUANTITY


def test_oee_is_the_product_only_when_availability_performance_and_quality_exist():
    avail = availability(
        "ok", (span(0, 400),),
        (Pause(span(0, 100).start, span(0, 100).end, verified=True),),
        window(400))
    perf = performance(
        running(25 * 60), (Output(ORIGIN, "widget", "op", 10),),
        (_standard("v1", "widget", 2 * 60 * 1000, ORIGIN),))
    qual = quality_factor(Counts(processed=10, first_pass_good=7))
    oee = official_oee(avail, perf, qual)
    assert avail.value == Fraction(300, 400)
    assert perf.value == Fraction(20, 25)
    assert qual.value == Fraction(7, 10)
    assert oee.available is True
    assert oee.value == Fraction(300, 400) * Fraction(20, 25) * Fraction(7, 10)
    withheld = official_oee(
        avail, performance(running(25 * 60), (Output(ORIGIN, "widget", "op", 10),), ()), qual)
    assert withheld.available is False
    assert withheld.reason == NO_APPROVED_STANDARD
    assert withheld.value is None


def test_cross_midnight_planned_time_is_the_length_of_the_instants():
    # A night shift the calendar has already turned into instants: 22:00 to 06:00.
    start = datetime(2026, 1, 14, 22, 0, tzinfo=UTC)
    end = datetime(2026, 1, 15, 6, 0, tzinfo=UTC)
    night = Span(start, end)
    full = availability("ok", (night,), (), night)
    assert full.planned_seconds == 8 * 60 * 60
    assert full.value == Fraction(1)
    # The part of that shift that falls after midnight is 6 hours, not 8.
    after_midnight = Span(datetime(2026, 1, 15, 0, 0, tzinfo=UTC),
                          datetime(2026, 1, 15, 8, 0, tzinfo=UTC))
    clipped = availability("ok", (night,), (), after_midnight)
    assert clipped.planned_seconds == 6 * 60 * 60
    # A spring-forward night is the shorter pair of instants the calendar returns.
    spring = Span(datetime(2026, 3, 28, 22, 0, tzinfo=UTC),
                  datetime(2026, 3, 29, 5, 0, tzinfo=UTC))
    short = availability("ok", (spring,), (), spring)
    assert short.planned_seconds == 7 * 60 * 60


def test_eta_at_standard_and_eta_at_current_pace_are_different_fields():
    as_of = datetime(2026, 1, 14, 10, 0, tzinfo=UTC)
    standard = eta_at_standard(
        as_of,
        (Remaining("widget", "op", 20),),
        (_standard("v1", "widget", 2 * 60 * 1000, ORIGIN),),
        (
            Span(as_of, as_of + timedelta(minutes=30)),
            Span(as_of + timedelta(minutes=45), as_of + timedelta(hours=3)),
        ),
        productive_seconds=25 * 60,
        ideal_milliseconds=10 * 2 * 60 * 1000,
    )
    # 30 units at 2 min = 60 min standard; 25 min productive elapsed leaves
    # 35 min. 30 on shift, 15 min break, then 5 more — finish 10:50.
    assert standard.available is True
    assert standard.remaining_productive_seconds == 35 * 60
    assert standard.finish_at == as_of + timedelta(minutes=50)
    assert standard.assumes_no_further_downtime is False
    future = (
        Span(as_of, as_of + timedelta(minutes=30)),
        Span(as_of + timedelta(minutes=45), as_of + timedelta(hours=3)),
    )
    pace = eta_at_current_pace(
        as_of, remaining_quantity=20, done=10, productive_seconds=25 * 60, future_planned=future)
    assert pace.available is True
    # 50 productive minutes: 30 before the break, 20 after — same calendar walk as standard.
    assert pace.finish_at == as_of + timedelta(minutes=65)
    assert pace.remaining_productive_seconds == 50 * 60
    assert pace.assumes_no_further_downtime is True
    assert pace.finish_at != standard.finish_at
    assert pace.name == "eta_at_current_pace"
    assert standard.name == "eta_at_standard"


def test_eta_at_standard_is_learning_without_an_approved_standard():
    estimate = eta_at_standard(
        ORIGIN, (Remaining("widget", "op", 4),), (), (span(0, 400),))
    assert estimate.available is False
    assert estimate.reason == LEARNING
    assert estimate.finish_at is None


def test_eta_at_current_pace_is_absent_until_there_is_output():
    estimate = eta_at_current_pace(ORIGIN, remaining_quantity=4, done=0, productive_seconds=600)
    assert estimate.available is False
    assert estimate.reason == NO_OUTPUT
    assert estimate.finish_at is None
    assert estimate.assumes_no_further_downtime is True


def test_eta_at_current_pace_projects_onto_future_planned_like_standard():
    friday = datetime(2026, 1, 16, 23, 30, tzinfo=UTC)
    monday = datetime(2026, 1, 19, 6, 0, tzinfo=UTC)
    friday_end = datetime(2026, 1, 17, 0, 0, tzinfo=UTC)
    monday_end = datetime(2026, 1, 19, 18, 0, tzinfo=UTC)
    future = (Span(friday, friday_end), Span(monday, monday_end))
    # 60 standard minutes and ~107% pace (56 min productive for the same quantity).
    productive_seconds = 56 * 140
    standard = eta_at_standard(
        friday,
        (Remaining("widget", "op", 30),),
        (_standard("v1", "widget", 2 * 60 * 1000, ORIGIN),),
        future,
        productive_seconds=productive_seconds,
        ideal_milliseconds=70 * 2 * 60 * 1000,
    )
    pace = eta_at_current_pace(
        friday, remaining_quantity=30, done=70, productive_seconds=productive_seconds,
        future_planned=future)
    assert standard.available is True
    assert pace.available is True
    assert pace.finish_at == monday + timedelta(minutes=26)
    productive_delta_min = (
        standard.remaining_productive_seconds - pace.remaining_productive_seconds) // 60
    assert 10 <= productive_delta_min <= 15
    wall_delta_min = int((pace.finish_at - standard.finish_at).total_seconds() // 60)
    assert abs(wall_delta_min) < 60


def test_eta_at_current_pace_without_calendar_uses_wall_clock():
    as_of = datetime(2026, 1, 14, 10, 0, tzinfo=UTC)
    pace = eta_at_current_pace(as_of, remaining_quantity=10, done=5, productive_seconds=30 * 60)
    assert pace.finish_at == as_of + timedelta(minutes=60)


def test_eta_at_standard_without_covering_calendar_uses_wall_clock():
    """Saturday (or any gap the shift calendar does not cover) still shows Std ETA.

    An approved standard and remaining quantity project onto wall-clock time,
    matching ``eta_at_current_pace``, instead of disappearing as
    ``no_planned_production_time``.
    """

    saturday = datetime(2026, 1, 17, 10, 0, tzinfo=UTC)
    standard = eta_at_standard(
        saturday,
        (Remaining("widget", "op", 10),),
        (_standard("v1", "widget", 2 * 60 * 1000, ORIGIN),),
        (),
        productive_seconds=10 * 60,
        ideal_milliseconds=5 * 2 * 60 * 1000,
    )
    assert standard.available is True
    assert standard.reason is None
    assert standard.finish_at == saturday + timedelta(minutes=20)
    assert standard.remaining_productive_seconds == 20 * 60
    assert standard.assumes_no_further_downtime is False
    pace = eta_at_current_pace(
        saturday, remaining_quantity=10, done=5, productive_seconds=10 * 60, future_planned=())
    assert pace.available is True
    assert pace.finish_at == saturday + timedelta(minutes=20)


def test_eta_at_standard_partial_calendar_falls_back_to_wall_clock():
    as_of = datetime(2026, 1, 16, 23, 30, tzinfo=UTC)
    # Ten minutes of planned time remain; the standard still needs twenty.
    future = (Span(as_of, as_of + timedelta(minutes=10)),)
    standard = eta_at_standard(
        as_of,
        (Remaining("widget", "op", 10),),
        (_standard("v1", "widget", 2 * 60 * 1000, ORIGIN),),
        future,
        productive_seconds=10 * 60,
        ideal_milliseconds=5 * 2 * 60 * 1000,
    )
    pace = eta_at_current_pace(
        as_of, remaining_quantity=10, done=5, productive_seconds=10 * 60, future_planned=future)
    assert standard.available is True
    assert standard.reason is None
    assert standard.finish_at == as_of + timedelta(minutes=20)
    assert pace.finish_at == as_of + timedelta(minutes=20)
    assert standard.finish_at == pace.finish_at


def test_eta_at_standard_ahead_near_job_completion():
    """Std ETA uses full-plan standard budget minus productive elapsed."""
    as_of = datetime(2026, 6, 2, 17, 17, tzinfo=UTC)
    cycle_ms = 3_600_000 // 97
    productive_seconds = 50 * 60
    done = 144
    remaining_qty = 6
    standard = eta_at_standard(
        as_of,
        (Remaining("widget", "op", remaining_qty),),
        (_standard("v1", "widget", cycle_ms, ORIGIN),),
        (),
        productive_seconds=productive_seconds,
        ideal_milliseconds=done * cycle_ms,
    )
    pace = eta_at_current_pace(
        as_of, remaining_quantity=remaining_qty, done=done, productive_seconds=productive_seconds)
    assert standard.available is True
    assert pace.available is True
    std_rem_min = standard.remaining_productive_seconds // 60
    pace_rem_min = pace.remaining_productive_seconds // 60
    assert 39 <= std_rem_min - pace_rem_min <= 43
    assert 40 <= std_rem_min <= 44
    assert 1 <= pace_rem_min <= 3
    wall_ahead_min = int((standard.finish_at - pace.finish_at).total_seconds() // 60)
    assert 39 <= wall_ahead_min <= 43


def test_eta_at_standard_behind_after_standard_budget_elapsed():
    as_of = datetime(2026, 6, 2, 12, 0, tzinfo=UTC)
    cycle_ms = 2 * 60 * 1000
    standard = eta_at_standard(
        as_of,
        (Remaining("widget", "op", 10),),
        (_standard("v1", "widget", cycle_ms, ORIGIN),),
        (),
        productive_seconds=35 * 60,
        ideal_milliseconds=5 * cycle_ms,
    )
    pace = eta_at_current_pace(
        as_of, remaining_quantity=10, done=5, productive_seconds=35 * 60)
    assert standard.available is True
    assert standard.remaining_productive_seconds == -5 * 60
    assert standard.finish_at == as_of - timedelta(minutes=5)
    assert pace.remaining_productive_seconds == 70 * 60
    assert standard.remaining_productive_seconds < pace.remaining_productive_seconds


def test_eta_at_standard_on_pace_matches_actual_eta():
    as_of = datetime(2026, 6, 2, 10, 0, tzinfo=UTC)
    cycle_ms = 60 * 1000
    productive_seconds = 10 * 60
    standard = eta_at_standard(
        as_of,
        (Remaining("widget", "op", 10),),
        (_standard("v1", "widget", cycle_ms, ORIGIN),),
        (),
        productive_seconds=productive_seconds,
        ideal_milliseconds=10 * cycle_ms,
    )
    pace = eta_at_current_pace(
        as_of, remaining_quantity=10, done=10, productive_seconds=productive_seconds)
    assert standard.finish_at == pace.finish_at
    assert standard.remaining_productive_seconds == pace.remaining_productive_seconds


def test_evaluate_keeps_the_etas_out_of_the_oee_figure():
    scope = Scope(
        calendar_status="ok",
        planned_production=(span(0, 400),),
        bounds=window(400),
        pauses=(Pause(span(0, 100).start, span(0, 100).end, verified=True),),
        outputs=(Output(ORIGIN, "widget", "op", 10),),
        standards=(_standard("v1", "widget", 2 * 60 * 1000, ORIGIN),),
        quality=Counts(processed=10, first_pass_good=7),
        session_spans=(span(0, 25),),
        done=10,
        planned_quantity=20,
        remaining=(Remaining("widget", "op", 10),),
        as_of=ORIGIN + timedelta(minutes=25),
        future_planned=(span(25, 375),),
        rolling_cycle_milliseconds=90_000,
    )
    result = evaluate(scope)
    public = to_public_dict(result)
    assert result.availability.value == Fraction(300, 400)
    assert result.performance.value == Fraction(20, 300)
    assert result.quality.value == Fraction(7, 10)
    assert result.oee.value == (
        result.availability.value * result.performance.value * result.quality.value)
    assert "finish_at" not in public["oee"]
    assert "numerator" not in public["eta_at_standard"]
    assert public["eta_at_standard"]["finish_at"] != public["eta_at_current_pace"]["finish_at"]
    assert public["eta_at_current_pace"]["assumes_no_further_downtime"] is True
    assert public["progress"] == {"done": 7, "planned": 20, "remaining": 13}
    assert public["definition"] == "OEE_V1"
    # The rolling value was on the scope. Performance still cites the approved version.
    assert public["performance"]["standard_version_ids"] == ["v1"]
    assert result.performance.standard_version_ids == ("v1",)


def test_rollup_sums_inputs_and_does_not_average_percentages():
    first_availability = Factor(
        True, Fraction(1, 2), None, planned_seconds=200, operating_seconds=100)
    second_availability = Factor(
        True, Fraction(1, 1), None, planned_seconds=50, operating_seconds=50)
    first_performance = Factor(
        True, Fraction(1, 1), None, operating_seconds=100, ideal_milliseconds=100_000,
        coverage_numerator=1, coverage_denominator=1, standard_version_ids=("v1",))
    second_performance = Factor(
        True, Fraction(1, 5), None, operating_seconds=50, ideal_milliseconds=10_000,
        coverage_numerator=1, coverage_denominator=1, standard_version_ids=("v2",))
    first_quality = quality_factor(Counts(processed=10, first_pass_good=8))
    second_quality = quality_factor(Counts(processed=2, first_pass_good=1))
    combined = rollup((
        _shell(first_availability, first_performance, first_quality, 8),
        _shell(second_availability, second_performance, second_quality, 1),
    ), (
        Counts(processed=10, first_pass_good=8),
        Counts(processed=2, first_pass_good=1),
    ))
    assert combined.availability.value == Fraction(150, 250)
    assert combined.availability.value != (Fraction(1, 2) + Fraction(1, 1)) / 2
    assert combined.performance.value == Fraction(110_000, 150_000)
    assert combined.quality.value == Fraction(9, 12)
    assert combined.oee.value == Fraction(150, 250) * Fraction(110_000, 150_000) * Fraction(9, 12)

    poisoned = Factor(False, None, NO_PLANNED_PRODUCTION_TIME)
    blocked = rollup((
        _shell(first_availability, first_performance, first_quality, 8),
        _shell(poisoned, second_performance, second_quality, 1),
    ), (
        Counts(processed=10, first_pass_good=8),
        Counts(processed=2, first_pass_good=1),
    ))
    assert blocked.availability.available is False
    assert blocked.availability.reason == NO_PLANNED_PRODUCTION_TIME
    assert blocked.availability.value is None
    assert blocked.oee.available is False
    assert blocked.oee.value is None


def test_a_faster_run_can_exceed_100_percent_while_both_minute_labels_stay_14():
    """14 ideal minutes in 14 operating minutes can still be 100.2%.

    The public minutes are whole minutes (the remainder is dropped). The ratio
    uses the exact ideal milliseconds and operating seconds. A second output
    adds only its own quantity: the first count is not recorded again.
    """

    operating = Factor(available=True, value=Fraction(1), reason=None, operating_seconds=870)
    standard = _standard("v1", "product", 62_267, ORIGIN)
    once = performance(operating, (Output(ORIGIN, "product", "op", 14),), (standard,))
    twice = performance(operating, (
        Output(ORIGIN, "product", "op", 7),
        Output(ORIGIN + timedelta(minutes=1), "product", "op", 7),
    ), (standard,))
    assert once.available is True
    assert once.value == Fraction(14 * 62_267, 870 * 1000)
    assert Fraction(1) < once.value < Fraction(101, 100)
    assert once.operating_seconds // 60 == 14
    assert once.ideal_milliseconds // 60_000 == 14
    assert twice.ideal_milliseconds == once.ideal_milliseconds
    assert twice.coverage_denominator == 14


def test_blocked_quality_keeps_its_explanation_on_oee():
    detail = quality_record_problem(
        "J1", Counts(processed=10, first_pass_good=12), policy_code="EXPLICIT_CONFIRMATION")
    blocked = Factor(available=False, value=None, reason=QUALITY_INVALID, detail=detail)
    available = Factor(available=True, value=Fraction(1, 2), reason=None)
    oee = official_oee(available, available, blocked)
    assert oee.available is False
    assert oee.reason == QUALITY_INVALID
    assert oee.detail == detail
    assert "Job J1" in detail
    assert "12 first-pass good" in detail
    body = to_public_dict(_shell(available, available, blocked, 0))
    assert body["quality"]["detail"] == detail
    assert body["oee"]["detail"] == detail
    assert "detail" not in body["availability"]


def test_scrap_entered_later_does_not_make_a_window_invalid():
    events = (
        WindowQuantity("PROCESSED", 20, in_window=False),
        WindowQuantity("PROCESSED", 14, in_window=True),
        WindowQuantity("FIRST_PASS_SCRAP", 18, in_window=True),
    )
    counted = counts_for_definition(
        "GOOD_BY_DEFAULT_V1",
        (("GOOD_BY_DEFAULT", attribute_job_window("GOOD_BY_DEFAULT", events)),),
    )
    factor = quality_factor(counted, quality_definition="GOOD_BY_DEFAULT_V1")
    assert factor.available is True
    assert factor.value == Fraction(14, 14)
    assert quality_record_problem(
        "J1", Counts(processed=34, first_pass_scrap=18), policy_code="GOOD_BY_DEFAULT") is None


def test_one_step_rework_counts_as_required_and_accepted():
    events = (
        WindowQuantity("PROCESSED", 10, in_window=True),
        WindowQuantity("REWORK_ACCEPTED", 2, in_window=True, rework_completed=True),
    )
    counted = counts_for_definition(
        "GOOD_BY_DEFAULT_V1",
        (("GOOD_BY_DEFAULT", attribute_job_window("GOOD_BY_DEFAULT", events)),),
    )
    factor = quality_factor(counted, quality_definition="GOOD_BY_DEFAULT_V1")
    assert counted.rework_required == 2
    assert counted.rework_accepted == 2
    assert factor.available is True
    assert factor.value == Fraction(8, 10)


def test_explicit_good_declared_today_only_covers_todays_units():
    events = (
        WindowQuantity("PROCESSED", 10, in_window=False),
        WindowQuantity("PROCESSED", 4, in_window=True),
        WindowQuantity("FIRST_PASS_GOOD", 14, in_window=True),
    )
    counted = counts_for_definition(
        "FPY_V1",
        (("EXPLICIT_CONFIRMATION", attribute_job_window("EXPLICIT_CONFIRMATION", events)),),
    )
    factor = quality_factor(counted, quality_definition="FPY_V1")
    assert factor.available is True
    assert factor.value == Fraction(4, 4)


def test_rollup_keeps_the_job_quality_explanation():
    detail = quality_record_problem(
        "J1", Counts(processed=10, first_pass_good=12), policy_code="EXPLICIT_CONFIRMATION")
    blocked = Factor(available=False, value=None, reason=QUALITY_INVALID, detail=detail)
    availability_factor = Factor(
        available=True, value=Fraction(1, 2), reason=None,
        planned_seconds=100, operating_seconds=50)
    performance_factor = Factor(
        available=True, value=Fraction(1), reason=None,
        operating_seconds=50, ideal_milliseconds=50_000,
        coverage_numerator=1, coverage_denominator=1)
    quality = quality_factor(Counts(processed=4, first_pass_good=4))
    combined = rollup((
        _shell(availability_factor, performance_factor, blocked, 0),
        _shell(availability_factor, performance_factor, quality, 4),
    ), (
        Counts(processed=10, first_pass_good=12),
        Counts(processed=4, first_pass_good=4),
    ))
    assert combined.quality.available is False
    assert combined.quality.detail == detail
    assert combined.oee.detail == detail
    assert combined.availability.available is True


def _shell(availability_factor, performance_factor, quality, done):
    return Result(
        calendar_status="ok" if availability_factor.available else "missing",
        availability=availability_factor,
        performance=performance_factor,
        quality=quality,
        oee=official_oee(availability_factor, performance_factor, quality),
        unverified_downtime_seconds=0,
        eta_at_standard=Estimate("eta_at_standard", False, None, None, None, False),
        eta_at_current_pace=Estimate("eta_at_current_pace", False, None, None, None, True),
        progress=Progress(done, 1),
    )


def test_engine_has_no_django_dependency():
    import engines.oee as module
    tree = ast.parse(inspect.getsource(module))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert "django" not in imported
    assert "rest_framework" not in imported


def _standard(version_id, product_id, cycle_milliseconds, effective_from, cell_id=None):
    return Standard(
        version_id=version_id, product_id=product_id, operation_id="op",
        cycle_milliseconds=cycle_milliseconds, effective_from=effective_from, cell_id=cell_id)


def _result(availability_factor=None, quality=None, quality_definition="FPY_V1"):
    """A result shell so a single factor can be serialised."""

    avail = availability_factor or availability("missing", (), (), window(1))
    perf = performance(avail, (), ())
    qual = quality or quality_factor(Counts())
    return Result(
        calendar_status="missing" if not avail.available else "ok",
        availability=avail,
        performance=perf,
        quality=qual,
        oee=official_oee(avail, perf, qual),
        unverified_downtime_seconds=avail.unverified_downtime_seconds,
        eta_at_standard=Estimate("eta_at_standard", False, "learning", None, None, False),
        eta_at_current_pace=Estimate("eta_at_current_pace", False, "no_output", None, None, True),
        progress=Progress(0, 1),
        quality_definition=quality_definition,
    )


def _staffed(version_id, cycle_milliseconds, staffing, *,
             effective_from=ORIGIN - timedelta(days=1), cell=None):
    return Standard(
        version_id=version_id, product_id="widget", operation_id="op",
        cycle_milliseconds=cycle_milliseconds, effective_from=effective_from,
        cell_id=cell, staffing=staffing)


def test_a_target_belongs_to_the_scope_and_not_to_the_crew_label():
    """A handover or a second operator must not un-learn an approved target.

    The staffing label comes from who is signed in, so it only picks between
    approved versions. It never falls back to Learning Mode on its own.
    """

    approved = (_staffed("v1", 60_000, "ONE"),)
    assert resolve_standard(approved, "widget", "op", ORIGIN, None, "ONE") is approved[0]
    assert resolve_standard(approved, "widget", "op", ORIGIN, None, "TWO_OR_MORE") is approved[0]
    assert resolve_standard(approved, "widget", "op", ORIGIN, None, "UNSTAFFED") is approved[0]


def test_the_matching_crew_label_still_wins_when_both_are_approved():
    both = (_staffed("one", 60_000, "ONE"), _staffed("two", 120_000, "TWO_OR_MORE"))
    picked_one = resolve_standard(both, "widget", "op", ORIGIN, None, "ONE")
    picked_two = resolve_standard(both, "widget", "op", ORIGIN, None, "TWO_OR_MORE")
    assert picked_one.version_id == "one"
    assert picked_two.version_id == "two"
    # An unlabelled request has no crew to match, so the newest approval applies.
    assert resolve_standard(both, "widget", "op", ORIGIN, None, None).version_id == "two"


def test_a_target_for_another_cell_is_still_not_a_fallback():
    """Staffing relaxed; the assembly area did not.

    A target approved for one cell is not reused for a different cell. Only a
    target with no cell at all serves every area.
    """

    pinned = (_staffed("v1", 60_000, "ONE", cell="cell-a"),)
    assert resolve_standard(pinned, "widget", "op", ORIGIN, "cell-b", "ONE") is None
    assert resolve_standard(pinned, "widget", "op", ORIGIN, "cell-a", "ONE") is pinned[0]
