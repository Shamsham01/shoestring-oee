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
- quantities only grow, and the planned quantity is never changed here.
  An authorised revision is a PLAN_REVISED event. The projector stores it on
  the current plan, and this engine reads that current plan;
- every pause starts as UNKNOWN_INTERRUPTION with classification status
  UNVERIFIED, because no production calendar exists to verify it (decision D2);
- a reason, once set on a pause, is not changed (corrections are 3b; decision D3);
- completing below plan needs a reason, and any quantity that takes the total
  above plan needs explicit confirmation (decision D4).

Identifiers (jobs, workstations, sessions, pause events, reasons) are opaque
hashable values supplied by the caller, so the functions stay deterministic.

State contract (docs/09 section 3.3). `decide` only sees the state it is given,
so the caller must supply, for every command, the job records, the workstation
records and the sessions the command touches, each as currently projected from
the full event history. A workstation with no history is still passed, as
`Workstation(id)`. Missing or contradictory state raises `InvalidEngineState`
instead of silently skipping the one-session-per-workstation, switching or
timestamp checks. Events must be folded with `evolve` in recording order, never
re-sorted by `occurred_at`: events of one command share a timestamp.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType

MAX_SHORT_CLOSE_REASON = 200


@dataclass(frozen=True)
class QuantityLimits:
    """Safeguards against mistyped quantities, configurable per installation.

    `max_per_entry` caps what one entry may add (an ADDITIONAL value, or the
    increment a CUMULATIVE value implies). `max_total` caps a job's processed
    total and planned quantity, and so also any CUMULATIVE value entered."""

    max_per_entry: int = 1_000_000
    max_total: int = 100_000_000

    def __post_init__(self):
        for name in ("max_per_entry", "max_total"):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise ValueError(f"{name} must be a positive whole number, got {value!r}")
        if self.max_per_entry > self.max_total:
            raise ValueError("max_per_entry cannot exceed max_total")


DEFAULT_LIMITS = QuantityLimits()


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
    # Planned pauses stay UNVERIFIED until a calendar confirms scheduled non-production.
    # Operator-coded unplanned downtime is OPERATOR_RECORDED and counts in Availability.
    UNVERIFIED = "UNVERIFIED"
    OPERATOR_RECORDED = "OPERATOR_RECORDED"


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


class InvalidEngineState(Rejected):
    """The state passed to `decide` is incomplete or contradictory. This is a fault
    in the caller (the service layer), not in the request."""

    def __init__(self, message: str, **details):
        super().__init__("engine_state_invalid", message, **details)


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


@dataclass(frozen=True)
class Workstation:
    """A workstation's production state: its current session (at most one, Decision 4)
    and the time of its latest event. `Workstation(id)` means no history yet."""

    id: Hashable
    current_session_id: Hashable | None = None
    last_event_at: datetime | None = None


def _frozen(mapping) -> Mapping:
    return MappingProxyType(dict(mapping))


@dataclass(frozen=True)
class ProductionState:
    """The part of production state a command needs: jobs, workstations and sessions,
    each keyed by id."""

    jobs: Mapping[Hashable, Job] = field(default_factory=dict)
    sessions: Mapping[Hashable, Session] = field(default_factory=dict)
    workstations: Mapping[Hashable, Workstation] = field(default_factory=dict)

    def __post_init__(self):
        for name in ("jobs", "sessions", "workstations"):
            object.__setattr__(self, name, _frozen(getattr(self, name)))

    def with_job(self, job: Job) -> ProductionState:
        return replace(self, jobs={**self.jobs, job.id: job})

    def with_session(self, session: Session) -> ProductionState:
        return replace(self, sessions={**self.sessions, session.id: session})

    def with_workstation(self, workstation: Workstation) -> ProductionState:
        return replace(self, workstations={**self.workstations, workstation.id: workstation})

    def current_session_at(self, station_id: Hashable) -> Session | None:
        workstation = self.workstations.get(station_id)
        if workstation is None or workstation.current_session_id is None:
            return None
        return self.sessions.get(workstation.current_session_id)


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
    # Set when a suspended job resumes at a different workstation. The new
    # session is recorded there; earlier sessions keep the workstation they had.
    transferred_from: Hashable | None = None
    make_up: bool = False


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
    replace_existing: bool = False


@dataclass(frozen=True)
class Resume:
    session_id: Hashable
    at: datetime


@dataclass(frozen=True)
class Suspend:
    session_id: Hashable
    at: datetime
    reason_id: Hashable | None = None
    reason_note: str | None = None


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
    downstream_pull: bool = False
    final_upstream_quantity: int | None = None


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


def resolve_planned_quantity(mode: QuantityMode | str, planned_quantity: int | None,
                             limits: QuantityLimits = DEFAULT_LIMITS) -> int:
    """Planned quantity for a new job: single-unit jobs default to 1 (Decision 1),
    batch jobs must state theirs (R1, R16)."""
    mode = _enum(QuantityMode, mode, "quantity_mode")
    if planned_quantity is None:
        if mode is QuantityMode.SINGLE_UNIT:
            return 1
        raise Rejected("validation_error", "A batch job needs a planned quantity.",
                       field="planned_quantity")
    _check_whole_number(planned_quantity, "planned_quantity", limits.max_total)
    return planned_quantity


# --- decide ------------------------------------------------------------------


def decide(state: ProductionState, command: Command,
           limits: QuantityLimits = DEFAULT_LIMITS) -> tuple[Event, ...]:
    """Events the command would record, or `Rejected`. Does not change `state`."""
    handler = _HANDLERS.get(type(command))
    if handler is None:
        raise Rejected("validation_error", f"Unknown command {type(command).__name__}.",
                       field="command")
    _check_aware(command.at)
    return tuple(handler(state, command, limits))


def _start(state: ProductionState, c: Start, limits: QuantityLimits):
    for value, name in ((c.job_id, "job"), (c.station_id, "station"), (c.session_id, "session")):
        _check_id(value, name)
    job = _job(state, c.job_id)
    workstation = _workstation(state, c.station_id)
    trigger = _enum(StartTrigger, c.trigger, "trigger")
    transferred_from = None
    if c.transferred_from not in (None, ""):
        _check_id(c.transferred_from, "workstation")
        if str(c.transferred_from) == str(c.station_id):
            raise Rejected("validation_error",
                           "A transfer names a different workstation.",
                           field="workstation")
        if job.status is not JobStatus.SUSPENDED:
            raise Rejected(
                "transfer_not_suspended",
                "Only a suspended job can be transferred to another workstation.",
                status=str(job.status))
        transferred_from = str(c.transferred_from)
    for other in state.sessions.values():
        if other.job_id == job.id and other.is_current and other.id != job.current_session_id:
            raise InvalidEngineState("A session is current for the job but the job does not "
                                     "refer to it.", job=job.id, session=other.id)
    if job.status is JobStatus.COMPLETED and not c.make_up:
        raise Rejected("job_completed", "This job is already completed.")
    if c.make_up and (job.status is not JobStatus.COMPLETED or transferred_from is not None):
        raise Rejected("invalid_state",
                       "Make-up work requires a completed step at its workstation.")
    if job.current_session_id is not None:
        current = _current_session_of_job(state, job)
        if current.station_id == c.station_id:
            raise Rejected("invalid_state", "This job is already in progress at this workstation.",
                           current_state=str(current.state))
        raise Rejected("job_active_elsewhere", "This job is in progress at another workstation.",
                       station=current.station_id)
    if c.session_id in state.sessions:
        raise Rejected("validation_error", "Session id already used.", field="session_id")
    current = _current_session_at(state, workstation)
    _not_before(c.at, job.last_event_at, workstation.last_event_at,
                current.last_event_at if current else None)

    switched_from = None
    if current is not None:
        switched_from = current.id
        yield Event(EventType.SESSION_SUSPENDED, c.at, current.job_id, current.station_id,
                    current.id, {"reason": str(SuspendReason.SWITCH)})
    payload = {"trigger": str(trigger), "switched_from_session": switched_from}
    if transferred_from is not None:
        payload["transferred_from_workstation_id"] = transferred_from
    if c.make_up:
        payload["make_up"] = True
    yield Event(EventType.JOB_STARTED, c.at, job.id, c.station_id, c.session_id, payload)


def _pause(state: ProductionState, c: Pause, limits: QuantityLimits):
    session, job, workstation = _session_context(state, c.session_id)
    _check_id(c.pause_event_id, "pause_event_id")
    _require_state(session, SessionState.ACTIVE, "Only a running job can be paused.")
    if session.pause(c.pause_event_id) is not None:
        raise Rejected("validation_error", "Pause id already used.", field="pause_event_id")
    _not_before(c.at, session.last_event_at, job.last_event_at, workstation.last_event_at)
    yield Event(EventType.JOB_PAUSED, c.at, session.job_id, session.station_id, session.id,
                {"classification": str(PauseClassification.UNKNOWN_INTERRUPTION),
                 "classification_status": str(ClassificationStatus.UNVERIFIED)},
                event_id=c.pause_event_id)


def _set_pause_reason(state: ProductionState, c: SetPauseReason, limits: QuantityLimits):
    session, job, workstation = _session_context(state, c.session_id)
    _check_id(c.pause_event_id, "pause_event_id")
    _check_id(c.reason_id, "reason")
    pause = session.pause(c.pause_event_id)
    if pause is None:
        raise Rejected("not_found", "No such pause in this session.", field="pause_event_id")
    # A stop stays codeable for as long as its job is open, even when the session it
    # happened in has ended (suspended, or switched to another job or workstation).
    # `_session_context` already refuses a completed job, so the job is the only gate.
    if pause.reason_id is not None and not c.replace_existing:
        raise Rejected("reason_already_set", "A reason has already been set for this pause.")
    classification = _enum(PauseClassification, c.classification, "classification")
    status = (ClassificationStatus.UNVERIFIED
              if classification is PauseClassification.PLANNED_NON_PRODUCTION
              else ClassificationStatus.OPERATOR_RECORDED)
    _not_before(c.at, session.last_event_at, job.last_event_at, workstation.last_event_at)
    payload = {
        "pause_event_id": pause.pause_event_id,
        "classification": str(classification),
        "classification_status": str(status),
    }
    if c.replace_existing and pause.reason_id is not None:
        payload["correction"] = True
        payload["previous_reason_id"] = str(pause.reason_id)
    yield Event(EventType.PAUSE_REASON_SET, c.at, session.job_id, session.station_id, session.id,
                payload, reason_id=c.reason_id)


def _resume(state: ProductionState, c: Resume, limits: QuantityLimits):
    session, job, workstation = _session_context(state, c.session_id)
    _require_state(session, SessionState.PAUSED, "Only a paused job can be resumed.")
    _not_before(c.at, session.last_event_at, job.last_event_at, workstation.last_event_at)
    yield Event(EventType.JOB_RESUMED, c.at, session.job_id, session.station_id, session.id,
                {"pause_event_id": session.open_pause.pause_event_id})


def _suspend(state: ProductionState, c: Suspend, limits: QuantityLimits):
    session, job, workstation = _session_context(state, c.session_id)
    if not session.is_current:
        raise Rejected("invalid_state", "This job's session has already ended.",
                       current_state=str(session.state))
    _not_before(c.at, session.last_event_at, job.last_event_at, workstation.last_event_at)
    if c.reason_id in (None, ""):
        raise Rejected("validation_error", "A reason is required to suspend the job.",
                       field="reason")
    _check_id(c.reason_id, "reason")
    # `reason` stays MANUAL or SWITCH. The operator's reason is a separate id so a
    # job switch, which does not ask for one, still ends as SUSPENDED_SWITCH.
    payload = {"reason": str(SuspendReason.MANUAL),
               "suspend_reason_id": str(c.reason_id)}
    if c.reason_note:
        payload["suspend_reason_note"] = c.reason_note
    yield Event(EventType.SESSION_SUSPENDED, c.at, session.job_id, session.station_id,
                session.id, payload, reason_id=c.reason_id)


def _record_quantity(state: ProductionState, c: RecordQuantity, limits: QuantityLimits):
    session, job, workstation = _session_context(state, c.session_id)
    _check_entry(c.entry, "entry")
    method = _enum(QuantityMethod, c.entry.method, "method")
    context = _enum(QuantityContext, c.context, "context")
    confirmed = _check_flag(c.confirm_over_production, "confirm_over_production")
    if context is QuantityContext.AT_COMPLETION:
        raise Rejected("validation_error", "Use completion to record a final quantity.",
                       field="context")
    if context is QuantityContext.HANDOVER and method is not QuantityMethod.CUMULATIVE:
        raise Rejected("validation_error",
                       "A handover count is the total so far: enter it as a cumulative total.",
                       field="method")
    _require_state(session, SessionState.ACTIVE,
                   "Quantities can only be recorded while the job is running.")
    _not_before(c.at, session.last_event_at, job.last_event_at, workstation.last_event_at)
    yield _quantity_event(job, session, c.entry, context, confirmed, c.at, limits)


def _complete(state: ProductionState, c: Complete, limits: QuantityLimits):
    session, job, workstation = _session_context(state, c.session_id)
    confirmed = _check_flag(c.confirm_over_production, "confirm_over_production")
    final = c.final_quantity
    if final is not None:
        _check_entry(final, "final_quantity")
        method = _enum(QuantityMethod, final.method, "method")
        if (method is QuantityMethod.CUMULATIVE and _is_whole_number(final.value)
                and final.value == job.processed_total and final.value >= 1):
            final = None  # confirms the total already recorded; adds nothing
    if not isinstance(c.short_close_reason, str):
        raise Rejected("validation_error", "The short-close reason must be text.",
                       field="short_close_reason")
    reason = c.short_close_reason.strip()
    if not reason.isprintable():
        raise Rejected("validation_error",
                       "The short-close reason must be a single line of plain text.",
                       field="short_close_reason")
    if len(reason) > MAX_SHORT_CLOSE_REASON:
        raise Rejected("validation_error",
                       f"The reason must be at most {MAX_SHORT_CLOSE_REASON} characters.",
                       field="short_close_reason")
    if not session.is_current:
        raise Rejected("invalid_state", "Only a job in progress can be completed.",
                       current_state=str(session.state))
    _not_before(c.at, session.last_event_at, job.last_event_at, workstation.last_event_at)
    total = job.processed_total
    if final is not None:
        event = _quantity_event(job, session, final, QuantityContext.AT_COMPLETION,
                                confirmed, c.at, limits)
        total = event.payload["total_after"]
        yield event
    short = total < job.planned_quantity
    if c.downstream_pull and (total == 0 or (
            short and total != c.final_upstream_quantity)):
        # End this block of work without ending the step. A later pull creates
        # a new session on the same job, retaining output, scrap and history.
        payload = {"reason": str(SuspendReason.MANUAL), "batch_complete": True,
                   "processed_total": total, "planned_quantity": job.planned_quantity}
        if reason:
            payload["suspend_reason_note"] = reason
        yield Event(EventType.SESSION_SUSPENDED, c.at, job.id, session.station_id,
                    session.id, payload)
        return
    if total == 0:
        raise Rejected("quantity_required",
                       "Record the quantity processed before completing the job.")
    if short and c.downstream_pull and not reason:
        reason = f"Processed all {total} units released by the upstream step."
    if short and not reason:
        raise Rejected("short_close_reason_required",
                       "This job is below its planned quantity. Give a reason to complete it.",
                       planned_quantity=job.planned_quantity, processed_total=total)
    if not short and reason:
        raise Rejected("validation_error",
                       "A short-close reason only applies when completing below plan.",
                       field="short_close_reason")
    yield Event(EventType.JOB_COMPLETED, c.at, job.id, session.station_id, session.id,
                {"processed_total": total, "planned_quantity": job.planned_quantity,
                 "short_closed": short, "short_close_reason": reason,
                 "over_produced": total > job.planned_quantity})


_HANDLERS = {
    Start: _start, Pause: _pause, SetPauseReason: _set_pause_reason, Resume: _resume,
    Suspend: _suspend, RecordQuantity: _record_quantity, Complete: _complete,
}


def quantity_increment(processed_total: int, entry: QuantityEntry,
                       limits: QuantityLimits = DEFAULT_LIMITS) -> tuple[int, int]:
    """(increment, total after) for an entry. ADDITIONAL adds; CUMULATIVE states the
    new total, which must be above the current one (R3). The increment is limited
    by `limits.max_per_entry` and the total by `limits.max_total`."""
    _check_entry(entry, "entry")
    method = _enum(QuantityMethod, entry.method, "method")
    if method is QuantityMethod.ADDITIONAL:
        _check_whole_number(entry.value, "value", limits.max_per_entry)
        increment, total_after = entry.value, processed_total + entry.value
    else:
        _check_whole_number(entry.value, "value", limits.max_total)
        if entry.value < processed_total:
            raise Rejected("quantity_below_total",
                           "The total entered is below the total already recorded.",
                           current_total=processed_total)
        if entry.value == processed_total:
            raise Rejected("validation_error", "That total is already recorded.", field="value")
        increment, total_after = entry.value - processed_total, entry.value
        if increment > limits.max_per_entry:
            raise Rejected("validation_error",
                           f"One entry can add at most {limits.max_per_entry:,} units.",
                           field="value", max_per_entry=limits.max_per_entry,
                           increment=increment)
    if total_after > limits.max_total:
        raise Rejected("validation_error",
                       f"A job's total cannot exceed {limits.max_total:,} units.",
                       field="value", max_total=limits.max_total)
    return increment, total_after


def _quantity_event(job, session, entry, context, confirmed, at, limits) -> Event:
    method = _enum(QuantityMethod, entry.method, "method")
    increment, total_after = quantity_increment(job.processed_total, entry, limits)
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
    when recorded), so this only folds them into state, in recording order."""
    at = event.occurred_at
    workstation = state.workstations.get(event.station_id) or Workstation(event.station_id)
    if event.type is EventType.JOB_STARTED:
        session = Session(event.session_id, event.job_id, event.station_id,
                          SessionState.ACTIVE, started_at=at, last_event_at=at)
        job = replace(state.jobs[event.job_id], status=JobStatus.IN_PROGRESS,
                      current_session_id=session.id)
        if event.payload.get("make_up"):
            job = replace(job, short_closed=False, short_close_reason="")
        workstation = replace(workstation, current_session_id=session.id)
    else:
        session = state.sessions[event.session_id]
        job = state.jobs[session.job_id]
        session, job = _APPLY[event.type](session, job, event)
        session = replace(session, last_event_at=at)
        if not session.is_current and workstation.current_session_id == session.id:
            workstation = replace(workstation, current_session_id=None)
    job = replace(job, last_event_at=at)
    workstation = replace(workstation, last_event_at=at)
    return state.with_job(job).with_session(session).with_workstation(workstation)


def replay(state: ProductionState, events) -> ProductionState:
    """Fold events into `state` in the order given, which must be recording order."""
    for event in events:
        state = evolve(state, event)
    return state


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


def execute(state: ProductionState, command: Command,
            limits: QuantityLimits = DEFAULT_LIMITS) -> tuple[tuple[Event, ...], ProductionState]:
    """`decide`, then fold the resulting events into a new state."""
    events = decide(state, command, limits)
    return events, replay(state, events)


# --- helpers -----------------------------------------------------------------


def _job(state: ProductionState, job_id) -> Job:
    job = state.jobs.get(job_id)
    if job is None:
        raise Rejected("not_found", "Unknown job.", field="job")
    _check_job(job_id, job)
    return job


def _session(state: ProductionState, session_id) -> Session:
    session = state.sessions.get(session_id)
    if session is None:
        raise Rejected("not_found", "Unknown session.", field="session")
    _check_session(session_id, session)
    return session


def _workstation(state: ProductionState, station_id) -> Workstation:
    workstation = state.workstations.get(station_id)
    if workstation is None:
        raise InvalidEngineState("Workstation state was not supplied.", station=station_id)
    if workstation.id != station_id or not _is_aware_or_none(workstation.last_event_at):
        raise InvalidEngineState("Workstation state is malformed.", station=station_id)
    return workstation


def _session_context(state: ProductionState, session_id) -> tuple[Session, Job, Workstation]:
    """The session a command addresses, with its job and workstation, checked for
    consistency. Commands on a completed job get `job_completed` (docs/11 section 6)."""
    _check_id(session_id, "session")
    session = _session(state, session_id)
    job = state.jobs.get(session.job_id)
    if job is None:
        raise InvalidEngineState("The session's job state was not supplied.",
                                 session=session.id, job=session.job_id)
    _check_job(session.job_id, job)
    workstation = _workstation(state, session.station_id)
    if job.status is JobStatus.COMPLETED:
        raise Rejected("job_completed", "This job is already completed.")
    if session.is_current:
        if job.current_session_id != session.id:
            raise InvalidEngineState("The session is current but its job does not refer to it.",
                                     session=session.id, job=job.id)
        if workstation.current_session_id != session.id:
            raise InvalidEngineState(
                "The session is current but its workstation does not refer to it.",
                session=session.id, station=workstation.id)
    return session, job, workstation


def _current_session_of_job(state: ProductionState, job: Job) -> Session:
    session = state.sessions.get(job.current_session_id)
    if session is None:
        raise InvalidEngineState("The job's current session was not supplied.",
                                 job=job.id, session=job.current_session_id)
    _check_session(job.current_session_id, session)
    if not session.is_current or session.job_id != job.id:
        raise InvalidEngineState("The job's current session is ended or belongs to another job.",
                                 job=job.id, session=session.id)
    workstation = _workstation(state, session.station_id)
    if workstation.current_session_id != session.id:
        raise InvalidEngineState("The job's current session is not current at its workstation.",
                                 job=job.id, session=session.id, station=workstation.id)
    return session


def _current_session_at(state: ProductionState, workstation: Workstation) -> Session | None:
    for other in state.sessions.values():
        if (other.station_id == workstation.id and other.is_current
                and other.id != workstation.current_session_id):
            raise InvalidEngineState("A session is current at the workstation but the "
                                     "workstation does not refer to it.",
                                     station=workstation.id, session=other.id)
    if workstation.current_session_id is None:
        return None
    session = state.sessions.get(workstation.current_session_id)
    if session is None:
        raise InvalidEngineState("The workstation's current session was not supplied.",
                                 station=workstation.id, session=workstation.current_session_id)
    _check_session(workstation.current_session_id, session)
    if not session.is_current or session.station_id != workstation.id:
        raise InvalidEngineState("The workstation's current session is ended or belongs to "
                                 "another workstation.", station=workstation.id,
                                 session=session.id)
    job = state.jobs.get(session.job_id)
    if job is None:
        raise InvalidEngineState("The job of the workstation's current session was not supplied.",
                                 station=workstation.id, job=session.job_id)
    _check_job(session.job_id, job)
    if job.current_session_id != session.id:
        raise InvalidEngineState("The workstation's current session is not its job's current "
                                 "session.", station=workstation.id, session=session.id)
    return session


def _check_job(job_id, job: Job) -> None:
    def fail(problem):
        raise InvalidEngineState(f"Job state is malformed: {problem}.", job=job_id)

    if not isinstance(job, Job) or job.id != job_id:
        fail("wrong record")
    if not isinstance(job.status, JobStatus):
        fail("unknown status")
    if not _is_whole_number(job.planned_quantity) or job.planned_quantity < 1:
        fail("planned quantity must be a whole number of at least 1")
    if not _is_whole_number(job.processed_total) or job.processed_total < 0:
        fail("processed total must be a whole number of at least 0")
    if not _is_aware_or_none(job.last_event_at):
        fail("last event time must be timezone-aware")
    if job.status is not JobStatus.NOT_STARTED and job.last_event_at is None:
        fail("a started job needs the time of its last event")
    if (job.status is JobStatus.IN_PROGRESS) != (job.current_session_id is not None):
        fail("only a job in progress has a current session")


def _check_session(session_id, session: Session) -> None:
    if (not isinstance(session, Session) or session.id != session_id
            or not isinstance(session.state, SessionState)
            or not _is_aware(session.started_at) or not _is_aware(session.last_event_at)):
        raise InvalidEngineState("Session state is malformed.", session=session_id)


def _require_state(session: Session, expected: SessionState, message: str) -> None:
    if session.state is not expected:
        raise Rejected("invalid_state", message, current_state=str(session.state))


def _is_aware(value) -> bool:
    return isinstance(value, datetime) and value.tzinfo is not None \
        and value.tzinfo.utcoffset(value) is not None


def _is_aware_or_none(value) -> bool:
    return value is None or _is_aware(value)


def _check_aware(at) -> None:
    if not _is_aware(at):
        raise Rejected("validation_error", "Time must be a timezone-aware datetime.", field="at")


def _not_before(at: datetime, *earlier: datetime | None) -> None:
    latest = max((t for t in earlier if t is not None), default=None)
    if latest is not None and at < latest:
        raise Rejected("validation_error",
                       "This action is dated before the previous action on this job or "
                       "workstation.", field="occurred_at")


def _check_id(value, name: str) -> None:
    try:
        hash(value)
    except TypeError:
        raise Rejected("validation_error", f"Invalid {name} id.", field=name) from None
    if value is None or isinstance(value, bool):
        raise Rejected("validation_error", f"Missing {name} id.", field=name)


def _check_flag(value, name: str) -> bool:
    if not isinstance(value, bool):
        raise Rejected("validation_error", f"{name} must be true or false.", field=name)
    return value


def _check_entry(entry, name: str) -> None:
    if not isinstance(entry, QuantityEntry):
        raise Rejected("validation_error", "Give a quantity method and value.", field=name)


def _is_whole_number(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_whole_number(value, name: str, maximum: int) -> None:
    if not _is_whole_number(value) or not 1 <= value <= maximum:
        raise Rejected("validation_error",
                       f"{name} must be a whole number from 1 to {maximum:,}.",
                       field=name, maximum=maximum)


def _enum(enum_cls, value, name: str):
    try:
        return enum_cls(value)
    except (ValueError, TypeError):
        raise Rejected("validation_error", f"Invalid {name}: {value!r}.", field=name) from None
