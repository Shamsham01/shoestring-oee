"""Regression tests for the slice 1 engine review (B1-B5, D1 and the missing
boundary cases listed under "Missing test coverage")."""

import random
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from engines.production import (
    DEFAULT_LIMITS,
    MAX_SHORT_CLOSE_REASON,
    Complete,
    EventType,
    InvalidEngineState,
    Job,
    JobStatus,
    Pause,
    PauseClassification,
    ProductionState,
    QuantityContext,
    QuantityEntry,
    QuantityLimits,
    QuantityMode,
    RecordQuantity,
    Rejected,
    Resume,
    SessionState,
    SetPauseReason,
    Start,
    Suspend,
    Workstation,
    decide,
    execute,
    quantity_increment,
    resolve_planned_quantity,
)
from tests.test_production_engine import ADD, CUM, jobs, rejected, run, t

UNKNOWN = PauseClassification.UNKNOWN_INTERRUPTION


@pytest.fixture
def started():
    """Job A (planned 10) running at workstation S1 in session s1; job B (planned 5) open."""
    _, state = run(jobs(("A", 10), ("B", 5)), Start("A", "S1", "s1", t(0)))
    return state


def completed_job():
    """Job A (planned 10) completed at S1 in session s1, with a pause p1 that had no reason."""
    _, state = run(jobs(("A", 10), ("B", 5)), Start("A", "S1", "s1", t(0)),
                   Pause("s1", "p1", t(1)), Resume("s1", t(2)),
                   RecordQuantity("s1", QuantityEntry(ADD, 10), t(3)), Complete("s1", t(4)))
    return state


# --- B1: commands on a completed job get job_completed -----------------------


@pytest.mark.parametrize("command", [
    Start("A", "S1", "s9", t(5)),
    Start("A", "S2", "s9", t(5)),
    Pause("s1", "p2", t(5)),
    SetPauseReason("s1", "p1", "R1", UNKNOWN, t(5)),
    Resume("s1", t(5)),
    Suspend("s1", t(5)),
    RecordQuantity("s1", QuantityEntry(ADD, 1), t(5)),
    RecordQuantity("s1", QuantityEntry(CUM, 11), t(5), confirm_over_production=True),
    Complete("s1", t(5)),
    Complete("s1", t(5), QuantityEntry(ADD, 1), confirm_over_production=True),
], ids=lambda c: type(c).__name__)
def test_every_command_on_a_completed_job_is_job_completed(command):
    rejected(completed_job(), command, "job_completed")


def test_job_completed_takes_precedence_over_a_backdated_time():
    rejected(completed_job(), Suspend("s1", t(0)), "job_completed")


def test_ended_session_of_an_open_job_is_still_invalid_state():
    _, state = run(jobs(("A", 10)), Start("A", "S1", "s1", t(0)), Suspend("s1", t(1), "r1"))
    for command in (Pause("s1", "p1", t(2)), Resume("s1", t(2)), Suspend("s1", t(2)),
                    RecordQuantity("s1", QuantityEntry(ADD, 1), t(2)), Complete("s1", t(2))):
        rejected(state, command, "invalid_state")


# --- B2: handover counts are cumulative ---------------------------------------


def test_handover_count_entered_as_additional_is_rejected(started):
    error = rejected(started, RecordQuantity("s1", QuantityEntry(ADD, 4), t(1),
                                             QuantityContext.HANDOVER), "validation_error")
    assert error.details["field"] == "method"


def test_handover_count_follows_cumulative_rules(started):
    _, state = run(started, RecordQuantity("s1", QuantityEntry(ADD, 5), t(1)))
    handover = QuantityContext.HANDOVER
    rejected(state, RecordQuantity("s1", QuantityEntry(CUM, 4), t(2), handover),
             "quantity_below_total")
    rejected(state, RecordQuantity("s1", QuantityEntry(CUM, 5), t(2), handover),
             "validation_error")
    events, state = run(state, RecordQuantity("s1", QuantityEntry(CUM, 7), t(2), handover))
    assert events[0].quantity == 2 and events[0].payload["context"] == "HANDOVER"
    assert state.jobs["A"].processed_total == 7


def test_additional_entries_during_the_job_are_still_allowed(started):
    events, _ = run(started, RecordQuantity("s1", QuantityEntry(ADD, 4), t(1)))
    assert events[0].payload["context"] == "DURING_JOB"


# --- B3: strict input validation ----------------------------------------------


@pytest.mark.parametrize("flag", ["false", "true", "", 0, 1, None, [], "yes"])
def test_over_production_confirmation_must_be_a_real_boolean(started, flag):
    over = QuantityEntry(ADD, 11)
    for command in (RecordQuantity("s1", over, t(1), confirm_over_production=flag),
                    Complete("s1", t(1), over, confirm_over_production=flag),
                    RecordQuantity("s1", QuantityEntry(ADD, 1), t(1),
                                   confirm_over_production=flag)):
        error = rejected(started, command, "validation_error")
        assert error.details["field"] == "confirm_over_production"


def test_false_confirmation_still_asks_and_true_confirms(started):
    over = QuantityEntry(ADD, 11)
    rejected(started, RecordQuantity("s1", over, t(1), confirm_over_production=False),
             "over_production_unconfirmed")
    events, _ = run(started, RecordQuantity("s1", over, t(1), confirm_over_production=True))
    assert events[0].payload["over_plan"] is True


@pytest.mark.parametrize("reason", [123, None, b"Shortage", ["Shortage"], 4.5, True])
def test_non_text_short_close_reason_is_a_validation_error(started, reason):
    _, state = run(started, RecordQuantity("s1", QuantityEntry(ADD, 4), t(1)))
    error = rejected(state, Complete("s1", t(2), short_close_reason=reason), "validation_error")
    assert error.details["field"] == "short_close_reason"


@pytest.mark.parametrize("reason", ["Line one\nline two", "Tab\tinside", "Bell\x07", "Nul\x00"])
def test_short_close_reason_with_control_characters_is_rejected(started, reason):
    _, state = run(started, RecordQuantity("s1", QuantityEntry(ADD, 4), t(1)))
    rejected(state, Complete("s1", t(2), short_close_reason=reason), "validation_error")


def test_short_close_reason_length_boundary(started):
    _, state = run(started, RecordQuantity("s1", QuantityEntry(ADD, 4), t(1)))
    longest = "x" * MAX_SHORT_CLOSE_REASON
    events, _ = run(state, Complete("s1", t(2), short_close_reason=f"  {longest}  "))
    assert events[-1].payload["short_close_reason"] == longest
    rejected(state, Complete("s1", t(2), short_close_reason=longest + "x"), "validation_error")


def test_whitespace_only_reason_counts_as_no_reason(started):
    _, state = run(started, RecordQuantity("s1", QuantityEntry(ADD, 4), t(1)))
    rejected(state, Complete("s1", t(2), short_close_reason="   \n  "),
             "short_close_reason_required")


@pytest.mark.parametrize("command", [
    Start(None, "S1", "s2", t(1)),
    Start("B", None, "s2", t(1)),
    Start("B", "S2", None, t(1)),
    Start(["B"], "S2", "s2", t(1)),
    Start("B", {"id": "S2"}, "s2", t(1)),
    Start("B", "S2", True, t(1)),
    Pause(None, "p1", t(1)),
    Pause("s1", None, t(1)),
    Pause("s1", ["p1"], t(1)),
    Suspend(["s1"], t(1)),
    SetPauseReason("s1", "p1", None, UNKNOWN, t(1)),
], ids=repr)
def test_missing_or_unhashable_ids_are_validation_errors(started, command):
    rejected(started, command, "validation_error")


@pytest.mark.parametrize("entry", [5, None, (ADD, 5), {"method": "ADDITIONAL", "value": 5}])
def test_malformed_quantity_entries_are_validation_errors(started, entry):
    rejected(started, RecordQuantity("s1", entry, t(1)), "validation_error")
    if entry is not None:
        rejected(started, Complete("s1", t(1), entry), "validation_error")


@pytest.mark.parametrize("at", [None, "2026-12-09T08:00:00Z", 1765267200,
                                datetime(2026, 12, 9, 8, 0)])
def test_times_must_be_aware_datetimes(started, at):
    rejected(started, Suspend("s1", at), "validation_error")


def test_unknown_commands_and_bad_enum_values_are_validation_errors(started):
    rejected(started, object(), "validation_error")
    rejected(started, "Suspend", "validation_error")
    rejected(started, Start("B", "S2", "s2", t(1), ["SCAN"]), "validation_error")
    _, paused = run(started, Pause("s1", "p1", t(1)))
    rejected(paused, SetPauseReason("s1", "p1", "R1", ["UNPLANNED_DOWNTIME"], t(2)),
             "validation_error")
    rejected(started, RecordQuantity("s1", QuantityEntry(ADD, 1), t(1), ["HANDOVER"]),
             "validation_error")


GARBAGE = [None, True, 0, -1, 2.5, "", "x" * 300, "\x00", b"bytes", [], {}, ("a",),
           object(), datetime(2026, 12, 9), float("nan")]


@pytest.mark.parametrize("seed", range(20))
def test_garbage_input_never_crashes_the_engine(started, seed):
    rng = random.Random(seed)
    _, state = run(started, Pause("s1", "p1", t(1)))

    def pick(valid):
        return rng.choice(GARBAGE) if rng.random() < 0.4 else valid

    for _ in range(200):
        entry = QuantityEntry(pick(rng.choice([ADD, CUM])), pick(rng.randint(1, 20)))
        command = rng.choice([
            lambda: Start(pick("B"), pick("S2"), pick("s2"), pick(t(2)), pick("MANUAL")),
            lambda: Pause(pick("s1"), pick("p2"), pick(t(2))),
            lambda: SetPauseReason(pick("s1"), pick("p1"), pick("R1"), pick(UNKNOWN), pick(t(2))),
            lambda: Resume(pick("s1"), pick(t(2))),
            lambda: Suspend(pick("s1"), pick(t(2)), pick("R1")),
            lambda entry=entry: RecordQuantity(pick("s1"), pick(entry), pick(t(2)),
                                               pick("DURING_JOB"), pick(False)),
            lambda entry=entry: Complete(pick("s1"), pick(t(2)), pick(entry), pick(False),
                                         pick("Short")),
        ])()
        try:
            decide(state, command)
        except Rejected:
            pass


# --- B4: final cumulative quantity equal to the recorded total ---------------


def test_final_cumulative_equal_to_total_completes_without_new_output(started):
    _, state = run(started, RecordQuantity("s1", QuantityEntry(ADD, 10), t(1)))
    events, state = run(state, Complete("s1", t(2), QuantityEntry(CUM, 10)))
    assert [e.type for e in events] == [EventType.JOB_COMPLETED]
    assert state.jobs["A"].processed_total == 10
    assert events[0].payload["processed_total"] == 10


def test_equal_final_total_below_plan_still_needs_a_reason(started):
    _, state = run(started, RecordQuantity("s1", QuantityEntry(ADD, 6), t(1)))
    rejected(state, Complete("s1", t(2), QuantityEntry(CUM, 6)), "short_close_reason_required")
    events, _ = run(state, Complete("s1", t(2), QuantityEntry(CUM, 6),
                                    short_close_reason="Order reduced"))
    assert [e.type for e in events] == [EventType.JOB_COMPLETED]
    assert events[0].payload["short_closed"] is True


def test_equal_final_total_after_confirmed_over_production_needs_no_new_confirmation(started):
    _, state = run(started, RecordQuantity("s1", QuantityEntry(ADD, 12), t(1),
                                           confirm_over_production=True))
    events, state = run(state, Complete("s1", t(2), QuantityEntry(CUM, 12)))
    assert [e.type for e in events] == [EventType.JOB_COMPLETED]
    assert state.jobs["A"].over_produced and state.jobs["A"].planned_quantity == 10


def test_equal_cumulative_during_the_job_is_still_refused(started):
    _, state = run(started, RecordQuantity("s1", QuantityEntry(ADD, 5), t(1)))
    rejected(state, RecordQuantity("s1", QuantityEntry(CUM, 5), t(2)), "validation_error")


def test_final_cumulative_of_zero_with_nothing_recorded_is_rejected(started):
    rejected(started, Complete("s1", t(1), QuantityEntry(CUM, 0)), "validation_error")


def test_final_cumulative_below_total_is_rejected(started):
    _, state = run(started, RecordQuantity("s1", QuantityEntry(ADD, 5), t(1)))
    rejected(state, Complete("s1", t(2), QuantityEntry(CUM, 4)), "quantity_below_total")


def test_final_cumulative_equal_to_total_from_paused(started):
    _, state = run(started, RecordQuantity("s1", QuantityEntry(ADD, 10), t(1)),
                   Pause("s1", "p1", t(2)))
    events, state = run(state, Complete("s1", t(3), QuantityEntry(CUM, 10)))
    assert [e.type for e in events] == [EventType.JOB_COMPLETED]
    assert state.sessions["s1"].pauses[0].ended_at == t(3)


# --- B5: per-entry limit separate from production totals ---------------------


def test_cumulative_entries_remain_possible_above_the_per_entry_limit():
    big = DEFAULT_LIMITS.max_per_entry
    _, state = run(jobs(("A", 3 * big)), Start("A", "S1", "s1", t(0)),
                   RecordQuantity("s1", QuantityEntry(ADD, big), t(1)),
                   RecordQuantity("s1", QuantityEntry(ADD, 5), t(2)))
    events, state = run(state, RecordQuantity("s1", QuantityEntry(CUM, big + 10), t(3)))
    assert events[0].quantity == 5 and state.jobs["A"].processed_total == big + 10


def test_per_entry_limit_applies_to_additional_value_and_cumulative_increment():
    big = DEFAULT_LIMITS.max_per_entry
    _, state = run(jobs(("A", 3 * big)), Start("A", "S1", "s1", t(0)))
    run(state, RecordQuantity("s1", QuantityEntry(ADD, big), t(1)))
    run(state, RecordQuantity("s1", QuantityEntry(CUM, big), t(1)))
    rejected(state, RecordQuantity("s1", QuantityEntry(ADD, big + 1), t(1)), "validation_error")
    error = rejected(state, RecordQuantity("s1", QuantityEntry(CUM, big + 1), t(1)),
                     "validation_error")
    assert error.details["max_per_entry"] == big and error.details["increment"] == big + 1


LIMITS = QuantityLimits(max_per_entry=10, max_total=25)


def _limited():
    state = jobs(("A", 20))
    events, state = execute(state, Start("A", "S1", "s1", t(0)), LIMITS)
    for minute, value in ((1, 10), (2, 10)):
        _, state = execute(state, RecordQuantity("s1", QuantityEntry(ADD, value), t(minute)),
                           LIMITS)
    return state


def test_configurable_limits_cap_the_total():
    state = _limited()
    confirm = {"confirm_over_production": True}
    _, at_cap = execute(state, RecordQuantity("s1", QuantityEntry(CUM, 25), t(3), **confirm),
                        LIMITS)
    assert at_cap.jobs["A"].processed_total == 25
    error = rejected_with(state, RecordQuantity("s1", QuantityEntry(ADD, 6), t(3), **confirm),
                          LIMITS)
    assert error.details["max_total"] == 25
    rejected_with(state, RecordQuantity("s1", QuantityEntry(CUM, 26), t(3), **confirm), LIMITS)
    rejected_with(state, Complete("s1", t(3), QuantityEntry(ADD, 6), **confirm), LIMITS)


def test_configurable_limits_cap_each_entry():
    state = _limited()
    rejected_with(state, RecordQuantity("s1", QuantityEntry(ADD, 11), t(3),
                                        confirm_over_production=True), LIMITS)


def rejected_with(state, command, limits, code="validation_error"):
    with pytest.raises(Rejected) as exc:
        decide(state, command, limits)
    assert exc.value.code == code
    return exc.value


def test_quantity_increment_uses_the_given_limits():
    assert quantity_increment(20, QuantityEntry(CUM, 25), LIMITS) == (5, 25)
    with pytest.raises(Rejected):
        quantity_increment(0, QuantityEntry(CUM, 11), LIMITS)


def test_planned_quantity_is_limited_by_the_total_limit():
    assert resolve_planned_quantity("BATCH", DEFAULT_LIMITS.max_total) == DEFAULT_LIMITS.max_total
    assert resolve_planned_quantity("BATCH", 25, LIMITS) == 25
    with pytest.raises(Rejected):
        resolve_planned_quantity("BATCH", 26, LIMITS)


@pytest.mark.parametrize("kwargs", [
    {"max_per_entry": 0}, {"max_total": -1}, {"max_per_entry": True}, {"max_total": 2.5},
    {"max_per_entry": 11, "max_total": 10},
])
def test_invalid_limit_configuration_is_refused(kwargs):
    with pytest.raises(ValueError):
        QuantityLimits(**kwargs)


# --- D1: incomplete or contradictory state is rejected, never skipped --------


def invalid_state(state, command):
    with pytest.raises(InvalidEngineState) as exc:
        decide(state, command)
    assert exc.value.code == "engine_state_invalid"
    return exc.value


def test_start_needs_the_target_workstation(started):
    state = replace(started, workstations={"S1": started.workstations["S1"]})
    invalid_state(state, Start("B", "S2", "s2", t(1)))


def test_workstation_that_lost_its_current_session_is_detected(started):
    """The review's probe: without this check B would start at S1 and A would never be
    suspended."""
    state = started.with_workstation(Workstation("S1", last_event_at=t(0)))
    invalid_state(state, Start("B", "S1", "s2", t(1)))


def test_workstation_current_session_must_be_supplied_and_current(started):
    no_session = replace(started, sessions={})
    no_session = no_session.with_job(replace(started.jobs["A"], status=JobStatus.SUSPENDED,
                                             current_session_id=None))
    invalid_state(no_session, Start("B", "S1", "s2", t(1)))
    ended = started.with_session(replace(started.sessions["s1"], state=SessionState.ENDED))
    invalid_state(ended, Start("B", "S1", "s2", t(1)))
    elsewhere = started.with_workstation(Workstation("S2", "s1", t(0)))
    invalid_state(elsewhere, Start("B", "S2", "s2", t(1)))


def test_job_of_workstation_current_session_must_be_supplied_and_agree(started):
    without_job = replace(started, jobs={"B": started.jobs["B"]})
    invalid_state(without_job, Start("B", "S1", "s2", t(1)))


def test_job_current_session_must_be_supplied(started):
    state = replace(started, sessions={})
    invalid_state(state, Start("A", "S2", "s2", t(1)))


def test_job_and_session_must_agree(started):
    state = started.with_job(replace(started.jobs["A"], status=JobStatus.SUSPENDED,
                                     current_session_id=None))
    invalid_state(state, Start("A", "S2", "s2", t(1)))
    invalid_state(state, Pause("s1", "p1", t(1)))


def test_started_job_without_last_event_time_is_rejected():
    """Otherwise the backdating check would be skipped for this job."""
    _, state = run(jobs(("A", 10)), Start("A", "S1", "s1", t(10)), Suspend("s1", t(20), "r1"))
    state = state.with_job(replace(state.jobs["A"], last_event_at=None))
    invalid_state(state, Start("A", "S2", "s2", t(5)))


@pytest.mark.parametrize("change", [
    {"planned_quantity": 0}, {"planned_quantity": True}, {"processed_total": -1},
    {"status": "IN_PROGRESS"}, {"last_event_at": datetime(2026, 12, 9, 8, 0)},
    {"id": "other"},
])
def test_malformed_job_records_are_rejected(started, change):
    state = started.with_job(replace(started.jobs["A"], **change))
    if "id" in change:
        state = replace(state, jobs={**started.jobs, "A": replace(started.jobs["A"], **change)})
    invalid_state(state, Suspend("s1", t(1)))


def test_malformed_session_and_workstation_records_are_rejected(started):
    invalid_state(started.with_session(replace(started.sessions["s1"], last_event_at=None)),
                  Suspend("s1", t(1)))
    invalid_state(started.with_session(replace(started.sessions["s1"], state="ACTIVE")),
                  Suspend("s1", t(1)))
    naive = Workstation("S1", "s1", datetime(2026, 12, 9, 8, 0))
    invalid_state(started.with_workstation(naive), Suspend("s1", t(1)))


def test_session_commands_need_the_job_and_workstation(started):
    invalid_state(replace(started, jobs={}), Suspend("s1", t(1)))
    invalid_state(replace(started, workstations={}), Suspend("s1", t(1)))
    lost = started.with_workstation(Workstation("S1", None, t(0)))
    invalid_state(lost, RecordQuantity("s1", QuantityEntry(ADD, 1), t(1)))


def test_session_commands_check_the_workstation_last_event_time(started):
    """Session, job and workstation last-event times are all checked (docs/09 §3.3)."""
    ahead = started.with_workstation(Workstation("S1", "s1", t(30)))
    rejected(ahead, Suspend("s1", t(10)), "validation_error")


def test_start_is_checked_against_the_job_history_at_another_workstation():
    _, state = run(jobs(("A", 10)), Start("A", "S1", "s1", t(10)), Suspend("s1", t(20), "r1"))
    assert state.workstations["S2"].last_event_at is None
    rejected(state, Start("A", "S2", "s2", t(19)), "validation_error")
    run(state, Start("A", "S2", "s2", t(20)))


def test_minimal_state_is_enough():
    """Only the records the command touches are needed."""
    state = ProductionState(jobs={"A": Job("A", QuantityMode.BATCH, 5)},
                            workstations={"S1": Workstation("S1")})
    events, _ = execute(state, Start("A", "S1", "s1", t(0)))
    assert [e.type for e in events] == [EventType.JOB_STARTED]


def test_rebuilt_workstation_state_matches_the_events(started):
    events, state = run(started, Start("B", "S1", "s2", t(5)), Suspend("s2", t(7), "r1"),
                        Start("A", "S2", "s3", t(9)))
    assert state.workstations["S1"] == Workstation("S1", None, t(7))
    assert state.workstations["S2"] == Workstation("S2", "s3", t(9))


# --- missing coverage from the review -----------------------------------------


def test_pause_id_cannot_be_reused_within_a_session(started):
    _, state = run(started, Pause("s1", "p1", t(1)), Resume("s1", t(2)))
    rejected(state, Pause("s1", "p1", t(3)), "validation_error")


def test_manual_suspend_from_paused_closes_the_open_pause(started):
    _, state = run(started, Pause("s1", "p1", t(1)), Suspend("s1", t(4), "r1"))
    assert state.sessions["s1"].pauses[0].ended_at == t(4)
    assert state.sessions["s1"].open_pause is None


def test_complete_from_paused_with_a_final_quantity(started):
    events, state = run(started, Pause("s1", "p1", t(1)),
                        Complete("s1", t(2), QuantityEntry(ADD, 10)))
    assert [e.type for e in events[-2:]] == [EventType.QUANTITY_RECORDED, EventType.JOB_COMPLETED]
    assert events[-2].payload["context"] == "AT_COMPLETION"
    assert state.sessions["s1"].pauses[0].ended_at == t(2)


def test_quantity_of_exactly_the_per_entry_limit_is_accepted():
    big = DEFAULT_LIMITS.max_per_entry
    events, _ = run(jobs(("A", big)), Start("A", "S1", "s1", t(0)),
                    RecordQuantity("s1", QuantityEntry(ADD, big), t(1)))
    assert events[-1].quantity == big and not events[-1].payload["over_plan"]


def test_equal_timestamps_are_allowed(started):
    events, state = run(started, Pause("s1", "p1", t(0)), Resume("s1", t(0)),
                        Start("B", "S1", "s2", t(0)), Start("A", "S1", "s3", t(0)))
    s2 = state.sessions["s2"]
    assert s2.started_at == s2.ended_at == t(0)
    assert state.workstations["S1"].current_session_id == "s3"
    assert all(e.occurred_at == t(0) for e in events)


def test_cumulative_final_quantity_over_plan_needs_confirmation(started):
    rejected(started, Complete("s1", t(1), QuantityEntry(CUM, 12)), "over_production_unconfirmed")
    events, state = run(started, Complete("s1", t(1), QuantityEntry(CUM, 12),
                                          confirm_over_production=True))
    assert events[-1].payload["over_produced"] is True
    assert state.jobs["A"].planned_quantity == 10


def test_completion_after_confirmed_over_production_needs_no_final_quantity(started):
    events, state = run(started, RecordQuantity("s1", QuantityEntry(ADD, 11), t(1),
                                                confirm_over_production=True),
                        Complete("s1", t(2)))
    assert events[-1].payload["over_produced"] is True and not events[-1].payload["short_closed"]


def test_r3_acceptance_example_as_written():
    events, state = run(jobs(("A", 20)), Start("A", "S1", "s1", t(0)),
                        RecordQuantity("s1", QuantityEntry(ADD, 5), t(1)),
                        RecordQuantity("s1", QuantityEntry(CUM, 12), t(2)))
    assert [e.quantity for e in events[1:]] == [5, 7]
    assert state.jobs["A"].processed_total == 12


def test_times_in_other_zones_compare_by_instant(started):
    later_but_looks_earlier = (t(30)).astimezone(timezone(timedelta(hours=-5)))
    _, state = run(started, Pause("s1", "p1", t(20)))
    run(state, Resume("s1", later_but_looks_earlier))
