"""Tests for the pure production engine (docs/11 slice 1)."""

import itertools
import random
from datetime import UTC, datetime, timedelta

import pytest

from engines.production import (
    DEFAULT_LIMITS,
    ClassificationStatus,
    Complete,
    EndReason,
    EventType,
    Job,
    JobStatus,
    Pause,
    PauseClassification,
    ProductionState,
    QuantityContext,
    QuantityEntry,
    QuantityMethod,
    QuantityMode,
    RecordQuantity,
    Rejected,
    Resume,
    SessionState,
    SetPauseReason,
    Start,
    StartTrigger,
    Suspend,
    Workstation,
    decide,
    evolve,
    execute,
    replay,
    resolve_planned_quantity,
)

T0 = datetime(2026, 12, 9, 8, 0, tzinfo=UTC)
ADD = QuantityMethod.ADDITIONAL
CUM = QuantityMethod.CUMULATIVE


def t(minutes):
    return T0 + timedelta(minutes=minutes)


STATION_IDS = ("S1", "S2", "S3")


def jobs(*specs):
    """specs: (job_id, planned_quantity) pairs; workstations S1-S3 with no history."""
    state = ProductionState(workstations={s: Workstation(s) for s in STATION_IDS})
    for job_id, planned in specs:
        state = state.with_job(Job(job_id, QuantityMode.BATCH, planned))
    return state


def run(state, *commands):
    events = []
    for command in commands:
        new, state = execute(state, command)
        events.extend(new)
    return events, state


def rejected(state, command, code):
    with pytest.raises(Rejected) as exc:
        decide(state, command)
    assert exc.value.code == code, exc.value.message
    return exc.value


@pytest.fixture
def started():
    """Job A (planned 10) running at workstation S1 in session s1."""
    _, state = run(jobs(("A", 10), ("B", 5)), Start("A", "S1", "s1", t(0)))
    return state


# --- job creation ------------------------------------------------------------


def test_single_unit_defaults_to_one_and_accepts_other_quantities():
    assert resolve_planned_quantity(QuantityMode.SINGLE_UNIT, None) == 1
    assert resolve_planned_quantity("SINGLE_UNIT", 3) == 3
    assert resolve_planned_quantity(QuantityMode.BATCH, 40) == 40


@pytest.mark.parametrize("mode,quantity", [
    ("BATCH", None), ("BATCH", 0), ("SINGLE_UNIT", -1), ("BATCH", True), ("BATCH", 2.5),
    ("BATCH", DEFAULT_LIMITS.max_total + 1), ("WHATEVER", 1),
])
def test_invalid_planned_quantities_are_rejected(mode, quantity):
    with pytest.raises(Rejected) as exc:
        resolve_planned_quantity(mode, quantity)
    assert exc.value.code == "validation_error"


# --- start -------------------------------------------------------------------


def test_start_opens_an_active_session(started):
    job, session = started.jobs["A"], started.sessions["s1"]
    assert job.status is JobStatus.IN_PROGRESS and job.current_session_id == "s1"
    assert session.state is SessionState.ACTIVE and session.station_id == "S1"
    assert started.current_session_at("S1") == session


def test_start_event_records_trigger():
    events, _ = run(jobs(("A", 1)), Start("A", "S1", "s1", t(0), StartTrigger.SCAN))
    assert [e.type for e in events] == [EventType.JOB_STARTED]
    assert dict(events[0].payload) == {"trigger": "SCAN", "switched_from_session": None}


def test_duplicate_start_at_same_workstation_is_rejected(started):
    error = rejected(started, Start("A", "S1", "s2", t(1)), "invalid_state")
    assert error.details["current_state"] == "ACTIVE"


def test_start_of_job_running_elsewhere_is_rejected(started):
    error = rejected(started, Start("A", "S2", "s2", t(1)), "job_active_elsewhere")
    assert error.details["station"] == "S1"


def test_start_rejects_unknown_job_reused_session_and_bad_trigger(started):
    rejected(started, Start("Z", "S2", "s2", t(1)), "not_found")
    rejected(started, Start("B", "S2", "s1", t(1)), "validation_error")
    rejected(started, Start("B", "S2", "s2", t(1), "TELEPATHY"), "validation_error")


# --- pause, reason, resume ---------------------------------------------------


def test_pause_and_resume(started):
    events, state = run(started, Pause("s1", "p1", t(5)), Resume("s1", t(15)))
    assert [e.type for e in events] == [EventType.JOB_PAUSED, EventType.JOB_RESUMED]
    assert events[0].event_id == "p1" and events[1].payload["pause_event_id"] == "p1"
    session = state.sessions["s1"]
    assert session.state is SessionState.ACTIVE
    (pause,) = session.pauses
    assert (pause.started_at, pause.ended_at) == (t(5), t(15))


def test_pause_without_reason_is_unknown_and_unverified(started):
    events, state = run(started, Pause("s1", "p1", t(5)), Resume("s1", t(15)))
    assert dict(events[0].payload) == {"classification": "UNKNOWN_INTERRUPTION",
                                       "classification_status": "UNVERIFIED"}
    (pause,) = state.sessions["s1"].pauses
    assert pause.reason_id is None
    assert pause.classification is PauseClassification.UNKNOWN_INTERRUPTION
    assert pause.classification_status is ClassificationStatus.UNVERIFIED


@pytest.mark.parametrize("classification", list(PauseClassification))
def test_pause_reason_status_depends_on_classification(started, classification):
    events, state = run(started, Pause("s1", "p1", t(5)),
                        SetPauseReason("s1", "p1", "R1", classification, t(6)))
    assert events[-1].reason_id == "R1"
    assert events[-1].payload["classification"] == classification
    expected = (ClassificationStatus.UNVERIFIED
                if classification is PauseClassification.PLANNED_NON_PRODUCTION
                else ClassificationStatus.OPERATOR_RECORDED)
    assert events[-1].payload["classification_status"] == expected.value
    (pause,) = state.sessions["s1"].pauses
    assert pause.classification is classification
    assert pause.classification_status is expected


def test_classification_status_values():
    assert [s.value for s in ClassificationStatus] == ["UNVERIFIED", "OPERATOR_RECORDED"]


def test_reason_can_be_set_once_even_after_resuming(started):
    _, state = run(started, Pause("s1", "p1", t(5)), Resume("s1", t(10)),
                   SetPauseReason("s1", "p1", "R1", "UNPLANNED_DOWNTIME", t(11)))
    rejected(state, SetPauseReason("s1", "p1", "R2", "TEMPORARY_PAUSE", t(12)),
             "reason_already_set")


def test_reason_can_be_set_on_a_stop_whose_session_ended_with_the_job_still_open(started):
    """Suspending ends the session but keeps the job open, so its stops stay codeable."""
    _, state = run(started, Pause("s1", "p1", t(5)), Suspend("s1", t(6), "r1"))
    _, state = run(state, SetPauseReason("s1", "p1", "R1", "TEMPORARY_PAUSE", t(7)))
    assert state.sessions["s1"].pause("p1").reason_id == "R1"
    assert state.sessions["s1"].state is SessionState.ENDED
    assert state.jobs["A"].status is JobStatus.SUSPENDED


def test_reason_cannot_be_set_on_a_completed_job(started):
    _, state = run(started, Pause("s1", "p1", t(5)), Resume("s1", t(6)),
                   Complete("s1", t(7), final_quantity=QuantityEntry(CUM, 10)))
    rejected(state, SetPauseReason("s1", "p1", "R1", "TEMPORARY_PAUSE", t(8)), "job_completed")


def test_supervisor_replaces_a_reason_on_an_ended_session(started):
    _, state = run(
        started,
        Pause("s1", "p1", t(5)),
        SetPauseReason("s1", "p1", "R1", "UNPLANNED_DOWNTIME", t(5)),
        Suspend("s1", t(6), "r1"),
    )
    _, state = run(
        state,
        SetPauseReason("s1", "p1", "R2", "TEMPORARY_PAUSE", t(7), replace_existing=True),
    )
    assert state.sessions["s1"].pause("p1").reason_id == "R2"


def test_reason_for_unknown_pause_or_classification_is_rejected(started):
    _, state = run(started, Pause("s1", "p1", t(5)))
    rejected(state, SetPauseReason("s1", "nope", "R1", "TEMPORARY_PAUSE", t(6)), "not_found")
    rejected(state, SetPauseReason("s1", "p1", "R1", "COFFEE", t(6)), "validation_error")


# --- quantities --------------------------------------------------------------


def test_additional_then_cumulative(started):
    events, state = run(started,
                        RecordQuantity("s1", QuantityEntry(ADD, 5), t(1)),
                        RecordQuantity("s1", QuantityEntry(CUM, 8), t(2)))
    assert [e.quantity for e in events] == [5, 3]
    assert [e.payload["total_after"] for e in events] == [5, 8]
    assert [e.payload["method"] for e in events] == ["ADDITIONAL", "CUMULATIVE"]
    assert [e.payload["entered"] for e in events] == [5, 8]
    assert all(e.payload["context"] == "DURING_JOB" and not e.payload["over_plan"]
               for e in events)
    assert state.jobs["A"].processed_total == 8


def test_handover_count_is_a_cumulative_entry(started):
    events, _ = run(started, RecordQuantity("s1", QuantityEntry(CUM, 4), t(1),
                                            QuantityContext.HANDOVER))
    assert events[0].payload["context"] == "HANDOVER" and events[0].quantity == 4


def test_cumulative_below_or_equal_to_total_is_rejected(started):
    _, state = run(started, RecordQuantity("s1", QuantityEntry(ADD, 5), t(1)))
    error = rejected(state, RecordQuantity("s1", QuantityEntry(CUM, 4), t(2)),
                     "quantity_below_total")
    assert error.details["current_total"] == 5
    rejected(state, RecordQuantity("s1", QuantityEntry(CUM, 5), t(2)), "validation_error")


@pytest.mark.parametrize("value", [0, -1, True, 2.5, "3", DEFAULT_LIMITS.max_per_entry + 1])
def test_invalid_quantity_values_are_rejected(started, value):
    rejected(started, RecordQuantity("s1", QuantityEntry(ADD, value), t(1)), "validation_error")


def test_quantity_needs_a_running_job(started):
    _, paused = run(started, Pause("s1", "p1", t(1)))
    rejected(paused, RecordQuantity("s1", QuantityEntry(ADD, 1), t(2)), "invalid_state")
    rejected(started, RecordQuantity("s1", QuantityEntry(ADD, 1), t(2),
                                     QuantityContext.AT_COMPLETION), "validation_error")
    rejected(started, RecordQuantity("s1", QuantityEntry("GUESS", 1), t(2)), "validation_error")


# --- over-production ---------------------------------------------------------


def test_over_production_needs_confirmation_and_never_revises_plan(started):
    _, state = run(started, RecordQuantity("s1", QuantityEntry(ADD, 9), t(1)))
    error = rejected(state, RecordQuantity("s1", QuantityEntry(ADD, 2), t(2)),
                     "over_production_unconfirmed")
    assert error.details == {"planned_quantity": 10, "total_after": 11}

    events, state = run(state, RecordQuantity("s1", QuantityEntry(ADD, 2), t(2),
                                              confirm_over_production=True))
    assert events[0].payload["over_plan"] is True
    job = state.jobs["A"]
    assert job.over_produced and job.processed_total == 11 and job.planned_quantity == 10

    # Every further entry above plan needs its own confirmation.
    rejected(state, RecordQuantity("s1", QuantityEntry(ADD, 1), t(3)),
             "over_production_unconfirmed")


def test_reaching_plan_exactly_needs_no_confirmation(started):
    events, _ = run(started, RecordQuantity("s1", QuantityEntry(CUM, 10), t(1)))
    assert events[0].payload["over_plan"] is False


# --- switching ---------------------------------------------------------------


def test_starting_another_job_suspends_the_current_one(started):
    events, state = run(started, Start("B", "S1", "s2", t(30)))
    assert [(e.type, e.session_id) for e in events] == [
        (EventType.SESSION_SUSPENDED, "s1"), (EventType.JOB_STARTED, "s2")]
    assert events[0].payload["reason"] == "SWITCH"
    assert events[0].reason_id is None
    assert "suspend_reason_id" not in events[0].payload
    assert events[1].payload["switched_from_session"] == "s1"
    assert state.jobs["A"].status is JobStatus.SUSPENDED
    assert state.jobs["A"].current_session_id is None
    assert state.sessions["s1"].end_reason is EndReason.SUSPENDED_SWITCH
    assert state.jobs["B"].status is JobStatus.IN_PROGRESS
    assert state.current_session_at("S1").id == "s2"


def test_switching_from_a_paused_job_closes_its_pause(started):
    _, state = run(started, Pause("s1", "p1", t(5)), Start("B", "S1", "s2", t(9)))
    (pause,) = state.sessions["s1"].pauses
    assert pause.ended_at == t(9)


def test_switch_back_and_move_to_another_workstation(started):
    _, state = run(started, Start("B", "S1", "s2", t(10)), Start("A", "S1", "s3", t(20)))
    assert state.jobs["B"].status is JobStatus.SUSPENDED
    assert state.jobs["A"].current_session_id == "s3"
    _, state = run(state, Suspend("s3", t(25), "r1"), Start("A", "S2", "s4", t(30)))
    assert state.sessions["s4"].station_id == "S2"
    assert state.current_session_at("S1") is None


def test_manual_suspend_keeps_job_open(started):
    events, state = run(started, Suspend("s1", t(5), "r1"))
    assert events[0].payload["reason"] == "MANUAL"
    assert events[0].payload["suspend_reason_id"] == "r1"
    assert events[0].reason_id == "r1"
    assert "classification" not in events[0].payload
    assert "classification_status" not in events[0].payload
    assert state.jobs["A"].status is JobStatus.SUSPENDED
    assert state.sessions["s1"].end_reason is EndReason.SUSPENDED_MANUAL


def test_manual_suspend_requires_a_reason(started):
    error = rejected(started, Suspend("s1", t(5)), "validation_error")
    assert error.details["field"] == "reason"


# --- completion and short close ----------------------------------------------


def test_complete_at_plan(started):
    events, state = run(started, RecordQuantity("s1", QuantityEntry(ADD, 10), t(1)),
                        Complete("s1", t(2)))
    assert dict(events[-1].payload) == {"processed_total": 10, "planned_quantity": 10,
                                        "short_closed": False, "short_close_reason": "",
                                        "over_produced": False}
    job = state.jobs["A"]
    assert job.status is JobStatus.COMPLETED and job.current_session_id is None
    assert state.sessions["s1"].end_reason is EndReason.COMPLETED


def test_complete_with_final_quantity_records_both_events(started):
    events, state = run(started, Complete("s1", t(1), QuantityEntry(CUM, 10)))
    assert [e.type for e in events] == [EventType.QUANTITY_RECORDED, EventType.JOB_COMPLETED]
    assert events[0].payload["context"] == "AT_COMPLETION"
    assert state.jobs["A"].processed_total == 10


def test_complete_needs_a_quantity(started):
    rejected(started, Complete("s1", t(1)), "quantity_required")


def test_short_close_requires_a_reason_and_keeps_the_plan(started):
    _, state = run(started, RecordQuantity("s1", QuantityEntry(ADD, 8), t(1)))
    error = rejected(state, Complete("s1", t(2)), "short_close_reason_required")
    assert error.details == {"planned_quantity": 10, "processed_total": 8}
    rejected(state, Complete("s1", t(2), short_close_reason="   "), "short_close_reason_required")
    rejected(state, Complete("s1", t(2), short_close_reason="x" * 201), "validation_error")

    events, state = run(state, Complete("s1", t(2), short_close_reason=" Material shortage "))
    assert events[-1].payload["short_closed"] is True
    assert events[-1].payload["short_close_reason"] == "Material shortage"
    job = state.jobs["A"]
    assert job.short_closed and job.short_close_reason == "Material shortage"
    assert job.planned_quantity == 10 and job.status is JobStatus.COMPLETED


def test_short_close_reason_is_refused_when_not_short(started):
    _, state = run(started, RecordQuantity("s1", QuantityEntry(ADD, 10), t(1)))
    rejected(state, Complete("s1", t(2), short_close_reason="why not"), "validation_error")


def test_final_quantity_over_plan_needs_confirmation(started):
    rejected(started, Complete("s1", t(1), QuantityEntry(ADD, 12)), "over_production_unconfirmed")
    events, state = run(started, Complete("s1", t(1), QuantityEntry(ADD, 12),
                                          confirm_over_production=True))
    assert events[-1].payload["over_produced"] is True
    assert state.jobs["A"].planned_quantity == 10


def test_rejected_completion_records_nothing(started):
    # The final quantity is valid on its own, but completion then needs a reason.
    rejected(started, Complete("s1", t(1), QuantityEntry(ADD, 3)), "short_close_reason_required")


def test_complete_from_paused_closes_the_pause(started):
    _, state = run(started, RecordQuantity("s1", QuantityEntry(ADD, 10), t(1)),
                   Pause("s1", "p1", t(2)), Complete("s1", t(4)))
    assert state.sessions["s1"].pauses[0].ended_at == t(4)


# --- invalid transitions -----------------------------------------------------


def _completed(state):
    return run(state, RecordQuantity("s1", QuantityEntry(ADD, 10), t(1)), Complete("s1", t(2)))[1]


def _suspended(state):
    return run(state, Suspend("s1", t(1), "r1"))[1]


def _paused(state):
    return run(state, Pause("s1", "p1", t(1)))[1]


@pytest.mark.parametrize("setup,command,code", [
    (_paused, Pause("s1", "p2", t(3)), "invalid_state"),
    (lambda s: s, Resume("s1", t(3)), "invalid_state"),
    (_suspended, Resume("s1", t(3)), "invalid_state"),
    (_suspended, Pause("s1", "p2", t(3)), "invalid_state"),
    (_suspended, Suspend("s1", t(3)), "invalid_state"),
    (_suspended, RecordQuantity("s1", QuantityEntry(ADD, 1), t(3)), "invalid_state"),
    (_suspended, Complete("s1", t(3), QuantityEntry(ADD, 10)), "invalid_state"),
    (_completed, Start("A", "S1", "s9", t(3)), "job_completed"),
    (_completed, Start("A", "S2", "s9", t(3)), "job_completed"),
    (_completed, Complete("s1", t(3)), "job_completed"),
    (_completed, RecordQuantity("s1", QuantityEntry(ADD, 1), t(3)), "job_completed"),
    (_completed, Pause("s1", "p2", t(3)), "job_completed"),
    (lambda s: s, Pause("nope", "p1", t(3)), "not_found"),
])
def test_invalid_transitions(started, setup, command, code):
    rejected(setup(started), command, code)


# --- time integrity ----------------------------------------------------------


def test_naive_or_backdated_times_are_rejected(started):
    rejected(started, Pause("s1", "p1", datetime(2026, 12, 9, 9, 0)), "validation_error")
    _, state = run(started, Pause("s1", "p1", t(10)))
    rejected(state, Resume("s1", t(9)), "validation_error")


def test_new_session_cannot_overlap_earlier_activity_at_the_workstation(started):
    _, state = run(started, Suspend("s1", t(30), "r1"))
    rejected(state, Start("B", "S1", "s2", t(29)), "validation_error")
    rejected(state, Start("A", "S2", "s2", t(29)), "validation_error")


def test_state_is_immutable(started):
    with pytest.raises(TypeError):
        started.jobs["X"] = None
    decide(started, Suspend("s1", t(1), "r1"))
    assert started.sessions["s1"].state is SessionState.ACTIVE


# --- random command sequences ------------------------------------------------

JOB_IDS = ("A", "B", "C")
STATIONS = ("S1", "S2")
REASONS = tuple(PauseClassification)


def _random_command(rng, state, step, at):
    sessions = list(state.sessions)
    session = rng.choice(sessions) if sessions else f"s{step}"
    kind = rng.randrange(8)
    if kind <= 1 or not sessions:
        return Start(rng.choice(JOB_IDS), rng.choice(STATIONS), f"s{step}", at,
                     rng.choice(list(StartTrigger)))
    if kind == 2:
        return Pause(session, f"p{step}", at)
    if kind == 3:
        pauses = state.sessions[session].pauses
        pause = rng.choice(pauses).pause_event_id if pauses else "none"
        return SetPauseReason(session, pause, f"R{step}", rng.choice(REASONS), at)
    if kind == 4:
        return Resume(session, at)
    if kind == 5:
        return Suspend(session, at, f"R{step}")
    entry = QuantityEntry(rng.choice([ADD, CUM]), rng.randint(1, 15))
    if kind == 6:
        return RecordQuantity(session, entry, at, confirm_over_production=rng.random() < 0.5)
    return Complete(session, at, entry if rng.random() < 0.5 else None,
                    confirm_over_production=rng.random() < 0.5,
                    short_close_reason=rng.choice(["", "Shortage"]))


def _intervals_overlap(intervals):
    intervals = sorted(intervals, key=lambda i: i[0])
    return any(later[0] < earlier[1] for earlier, later in itertools.pairwise(intervals))


def _check_invariants(state, initial, recorded, now):
    current = [s for s in state.sessions.values() if s.is_current]
    assert len({s.station_id for s in current}) == len(current)
    assert len({s.job_id for s in current}) == len(current)
    for job in state.jobs.values():
        assert job.planned_quantity == initial.jobs[job.id].planned_quantity
        assert job.processed_total == sum(e.quantity for e in recorded
                                          if e.type is EventType.QUANTITY_RECORDED
                                          and e.job_id == job.id)
        assert (job.status is JobStatus.IN_PROGRESS) == (job.current_session_id is not None)
        if job.status is JobStatus.COMPLETED:
            assert job.processed_total >= 1
            assert job.short_closed == (job.processed_total < job.planned_quantity)
    for session in state.sessions.values():
        open_pauses = [p for p in session.pauses if p.ended_at is None]
        assert len(open_pauses) == (1 if session.state is SessionState.PAUSED else 0)
        for pause in session.pauses:
            if pause.reason_id is None:
                assert pause.classification_status is ClassificationStatus.UNVERIFIED
            elif pause.classification is PauseClassification.PLANNED_NON_PRODUCTION:
                assert pause.classification_status is ClassificationStatus.UNVERIFIED
            else:
                assert pause.classification_status is ClassificationStatus.OPERATOR_RECORDED
    for key in ("station_id", "job_id"):
        groups = {}
        for s in state.sessions.values():
            groups.setdefault(getattr(s, key), []).append((s.started_at, s.ended_at or now))
        assert not any(_intervals_overlap(g) for g in groups.values())
    for workstation in state.workstations.values():
        current_here = [s.id for s in current if s.station_id == workstation.id]
        assert [workstation.current_session_id] == (current_here or [None])
        times = [e.occurred_at for e in recorded if e.station_id == workstation.id]
        assert workstation.last_event_at == max(times, default=None)
    for job in state.jobs.values():
        times = [e.occurred_at for e in recorded if e.job_id == job.id]
        assert job.last_event_at == max(times, default=None)
    for event in recorded:
        if event.type is EventType.QUANTITY_RECORDED:
            assert 1 <= event.quantity <= DEFAULT_LIMITS.max_per_entry
            assert event.payload["total_after"] <= DEFAULT_LIMITS.max_total


def _outcome(state, command):
    try:
        return "accepted", decide(state, command)
    except Rejected as error:
        return "rejected", error.code


def _required_records(state, command):
    """The records docs/09 §3.3 says the caller must supply for this command."""
    jobs_, sessions, stations = set(), set(), set()

    def add_session(session_id):
        session = state.sessions.get(session_id)
        if session is not None:
            sessions.add(session_id)
            jobs_.add(session.job_id)
            stations.add(session.station_id)

    if isinstance(command, Start):
        jobs_.add(command.job_id)
        stations.add(command.station_id)
        job = state.jobs.get(command.job_id)
        if job is not None and job.current_session_id is not None:
            add_session(job.current_session_id)
        workstation = state.workstations.get(command.station_id)
        if workstation is not None and workstation.current_session_id is not None:
            add_session(workstation.current_session_id)
    else:
        add_session(command.session_id)
    return {"jobs": jobs_, "sessions": sessions, "workstations": stations}


def _subset(state, records):
    return ProductionState(**{
        name: {k: getattr(state, name)[k] for k in keys if k in getattr(state, name)}
        for name, keys in records.items()})


def _check_state_contract(state, command):
    """The minimal state gives the same answer as the full state, and dropping any one
    required record makes the command fail instead of skipping a check."""
    records = _required_records(state, command)
    full = _outcome(state, command)
    assert _outcome(_subset(state, records), command) == full
    if full[0] != "accepted":
        return
    for name, keys in records.items():
        for key in keys:
            reduced = {**records, name: keys - {key}}
            assert _outcome(_subset(state, reduced), command)[1] in {
                "not_found", "engine_state_invalid"}


FORWARD_STEPS = [0, 1, 1, 2, 5]
# Backward steps exercise the backdating guard the non-overlap property relies on.
MIXED_STEPS = [-10, -3, -1, 0, 0, 1, 1, 2, 2, 5, 5]


@pytest.mark.parametrize("steps", [FORWARD_STEPS, MIXED_STEPS], ids=["forward", "backdated"])
@pytest.mark.parametrize("seed", range(150))
def test_random_command_sequences_keep_invariants(seed, steps):
    rng = random.Random(seed)
    initial = state = jobs(*((j, rng.randint(1, 12)) for j in JOB_IDS))
    recorded, minute, accepted = [], 0, 0
    for step in range(60):
        minute += rng.choice(steps)
        command = _random_command(rng, state, step, t(minute))
        _check_state_contract(state, command)
        try:
            events, new_state = execute(state, command)
        except Rejected:
            continue
        accepted += 1
        recorded.extend(events)
        state = new_state
        _check_invariants(state, initial, recorded, max(e.occurred_at for e in recorded))

    # Folding the recorded events from the initial state reproduces the final state.
    replayed = initial
    for event in recorded:
        replayed = evolve(replayed, event)
    assert replayed == state
    assert replay(initial, recorded) == state
    assert accepted > 0


# --- dependencies ------------------------------------------------------------


def test_engine_has_no_django_dependency():
    import ast
    import inspect

    import engines.production as module

    tree = ast.parse(inspect.getsource(module))
    imported = {alias.name.split(".")[0] for node in ast.walk(tree)
                if isinstance(node, ast.Import) for alias in node.names}
    imported |= {node.module.split(".")[0] for node in ast.walk(tree)
                 if isinstance(node, ast.ImportFrom) and node.module}
    assert imported <= {"__future__", "collections", "dataclasses", "datetime", "enum", "types"}
