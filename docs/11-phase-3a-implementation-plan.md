# 11 – Phase 3a Implementation Plan: Minimum Production Tracking

**Status: approved for implementation on 2026-12-09, built slice by slice** (progress in §3). It turns milestone 3a of the [Phase 3 design](09-phase-3-design.md#18-first-functional-milestone-3a) into ordered pull requests, updated for the five decisions approved on 2026-12-09 ([07 §4](07-manufacturing-requirements.md#4-approved-decisions-on-technical-conflicts)) and the five Phase 3a decisions 3a-D1 to 3a-D5 made with the authorisation ([07 §4.7](07-manufacturing-requirements.md#47-phase-3a-decisions-approved-2026-12-09)). Where this plan and 09 differ, this plan is the more specific and more recent; 09 remains the reference for later milestones.

## Contents

1. [Goal](#1-goal)
2. [How the approved decisions shape 3a](#2-how-the-approved-decisions-shape-3a)
3. [PR slices, in order](#3-pr-slices-in-order)
4. [Models and migrations](#4-models-and-migrations)
5. [Event types](#5-event-types)
6. [State machine](#6-state-machine)
7. [Endpoints](#7-endpoints)
8. [Validation](#8-validation)
9. [Transaction and idempotency boundaries](#9-transaction-and-idempotency-boundaries)
10. [Minimal operator UI](#10-minimal-operator-ui)
11. [Test plan](#11-test-plan)
12. [Acceptance criteria](#12-acceptance-criteria)
13. [Risks](#13-risks)
14. [Out of scope](#14-out-of-scope)
15. [Phase 3a decisions](#15-phase-3a-decisions)

## 1. Goal

A supervisor (or administrator) creates a job with product, operation, assigned workstation and planned quantity. An operator, signed in with their own account at one workstation, sees the jobs assigned to that workstation, selects one (from the list, by search or by scanning its barcode), starts it, pauses it with a reason, resumes, records quantities, switches to another job and back, and completes it, short (with a reason) or over plan (after confirming). Every action is stored as idempotent, append-only events; current state is a projection that can be rebuilt from them; and the job history shows what happened. No OEE, ETA or learned targets.

## 2. How the approved decisions shape 3a

| Decision | What 3a builds | What 3a deliberately does not build |
|---|---|---|
| 1 Single-unit quantity is a default | Remove the "exactly 1" constraint; default 1 at creation; planned quantity locked once production starts (service, API, admin, example-data loader and a database trigger) | The revision command (3b). The lock is a temporary limitation, not a change to R16 (3a-D1) |
| 2 Cross-shift quantities | Every quantity event stores the actual entry time and the server receipt time; `context` (`DURING_JOB`, `AT_COMPLETION`, `HANDOVER`) on quantity events; cumulative entry usable as a handover count | Handover prompt (3b), shift attribution (Phase 4), uncertainty flags and provisional shift OEE (Phase 7) |
| 3 Pause reasons | Pause reason codes with fixed classification and `operator_selectable` (default off); operators choose only approved reasons and set a reason once; every pause stores start, end, operator, reason as chosen and `classification_status = UNVERIFIED`, never treated as planned or unplanned (3a-D2) | Supervisor corrections (3b, originals preserved: 3a-D3), verification against a calendar (Phases 4/7) |
| 4 Parallel jobs | Exactly one current session per workstation (service and partial unique index); many unfinished jobs; switching suspends the current session in the same transaction | Any parallel sessions, allocation settings or time splitting |
| 5 Operator identification | Personal login; jobs created only by roles in `JOB_CREATION_ROLES` (default supervisor and administrator, 3a-D5); commands take an `Actor`; events carry `actor_method = SESSION_LOGIN`; workstation chosen per device and validated server-side; signing out never ends a session | Badge, PIN, shared-workstation sessions |

## 3. PR slices, in order

Each slice is one pull request against `main`, small enough to review on its own, with CI green, and approved and merged by the project owner before the next starts. Every slice leaves `main` releasable. Slice 5 is the operator screen. Slice 6, the recorded walkthrough, is separate.

| # | Slice | Contents | Depends on | Done when | Status |
|---|---|---|---|---|---|
| 1 | **Production engine** | `backend/engines/production.py`, pure Python with no Django import: session and job state machine (§6) as `decide(state, command) → events or rejection`, and quantity arithmetic (additional/cumulative, totals), short close with a reason and over-production with confirmation (3a-D4), pause `classification_status` `UNVERIFIED` (3a-D2), planned quantity never changed (3a-D1). Property tests use seeded sequences from the standard library's `random` module instead of Hypothesis, so no dependency is added. | – | Table-driven tests cover every allowed and rejected transition; property tests show random command sequences never yield two current sessions per workstation or job, overlapping sessions, a negative or decreasing total, a changed planned quantity, or a pause without a session; replaying the events reproduces the state | Merged ([PR #6](https://github.com/Shamsham01/shoestring-oee/pull/6)); review follow-up merged ([PR #7](https://github.com/Shamsham01/shoestring-oee/pull/7)) |
| 2 | **Schema and master data** | Migrations in §4; admin changes (pause reason fields, planned quantity read-only after start); single-unit default 1 on creation; event ordering in [09 §3.4](09-phase-3-design.md#34-event-ordering) and the projection columns the engine state contract needs ([09 §3.3](09-phase-3-design.md#33-engine-state-contract)); `rebuild_projections` replays by `sequence`; quantity limit settings; example pause reasons; `load_example_site` never changes a started job's planned quantity; `apply_db_privileges` covers new tables; permission tests extended | 1 (enum names) | Migrations apply on an empty database and on a populated Phase 2.1 database (CI `upgrade` job); runtime role can write projections, still cannot UPDATE/DELETE events, cannot change a started job's planned quantity or drop the trigger | Merged ([PR #8](https://github.com/Shamsham01/shoestring-oee/pull/8)) |
| 3 | **Command services and jobs projector** | `apps/jobs/services.py` (start with switch, pause, set pause reason, resume, suspend, record quantity, complete, create job), `JOB_CREATION_ROLES` setting (3a-D5), `Actor`, row locking, engine state loaded per [09 §3.3](09-phase-3-design.md#33-engine-state-contract) (an incomplete load is `engine_state_invalid`, HTTP 500), pause event UUIDs generated before `decide`, pause classification resolved from the reason code on the server, multi-event idempotency helper over `record_event`, jobs projector registered with `rebuild_projections` | 1, 2 | Service, concurrency, idempotency and rebuild-equivalence tests pass on PostgreSQL, including replay in `sequence` order and a service test showing a missed current session or a backdated command is rejected | Merged ([PR #9](https://github.com/Shamsham01/shoestring-oee/pull/9)). Integrity follow-up ([PR #10](https://github.com/Shamsham01/shoestring-oee/pull/10)): no DELETE on the two state rows, `current_planned_quantity` must equal the job plan, lock order matches the plan-lock trigger, deadlock and lock-timeout retries, rebuild reports incompatible history. No REST API and no operator UI |
| 4 | **REST API** | Endpoints in §7 with serializers, role checks, `Idempotency-Key` handling, `Idempotent-Replayed` header, stable error codes (§8), per-user throttle on commands, OpenAPI schema; smoke test extended with a full API job flow through nginx. The views call the slice 3 command services. The client `occurred_at` is stored with the key as `client_occurred_at`. Follow-up: product and operation lookup, job and history display fields, one-site refusal, projector fault returns `projection_inconsistent` | 3 | API contract tests pass; schema validates; Compose smoke test runs the flow end to end over HTTP and HTTPS | Merged ([PR #11](https://github.com/Shamsham01/shoestring-oee/pull/11)). Follow-up merged ([PR #12](https://github.com/Shamsham01/shoestring-oee/pull/12)) |
| 5 | **Operator UI** | React screens in §10 replacing the operator placeholder; command client with per-action keys and a retry queue; plain-language history. The screen calls `/api/v1` and stores each action's key, body and original time for a retry | 4 | Vitest + Testing Library tests pass; production build succeeds | Merged ([PR #13](https://github.com/Shamsham01/shoestring-oee/pull/13)) |
| 6 | **End-to-end, docs, release check** | Playwright walkthrough against the Compose stack (pinned version; run in the Compose CI job) with a recorded video; admin guide updated with generic examples: creating jobs, configuring products, workstations and pause reasons, how operators record quantities, how completion works (short close, over-production) and current limitations; `docs/12-phase-3a-implementation.md` report with real test results | 5 | All acceptance criteria (§12) demonstrated; CI green including `upgrade` and `arm64` | In review ([PR #14](https://github.com/Shamsham01/shoestring-oee/pull/14)) |

## 4. Models and migrations

Slice 2, as built, plus `jobs 0004` from slice 3. Each migration runs as the migrator role and keeps existing data. Reversing them drops the new columns, tables, triggers and the event sequence; that is for an empty development database. A production upgrade is applied forwards only.

The migration names differ from the earlier sketch where the design was tightened while building it. `sequence` cannot be filled by a column default on existing rows: the append-only trigger would reject that rewrite, and physical row order is not a defined order. The backfill is one `UPDATE` under the maintenance flag, in a deterministic order. Ordering within a command, a job and a workstation needs columns the sketch did not list; they are in [09 §3.4](09-phase-3-design.md#34-event-ordering).

| App | Migration | Change |
|---|---|---|
| `masterdata` | `0002_pause_reasons` | `ReasonCode.Kind` gains `PAUSE`. Fields `classification` and `operator_selectable` (default false). Checks: a pause has one of the four classifications and nothing else does; only a pause is operator-selectable; `kind` is one of the four. The station admin name becomes "workstation". |
| `events` | `0003_event_ordering` | `sequence` backfilled `row_number() OVER (ORDER BY received_at, txid, occurred_at, id)`, then `NOT NULL UNIQUE` with a `nextval` default on a sequence owned by the table. Nullable `command_id`, `command_index`, `job_sequence`, `station_sequence`, `session_id` (indexed with `sequence`; no foreign key). The checks and unique indexes in [09 §3.4](09-phase-3-design.md#34-event-ordering). `EventType` gains `SESSION_SUSPENDED` and `PAUSE_REASON_SET`. |
| `events` | `0004_guard_assigns_order` | The append-only guard also rejects an insert whose `sequence` was not just drawn by the column default. `txid` stamping and the ban on `UPDATE`/`DELETE`/`TRUNCATE` are unchanged. |
| `jobs` | `0002_production_state` | Drops `job_single_unit_quantity_is_one`. `planned_quantity` defaults to 1; `job_quantity_mode_valid` added. Nullable `station` and unique nullable `creation_key`. Creates `JobState`, `WorkstationState`, `ProductionSession` and `PauseInterval` with the checks below. |
| `jobs` | `0003_state_rows_and_plan_lock` | `AFTER INSERT` triggers create a `JobState` (`NOT_STARTED`) for every job and a `WorkstationState` for every workstation, and backfill both for existing rows. `BEFORE UPDATE OF planned_quantity, quantity_mode` refuses the change once any production event exists for the job, and otherwise copies the planned quantity onto `JobState`. Functions are not `SECURITY DEFINER`; `PUBLIC` cannot execute them. |
| `jobs` | `0004_creation_fingerprint` | `ProductionJob.creation_fingerprint`, the SHA-256 of the create-job request. The same `creation_key` with a different fingerprint is rejected. |

**Relationships.** Projections point at master data and at events with `PROTECT`, except a job's or workstation's own state row, which is deleted with it (`CASCADE`). `JobState.current_session` and `WorkstationState.current_session` point at `ProductionSession`. Events do not point at sessions: `session_id` is a bare UUID, so the event store does not depend on projections and a projection rebuild cannot block on it. `PauseInterval.pause_event` is the primary key.

**State-contract mapping.** The columns cover every field [09 §3.3](09-phase-3-design.md#33-engine-state-contract) requires, and nothing that is not in the events plus the job's master data. `Job.planned_quantity` is `JobState.current_planned_quantity` (the original until 3b). `Job.current_session_id` and `Workstation.current_session_id` are the `current_session` foreign keys. `last_event_at` is on `JobState`, `WorkstationState` and `ProductionSession`. `PauseRecord.pause_event_id` is `PauseInterval.pause_event`. Enum values are the engine's values. Slice 3 loads them as [09 §3.3](09-phase-3-design.md#33-engine-state-contract) describes; slice 2 does not.

**Projection constraints** (database checks, not a copy of every business rule):

| Table | Constraints |
|---|---|
| `JobState` | Status one of the four. Planned quantity ≥ 1. `current_session` set exactly when `IN_PROGRESS`. Last event, its time and `last_job_sequence` all empty or all set, and a started job has them. `completed_at` set exactly when `COMPLETED`, and then `processed_total ≥ 1`. Short-close only when completed, and then it has a reason and is not also over-produced |
| `ProductionSession` | State and end reason are valid. End fields set exactly when `ENDED`, and the end is not before the start. `last_event_at` is not before `started_at`. One current session per workstation and per job |
| `WorkstationState` | Last event, its time and `last_station_sequence` all empty or all set. A current session implies a last event. `current_session` unique |
| `PauseInterval` | Classification is one of the four; `classification_status` is `UNVERIFIED`. End is not before the start. Reason, reason event and `reason_set_at` all empty or all set; empty keeps `UNKNOWN_INTERRUPTION`. One open pause per session |
| `ProductionEvent` | `sequence ≥ 1`. Command id and index paired. Job and workstation sequences need their row and are at least 1. A session event has job, workstation, command position and both sequences. Unique command position, unique `(job, job_sequence)`, unique `(station, station_sequence)` |
| `ProductionJob` | Planned quantity ≥ 1. Quantity mode is `SINGLE_UNIT` or `BATCH`. Job number unique per site. The plan-lock trigger covers planned quantity and quantity mode |
| `ReasonCode` | Pause classification paired with kind `PAUSE`. Operator-selectable only for pauses |

**Upgrade safety.** Fresh install is `migrate` on an empty database. In-place upgrade runs the same migrations against the existing volume: no reset, no second database. Existing events keep every original column; they gain `sequence` 1..n in the backfill order and nulls elsewhere. Existing jobs and workstations gain state rows. The CI `upgrade` job does this from the merged Phase 2 commit (`792a890`) and the merged Phase 2.1 commit (`476b3b1`) with `docker compose up --build --force-recreate`, so the one-shot migrate container runs the new image instead of the one that already exited. It then checks event count, event id order, sequence 1..n, state-row counts, table ownership (`shoestring_migrator`), and that the runtime role can update `jobs_jobstate`, cannot update events, and cannot `UPDATE` the sequence. Index creation locks the event table briefly; at expected sizes (10,000 events ≈ 10 MB) this takes well under a second.

## 5. Event types

Only these seven event types are emitted in 3a. All use the Phase 2 envelope plus `session_id`. `recorded_by` is the signed-in user; `source` is `OPERATOR_UI` or `SCANNER` (set by the server); every payload includes `"actor_method": "SESSION_LOGIN"` (Decision 5). Payloads are validated by versioned serializers (`schema_version = 1`).

| Event | Emitted by | Envelope fields used | Payload (besides `actor_method`) |
|---|---|---|---|
| `JOB_STARTED` | start | job, product, operation, station, cell, session_id | `trigger` (`MANUAL` or `SCAN`), `switched_from_session` (UUID or null) |
| `SESSION_SUSPENDED` *new* | suspend; start when switching | job, station, session_id | `reason` (`SWITCH` or `MANUAL`) |
| `JOB_PAUSED` | pause | job, station, session_id | `classification` (`UNKNOWN_INTERRUPTION` until a reason is set), `classification_status` (`UNVERIFIED`) |
| `PAUSE_REASON_SET` *new* | set pause reason | job, station, session_id, reason | `pause_event_id`, `classification` (resolved by the server from the reason), `classification_status` (`UNVERIFIED`) |
| `JOB_RESUMED` | resume | job, station, session_id | `pause_event_id` |
| `QUANTITY_RECORDED` | record quantity; complete with a final quantity | job, station, session_id, quantity (increment), quantity_category `PROCESSED` | `method` (`ADDITIONAL` or `CUMULATIVE`), `entered`, `total_after`, `context` (`DURING_JOB`, `AT_COMPLETION`, `HANDOVER`), `over_plan` (true when confirmed over-production) |
| `JOB_COMPLETED` | complete | job, station, session_id | `processed_total`, `planned_quantity` (unchanged original), `short_closed`, `short_close_reason`, `over_produced` |

`occurred_at` is the time of the action: the server's clock, or for a command that was queued during a network drop, the client's time of the tap, within the limits in §8 (Decision 2: the actual entry time). `received_at` is always the database clock. Suspending a paused session closes its open pause at the same `occurred_at` (no separate resume event).

## 6. State machine

Implemented once, in the pure engine (slice 1), and used by the services.

**Job**

| From | Command | To | Notes |
|---|---|---|---|
| `NOT_STARTED` | start | `IN_PROGRESS` | |
| `SUSPENDED` | start | `IN_PROGRESS` | Same command; resumes work at any workstation of the site |
| `IN_PROGRESS` | suspend, or start of another job at its workstation | `SUSPENDED` | Job stays open (R14) |
| `IN_PROGRESS` | complete | `COMPLETED` | Needs processed total ≥ 1 or a final quantity; below plan needs a reason; a final quantity above plan needs confirmation (3a-D4) |
| `SUSPENDED` | complete | – | Rejected in 3a (`invalid_state`): start it, then complete. Supervisor completion without a session is 3b |
| `COMPLETED` | anything | – | Rejected (`job_completed`) |

**Session** (at most one current, i.e. `ACTIVE` or `PAUSED`, per workstation and per job)

| From | Command | To | Events |
|---|---|---|---|
| – | start | `ACTIVE` | `JOB_STARTED`; first `SESSION_SUSPENDED` for the workstation's current session, if any |
| `ACTIVE` | pause | `PAUSED` | `JOB_PAUSED` |
| `PAUSED` or `ACTIVE` | set pause reason (operator: once, on a pause with no reason; allowed while the job is open, even if that session has since ended) | unchanged | `PAUSE_REASON_SET` |
| `PAUSED` | resume | `ACTIVE` | `JOB_RESUMED` |
| `ACTIVE` or `PAUSED` | suspend | `ENDED` | `SESSION_SUSPENDED` |
| `ACTIVE` | record quantity | `ACTIVE` | `QUANTITY_RECORDED` |
| `ACTIVE` or `PAUSED` | complete | `ENDED` | `QUANTITY_RECORDED` (if a final quantity is given), `JOB_COMPLETED` |

Recording quantity while paused is rejected (`invalid_state`): resume first. Any quantity entry that takes the total above plan needs `confirm_over_production`. The pause's original events are never changed; the reason is set once and corrections come in 3b (3a-D3). Signing out, shift changes and restarts change nothing (R8, R13).

## 7. Endpoints

All under `/api/v1/`, session authentication with CSRF, Phase 2 error envelope, documented in the OpenAPI schema.

| Method and path | Role | Purpose |
|---|---|---|
| `GET /products/?search=` and `GET /products/lookup/?code=` | operator+ | Active products, paged (default 50, max 100) and searchable by code or name. Lookup returns one code |
| `GET /operations/?search=` and `GET /operations/lookup/?code=` | operator+ | Active operations, paged and searchable the same way |
| `GET /stations/?search=` | operator+ | Active workstations, paged, with code and name. Search matches code or name |
| `GET /stations/{id}/` | operator+ | Workstation with its current session and unfinished jobs last worked there |
| `GET /jobs/?status=open&station=&cell=&search=` | operator+ | Unfinished jobs (assigned to a workstation with `station=`), filterable and paginated |
| `GET /jobs/lookup/?code=` | operator+ | Resolve a typed or scanned job number to one job |
| `GET /jobs/{id}/` | operator+ | Job with product, operation and workstation names, `processed_total`, `current_session_status` and open pause |
| `GET /jobs/{id}/events/` | operator+ | Job history, newest first, paginated. Workstation, operator id and name, pause reason, quantity method and entered value. Read-only |
| `GET /reason-codes/?kind=PAUSE` | operator+ | Pause reasons the caller may choose (operators: operator-selectable only) |
| `POST /jobs/` | roles in `JOB_CREATION_ROLES` | Create a job (`job_number`, `product`, `operation`, `station`, `cell?`, `quantity_mode`, `planned_quantity?`, `external_reference?`); single-unit default 1; batch requires a quantity |
| `POST /production/start/` | operator+ | `{station, job, trigger}`; suspends the workstation's current session first if there is one |
| `POST /production/pause/` | operator+ | `{session}` |
| `POST /production/pause-reason/` | operator+ | `{session, pause_event, reason}` |
| `POST /production/resume/` | operator+ | `{session}` |
| `POST /production/suspend/` | operator+ | `{session}` |
| `POST /production/quantity/` | operator+ | `{session, method, value, context?, confirm_over_production?, occurred_at?}` |
| `POST /production/complete/` | operator+ | `{session, final_quantity?: {method, value}, short_close_reason?, confirm_over_production?, occurred_at?}` |

All `POST`s require `Idempotency-Key` (8–120 characters). Every command (except `POST /jobs/`) accepts an optional `occurred_at` for queued retries. Success: `201` with `{events, session, job}`; replay: `200` with `Idempotent-Replayed: true`. The events are the stored rows (`occurred_at`, `received_at`, `client_occurred_at` do not change). The `job` and `session` are the current projection, so a retry after a later command shows that later state. A job's recorded quantity is `processed_total`. An event does not return the raw payload, an email address, or `command_fingerprint`. Command `POST`s are limited per signed-in user (`DJANGO_COMMAND_THROTTLE`, default 120/min, HTTP 429 `throttled`). Reads are not throttled. Anonymous callers get 401. A reporting-only user gets 403. There is no per-user site list. More than one site returns 409 `multiple_sites` for every production read and command, and stores nothing. Station settings and reason codes stay in the Django admin. `load_example_site` creates one site. The operator screen is at `/operator`.

## 8. Validation

| Condition | Code (HTTP) |
|---|---|
| Missing or malformed `Idempotency-Key` | `idempotency_key_required` (400) |
| Same key, different content or different user | `idempotency_conflict` (409) |
| Unknown or inactive job, workstation or reason | `not_found` (404) |
| Job, workstation and reason not all at one site | `site_mismatch` (409) |
| Command not allowed in the current state | `invalid_state` (409), `details.current_state` |
| Job completed | `job_completed` (409) |
| Job has a current session at another workstation | `job_active_elsewhere` (409), `details.station` |
| Quantity not a whole number of at least 1; one entry adding more than `PRODUCTION_MAX_QUANTITY_PER_ENTRY` (default 1,000,000); a total or cumulative value above `PRODUCTION_MAX_JOB_TOTAL` (default 100,000,000) | `validation_error` (400) |
| Handover count (`context = HANDOVER`) with method `ADDITIONAL` | `validation_error` (400) |
| `confirm_over_production` not a JSON boolean; short-close reason not a string, not a single printable line, or over 200 characters | `validation_error` (400) |
| Cumulative value below the current total | `quantity_below_total` (409) |
| Cumulative value equal to the current total (would record nothing) | `validation_error` (400); as the final quantity at completion it is accepted and confirms the total, with no quantity event |
| Completion with no processed units and no final quantity | `quantity_required` (409) |
| Completion below plan without a reason | `short_close_reason_required` (409) |
| Short-close reason over 200 characters, or given when the total is not below plan | `validation_error` (400) |
| Quantity or final quantity taking the total above plan without `confirm_over_production` | `over_production_unconfirmed` (409), `details.planned_quantity`, `details.total_after` |
| Pause reason not operator-selectable (operator caller) or not a pause reason | `reason_not_permitted` (403) |
| Reason already set on that pause (operator caller) | `reason_already_set` (409) |
| Request includes `classification`, OEE treatment, `recorded_by` or `source` | `validation_error` (400) |
| `occurred_at` more than 2 minutes in the future, or before the latest event of the session, its job or its workstation (for a start: the job, the target workstation and the session being switched away from) | `validation_error` (400); more than 15 minutes old is accepted and flagged `late_submission` |
| Batch job without planned quantity; planned quantity < 1 | `validation_error` (400) |
| Duplicate job number at the site | `job_number_exists` (409) |
| More than one site in the database | `multiple_sites` (409); production reads and commands do not run |
| Role not permitted, including job creation by a role not in `JOB_CREATION_ROLES` | `permission_denied` (403) |
| Engine state incomplete or contradictory, including a missing `JobState` or `WorkstationState` (server fault; logged) | `engine_state_invalid` (500) |
| Production events exist that the projector cannot rebuild (Phase 2 rows, or a history with a gap) | `projection_inconsistent` (500) |
| Deadlock (`40P01`) after the bounded retries | `deadlock` (503); nothing stored |
| Lock timeout (`55P03`) after the bounded retries | `lock_timeout` (503); nothing stored |

## 9. Transaction and idempotency boundaries

**One command = one database transaction.** As built in slice 3 (`apps/jobs/services.py`), inside `transaction.atomic()`:

1. **Locks**, always in this order, each id set sorted, held until commit: `WorkstationState`, then the `ProductionJob` row, then `JobState`, using `SELECT … FOR UPDATE`. The plan-lock trigger holds the job row and then updates `JobState`, so the command takes that pair in the same order. Workstations stay first. `lock_timeout` is 10 seconds. Session-addressed commands lock that session's workstation and job. If the current session or an existing event touches a row that is not locked, the transaction rolls back and retries with the union, workstations still before jobs. A switch therefore locks the job it suspends without locking a job and then a workstation.
2. A deadlock (`40P01`) or lock timeout (`55P03`) retries the whole transaction, up to four times, with the same idempotency key and exponential backoff. Other database errors are not retried. Exhaustion is `deadlock` or `lock_timeout` (503) and stores nothing.
3. **Replay check** under those locks. Look up the parent key. Same command fingerprint: return the stored events. Different fingerprint: 409. The fingerprint is the command name, the user id and the request body. A client-supplied `occurred_at` is included; a server-assigned clock is not, so a retry without a time still matches. A retry that sends a new client time does not match: the client must keep the original `occurred_at` with the key. The fingerprint is stored on the event as `command_fingerprint` and is not the event row's `request_fingerprint`. The API also stores that client time on the event payload as `client_occurred_at` (null when the server assigned the clock). The hash is unchanged. A replay returns the stored `occurred_at` and does not stamp a new one.
4. **Reconcile** before `decide`, as [09 §3.3](09-phase-3-design.md#33-engine-state-contract) describes. Service events with an unstarted projection are rebuilt. Engine-type events the projector cannot fold are `projection_inconsistent` (500), not a new job. A missing `JobState` is `engine_state_invalid` (500), not `not_found`.
5. **Decide** with the pure engine against that state and the configured `QuantityLimits`.
6. **Append events** with `record_event`. The first event uses the request key; further events use derived keys `{key}:2`, `{key}:3` (a switch is `SESSION_SUSPENDED` then `JOB_STARTED`; a completion with a final quantity is `QUANTITY_RECORDED` then `JOB_COMPLETED`). The 120-character key limit keeps derived keys within the 128-character column. `command_id` is new for the command; `command_index` follows yield order; `job_sequence` and `station_sequence` are assigned under the locks. `sequence` stays database-assigned. The reporting `txid` watermark is not changed.
7. **Project** each event with the jobs projector, inside `record_event`, in recording order. The projector checks the sequences are contiguous and writes `JobState`, `WorkstationState`, `ProductionSession` and `PauseInterval`. It does not change `current_planned_quantity`.
8. **Commit.** Any error rolls back the whole command, including a rebuild from step 4: no event without its projection, no projection without its events, and no partial switch.

`manage.py rebuild_projections` reports replayed, folded, skipped and incompatible events. Incompatible events (engine types with no session and no `actor_method`) are not counted as reconstructed, the original rows are not changed, and the command exits non-zero. It does not invent session ids. A command that later touches one of those jobs is still `projection_inconsistent`.

The partial unique indexes are a backstop only. They reject a second current session. They do not show the writer the session that is already current, so they cannot suspend it. The locks do that.

**Job creation** is a master-data row, not an event. The service stores the key in `creation_key` and the fingerprint in `creation_fingerprint`. A replay with the same body returns the existing job; a different body is 409. `POST /jobs/` is slice 4.

**Client side.** The browser generates one key per user action, stores it with the queued command and the `occurred_at` it sent, and reuses both on every retry. A new client time with the same key is 409, not a replay. Reads never carry keys.

## 10. Minimal operator UI

Replaces the operator placeholder page in the existing React app. Touch-first, large targets, no metrics beyond progress against plan. Slice 5 implements this list. Scan-to-start, job creation on this screen, and the recorded walkthrough are not part of it.

1. **Workstation setup** (once per device, supervisor or administrator): choose the workstation; stored in the browser; changeable from the menu. The server validates it on every command.
2. **Job list**: unfinished jobs assigned to this workstation first, then others for its cell; search box; scan field that accepts a keyboard-wedge scanner (typed text + Enter selects the job; it never starts it in 3a).
3. **Job panel**: job number, product, operation, "35 of 40" progress, current state and big buttons: **Start** (not started or suspended), **Pause**, **Record quantity**, **Complete**, **Switch job** (active), **Resume** (paused). Switching to a job while another is current shows "Job A will be suspended" in the confirmation.
4. **Pause reason picker**: opens on Pause; lists only operator-selectable reasons; can be skipped and set once later; shows the chosen reason as fixed afterwards.
5. **Record quantity dialog**: tabs "Add units" and "Total so far", number pad; "+1" shortcut for single-unit jobs (P1).
6. **Complete dialog**: shows the total, offers a final quantity, asks for a reason below plan, and warns and asks for confirmation when the total would go above plan (the record-quantity dialog does the same).
7. **History tab**: events in plain words, including the quantity method and the value typed.

Throughout: the signed-in name is always visible (Decision 5); buttons disable while a command is in flight; state shown comes from server responses, not optimistic guesses; failed sends stay queued with their keys, with a banner ("Waiting to send 2 actions"); on `401`, queued actions are sent after login only if the same user signs in, otherwise discarded with a warning.

## 11. Test plan

| Layer | Cases | Slice |
|---|---|---|
| Engine | Every row of §6, allowed and rejected; quantity arithmetic (R3 example: ADDITIONAL 5 then CUMULATIVE 12 gives increments 5 and 7); short close with reason and over-production with confirmation; unverified pause classification; seeded random sequences (forward and backdated) keep invariants and replay to the same state; regression tests for review findings B1–B5; state contract: a minimal state gives the same result as the full state, and removing any required record is refused (D1) | 1 |
| Migrations | Apply forward on empty and on populated data; reverse where reversible; single-unit job with quantity 3 accepted after migration; trigger blocks planned-quantity change after an event and allows it before | 2 |
| Database permissions (extend `test_db_privileges.py`) | Runtime role: INSERT/UPDATE on projection tables allowed; UPDATE/DELETE on events still refused; cannot drop or disable the planned-quantity trigger; reporting role can read projections | 2 |
| Admin and loader | Planned quantity read-only in admin after start; `load_example_site` leaves started jobs' planned quantity unchanged; example pause reasons have the right classification and selectability | 2 |
| Services | Each command writes the expected events and projections; switch is atomic; derived keys; rollback on injected failure leaves no events | 3 |
| Concurrency (real separate connections) | Two different jobs started at one workstation at once: exactly one current session. One job started at two workstations: one success, one `job_active_elsewhere`. Same command raced twice: one set of events | 3 |
| Idempotency | Replay returns identical body; different body 409; another user's key 409; replayed switch does not suspend twice | 3, 4 |
| Projection rebuild | Generated scenarios: rebuilt `JobState`, `WorkstationState`, `ProductionSession`, `PauseInterval` equal the incrementally maintained rows; replay uses `sequence`, including commands whose events share a timestamp | 3 |
| Engine state loading | A service that loses a current session, a workstation row or a last-event time gets `engine_state_invalid`, never a silent start; a backdated queued command is rejected | 3 |
| API contract | Every endpoint: authentication, roles, CSRF, site checks, each error code in §8, response matches the OpenAPI schema, throttle | 4 |
| Smoke (Compose, through nginx, HTTP and HTTPS) | Create job → start → pause → reason → resume → quantity → switch → back → complete; history readable; restart keeps state | 4 |
| Frontend (Vitest + Testing Library) | Button states per job state; reason picker filtering; quantity dialog tabs; retry queue reuses keys; error codes mapped to messages; 401 handling | 5 |
| End to end (Playwright, recorded) | The operator flow by touch and with a simulated keyboard-wedge scan; duplicate tap does not duplicate events | 6 |
| Regression | All existing suites, secret scan, upgrade and arm64 jobs | every slice |

**Required tests by slice.** Every test area named in the Phase 3a authorisation, and the slices that cover it:

| Required test | Slices |
|---|---|
| Job creation permissions (`JOB_CREATION_ROLES`) | 3, 4 |
| Start; duplicate start | 1 (rules), 3, 4 |
| Pause and resume | 1, 3, 4 |
| Unverified pause classification | 1, 3 |
| Quantity recording | 1, 3, 4 |
| Duplicate quantity submissions (same idempotency key) | 3, 4, 6 |
| Job switching | 1, 3, 4 |
| Short close | 1, 3, 4 |
| Overproduction | 1, 3, 4 |
| Completion | 1, 3, 4 |
| Invalid transitions | 1, 3, 4 |
| Concurrent requests | 3 |
| Event immutability (engine values; database refuses UPDATE/DELETE) | 1, 2 |
| Projection rebuild | 1 (event replay), 3 |
| Database persistence | 2, 3, 4 (smoke test restart) |

## 12. Acceptance criteria

3a is done when all of these pass and are shown in the slice 6 report.

1. A supervisor creates a single-unit job without a quantity and it has planned quantity 1; a single-unit job with quantity 3 is accepted; a batch job without a quantity is rejected; every job has an assigned workstation; an operator cannot create jobs, and the allowed roles come from `JOB_CREATION_ROLES` (Decision 1, R1, R16, 3a-D5).
2. After a job's first production event its planned quantity cannot be changed through the API, the Django admin, the example-data loader or a direct UPDATE by the runtime database role (R16, Decision 1).
3. Without a scanner, an operator selects and starts a job by touch; a scan or typed job number followed by Enter selects the job and does not start it (R2).
4. Starting job B while job A is active or paused at the same workstation suspends A (still open) and starts B in one transaction; history shows both events (R14, Decision 4).
5. Two simultaneous starts at one workstation leave exactly one current session; a job cannot be current at two workstations (R14, Decision 4).
6. The reason picker shows only operator-selectable reasons; an operator submitting another reason gets 403; a pause without a reason stays `UNKNOWN_INTERRUPTION`; every pause records start, end, operator, reason as chosen and `classification_status = UNVERIFIED`; an operator can set a reason once, and a second attempt is rejected; a request that sets a classification is rejected (R12, Decision 3, 3a-D2, 3a-D3).
7. ADDITIONAL 5 then CUMULATIVE 12 gives total 12 with increments 5 and 7; a cumulative value below or equal to the total is rejected; each quantity event stores entry time, receipt time, method, entered value and context (R3, Decision 2).
8. Repeating any command with the same key creates no new events and returns the same body; the same key with a different body or user gets 409 (safeguard B).
9. Completion below plan needs a reason and is flagged short-closed; over-production is accepted only after a warning and explicit confirmation and is flagged; neither changes the planned quantity; completion with nothing processed and no final quantity is rejected; a completed job accepts no further commands (R16, 3a-D4).
10. Signing out, restarting the stack or crossing midnight does not change job or session state (R8, R13).
11. Rebuilding projections from events reproduces the same state (principle 1 in 09).
12. The runtime database role still cannot UPDATE, DELETE or TRUNCATE events (safeguard A).
13. Every event records the signed-in user as `recorded_by` and `actor_method = SESSION_LOGIN`; user or source fields in the request are rejected (Decision 5).
14. No OEE, ETA, learned target or time split appears in any screen or response (scope, Decision 4).
15. The complete flow runs through nginx in Compose by touch and with a keyboard-wedge scan, recorded as a walkthrough video; CI is green including the upgrade-from-2.1 and arm64 jobs.

## 13. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| Multi-event commands on top of the single-event `record_event` | Partial replays or duplicate child events | Whole command in one transaction; replay detected on the parent key only; derived keys deterministic; replay tests per multi-event command |
| Lock ordering mistakes | Deadlocks under load | One documented order (workstation state, then the job row, then job state, each set by id), matching the plan-lock trigger. A wider set rolls back and retries in that same order. A deadlock or lock timeout retries the whole transaction up to four times with the same idempotency key; exhaustion is a 503 and stores nothing. Concurrency tests use separate connections and check `pg_locks` for a waiter. Partial unique indexes are a backstop only |
| Projection drift from events | Wrong current state | Pure engine shared by services and projector; rebuild-equivalence and property tests |
| Replay in the wrong order (Phase 2 `rebuild_projections` sorted by `occurred_at`; events of one command share a timestamp) | Rebuilt state differs from live state | `sequence` is the replay order and `rebuild_projections` uses it ([09 §3.4](09-phase-3-design.md#34-event-ordering)). Same-timestamp ordering is covered by a test |
| `sequence` or a bigserial used as a reporting watermark | A late commit is skipped forever | Extraction stays on the `txid` watermark. A batch is ordered by `sequence` only after it is closed. Tested by the existing watermark tests |
| An upgraded job has events and a `NOT_STARTED` projection | The next command could start it as if it had never run | Slice 3 rebuilds service events before `decide`. Events without a session and `actor_method` (Phase 2 rows) cannot be rebuilt; the command is `projection_inconsistent` and stores nothing. `rebuild_projections` reports those rows as incompatible, does not count them as reconstructed, does not invent a session, and the management command exits non-zero. Those histories stay unprojected until a later migration can attach what the rows do not contain |
| `job_sequence` / `station_sequence` assigned with a gap or by a caller | A rebuild cannot check the per-job history | Unique indexes forbid duplicates. Slice 3 assigns the next value under the row lock. Slice 2 does not assign them |
| Engine given partial state by the service | Skipped switch or timestamp checks | Engine refuses incomplete state (`engine_state_invalid`). State rows always exist, so a missing row is that fault and not an idle workstation ([09 §3.3](09-phase-3-design.md#33-engine-state-contract)) |
| Planned quantity above `PRODUCTION_MAX_JOB_TOTAL` typed into the admin | Rejected later, at the first quantity command | The database requires ≥ 1. The ceiling is the engine's, applied in slice 3. The two settings cannot be a check constraint, because they are configuration |
| Wrong person recorded on a shared PC if someone does not sign out (Decision 5) | Misattributed actions | Signed-in name on every screen and in confirmations; site guidance to sign out; idle session length is configurable (`DJANGO_SESSION_COOKIE_AGE`, default 12 h, site-wide); badge/PIN extension points kept for later |
| Client clocks on queued commands | Misleading entry times | Server time unless queued; bounds in §8; receipt time always stored; late submissions flagged |
| Planned-quantity lock with no revision command until 3b (3a-D1) | An order change cannot be reflected in 3a | Temporary limitation, documented in the admin guide; complete short with a reason or create a follow-up job |
| No pause can be verified before a calendar exists (3a-D2) | Large amounts of unverified time once Availability is built | Stored as `UNVERIFIED` with full detail, so Phases 4/7 can verify it later; official Availability and OEE unavailable where classification is missing, never estimated |
| Offline retry queue edge cases | Stale or duplicate actions | Keys make retries safe; queue tied to the signed-in user; state refreshed after every 409 |
| New dependency (Playwright for the walkthrough, slice 6) | Supply-chain and CI time | Exact version pin; Playwright only in the Compose CI job; secret scan unchanged. Hypothesis was dropped in favour of seeded standard-library sequences |
| Raspberry Pi performance still untested | Slow screens on real hardware | Endpoints are single-row lookups with indexes; measure on a Pi before release if hardware is available |

## 14. Out of scope

Not built in 3a (milestone in brackets where planned):

- OEE, ETA, Target Learning and any metric beyond progress against plan (Phases 5–7).
- Downtime module, quality dispositions, scrap and rework recording (Phase 4).
- Calendars, shifts, shift attribution, uncertainty flags, provisional shift OEE (Phases 4 and 7; Decision 2).
- Team participation, join/leave, handover and the handover count prompt (3b).
- Planned-quantity revisions (3b; Decision 1, 3a-D1).
- Verifying pause classifications against a calendar (Phases 4/7; 3a-D2).
- Operators creating jobs (configurable later; 3a-D5).
- Supervisor corrections, voids and pause reason changes (3b; Decision 3, 3a-D3).
- Scan-to-start (3b).
- Recovery mode: interruption detection and reconciliation (3c).
- Parallel sessions, allocation policies or any time splitting (not scheduled; Decision 4).
- Badge, PIN and shared-workstation sessions (later; Decision 5).
- MQTT, sensors, ERP import, Power BI interface, full offline mode.

## 15. Phase 3a decisions

Decided with the authorisation on 2026-12-09; full text in [07 §4.7](07-manufacturing-requirements.md#47-phase-3a-decisions-approved-2026-12-09).

| Item | Decision |
|---|---|
| 3a-D1 Planned quantity (P2) | Locked once a job starts; authorised revisions in 3b. A temporary implementation limitation, not a change to R16 |
| 3a-D2 Planned pauses (P3) | Record reason, start and end, operator and `classification_status`; `UNVERIFIED` while no calendar exists; never treated as confirmed planned or unplanned; official Availability and OEE unavailable where classification is missing |
| 3a-D3 Pause corrections (P6) | Deferred to 3b; original events preserved |
| 3a-D4 Short close and over-production (U15) | Short close needs a reason, keeps the planned quantity and flags the job; over-production needs a warning and explicit confirmation, keeps the planned quantity and is flagged |
| 3a-D5 Job creation | Supervisors and administrators; not operators; configurable (`JOB_CREATION_ROLES`) |
| Operator-selectable default | Off until an administrator approves each reason (from Decision 3's "approved operator-selectable reasons") |
