# 09 – Phase 3 Design: Production Tracking

Phase 3a slice 5 implements the operator screens in [§14](#14-operator-workflow). Slice 4 implements the REST API in [§7](#7-rest-api). Slice 3 implements the command services and the jobs projector described in [§3.3](#33-engine-state-contract), [§9](#9-transaction-boundaries-and-concurrency) and [§10](#10-idempotency-behaviour). Slice 2 implemented the schema in [§3.1](#31-existing-tables-changed), [§3.2](#32-new-projection-tables-appsjobs) and [§3.4](#34-event-ordering). It builds on the Phase 2 foundation (event store, idempotency, projections, roles; see [04 §8](04-data-architecture.md#8-production-event-model-as-implemented) and [06](06-phase-2-implementation.md)) and on the approved rules in [07](07-manufacturing-requirements.md). Rule references (R1–R16), approved Decisions 1–5 and points P1–P6 refer to 07.

> **Updated 2026-12-09 for the approved decisions** ([07 §4](07-manufacturing-requirements.md#4-approved-decisions-on-technical-conflicts)): single-unit quantity is a default (Decision 1); quantity entry times and shift attribution (Decision 2); operator-selectable pause reasons and calendar validation (Decision 3); no automatic time splitting and no parallel sessions in 3a (Decision 4); personal login with extension points (Decision 5). The step-by-step plan for milestone 3a is [11-phase-3a-implementation-plan.md](11-phase-3a-implementation-plan.md). Slices 1–5 of that plan are built (engine, schema, command services, projector, REST API and operator screen). Slice 6 (the recorded end-to-end walkthrough, operator guide and pilot checklist) is in review. The production API refuses to run when the database holds more than one site.

Phase 3 will eventually deliver: job creation, job selection, manual production start, a barcode-compatible start interface, pause and resume, job switching, quantity recording, job completion, production event history and recovery handling. **OEE, ETA and Target Learning are excluded from the first production-tracking milestone** (and from Phase 3 as a whole). Later milestones are planned in [15](15-remaining-development-roadmap.md). This design is not rewritten by that plan.

## Contents

1. [Principles](#1-principles)
2. [Feature dependencies and milestones](#2-feature-dependencies-and-milestones)
3. [Data model](#3-data-model)
4. [State machines](#4-state-machines)
5. [Event definitions](#5-event-definitions)
6. [Pause classification](#6-pause-classification)
7. [REST API](#7-rest-api)
8. [Validation rules](#8-validation-rules)
9. [Transaction boundaries and concurrency](#9-transaction-boundaries-and-concurrency)
10. [Idempotency behaviour](#10-idempotency-behaviour)
11. [Quantity handling](#11-quantity-handling)
12. [Shift handling](#12-shift-handling)
13. [Multi-job handling](#13-multi-job-handling)
14. [Operator workflow](#14-operator-workflow)
15. [Error handling](#15-error-handling)
16. [Security requirements](#16-security-requirements)
17. [Automated test strategy](#17-automated-test-strategy)
18. [First functional milestone (3a)](#18-first-functional-milestone-3a)
19. [Decisions recorded and items to confirm](#19-decisions-recorded-and-items-to-confirm)

## 1. Principles

1. **Events are the record; state is derived.** Every operator action appends events through `apps.events.services.record_event`. Current job and session state lives in projection tables, updated in the same transaction and rebuildable from events (`rebuild_projections`).
2. **One command, one transaction.** A command validates against current state, appends its events and updates projections atomically, or does nothing.
3. **Commands are idempotent.** Every state-changing request carries an `Idempotency-Key`; a retry returns the original result.
4. **The server decides time and identity.** `recorded_by` comes from the session, and `received_at` from the database clock. `occurred_at` is server time unless a queued offline command supplies it, within limits (§8).
5. **The workstation is the unit of concurrency** (R14), not the cell. One current session per workstation (Decision 4).
6. **Never invent data.** No estimated time splits or quantity attributions; uncertainty is flagged, not filled in (Decisions 2 and 4).
7. **Plain operator screens.** Few large buttons, no metrics beyond progress against plan.

## 2. Feature dependencies and milestones

```
job creation ──► job selection ──► start ──► pause/reason/resume ──► complete
      │               │              │                │                  ▲
      │          barcode input       ├──► switch (suspend) ──────────────┤
      │               │              ├──► quantity recording ────────────┘
      │          scan-to-start       ├──► participation (team) ──► handover (+ optional count)
      ▼                              ▼
planned-quantity revision      event history ──► corrections ──► recovery/reconciliation
```

- Start depends on job selection and on the workstation being known.
- Pause reasons depend on pause reason codes (master data).
- Switching depends on start (it is "suspend current + start other" in one transaction).
- Completion depends on quantity recording (a completion may carry the final quantity).
- Recovery depends on event history and on session state being derivable after a restart.
- Scan-to-start depends on barcode input and the workstation setting.

| Milestone | Contents | Rules |
|---|---|---|
| **3a – Minimum production tracking** | Job creation (supervisor), workstation selection, job list/search/barcode-as-keyboard selection, Start, Pause → Reason → Resume, quantity recording (processed; additional or cumulative; entry time recorded), Complete, switching with auto-suspend, job event history, one current session per workstation, planned quantity locked after start | R1, R2 (manual and barcode selection), R3, R12 (workflow), R14 (default), R16 (required quantity, original preserved); Decisions 1, 3, 4, 5 |
| 3b – Teams and supervision | Operator join/leave and handover (with optional handover count prompt), planned-quantity revisions, scan-to-start, supervisor void/correct of operator events including pause reasons | R2 (scan-to-start), R7, R8 (handover), R11 (capture), R16 (revisions); Decisions 1, 2, 3 |
| 3c – Recovery mode | Interruption detection, uncertain intervals, supervisor reconciliation | R13 |
| Not scheduled | Parallel production at one workstation, only with an explicitly configured allocation policy | R14 (parallel); Decision 4, P5 |
| Phase 4 | Shift attribution of quantities (needs the calendar) | R8; Decision 2 |

## 3. Data model

### 3.1 Existing tables changed

| Table | Change | Why |
|---|---|---|
| `jobs_productionjob` | `planned_quantity` is the **original** planned quantity (default 1). Check `job_single_unit_quantity_is_one` is removed; check `job_planned_quantity_positive` (`≥ 1`) and `job_quantity_mode_valid` stay. A `BEFORE UPDATE OF planned_quantity, quantity_mode` trigger refuses a change once any production event exists for the job. Until then, an `AFTER UPDATE` trigger copies the new planned quantity onto `JobState`, so the state-row guard sees the new plan. The Django admin makes the same two fields read-only, and `load_example_site` will not change them. Locking until 3b is a temporary limitation, not a change to R16 (3a-D1). New nullable `station` (FK to the assigned workstation, `PROTECT`): operators will see the jobs assigned to their workstation, and a job can still be started elsewhere. New nullable unique `creation_key` (120 characters) and `creation_fingerprint` (SHA-256) for idempotent job creation. | R16, R1, Decision 1, 3a-D1 |
| `masterdata_station` | No new columns in 3a (no scan-to-start, no session limit). The admin label is "workstation". An `AFTER INSERT` trigger creates the workstation's `WorkstationState` row. 3b: add `scan_to_start` (bool, default false). | R2, R14, §3.3 |
| `masterdata_reasoncode` | Kind `PAUSE`. `classification` (required for pause reasons, one of the four in §6; empty otherwise) and `operator_selectable` (bool, default **false**). Checks: a pause reason has a classification and nothing else does; `operator_selectable` only for pauses; `kind` is one of the four; a planned stop is downtime only. Unique per site is `(site, kind, code)`, so a pause reason may share a code with a downtime reason. | R12, Decision 3 |
| `events_productionevent` | Ordering columns in [§3.4](#34-event-ordering): `sequence` (`bigint NOT NULL UNIQUE`), `command_id`, `command_index`, `job_sequence`, `station_sequence`, and nullable `session_id` (UUID, indexed with `sequence`; no foreign key, so events do not depend on projections). `EventType` gains `SESSION_SUSPENDED` and `PAUSE_REASON_SET` (choices only; no database check on event type). Existing rows are kept and numbered; their new columns other than `sequence` stay null. | Replay in recording order; one command's events share a timestamp |

### 3.2 New projection tables (`apps.jobs`)

The tables below are the structure of the engine state contract. The jobs projector writes them in the same transaction as the events they derive from, and `rebuild_projections` empties and rebuilds them by `sequence` ([§3.4](#34-event-ordering)). The runtime role gets `SELECT`, `INSERT` and `UPDATE` on `JobState` and `WorkstationState`, and ordinary DML including `DELETE` on `ProductionSession` and `PauseInterval`, through `apply_db_privileges`. It cannot `DELETE` the two state rows. A `BEFORE UPDATE` trigger on `JobState` allows `current_planned_quantity` only when it equals the latest `PLAN_REVISED` payload, or the job's original `planned_quantity` when there is no such event. There is no setting the runtime can turn on to store a different number. A rebuild writes that authorised plan in one update. The original column stays locked once any event exists. The reporting role gets `SELECT`.

`JobState` and `WorkstationState` are not created by the projector. An `AFTER INSERT` trigger creates one row for every new job (`NOT_STARTED`) and every new workstation (idle), including bulk and raw inserts, and migration `jobs 0003` creates the rows for jobs and workstations that already exist. A missing row is a fault ([§3.3](#33-engine-state-contract)).

**`JobState`** (`jobs_jobstate`, one row per job, always)

| Field | Notes |
|---|---|
| `job` (PK, FK) | |
| `status` | `NOT_STARTED`, `IN_PROGRESS`, `SUSPENDED`, `COMPLETED` (§4.1) |
| `current_planned_quantity` | Original, or the latest revision (3b) |
| `processed_total` | Sum of processed increments |
| `current_session` (FK, nullable) | Set exactly while `IN_PROGRESS` |
| `first_started_at`, `completed_at` | |
| `last_event` (FK), `last_event_at` | Latest event of the job and its `occurred_at` (§3.3). Both null, with `last_job_sequence = 0`, until the first event |
| `last_job_sequence` | `job_sequence` of that latest event (0 when none). Slice 3 increments it under the job row lock |
| `short_closed`, `short_close_reason`, `over_produced` | `over_produced` once a confirmed quantity passes the plan; `short_closed` and its reason only when completed below plan (3a-D4) |

Checks: `jobstate_status_valid`; `jobstate_planned_quantity_positive`; `jobstate_current_session_iff_in_progress`; `jobstate_last_event_fields_together`; `jobstate_started_job_has_last_event`; `jobstate_completed_at_iff_completed`; `jobstate_short_close_only_when_completed`; `jobstate_short_close_has_reason`; `jobstate_not_both_short_and_over`; `jobstate_completed_job_processed_something` (a completed job has `processed_total ≥ 1`). `processed_total ≥ 0` is the column type. Deleting a job deletes its state row; deleting an event or session it points at is refused (`PROTECT`).

**`ProductionSession`** (a job being worked at one workstation)

| Field | Notes |
|---|---|
| `id` (UUID) | Generated by the server at start; also stored on every related event as `session_id` |
| `job`, `station`, `cell` | `PROTECT`. Cell taken from the station (or chosen) at start |
| `state` | `ACTIVE`, `PAUSED`, `ENDED` (§4.2) |
| `started_at`, `ended_at` | `ended_at` null exactly while current, and not before `started_at` |
| `started_event`, `last_event` (FK), `last_event_at` | The `JOB_STARTED` event, the latest event, and that event's `occurred_at` (§3.3). `last_event_at` is not before `started_at` |
| `end_reason` | Empty while current; `SUSPENDED_SWITCH`, `SUSPENDED_MANUAL` or `COMPLETED` when ended |
| `started_by` | Operator, nullable |

Checks: `session_state_valid`, `session_end_reason_valid`, `session_end_matches_state`, `session_ends_after_start`, `session_last_event_after_start`. Partial unique indexes: `uniq_current_session_per_station` and `uniq_current_session_per_job`, both `WHERE state IN ('ACTIVE','PAUSED')` (Decision 4). If parallel production is ever introduced, the workstation index changes together with the allocation-policy design. The job index means a job is worked at one workstation at a time.

**`WorkstationState`** (`jobs_workstationstate`, one row per workstation, always): `station` (PK, FK, cascade on delete), `current_session` (FK to `ProductionSession`, nullable, unique), `last_event` (FK, `PROTECT`), `last_event_at`, `last_station_sequence` (0 when none). Checks `workstationstate_last_event_fields_together` and `workstationstate_current_session_has_history` (a current session implies a last event). This is what lets the service hand the engine the workstation's current session and latest event time without scanning events (§3.3).

**`PauseInterval`** (`jobs_pauseinterval`): primary key `pause_event` (the `JOB_PAUSED` event), `session`, `started_at`, `ended_at` (null while open, and not before `started_at`), `reason` (FK, nullable), `classification` (default `UNKNOWN_INTERRUPTION`), `reason_event` (the `PAUSE_REASON_SET` event, nullable), `reason_set_by`, `reason_set_at`, `classification_status` (only `UNVERIFIED` in 3a, because without a production calendar nothing can confirm whether the time was scheduled; Phases 4/7 add verified values, and a period with unverified time has no official Availability or OEE; 3a-D2). The reason, its event and `reason_set_at` are all set or all null; with no reason the classification stays `UNKNOWN_INTERRUPTION`. Partial unique `uniq_open_pause_per_session`. The operator is the actor on the pause event.

**`ParticipationInterval`** (3b): `session`, `operator`, `started_at`, `ended_at`.

**`UncertainInterval`** (3c): `session`, `starts_at`, `ends_at`, `detected_by` (`INACTIVITY` or `SERVER_RESTART`), `status` (`UNRESOLVED`, `RECONCILED`), `resolution`, `reconciled_by`, `reconciled_at`.

**`QuantityShiftAttribution`** (Phase 4, Decision 2): `quantity_event`, `shift`, `quantity`, `attributed_by`, `attributed_at`, `attribution_event`. Projected from attribution events; the parts for one quantity event add up to its quantity.

### 3.3 Engine state contract

The production engine (`backend/engines/production.py`) is pure: `decide(state, command)` sees only the state it is given. To make sure the one-session-per-workstation check, the switching rule and the timestamp checks can never be skipped by loading too little, the engine **rejects incomplete or contradictory state** with `InvalidEngineState` (code `engine_state_invalid`) instead of assuming that a missing record means "nothing there". That code means a server fault, not a bad request: the API returns it as HTTP 500 and logs it, and the transaction is rolled back.

**What the caller must supply for each command.** Every record is the current projection, built from the complete event history (never a partial or time-filtered replay).

| Command | Jobs | Workstations | Sessions |
|---|---|---|---|
| Start | The job being started; the job of the workstation's current session, if any | The target workstation (always, even with no history); the workstation of the job's current session, if any | The job's current session, if any; the target workstation's current session, if any |
| Pause, set pause reason, resume, suspend, record quantity, complete | The session's job | The session's workstation | The addressed session |

Other records may be supplied; they are ignored except that any supplied session that is current must agree with its job and workstation.

**Required job state** (`Job`): `id`, `quantity_mode`, `planned_quantity` (whole number ≥ 1, the original value in 3a), `status`, `processed_total` (whole number ≥ 0, the sum of recorded increments), `current_session_id` (set exactly when the status is `IN_PROGRESS`), `last_event_at` (required once the job has any event), and the completion flags `short_closed`, `short_close_reason`, `over_produced`. A job with no events is passed as `Job(id, quantity_mode, planned_quantity)`.

**Required workstation state** (`Workstation`): `id`, `current_session_id` (the one current session, or none) and `last_event_at` (time of the latest event at the workstation, or none). A workstation with no events is passed as `Workstation(id)`; it must still be passed, because a missing workstation cannot be told apart from an empty one.

**Required session state** (`Session`): `id`, `job_id`, `station_id`, `state`, `started_at`, `last_event_at`, its pauses (each with its `JOB_PAUSED` event id, start, end, reason, classification and `classification_status`), `ended_at` and `end_reason`.

**Consistency the engine checks.** A current session must be referred to by both its job and its workstation, and vice versa; a referred-to session must be supplied, current, and belong to that job or workstation; a started job must have a `last_event_at`; all times must be timezone-aware; quantities must be whole numbers in range. Any failure is `engine_state_invalid`.

**Required event history metadata.** Every production event stores: `id` (UUID; for `JOB_PAUSED` it is the pause id later events refer to, so the service generates it before calling the engine), `sequence` (recording order, [§3.4](#34-event-ordering)), `event_type`, `occurred_at` (timezone-aware), `received_at`, `job`, `station`, `session_id`, `recorded_by`, `source`, the payload fields in §5 (including `classification_status`, `over_plan`, `short_close_reason`), `quantity` (increment, for quantity events) and `reason` (for reason events).

**Last-event timestamp requirements.** A command's `occurred_at` must not be earlier than the latest `last_event_at` of every record it touches: the session, its job and its workstation; for Start, also the target workstation and the session being switched away from. Equal times are allowed. This is stricter than "not before the session's previous event" and is what guarantees that sessions never overlap in time at a workstation or for a job; it also means a queued offline command dated before another action on the same job or workstation is rejected (`validation_error`) rather than inserted into the past. The 2-minute future limit and the `late_submission` flag (§8) are applied by the service, which has a clock; the engine has none.

**How projections are reconstructed.** State is the fold of `evolve` over the events in **recording order** (`sequence`, [§3.4](#34-event-ordering)), starting from the master data alone: every job as `Job(id, quantity_mode, planned_quantity)` and every workstation as `Workstation(id)`. Events must never be re-sorted by `occurred_at`: the events of one command (a switch, or a completion with a final quantity) share a timestamp, and a backdated event was decided after the events recorded before it. `rebuild_projections` replays by `sequence` and returns a report: how many events were visited, how many the jobs projector folded, which were skipped, and which are incompatible. Incompatible events are engine history with no session and no `actor_method` (Phase 2 rows, and any later insert that bypassed the command service). The rebuild does not invent a session id or a job sequence for them, does not change the original rows, and does not count them as reconstructed. The management command prints that split and exits non-zero when any incompatible event remains, so a replay count is not a claim that every job was rebuilt. Commands that touch such a job stay `projection_inconsistent`. The rebuilt rows equal the incrementally maintained ones for events the projector folds.

The projector folds an event only when `payload.actor_method` is `SESSION_LOGIN` and `session_id` is set. Those are the events the command service writes. A Phase 2 event, or any engine-type event stored without that marker, is not folded: the service refuses the next command on that job or workstation with `projection_inconsistent` (HTTP 500). It does not invent a session or a `job_sequence` for an immutable row, and it does not treat the job as one that has never been started.

**How a command loads this state.** Inside the command's one transaction, after the locks in §9:

1. If any locked job or workstation has an engine-type event without `actor_method = SESSION_LOGIN`, stop with `projection_inconsistent`. Do not call `decide`.
2. If service events exist and `JobState.last_event` or `WorkstationState.last_event` is null, rebuild those rows from the service events in `sequence` order before reading them as current. This is the shape an upgrade leaves behind (events stored, projection still `NOT_STARTED` / idle) and the shape of a projection whose pointers were cleared. `NOT_STARTED` with a null `last_event_at` means "no service events" only after this check finds none. A command that `decide` then rejects rolls the rebuild back with the command; the next command rebuilds again.
3. Read `JobState` for each locked job, `WorkstationState` for each locked workstation, every `ProductionSession` those rows name as `current_session`, the session the command addressed (even if it has ended), and that session's `PauseInterval` rows. The locks are held, so the rows cannot change underneath the command.
4. A missing `JobState` or `WorkstationState` row, while the job or workstation itself exists, is `engine_state_invalid` (HTTP 500) and the transaction rolls back. It is never `not_found` and never "no active job". An unknown job or workstation id is `not_found`. The insert triggers and the upgrade backfill make a missing state row a fault.
5. Map the rows onto the engine records. `Job` takes `status`, `processed_total`, `current_session`, `last_event_at` and the completion flags from `JobState`, `planned_quantity` from `current_planned_quantity`, and `quantity_mode` from the job. `Workstation` takes `current_session` and `last_event_at`. `Session` takes the session row; each `PauseRecord` takes `pause_event` as its id. A workstation row with a null `current_session` and a null `last_event_at`, and no service events, is `Workstation(id)`.
6. Pass that state to `decide`. Do not scan events to discover the current session. The rebuild above is the only event scan, and it runs only when the projection is stale or the history cannot be projected.
7. Append the events `decide` yields, in that order, through `record_event`, still in the same transaction. Assign `job_sequence` and `station_sequence` as `last_*_sequence + 1` while the locks are held. Leave `sequence` to the database. The projector writes the projection rows before commit and checks that the sequences are contiguous.

**Quantity limits.** `QuantityLimits(max_per_entry, max_total)` is passed to the engine from settings (`PRODUCTION_MAX_QUANTITY_PER_ENTRY`, default 1,000,000; `PRODUCTION_MAX_JOB_TOTAL`, default 100,000,000) by `apps.jobs.limits.production_limits()`. `max_per_entry` limits what one entry adds (an additional value, or the increment a cumulative value implies); `max_total` limits a job's processed total and planned quantity. They guard against mistyped values, not real production limits. The database itself only requires a planned quantity of at least 1; the ceiling is applied by the engine when a command records a quantity or creates a job. Command services do not change `planned_quantity` or `current_planned_quantity`.

### 3.4 Event ordering

Timestamps are not an ordering key. The events of one command share `occurred_at`. `received_at` is the statement clock: several inserts in one transaction can share it, and it is not commit order. A device clock can be hours off. Replay by `occurred_at` would both reorder a backdated event to before the events it was decided after, and would leave same-timestamp events in an undefined order.

`events_productionevent` carries five ordering values. `sequence` is the replay order. The other four say where an event sits inside one command, one job and one workstation; they are how slice 3 assigns order under the row locks, and how a rebuild can check that a job's or workstation's own history is gap-free.

| Column | Meaning | Rule |
|---|---|---|
| `sequence` | Recording order, `bigint`, unique, at least 1 | The database draws it from `events_productionevent_sequence_seq` on insert. The append-only guard rejects a row whose `sequence` is anything else. Callers do not set it. This is insert order, not commit order |
| `command_id`, `command_index` | Which command produced the event, and its position among that command's events (1, 2, …) | Both null or both set (`event_command_position_paired`). Unique together (`uniq_event_command_position`). One command's events share a timestamp; `command_index` is their order, and they are inserted in that order so it agrees with `sequence` |
| `job_sequence` | Gap-free position in that job's history | Null, or at least 1 with a job (`event_job_sequence_needs_job`). Unique per job (`uniq_event_job_sequence`). Slice 3 sets it to `JobState.last_job_sequence + 1` while holding the job lock |
| `station_sequence` | Gap-free position in that workstation's history | Null, or at least 1 with a workstation (`event_station_sequence_needs_station`). Unique per workstation (`uniq_event_station_sequence`). Assigned the same way from `WorkstationState.last_station_sequence` |
| `session_id` | The production session, with no foreign key | An event with a `session_id` must also have its job, workstation, command position, `job_sequence` and `station_sequence` (`event_session_event_fully_ordered`). Events from Phase 2 have none of these |

**Within one command.** Slice 3 inserts the events `decide` yields as one transaction, with one new `command_id` and `command_index` 1, 2, … in yield order. A switch is `SESSION_SUSPENDED` then `JOB_STARTED`. A completion with a final quantity is `QUANTITY_RECORDED` then `JOB_COMPLETED`. Replaying by `sequence` keeps that order. It is the order that matters where two events share a timestamp and do not commute: folding `PAUSE_REASON_SET` before its `JOB_PAUSED` does not produce the same state.

**Within a job, and within a workstation.** Commands that share a job or a workstation take the row locks in §9 before they insert, so their `sequence` values and their `job_sequence` or `station_sequence` values increase together. Commands on disjoint jobs and workstations interleave freely. Folding every event by `sequence` still matches `evolve`, because an event only changes its own job and workstation, and each of those histories stays in order. `rebuild_projections` therefore orders by `sequence` and by nothing else.

**Incremental reporting extraction.** `sequence` must not be used as a watermark. A transaction that commits late can hold a lower `sequence` than one that started after it and committed first, and a reader that has passed that later `sequence` would skip the earlier row for good. The same is true of a bigserial used as commit order. Extraction stays on the Phase 2 watermark (`apps/reporting/watermark.py`): events whose inserting transaction id is below `pg_snapshot_xmin(pg_current_snapshot())`, which cannot change underneath a reader. Within one closed batch the events are returned in `sequence` order. The later public extract is the versioned API in [16](16-power-bi.md). It calls this watermark.

**Upgrade.** Migration `events 0003` adds `sequence` nullable, numbers every existing row with `row_number() OVER (ORDER BY received_at, txid, occurred_at, id)` under the documented maintenance flag (`SET LOCAL shoestring_oee.allow_event_maintenance`), then sets the sequence, the `nextval` default and `NOT NULL`. No other column of an existing event changes. New inserts continue after the highest assigned value. The numbering order is deterministic and matches the order those rows were stored; it is not physical tuple order, which PostgreSQL does not promise.

### 3.5 Not in Phase 3

Calendars and shifts (Phase 4), shift attribution (Phase 4), sensor and MQTT downtime (Phase 4; a manual interruption is the pause projection, §6), observations (Phase 5), standards (Phase 6), OEE and ETA (Phase 7). Official Availability is not calculated. Quality dispositions are recorded by the Phase 3c API (§7.4) and on the operator screen's Quality tab. A correction command for a quality event, a separate rework duration and serial numbers are not built.

## 4. State machines

### 4.1 Job

```
NOT_STARTED ──start──► IN_PROGRESS ──complete──► COMPLETED
                         │     ▲
                 suspend │     │ start/resume elsewhere or later
                         ▼     │
                       SUSPENDED
```

| From | Command | To | Precondition |
|---|---|---|---|
| NOT_STARTED | start | IN_PROGRESS | Job active, same site as workstation |
| SUSPENDED | start | IN_PROGRESS | As above |
| IN_PROGRESS | suspend (manual, or a switch at its workstation) | SUSPENDED | Has a current session |
| IN_PROGRESS | complete | COMPLETED | Has a current session; processed total ≥ 1, or completion carries a final quantity; a total below plan needs a short-close reason; a final quantity taking the total above plan needs over-production confirmation (3a-D4) |
| SUSPENDED | complete | COMPLETED | 3b, supervisor only (completing without a current session). In 3a, start the job again, then complete it |
| COMPLETED | any | – | Rejected (`job_completed`); reopening is a supervisor correction (3b) |

Shift end, logout and server restarts **never** change job state (R8, R13).

### 4.2 Session

```
          start
  ─────────────────► ACTIVE ◄──resume── PAUSED
                       │  └──pause──────►  │
                       │                   │
        suspend/complete                suspend/complete
                       ▼                   ▼
                     ENDED ◄───────────────┘
```

| From | Command | To | Events |
|---|---|---|---|
| (none) | start | ACTIVE | `JOB_STARTED` (+ `SESSION_SUSPENDED` for the previous session when switching) |
| ACTIVE | pause | PAUSED | `JOB_PAUSED` |
| PAUSED | set-pause-reason | PAUSED | `PAUSE_REASON_SET` |
| PAUSED | resume | ACTIVE | `JOB_RESUMED` |
| ACTIVE/PAUSED | suspend | ENDED | `SESSION_SUSPENDED` (closes any open pause) |
| ACTIVE/PAUSED | complete | ENDED | optional `QUANTITY_RECORDED`, then `JOB_COMPLETED` |

A pause reason may also be set after resuming, as long as none has been set and the session has not ended. **Operators set a reason once** (Decision 3). Any change to a set reason, or setting one after the session ended, is a supervisor correction with audit history (3b).

## 5. Event definitions

All events use the Phase 2 envelope (`id`, `idempotency_key`, `request_fingerprint`, `event_type`, `schema_version`, `occurred_at`, `received_at`, `source`, `site`, `station`, `recorded_by`, `job`, `product`, `operation`, `cell`, `reason`, `quantity`, `quantity_category`, `supersedes`, `payload`, `txid`) plus the new `session_id`. Types marked *new* are added to `EventType`.

Every operator-command payload also carries `actor_method` (`SESSION_LOGIN` in Phase 3; `BADGE` and `PIN` reserved for later), the identification extension point from Decision 5. For quantity events, `occurred_at` is the actual time of entry and `received_at` the time the server stored it (Decision 2).

| Event type | Emitted by | Key fields | Payload (schema v1) |
|---|---|---|---|
| `JOB_STARTED` | start | job, station, cell, session_id | `{"trigger": "MANUAL"|"SCAN", "switched_from_session": uuid|null}` |
| `SESSION_SUSPENDED` *new* | suspend, switch | session_id | `{"reason": "SWITCH"|"MANUAL"}` |
| `JOB_PAUSED` | pause | session_id | `{}` |
| `PAUSE_REASON_SET` *new* | set-pause-reason | session_id, reason | `{"pause_event_id": uuid, "classification": "..."}` (classification resolved by the backend from the reason; the client never sends it) |
| `JOB_RESUMED` | resume | session_id | `{"pause_event_id": uuid}` |
| `QUANTITY_RECORDED` | record-quantity, complete | session_id, quantity (increment), quantity_category=`PROCESSED` | `{"method": "ADDITIONAL"|"CUMULATIVE", "entered": int, "total_after": int, "context": "DURING_JOB"|"AT_COMPLETION"|"HANDOVER"}` |
| `JOB_COMPLETED` | complete | session_id | `{"processed_total": int, "planned_quantity": int, "short_closed": bool, "over_produced": bool}` |
| `PLANNED_QUANTITY_REVISED` *new*, 3b | revise | job | `{"from": int, "to": int, "reason": str}` |
| `QUANTITY_SHIFT_ATTRIBUTED` *new*, Phase 4 | attribute (supervisor) | job, session_id (copied from the quantity event, which stays unchanged; `supersedes` is not used) | `{"quantity_event_id": uuid, "parts": [{"shift_id": uuid, "quantity": int}], "reason": str}` (Decision 2) |
| `OPERATOR_JOINED` / `OPERATOR_LEFT` *new*, 3b | join/leave | session_id | `{"operator_id": int, "handover_from": int|null}` |
| `SESSION_INTERRUPTED` *new*, 3c | detector (`source = SYSTEM`) | session_id | `{"from": ts, "to": ts, "detected_by": "INACTIVITY"|"SERVER_RESTART"}` |
| `INTERVAL_RECONCILED` *new*, 3c | reconcile | session_id, supersedes (the interruption) | `{"resolution": "PRODUCING"|"STOPPED_AT"|"UNKNOWN", "stopped_at": ts|null, "note": str}` |
| `EVENT_VOIDED` / `EVENT_CORRECTED` | supervisor correction, 3b | supersedes | `{"reason": str, ...}` (existing types) |

Payloads are validated by versioned serializers. A future schema change increments `schema_version` and the projector handles every version it has ever written.

## 6. Pause classification

Classifications are fixed in code (R12). The reasons within them are configurable, and operators see only reasons an administrator has approved as operator-selectable (Decision 3). OEE treatment, to be applied by the Phase 7 engine (Phase 3 only records):

| Classification | Meaning | Proposed OEE treatment during scheduled production |
|---|---|---|
| `PLANNED_NON_PRODUCTION` | Agreed non-production (meeting, planned cleaning) | Excluded from PPT **only if** the production calendar in effect at the time has scheduled non-production, or a supervisor confirms it; an unplanned loss where the calendar shows scheduled production (Decision 3) |
| `UNPLANNED_DOWNTIME` | Breakdown, waiting for material | Availability loss |
| `TEMPORARY_PAUSE` | Short personal or operational pause | Availability loss (configurable later, for example as a performance loss below a short-stop threshold; open item U12) |
| `UNKNOWN_INTERRUPTION` | No reason given | Availability loss, flagged unclassified |

The treatments above apply only to **verified** time. Every pause also carries a `classification_status`. It is `UNVERIFIED` for every pause, because no production calendar exists to establish whether the time was scheduled. Unverified time is never treated as confirmed planned non-production or as confirmed unplanned downtime, and wherever a period contains unverified or unclassified time the Phase 7 engine reports official Availability and OEE as unavailable rather than estimating them (3a-D2).

The downtime read API adds a review label on top of the stored classification. It does not change the stored reason or the stored classification, and it is not an availability decision:

| Review label | When |
|---|---|
| `UNVERIFIED` | No reason, or the reason's classification is `UNKNOWN_INTERRUPTION` |
| `UNPLANNED` | Reason classification `UNPLANNED_DOWNTIME` or `TEMPORARY_PAUSE` |
| `PLANNED_NON_PRODUCTION` | Reason classification `PLANNED_NON_PRODUCTION` |

`counts_as_scheduled_non_production` is false on every row, and `scheduled_non_production_seconds` is 0. An operator cannot remove time by picking a planned reason.

Duration is the stored event time: `ended_at − started_at` when the pause is closed, and the server clock minus `started_at` while it is open. The client does not supply the clock. Overlapping spans are merged before a job or workstation total is added, so a gap between sessions is neither productive time nor an interruption. One pause is one interruption. Suspending the session or completing the job closes a pause that is still open, at that command's time. A retry of the same idempotency key does not open a second one.

## 7. REST API

All under `/api/v1/`, JSON, session authentication with CSRF, the Phase 2 error envelope, and OpenAPI docs generated by drf-spectacular. Command endpoints **require** an `Idempotency-Key` header (8–120 characters, leaving room for derived child keys within the 128-character column; clients send a UUIDv4).

### 7.1 Reads (operator and above)

| Method and path | Purpose |
|---|---|
| `GET /products/?search=` and `GET /products/lookup/?code=` | Active products, one page at a time (default 50, at most 100). Lookup is one code |
| `GET /operations/?search=` and `GET /operations/lookup/?code=` | Active operations, paged and searchable the same way |
| `GET /stations/?search=` | Active workstations, paged, with code and name. Search matches code or name |
| `GET /stations/{id}/` | Workstation with its current session and unfinished jobs |
| `GET /jobs/?status=open&cell=&search=` | Open (not completed) jobs, filterable and paged |
| `GET /jobs/lookup/?code=` | Resolve a scanned or typed job number to one job (barcode input) |
| `GET /jobs/{id}/` | Job with state, names, progress and the current session's status |
| `GET /jobs/{id}/events/` | Event history, newest first, paginated. Read-only |
| `GET /jobs/{id}/time/` | Production elapsed, recorded interruption, net productive time, and scheduled non-production (0) for one job |
| `GET /stations/{id}/time/` | The same four figures for one workstation |
| `GET /interruptions/` | One row per pause. Filters: `workstation`, `job`, `reason`, `from`, `to`, `classification` (the review label), `data_quality` |
| `GET /interruptions/summary/` | The same filters. Duration inside the window, grouped by reason, plus unclassified and data-quality counts |
| `GET /reason-codes/?kind=PAUSE` | Pause reasons the user may select (operators: operator-selectable only), including description and category |

An interruption row carries the pause id, job, workstation, session, start, end, duration in whole seconds, the reason (or none), the review classification, `classification_status` (`UNVERIFIED`), a data-quality label, whether a timestamp was late, and the ids of the pause, reason and closing events. Data quality is `ONGOING_UNCLASSIFIED`, `ONGOING`, `UNCLASSIFIED` or `RECORDED`. The list returns the full duration. The summary clips duration to `from`/`to`. There is no command on these paths. Pause, reason and resume stay the commands in §7.2.

### 7.2 Production commands (operator and above)

| Method and path | Body | Result |
|---|---|---|
| `POST /production/start/` | `{station, job, trigger}` | Session; suspends the workstation's current session (if any) in the same transaction |
| `POST /production/pause/` | `{session}` | Session (PAUSED) |
| `POST /production/pause-reason/` | `{session, pause_event, reason}` | Pause interval with classification |
| `POST /production/resume/` | `{session}` | Session (ACTIVE) |
| `POST /production/suspend/` | `{session}` | Session (ENDED), job SUSPENDED |
| `POST /production/quantity/` | `{session, method, value, context?, confirm_over_production?: bool}` | Updated totals |
| `POST /production/complete/` | `{session, final_quantity?: {method, value}, short_close_reason?: str, confirm_over_production?: bool}` | Job (COMPLETED) |

Responses: `201` with `{events, session, job}` on first execution; `200` with `Idempotent-Replayed: true` on replay. The events in that body are the stored rows. The `job` and `session` are read again, so a later retry shows the current projection rather than a frozen copy of the first response. A job carries `job_number`, product and operation id, code and name, workstation id, code and name, `planned_quantity`, `processed_total` (the recorded quantity), `status` and `current_session_status`. An event carries its id, type, server timestamps, ordering (`sequence`, `command_id`, `command_index`, `job_sequence`, `station_sequence`), workstation id, code and name, `operator_id` and `operator_name` (the person's name, or their username; never an email address), pause reason id, code and name when one was stored, `quantity` (the increment), `quantity_method` and `quantity_entered` (how the quantity was typed), and `client_occurred_at`. The stored payload is not rewritten and is not returned. Command `POST`s are throttled per user (default 120/min). The views call the command services and do not apply their own transition rules. The operator screen is still a placeholder.

Phase 3a does not assign users to sites. The database is one site. If more than one `Site` row exists, every production read and command returns 409 `multiple_sites` and changes nothing. A job, workstation and reason that are not at the same site are still `site_mismatch` (409) inside the command service.

### 7.3 Supervisor and administrator

| Method and path | Role | Milestone |
|---|---|---|
| `POST /jobs/` | roles in `JOB_CREATION_ROLES` (default `operator,supervisor,administrator` after decision 11 on 11 Dec 2026; 3a-D5 had refused operators). Optional `order` links the new job to a production order of the same product and site. The plan counts toward that order's allocated quantity. `GET /jobs/scan/` and `POST /jobs/from-scan/` resolve a scan and create and start one job. | 3a |
| `POST /jobs/{id}/planned-quantity/` `{quantity, reason}` | supervisor or administrator. Idempotency-Key. Stores one `PLAN_REVISED` event. The original column stays. Operators receive 403. | M3a |
| `POST /jobs/{id}/split/` `{reason, split_quantity?, target_workstation_id?}` | supervisor or administrator. Idempotency-Key. Revises the source plan down with one `PLAN_REVISED` event and creates a new `NOT_STARTED` job for that quantity. Processed quantity, scrap, rework, and production time are not copied. Operators receive 403. There is no merge. | M3c |
| `POST /orders/` | supervisor or administrator. Body: `order_number`, `product`, `planned_quantity`, optional `source` (`MANUAL` or `SYSTEM`), `external_reference`, `due_date`, `priority`. Idempotency-Key. | M3a |
| `GET /orders/` | operator and above. Search by order number or external reference. Page size 50. | M3a |
| `GET /orders/{id}/` | operator and above. The order plus its quantity summary. | M3a |
| `GET /orders/{id}/jobs/` | operator and above. Each job's own plan and processed quantity. | M3a |
| `GET /orders/{id}/quantity/` | operator and above. `original_ordered`, `current_ordered`, `allocated`, `processed`, `final_accepted`, `scrap`, `outstanding`, `cancelled`. | M3a |
| `POST /orders/{id}/planned-quantity/` `{quantity, reason}` | supervisor or administrator. Idempotency-Key. Appends one revision. The original ordered quantity stays. | M3a |
| `POST /events/{id}/void/` `{reason}` | supervisor | 3b |
| `POST /quantity-events/{id}/shift-attribution/` `{parts, reason}` | supervisor | Phase 4 |
| `GET /recovery/intervals/?status=UNRESOLVED` | supervisor | 3c |
| `POST /recovery/intervals/{id}/reconcile/` | supervisor | 3c |

Station settings and reason codes stay in the Django admin in Phase 3 (administrator).

Order and plan-revision commands use the same session authentication and CSRF check as the other commands. A repeated `Idempotency-Key` with the same body returns the stored row and `Idempotent-Replayed: true`. A different body for that key is `409 idempotency_conflict`. More than one site returns `409 multiple_sites`.

The quantity summary is not a stored second plan. `original_ordered` is the order's original quantity. `current_ordered` is the original, or the latest order revision. `allocated` is the sum of the linked jobs' current plans. `processed` is the sum of processed quantity and is not accepted quantity. `final_accepted` and `scrap` are summed from each job under that job's own policy: explicit confirmation uses first-pass good plus rework accepted, and Good by Default uses processed minus scrap. Scrap is not fulfilled demand. `cancelled` is 0. `outstanding` is `current_ordered - final_accepted - cancelled`. A job revision does not change `jobs_productionjob.planned_quantity`. It appends `PLAN_REVISED` and the projection's current plan follows that event.

### 7.4 Quality (operator records, supervisor reads the summary)

| Method and path | Who | Body or filters |
|---|---|---|
| `POST /quality/first-pass-accepted/` | operator and above | `{workstation, job, quantity, reason?, notes?, occurred_at?}` |
| `POST /quality/scrap/` | operator and above | `{workstation, job, quantity, reason, notes?, occurred_at?}` |
| `POST /quality/rework-required/` | operator and above | `{workstation, job, quantity, reason, notes?, occurred_at?}` |
| `POST /quality/rework-accepted/` | operator and above | `{workstation, job, quantity, reason?, notes?, occurred_at?}` |
| `POST /quality/rework-scrap/` | operator and above | `{workstation, job, quantity, reason, notes?, occurred_at?}` |
| `GET /jobs/{id}/quality/` | operator and above | The job's processed, dispositions, unresolved, rates and `quality_definition` |
| `GET /jobs/{id}/quality/events/` | operator and above | Quality events, newest first |
| `GET /quality/reasons/?disposition=` | operator and above | Scrap and rework reasons the caller may choose |
| `GET /quality/summary/` | supervisor and administrator | `workstation`, `job`, `product`, `operation`, `reason`, `from`, `to` |

First-pass accepted is recorded explicitly. Processed units are not assumed good. The command response is the same shape as a production command, plus `quality`. A session is not required: the units must already have been processed, at a workstation on the same site. The lock order is the production order (workstation state, job, job state). The event has no session and no job or station sequence. An identical retry returns the stored event and does not add the quantity again. A quantity past the units still available is `disposition_exceeds_available` (409). A rework outcome past rework still required is `rework_exceeds_required` (409). Reporting-only is refused. Anonymous is 401.

The summary counts processed from production quantity events in the same workstation, job, product, operation and time window, and does not apply the reason filter to that denominator. Disposition counts do use the reason filter. A window that does not balance sets a flag and returns null rates instead of failing the read. Rates are `{numerator, denominator}`. `quality_definition` is `FPY_V1`. No OEE number is returned.

Rework is not a timed interval. Production elapsed, recorded interruption and net productive time are unchanged. A later event can mark a rework interval without adding processed quantity. There is no command yet to correct or void a quality event. Operators cannot edit or delete one.

### 7.5 Catalogue import (administrator)

The live description is the generated OpenAPI document at `/api/v1/schema/` and `/api/v1/docs/`. These paths are the ones that document adds.

| Method and path | Who | What it does |
|---|---|---|
| `GET /catalogue/template/` | administrator | The CSV template, `text/csv` |
| `POST /catalogue/import/preview/` | administrator | Multipart field `file`. Writes nothing. Returns counts, `committable`, and at most 20 samples of each kind |
| `POST /catalogue/import/commit/` | administrator | The same file, plus `Idempotency-Key`. `201` on the first successful commit, `200` with `Idempotent-Replayed: true` when that key is retried with the same bytes. A rejected file is `400` `validation_error` and the details are the same preview body. A different file with the same key is `409` `idempotency_conflict` |
| `GET /catalogue/imports/` | administrator | History, one page at a time. The file bytes are not included |
| `GET /catalogue/imports/{id}/` | administrator | One history row, including the stored samples |

### 7.6 Schedule import (supervisor or administrator)

CSV only. Excel is not part of this release. The commit mode is `reject_file` and is not configurable. One invalid row stores a rejected audit row and no orders.

| Method and path | Who | What it does |
|---|---|---|
| `GET /orders/schedule/template/` | supervisor or administrator | The CSV template, `text/csv` |
| `POST /orders/schedule/import/preview/` | supervisor or administrator | Multipart field `file`. Writes nothing. Returns counts, `committable`, `commit_mode`, and samples |
| `POST /orders/schedule/import/commit/` | supervisor or administrator | The same file, plus `Idempotency-Key`. `201` on the first successful commit, `200` with `Idempotent-Replayed: true` when that key is retried with the same bytes. A rejected file is `400` `validation_error` and the details are the preview body. A different file with the same key is `409` `idempotency_conflict` |
| `GET /orders/schedule/imports/` | supervisor or administrator | History, one page at a time. The file bytes are not included |
| `GET /orders/schedule/imports/{id}/` | supervisor or administrator | One history row, including the stored samples |

The natural key is the order number at the site. Re-import updates that order. When both `operation` and `workstation` are set and the order has no job, commit creates one `NOT_STARTED` job and does not start it. A job with a production event is not rewritten. Operators and reporting accounts receive 403. Anonymous requests are 401. The commit takes one transaction and the same site advisory lock as catalogue import.
| `GET /products/item/?code=` | operator, supervisor, administrator | The product for that item number at this site, plus a page of unfinished jobs. Does not start, merge, or cancel a job. `GET /products/lookup/?code=` is unchanged and is not this lookup |

Preview and commit use the session and CSRF, like every other write. There is no anonymous upload. More than one site returns `409` `multiple_sites`, and no site returns `404`. The commit takes one transaction and a transaction-scoped advisory lock for that site, so two imports cannot create the same product twice. A crash before the transaction commits leaves no history row, and the same key can be sent again.

An item number is `Product.code`. A job number is `ProductionJob.job_number`. The commit does not write jobs or events.

## 8. Validation rules

| Rule | Error code (HTTP) |
|---|---|
| Missing or malformed `Idempotency-Key` | `idempotency_key_required` (400) |
| Same key, different request content | `idempotency_conflict` (409) |
| Unknown or inactive job, station, reason | `not_found` (404) or `validation_error` (400) |
| Job and workstation at different sites | `site_mismatch` (409) |
| Command not allowed in current state (e.g. resume when not paused) | `invalid_state` (409), with `details.current_state` |
| Job already completed | `job_completed` (409) |
| Job has a current session at another workstation | `job_active_elsewhere` (409), with the workstation |
| Quantity value < 1, or not an integer; one entry adding more than `max_per_entry`; a total above `max_total` (§3.3) | `validation_error` (400) |
| Handover count entered as `ADDITIONAL` | `validation_error` (400): a handover count is cumulative |
| `confirm_over_production` not a boolean; short-close reason not text, not a single printable line, or over 200 characters; missing or malformed ids | `validation_error` (400) |
| Cumulative value below current total | `quantity_below_total` (409) |
| Completion with zero processed and no final quantity | `quantity_required` (409) |
| Completion below planned without a reason | `short_close_reason_required` (409); the UI asks the operator for a reason (3a-D4) |
| Quantity or final quantity taking the total above plan without `confirm_over_production` | `over_production_unconfirmed` (409); the UI warns and asks the operator to confirm (3a-D4) |
| Planned quantity revision below processed (3b) | `planned_below_processed` (409) |
| Pause reason not operator-selectable for operators | `reason_not_permitted` (403) |
| Operator setting a reason on a pause that already has one, or after the session ended | `reason_already_set` (409) / `invalid_state` (409) |
| Request tries to set a classification or OEE treatment directly | `validation_error` (400) (R12) |
| Client `occurred_at` (offline queue only) more than 2 minutes in the future, or before the latest event of the session, job or workstation (§3.3) | `validation_error` (400); timestamps older than 15 minutes are accepted but flagged `late_submission` |
| More than one site in the database | `multiple_sites` (409); no production read or command runs |
| Role not permitted | `permission_denied` (403) |
| Incomplete or contradictory engine state, including a missing state row (a server fault, §3.3) | `engine_state_invalid` (500) |
| Events exist that the projector cannot rebuild (§3.3) | `projection_inconsistent` (500) |

Over-production is allowed after explicit confirmation and flagged (`over_plan` on the entry, `over_produced` on the job): real output must be recordable, but never silently. The planned quantity is never revised automatically (3a-D4).

## 9. Transaction boundaries and concurrency

Each command runs in one `transaction.atomic()` block. The HTTP API calls the functions in `apps/jobs/services.py` and does not decide state transitions itself. `SET LOCAL lock_timeout = '10s'`.

1. **Locks**, always in this order, each set sorted by id, and held until commit: `WorkstationState`, then the `ProductionJob` row, then `JobState`. The plan-lock trigger holds the job row and then updates `JobState`, so the command takes the job row before the state row. Workstations stay first; the trigger does not lock them. The job-row lock is held so the plan-lock trigger's check for an existing event cannot miss an insert in another transaction. Session commands lock that session's workstation and job. `SELECT … FOR UPDATE`. `lock_timeout` is 10 seconds.
2. If the workstation's current session, the job's current session, or an event of either belongs to a workstation or job that is not locked yet, roll back (which releases the locks) and retry with the union. Workstations are still locked before jobs, and each job row is still locked before its state row. This is how a switch locks the job it is about to suspend without ever locking a job and then a workstation.
3. A PostgreSQL deadlock (`40P01`) or lock timeout (`55P03`) rolls the transaction back and retries the whole command, up to four attempts, with exponential backoff. The retry uses the same idempotency key and the same request, so it cannot insert a second copy of an event the first attempt stored. Any other database error is not retried. When the attempts are exhausted the command raises `deadlock` or `lock_timeout` (503) and stores nothing.
4. **Replay check** under those locks. The parent key with the same command fingerprint returns the stored events. A different fingerprint is 409. The check is repeated after the locks so two concurrent retries cannot both insert.
5. **Reconcile** as in §3.3: refuse a history the projector cannot rebuild, and rebuild a stale projection, before `decide`.
6. **Decide** with the pure engine and the configured `QuantityLimits`. Incomplete state is `engine_state_invalid`. The engine is not modified by this slice.
7. **Append events** via `record_event`, which runs the projector in the same transaction. The first event uses the request's idempotency key. Further events use `{key}:2`, `{key}:3`, in yield order (a switch is `SESSION_SUSPENDED` then `JOB_STARTED`; a completion with a final quantity is `QUANTITY_RECORDED` then `JOB_COMPLETED`). One new `command_id`; `command_index` is 1, 2, … in that same order. `job_sequence` and `station_sequence` are `last_*_sequence + 1`. `sequence` is left to the database. The reporting watermark is unchanged.
8. **Commit.** Any error rolls the whole command back, including a rebuild done in step 5: no event without its projection, no projection without its events, and no partial switch.

The partial unique indexes (§3.2) are a backstop only. They reject a second current session. They do not make a writer see the session that is already current and suspend it. The locks do that. Concurrency tests (§17) use separate database connections.

## 10. Idempotency behaviour

- The client generates a key per **user action** (one tap), stores it with the queued command before sending, and reuses it for every retry of that action. Keys are 8–120 characters so `{key}:2` fits the 128-character event column. A retry must send the original `occurred_at` as well as the original key. A new client time is a different command and is rejected with `idempotency_conflict` (409); it does not replay. When the client omits `occurred_at`, the server clock is not part of the fingerprint, so a later retry of that same action still matches. The API stores that client time on the event payload as `client_occurred_at` (null when the server assigned the clock) and returns the stored `occurred_at` on replay. The hash is unchanged.
- The server stores that key on the first event. Further events of the same command use `{key}:2`, `{key}:3`. A replay is detected on the parent key and returns the original events. It does not append again.
- The command fingerprint is the SHA-256 of a canonical JSON object: command name, user id, and the request fields. A client-supplied `occurred_at` is included. When the server assigns the time, the clock is not part of the fingerprint, so a retry of the same action matches. The fingerprint is stored in the event payload as `command_fingerprint`. It is separate from the event row's `request_fingerprint`, which includes the stored clock and payload and would reject a retry that did not send a time.
- The same key with a different body, or from a different user, is `idempotency_conflict` (409).
- Job creation stores the key on `ProductionJob.creation_key` and the fingerprint on `creation_fingerprint`. The same key and fingerprint return the existing job. A different fingerprint is 409. A different key with the same job number is `job_number_exists`.
- Keys never expire in Phase 3 (the event table is the store).
- Read endpoints ignore the header. The production API applies the same rules by calling the command services.

## 11. Quantity handling

- Phase 3a records **processed** quantities. Phase 3c records first-pass good, rework and scrap against those units (§7.4), using the existing categories. The quality commands do not add processed quantity. The operator screen records the same dispositions on the Quality tab and does not add processed quantity either.
- `ADDITIONAL n`: increment = n.
- `CUMULATIVE t`: increment = t − current total; t must be greater than the current total (equal is a no-op, rejected as `validation_error` to avoid empty events). At completion, a final cumulative quantity equal to the recorded total confirms it: the job completes and no quantity event is recorded.
- Limits: one entry adds at most `max_per_entry`, and a job's total (and any cumulative value) is at most `max_total`, both configurable (§3.3). The per-entry limit never stops a cumulative entry on a large job.
- Every quantity event stores `method`, `entered` and `total_after` in its payload, and the increment in `quantity` (R3). The job's `processed_total` is the sum of increments, so replaying events reproduces it exactly.
- Corrections (3b) are `EVENT_VOIDED` for a wrong entry, followed by a new entry; the projector subtracts voided increments.
- Progress = `processed_total / current_planned_quantity`, shown as "35 of 40". No ETA in Phase 3.
- The entry time is recorded on every quantity event and never edited (Decision 2). A handover count is a cumulative entry with `context = HANDOVER`; `ADDITIONAL` is rejected for handovers.
- Single-unit jobs may have a planned quantity above 1 (Decision 1). The operator screen offers "+1" for them; how multi-unit entries become observations is P1 (Phase 5).

## 12. Shift handling

Phase 3 has no calendar. It guarantees what shift reporting will need later:

- Jobs and sessions are never closed at shift end; logging out does not end a session (R8).
- All timestamps are stored in UTC with the site time zone on `Site`, so Phase 4 and Phase 7 can split intervals at shift boundaries, including across midnight and daylight-saving changes.
- Handover (3b): the incoming operator joins the session and the outgoing operator leaves it; the session itself continues, so productive time is unbroken.
- The optional handover count prompt (3b, default off) is a UI feature over the existing cumulative quantity command (Decision 2).
- Shift attribution (Phase 4, Decision 2): when the production shift of a quantity is known, a supervisor attributes it, possibly split across shifts, with a `QUANTITY_SHIFT_ATTRIBUTED` event. The parts must add up to the original quantity and lie within shifts when the job had a session. The original event is unchanged.
- Output whose shift is uncertain is flagged, and the affected shift-level OEE is provisional, never final, until resolved (Phase 7; P4 for the unresolvable case). No proportional estimates.

## 13. Multi-job handling

- **Open jobs** at a workstation are jobs with status `IN_PROGRESS` or `SUSPENDED` whose last session ran there, plus jobs planned for its cell. The job list shows them first.
- **Switching:** `start` for job B at a workstation with a current session (job A, active or paused) suspends A's session and starts B, in one transaction with one idempotency key (R14). A stays open (`SUSPENDED`) and can be resumed later with `start`.
- **Parallel production** is not part of Phase 3 (Decision 4). Automatic equal splitting was rejected. If it is introduced later, a workstation can only run parallel sessions under an allocation policy an administrator has explicitly configured, results are labelled as allocated, and the system never invents an allocation (P5). Phase 3 records exact session intervals, which any future policy would need.

## 14. Operator workflow

Operators sign in with their own account (Decision 5); the signed-in name is shown on every screen, and signing out does not end production sessions. Slice 5 implements the screens below at `/operator`. A scan selects a job and does not start it. Scan-to-start is not available. The screen records scrap and rework on the Quality tab. It does not show OEE, an ETA, a learned target, sensors, shifts, more than one person on a job, or parallel jobs. Unclassified units are not shown as good, and unresolved rework is not accepted or scrapped when the job is completed. There is no correction workflow. A waiting action keeps its original key, body and time, and is sent again only for the same person. Screens (React, touch-first, large targets, no metrics beyond progress):

1. **Workstation setup** (once per device, administrator or supervisor): pick the workstation; stored in the browser's local storage, changeable from a menu.
2. **Job list:** open jobs assigned to this workstation; a search box; a scan field that accepts keyboard-wedge scanners (a scan is typed text followed by Enter, so it works with or without a scanner, R2). Selecting a job opens the job panel.
3. **Job panel:** job number, product, operation, "35 of 40" progress and big state buttons:
   - Not started or suspended: **Start**.
   - Active: **Pause**, **Record quantity**, **Complete**, **Switch job** (back to the list).
   - Paused: **Resume** and the reason picker (opened automatically on Pause; can be skipped and filled in once later; lists only operator-selectable reasons).
4. **Record quantity dialog:** two clearly labelled tabs, "Add units" (additional) and "Total so far" (cumulative), and a number pad.
5. **Complete dialog:** shows the total; offers a final quantity entry; asks for a short-close reason when the total is below plan, and warns and asks for confirmation when a final quantity takes the total above plan.
6. **History tab:** the job's events in plain words ("09:12 Started by Sam on Cell 1 workstation").

Every button disables while its command is in flight, and the result comes from the server response, never from optimistic local state. Commands that fail on the network stay queued with their keys and are retried. A banner shows "Waiting to send 2 actions" until they succeed (offline queue; full offline mode remains Phase 8).

## 15. Error handling

- Server errors use the existing envelope `{"error": {"code", "message", "details"}}`; `code` is stable and listed in §8, and `message` is plain English suitable for operators.
- Client behaviour by class:
  - Network failure or 5xx: keep the command queued and retry with backoff using the **same** key.
  - `409 invalid_state` or `job_active_elsewhere`: refresh job and workstation state and show what changed ("This job was paused by Alex at 10:02").
  - `409 idempotency_conflict`: a client bug; log it and do not retry.
  - `400` or `403`: show the message; do not retry.
  - `401`: go to login; queued commands are kept and sent after login only if the same user signs in, otherwise discarded with a warning.
- Server logs record the command, key, user and outcome, without request bodies containing personal data beyond user ids.

## 16. Security requirements

1. All endpoints require authentication except health and login; CSRF is enforced on every state-changing request (Phase 2 behaviour).
2. Role checks per endpoint (§7): operators run production commands; supervisors create jobs, revise quantities, void events and reconcile; administrators configure workstations and reasons.
3. Object-level checks: the job, workstation and reason must belong to the same site. There is no per-user site list. More than one site in the database makes the production API return `multiple_sites` instead of serving every site.
4. `recorded_by` is always the authenticated user, never taken from the request body. `source` is set by the server from the endpoint and trigger. Commands receive an actor (user and identification method) built by the API layer, so badge or PIN identification can be added later without changing them (Decision 5).
5. The runtime database role can only INSERT events (Phase 2.1); projections are ordinary tables. No endpoint updates or deletes events; corrections are new events.
6. Input limits: string lengths, integer ranges (quantities ≤ 1,000,000 per entry), page sizes, and the request body limit (nginx 2 MB).
7. The login throttle remains. Command `POST`s have a per-user rate limit (`DJANGO_COMMAND_THROTTLE`, default 120/min) to contain runaway clients. Reads are not throttled.
8. Station selection in the browser is a convenience, not an authorisation: the server validates the station on every command.
9. No secrets or personal data in events beyond user ids; event payloads are validated against schemas, never stored as free-form client JSON.

## 17. Automated test strategy

| Layer | What | Tooling |
|---|---|---|
| State machine | Pure functions `next_state(state, command) → (events, new_state)` in `engines/production.py`, covering every allowed and rejected transition in §4 | pytest, table-driven; property-based tests (sequences of random commands never produce two current sessions or negative totals) using seeded standard-library `random` sequences, so no new dependency |
| Services | Each command: events written, projections updated, rollback on failure, child key derivation | pytest on PostgreSQL |
| Concurrency | Parallel starts at one workstation; the same job started at two workstations; duplicate submissions racing | Real separate connections (pattern in Phase 2 `test_events.py`) |
| Idempotency | Replays return identical bodies with `Idempotent-Replayed`; key reuse with a different body gives 409; another user's key gives 409 | API tests |
| API contract | Every endpoint: auth, roles, CSRF, validation errors and codes, response schema matches the OpenAPI schema | DRF test client, schema validation |
| Projection rebuild | Rebuilding from events equals incrementally maintained state for generated scenarios | `rebuild_projections` equivalence test |
| Quantity | Additional/cumulative sequences, voids (3b), over-production and short-close flags | pytest |
| Database permissions | The runtime role still cannot UPDATE/DELETE events after new migrations; new projection tables are writable | Extend `test_db_privileges.py` |
| Frontend | Screens, button states, queued retries reuse keys, error mapping | Vitest + Testing Library |
| End to end | Operator: select → start → pause → reason → resume → quantity → switch → complete, through nginx in Compose; recorded walkthrough | Playwright, smoke-test extension |
| Recovery (3c) | Restart mid-session keeps state; outage gap flagged; reconciliation keeps originals | Compose test with `docker compose restart` |

CI keeps all existing jobs (secret scan, backend, frontend, Compose, upgrade, arm64).

## 18. First functional milestone (3a)

**Goal:** a supervisor creates a job and an operator at one workstation can run it from start to completion with pauses, quantities and a job switch, with every action stored as idempotent, append-only events, and visible in the job history.

**In scope:**
1. Migrations: remove the single-unit quantity constraint, pause reason fields, event `session_id`, `JobState`, `ProductionSession`, `PauseInterval`. (No station settings in 3a.)
2. Jobs projector registered in the projection registry; rebuild support.
3. Read endpoints (§7.1) and production commands (§7.2); `POST /jobs/` for supervisors.
4. Operator screens 1–6 (§14) in the existing React app, replacing the operator placeholder page.
5. Example data: pause reasons for the fictional example site.
6. Tests per §17 (except 3b/3c rows); the smoke test extended with one full job flow through nginx.
7. Admin guide sections 6 (jobs), 8 (pause reasons) and the workstation part of 4 move from "planned" to "implemented".

**Explicitly out of scope for 3a:** OEE, ETA, Target Learning, downtime module, quality dispositions, calendars, shifts and shift attribution, team participation and handover prompts, planned-quantity revisions, scan-to-start, parallel sessions, supervisor corrections, recovery mode, badge/PIN identification and shared-workstation sessions, MQTT and sensors. M3a later added the production order and the authorised plan revision. The rest of this list is unchanged.

The ordered PR slices, test plan and acceptance criteria are in [11](11-phase-3a-implementation-plan.md).

**Exit criteria:** the operator flow works by touch alone and with a keyboard-wedge scanner; duplicate taps and network retries never duplicate events; two simultaneous starts at one workstation leave one current session; a full projection rebuild reproduces the same state; CI green; walkthrough video attached.

## 19. Decisions recorded and items to confirm

The open questions from Phase 2.1 were decided on 2026-12-09 ([07 §4](07-manufacturing-requirements.md#4-approved-decisions-on-technical-conflicts)):

| Decision | Was | Effect on this design |
|---|---|---|
| 1 Single-unit quantity is a default | C1 | Constraint removed in 3a; planned quantity locked after start; revisions (3b) audited per R16 |
| 2 Cross-shift quantities | C2 | Entry timestamps (3a); handover counts (entry 3a, prompt 3b); shift attribution events (Phase 4); uncertain attribution flagged and shift OEE provisional (Phase 7) |
| 3 Pause reasons | C3 | `operator_selectable` (default off); reason set once by the operator; corrections audited (3b); planned non-production validated against the calendar (Phases 4/7) |
| 4 Parallel jobs | C4 | Equal split rejected; one current session per workstation; parallel production unscheduled, explicit policy only |
| 5 Operator identification | D1 | Personal login in 3a; actor and `actor_method` extension points; badge, PIN and shared sessions later |

Decided with the Phase 3a authorisation ([07 §4.7](07-manufacturing-requirements.md#47-phase-3a-decisions-approved-2026-12-09)):

| Id | Question | Decision |
|---|---|---|
| 3a-D1 (P2) | Order changes during 3a | Planned quantity locked once a job starts; revisions in 3b; a temporary limitation, not a change to R16 |
| 3a-D2 (P3) | Planned pauses before a calendar exists | Recorded with reason, times, operator and `classification_status` `UNVERIFIED`; never treated as planned or unplanned; official Availability and OEE unavailable where classification is missing |
| 3a-D3 (P6) | Wrong pause reasons before corrections exist | Corrections in 3b; original events preserved |
| 3a-D4 (U15) | Short close and over-production | Short close needs a reason; over-production needs explicit confirmation; both flagged; planned quantity never changed |
| 3a-D5 | Who creates jobs in 3a | Supervisors and administrators; operators cannot; configurable through `JOB_CREATION_ROLES`. Superseded for operators on 11 Dec 2026 ([15 decision 11](15-remaining-development-roadmap.md#9-decisions)) |
