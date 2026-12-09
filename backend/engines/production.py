"""Production state machine for Phase 3a (docs/11 sections 5 and 6).

Pure functions, no Django. `decide(state, command)` checks a command against the
current state and returns the events it would record, or raises `Rejected` with
a stable error code. `evolve(state, event)` applies one event. Current state is
always the fold of `evolve` over the event history, which is what lets the jobs
projector rebuild it.

Invariants kept by `decide` (and checked by the tests):

- at most one current (ACTIVE or PAUSED) session per workstation and per job;
- sessions never overlap in time at a workstation or for a job, so workstation
  time is never counted twice and never split (Decision 4);
- quantities only grow, and the planned quantity is never changed here
  (revisions are milestone 3b; Phase 3a decision D1);
- every pause starts as UNKNOWN_INTERRUPTION with classification status
  UNVERIFIED, because no production calendar exists to verify it (decision D2);
- a reason, once set on a pause, is not changed (corrections are 3b; decision D3);
- completing below plan needs a reason, and any quantity that takes the total
  above plan needs explicit confirmation (decision D4).

Identifiers (jobs, workstations, sessions, pause events, reasons) are opaque
hashable values supplied by the caller, so the functions stay deterministic.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType

MAX_QUANTITY_PER_ENTRY = 1_000_000
MAX_SHORT_CLOSE_REASON = 200


class JobStatus(StrEnum):
    NOT_STARTED = "NOT_STARTED"
    IN_PROGRESS = "IN_PROGRESS"
    SUSPENDED = "SUSPENDED"
    COMPLETED = "COMPLETED"


class SessionState(StrEnum):
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    ENDED = "ENDED"


class EndReason(StrEnum):
    SUSPENDED_SWITCH = "SUSPENDED_SWITCH"
    SUSPENDED_MANUAL = "SUSPENDED_MANUAL"
    COMPLETED = "COMPLETED"


class SuspendReason(StrEnum):
    SWITCH = "SWITCH"
    MANUAL = "MANUAL"


class QuantityMode(StrEnum):
    SINGLE_UNIT = "SINGLE_UNIT"
    BATCH = "BATCH"


class QuantityMethod(StrEnum):
    ADDITIONAL = "ADDITIONAL"
    CUMULATIVE = "CUMULATIVE"


class QuantityContext(StrEnum):
    DURING_JOB = "DURING_JOB"
    AT_COMPLETION = "AT_COMPLETION"
    HANDOVER = "HANDOVER"


class StartTrigger(StrEnum):
    MANUAL = "MANUAL"
    SCAN = "SCAN"


class PauseClassification(StrEnum):
    PLANNED_NON_PRODUCTION = "PLANNED_NON_PRODUCTION"
    UNPLANNED_DOWNTIME = "UNPLANNED_DOWNTIME"
    TEMPORARY_PAUSE = "TEMPORARY_PAUSE"
    UNKNOWN_INTERRUPTION = "UNKNOWN_INTERRUPTION"


class ClassificationStatus(StrEnum):
    # Verification against a production calendar arrives with calendars (Phase 4);
    # until then nothing may treat a pause as confirmed planned or unplanned time.
    UNVERIFIED = "UNVERIFIED"


class EventType(StrEnum):
    JOB_STARTED = "JOB_STARTED"
    SESSION_SUSPENDED = "SESSION_SUSPENDED"
    JOB_PAUSED = "JOB_PAUSED"
    PAUSE_REASON_SET = "PAUSE_REASON_SET"
    JOB_RESUMED = "JOB_RESUMED"
    QUANTITY_RECORDED = "QUANTITY_RECORDED"
    JOB_COMPLETED = "JOB_COMPLETED"


class Rejected(Exception):
    """A command that is not allowed. `code` is the stable API error code (docs/11 §8)."""

    def __init__(self, code: str, message: str, **details):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


# --- State -------------------------------------------------------------------


@dataclass(frozen=True)
class PauseRecord:
    pause_event_id: Hashable
    started_at: datetime
    ended_at: datetime | None = None
    reason_id: Hashable | None = None
    classification: PauseClassification = PauseClassification.UNKNOWN_INTERRUPTION
    classification_status: ClassificationStatus = ClassificationStatus.UNVERIFIED


@dataclass(frozen=True)
class Session:
    id: Hashable
    job_id: Hashable
    station_id: Hashable
    state: SessionState
    started_at: datetime
    last_event_at: datetime
    pauses: tuple[PauseRecord, ...] = ()
    ended_at: datetime | None = None
    end_reason: EndReason | None = None

    @property
    def is_current(self) -> bool:
        return self.state is not SessionState.ENDED

    @property
    def open_pause(self) -> PauseRecord | None:
        return next((p for p in self.pauses if p.ended_at is None), None)

    def pause(self, pause_event_id: Hashable) -> PauseRecord | None:
        return next((p for p in self.pauses if p.pause_event_id == pause_event_id), None)


@dataclass(frozen=True)
class Job:
    id: Hashable
    quantity_mode: QuantityMode
    planned_quantity: int
    status: JobStatus = JobStatus.NOT_STARTED
    processed_total: int = 0
    current_session_id: Hashable | None = None
    last_event_at: datetime | None = None
    short_closed: bool = False
    short_close_reason: str = ""
    over_produced: bool = False


def _frozen(mapping) -> Mapping:
    return MappingProxyType(dict(mapping))


@dataclass(frozen=True)
class ProductionState:
    """The part of production state a command needs: jobs, their sessions, and the
    last event time at each workstation."""

    jobs: Mapping[Hashable, Job] = field(default_factory=dict)
    sessions: Mapping[Hashable, Session] = field(default_factory=dict)
    station_last_event_at: Mapping[Hashable, datetime] = field(default_factory=dict)

    def __post_init__(self):
        for name in ("jobs", "sessions", "station_last_event_at"):
            object.__setattr__(self, name, _frozen(getattr(self, name)))

    def with_job(self, job: Job) -> ProductionState:
        return replace(self, jobs={**self.jobs, job.id: job})

    def with_session(self, session: Session) -> ProductionState:
        return replace(self, sessions={**self.sessions, session.id: session})

    def current_session_at(self, station_id: Hashable) -> Session | None:
        return next((s for s in self.sessions.values()
                     if s.station_id == station_id and s.is_current), None)


# --- Commands and events -----------------------------------------------------


@dataclass(frozen=True)
class QuantityEntry:
    method: QuantityMethod
    value: int


@dataclass(frozen=True)
class Start:
    job_id: Hashable
    station_id: Hashable
    session_id: Hashable
    at: datetime
    trigger: StartTrigger = StartTrigger.MANUAL


@dataclass(frozen=True)
class Pause:
    session_id: Hashable
    pause_event_id: Hashable
    at: datetime


@dataclass(frozen=True)
class SetPauseReason:
    session_id: Hashable
    pause_event_id: Hashable
    reason_id: Hashable
    classification: PauseClassification
    at: datetime


@dataclass(frozen=True)
class Resume:
    session_id: Hashable
    at: datetime


@dataclass(frozen=True)
class Suspend:
    session_id: Hashable
    at: datetime


@dataclass(frozen=True)
class RecordQuantity:
    session_id: Hashable
    entry: QuantityEntry
    at: datetime
    context: QuantityContext = QuantityContext.DURING_JOB
    confirm_over_production: bool = False


@dataclass(frozen=True)
class Complete:
    session_id: Hashable
    at: datetime
    final_quantity: QuantityEntry | None = None
    confirm_over_production: bool = False
    short_close_reason: str = ""


Command = Start | Pause | SetPauseReason | Resume | Suspend | RecordQuantity | Complete


@dataclass(frozen=True)
class Event:
    type: EventType
    occurred_at: datetime
    job_id: Hashable
    station_id: Hashable
    session_id: Hashable
    payload: Mapping = field(default_factory=dict)
    quantity: int | None = None
    reason_id: Hashable | None = None
    event_id: Hashable | None = None  # set for JOB_PAUSED: later events refer to the pause by it

    def __post_init__(self):
        object.__setattr__(self, "payload", _frozen(self.payload))


# --- Job creation ------------------------------------------------------------


def resolve_planned_quantity(mode: QuantityMode | str, planned_quantity: int | None) -> int:
    """Planned quantity for a new job: single-unit jobs default to 1 (Decision 1),
    batch jobs must state theirs (R1, R16)."""
    mode = _enum(QuantityMode, mode, "quantity_mode")
    if planned_quantity is None:
        if mode is QuantityMode.SINGLE_UNIT:
            return 1
        raise Rejected("validation_error", "A batch job needs a planned quantity.",
                       field="planned_quantity")
    _check_whole_number(planned_quantity, "planned_quantity")
    return planned_quantity


# --- decide ------------------------------------------------------------------


def decide(state: ProductionState, command: Command) -> tuple[Event, ...]:
    """Events the command would record, or `Rejected`. Does not change `state`."""
    _check_aware(command.at)
    handler = _HANDLERS.get(type(command))
    if handler is None:
        raise TypeError(f"Unknown command {command!r}")
    return tuple(handler(state, command))


def _start(state: ProductionState, c: Start):
    job = _job(state, c.job_id)
    trigger = _enum(StartTrigger, c.trigger, "trigger")
    if job.status is JobStatus.COMPLETED:
        raise Rejected("job_completed", "This job is already completed.")
    if job.current_session_id is not None:
        current = state.sessions[job.current_session_id]
        if current.station_id == c.station_id:
            raise Rejected("invalid_state", "This job is already in progress at this workstation.",
                           current_state=str(current.state))
        raise Rejected("job_active_elsewhere", "This job is in progress at another workstation.",
                       station=current.station_id)
    if c.session_id in state.sessions:
        raise Rejected("validation_error", "Session id already used.", field="session_id")
    _not_before(c.at, job.last_event_at, state.station_last_event_at.get(c.station_id))

    switched_from = None
    current = state.current_session_at(c.station_id)
    if current is not None:
        switched_from = current.id
        yield Event(EventType.SESSION_SUSPENDED, c.at, current.job_id, current.station_id,
                    current.id, {"reason": str(SuspendReason.SWITCH)})
    yield Event(EventType.JOB_STARTED, c.at, job.id, c.station_id, c.session_id,
                {"trigger": str(trigger), "switched_from_session": switched_from})


def _pause(state: ProductionState, c: Pause):
    session = _session(state, c.session_id)
    _require_state(session, SessionState.ACTIVE, "Only a running job can be paused.")
    if session.pause(c.pause_event_id) is not None:
        raise Rejected("validation_error", "Pause id already used.", field="pause_event_id")
    _not_before(c.at, session.last_event_at)
    yield Event(EventType.JOB_PAUSED, c.at, session.job_id, session.station_id, session.id,
                {"classification": str(PauseClassification.UNKNOWN_INTERRUPTION),
                 "classification_status": str(ClassificationStatus.UNVERIFIED)},
                event_id=c.pause_event_id)


def _set_pause_reason(state: ProductionState, c: SetPauseReason):
    session = _session(state, c.session_id)
    if not session.is_current:
        raise Rejected("invalid_state",
                       "This job's session has ended; its pause reasons can no longer be set.",
                       current_state=str(session.state))
    pause = session.pause(c.pause_event_id)
    if pause is None:
        raise Rejected("not_found", "No such pause in this session.", field="pause_event_id")
    if pause.reason_id is not None:
        raise Rejected("reason_already_set", "A reason has already been set for this pause.")
    classification = _enum(PauseClassification, c.classification, "classification")
    _not_before(c.at, session.last_event_at)
    yield Event(EventType.PAUSE_REASON_SET, c.at, session.job_id, session.station_id, session.id,
                {"pause_event_id": pause.pause_event_id,
                 "classification": str(classification),
                 "classification_status": str(ClassificationStatus.UNVERIFIED)},
                reason_id=c.reason_id)


def _resume(state: ProductionState, c: Resume):
    session = _session(state, c.session_id)
    _require_state(session, SessionState.PAUSED, "Only a paused job can be resumed.")
    _not_before(c.at, session.last_event_at)
    yield Event(EventType.JOB_RESUMED, c.at, session.job_id, session.station_id, session.id,
                {"pause_event_id": session.open_pause.pause_event_id})


def _suspend(state: ProductionState, c: Suspend):
    session = _session(state, c.session_id)
    if not session.is_current:
        raise Rejected("invalid_state", "This job's session has already ended.",
                       current_state=str(session.state))
    _not_before(c.at, session.last_event_at)
    yield Event(EventType.SESSION_SUSPENDED, c.at, session.job_id, session.station_id,
                session.id, {"reason": str(SuspendReason.MANUAL)})


def _record_quantity(state: ProductionState, c: RecordQuantity):
    session = _session(state, c.session_id)
    _require_state(session, SessionState.ACTIVE,
                   "Quantities can only be recorded while the job is running.")
    context = _enum(QuantityContext, c.context, "context")
    if context is QuantityContext.AT_COMPLETION:
        raise Rejected("validation_error", "Use completion to record a final quantity.",
                       field="context")
    _not_before(c.at, session.last_event_at)
    job = state.jobs[session.job_id]
    yield _quantity_event(job, session, c.entry, context, c.confirm_over_production, c.at)


def _complete(state: ProductionState, c: Complete):
    session = _session(state, c.session_id)
    if not session.is_current:
        raise Rejected("invalid_state", "Only a job in progress can be completed.",
                       current_state=str(session.state))
    _not_before(c.at, session.last_event_at)
    job = state.jobs[session.job_id]
    total = job.processed_total
    if c.final_quantity is not None:
        event = _quantity_event(job, session, c.final_quantity, QuantityContext.AT_COMPLETION,
                                c.confirm_over_production, c.at)
        total = event.payload["total_after"]
        yield event
    if total == 0:
        raise Rejected("quantity_required",
                       "Record the quantity processed before completing the job.")
    reason = (c.short_close_reason or "").strip()
    short = total < job.planned_quantity
    if short and not reason:
        raise Rejected("short_close_reason_required",
                       "This job is below its planned quantity. Give a reason to complete it.",
                       planned_quantity=job.planned_quantity, processed_total=total)
    if not short and reason:
        raise Rejected("validation_error",
                       "A short-close reason only applies when completing below plan.",
                       field="short_close_reason")
    if len(reason) > MAX_SHORT_CLOSE_REASON:
        raise Rejected("validation_error",
                       f"The reason must be at most {MAX_SHORT_CLOSE_REASON} characters.",
                       field="short_close_reason")
    yield Event(EventType.JOB_COMPLETED, c.at, job.id, session.station_id, session.id,
                {"processed_total": total, "planned_quantity": job.planned_quantity,
                 "short_closed": short, "short_close_reason": reason,
                 "over_produced": total > job.planned_quantity})


_HANDLERS = {
    Start: _start, Pause: _pause, SetPauseReason: _set_pause_reason, Resume: _resume,
    Suspend: _suspend, RecordQuantity: _record_quantity, Complete: _complete,
}


def quantity_increment(processed_total: int, entry: QuantityEntry) -> tuple[int, int]:
    """(increment, total after) for an entry. ADDITIONAL adds; CUMULATIVE states the
    new total, which must be above the current one (R3)."""
    method = _enum(QuantityMethod, entry.method, "method")
    _check_whole_number(entry.value, "value")
    if method is QuantityMethod.ADDITIONAL:
        return entry.value, processed_total + entry.value
    if entry.value < processed_total:
        raise Rejected("quantity_below_total",
                       "The total entered is below the total already recorded.",
                       current_total=processed_total)
    if entry.value == processed_total:
        raise Rejected("validation_error", "That total is already recorded.", field="value")
    return entry.value - processed_total, entry.value


def _quantity_event(job, session, entry, context, confirmed, at) -> Event:
    method = _enum(QuantityMethod, entry.method, "method")
    increment, total_after = quantity_increment(job.processed_total, entry)
    over_plan = total_after > job.planned_quantity
    if over_plan and not confirmed:
        raise Rejected("over_production_unconfirmed",
                       "This takes the total above the planned quantity. Confirm to record it.",
                       planned_quantity=job.planned_quantity, total_after=total_after)
    return Event(EventType.QUANTITY_RECORDED, at, job.id, session.station_id, session.id,
                 {"method": str(method), "entered": entry.value, "total_after": total_after,
                  "context": str(context), "over_plan": over_plan},
                 quantity=increment)


# --- evolve ------------------------------------------------------------------


def evolve(state: ProductionState, event: Event) -> ProductionState:
    """Apply one event recorded by `decide`. Events are trusted (they were validated
    when recorded), so this only folds them into state."""
    at = event.occurred_at
    if event.type is EventType.JOB_STARTED:
        session = Session(event.session_id, event.job_id, event.station_id,
                          SessionState.ACTIVE, started_at=at, last_event_at=at)
        job = replace(state.jobs[event.job_id], status=JobStatus.IN_PROGRESS,
                      current_session_id=session.id)
    else:
        session = state.sessions[event.session_id]
        job = state.jobs[session.job_id]
        session, job = _APPLY[event.type](session, job, event)
        session = replace(session, last_event_at=at)
    job = replace(job, last_event_at=at)
    return replace(state.with_job(job).with_session(session),
                   station_last_event_at={**state.station_last_event_at,
                                          session.station_id: at})


def _close_pause(session: Session, at: datetime) -> tuple[PauseRecord, ...]:
    return tuple(replace(p, ended_at=at) if p.ended_at is None else p for p in session.pauses)


def _end(session: Session, at: datetime, reason: EndReason) -> Session:
    return replace(session, state=SessionState.ENDED, ended_at=at, end_reason=reason,
                   pauses=_close_pause(session, at))


def _apply_suspended(session, job, e):
    reason = (EndReason.SUSPENDED_SWITCH if e.payload["reason"] == SuspendReason.SWITCH
              else EndReason.SUSPENDED_MANUAL)
    return (_end(session, e.occurred_at, reason),
            replace(job, status=JobStatus.SUSPENDED, current_session_id=None))


def _apply_paused(session, job, e):
    pause = PauseRecord(e.event_id, started_at=e.occurred_at)
    return replace(session, state=SessionState.PAUSED, pauses=(*session.pauses, pause)), job


def _apply_reason_set(session, job, e):
    pauses = tuple(
        replace(p, reason_id=e.reason_id,
                classification=PauseClassification(e.payload["classification"]),
                classification_status=ClassificationStatus(e.payload["classification_status"]))
        if p.pause_event_id == e.payload["pause_event_id"] else p
        for p in session.pauses)
    return replace(session, pauses=pauses), job


def _apply_resumed(session, job, e):
    return (replace(session, state=SessionState.ACTIVE,
                    pauses=_close_pause(session, e.occurred_at)), job)


def _apply_quantity(session, job, e):
    total = job.processed_total + e.quantity
    return session, replace(job, processed_total=total,
                            over_produced=job.over_produced or total > job.planned_quantity)


def _apply_completed(session, job, e):
    return (_end(session, e.occurred_at, EndReason.COMPLETED),
            replace(job, status=JobStatus.COMPLETED, current_session_id=None,
                    short_closed=e.payload["short_closed"],
                    short_close_reason=e.payload["short_close_reason"],
                    over_produced=e.payload["over_produced"]))


_APPLY = {
    EventType.SESSION_SUSPENDED: _apply_suspended,
    EventType.JOB_PAUSED: _apply_paused,
    EventType.PAUSE_REASON_SET: _apply_reason_set,
    EventType.JOB_RESUMED: _apply_resumed,
    EventType.QUANTITY_RECORDED: _apply_quantity,
    EventType.JOB_COMPLETED: _apply_completed,
}


def execute(state: ProductionState, command: Command) -> tuple[tuple[Event, ...], ProductionState]:
    """`decide`, then fold the resulting events into a new state."""
    events = decide(state, command)
    for event in events:
        state = evolve(state, event)
    return events, state


# --- helpers -----------------------------------------------------------------


def _job(state: ProductionState, job_id) -> Job:
    try:
        return state.jobs[job_id]
    except KeyError:
        raise Rejected("not_found", "Unknown job.", field="job") from None


def _session(state: ProductionState, session_id) -> Session:
    try:
        return state.sessions[session_id]
    except KeyError:
        raise Rejected("not_found", "Unknown session.", field="session") from None


def _require_state(session: Session, expected: SessionState, message: str) -> None:
    if session.state is not expected:
        raise Rejected("invalid_state", message, current_state=str(session.state))


def _check_aware(at) -> None:
    if not isinstance(at, datetime) or at.tzinfo is None:
        raise Rejected("validation_error", "Time must be a timezone-aware datetime.", field="at")


def _not_before(at: datetime, *earlier: datetime | None) -> None:
    latest = max((t for t in earlier if t is not None), default=None)
    if latest is not None and at < latest:
        raise Rejected("validation_error",
                       "This action is dated before the previous action on this job or "
                       "workstation.", field="occurred_at")


def _check_whole_number(value, name: str) -> None:
    if (not isinstance(value, int) or isinstance(value, bool)
            or not 1 <= value <= MAX_QUANTITY_PER_ENTRY):
        raise Rejected("validation_error",
                       f"{name} must be a whole number from 1 to {MAX_QUANTITY_PER_ENTRY:,}.",
                       field=name)


def _enum(enum_cls, value, name: str):
    try:
        return enum_cls(value)
    except ValueError:
        raise Rejected("validation_error", f"Invalid {name}: {value!r}.", field=name) from None
