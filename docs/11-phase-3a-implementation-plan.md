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

Each slice is one pull request against `main`, small enough to review on its own, with CI green, and approved and merged by the project owner before the next starts. Every slice leaves `main` releasable: until slice 5, the new API exists but the operator page is still the placeholder.

| # | Slice | Contents | Depends on | Done when | Status |
|---|---|---|---|---|---|
| 1 | **Production engine** | `backend/engines/production.py`, pure Python with no Django import: session and job state machine (§6) as `decide(state, command) → events or rejection`, and quantity arithmetic (additional/cumulative, totals), short close with a reason and over-production with confirmation (3a-D4), pause `classification_status` `UNVERIFIED` (3a-D2), planned quantity never changed (3a-D1). Property tests use seeded sequences from the standard library's `random` module instead of Hypothesis, so no dependency is added. | – | Table-driven tests cover every allowed and rejected transition; property tests show random command sequences never yield two current sessions per workstation or job, overlapping sessions, a negative or decreasing total, a changed planned quantity, or a pause without a session; replaying the events reproduces the state | Merged ([PR #6](https://github.com/Shamsham01/shoestring-oee/pull/6)); review follow-up (B1–B5, D1, engine state contract) in a separate corrective PR |
| 2 | **Schema and master data** | Migrations in §4; admin changes (pause reason fields, planned quantity read-only after start); single-unit default 1 on creation; event `sequence` and the projection columns the engine state contract needs ([09 §3.3](09-phase-3-design.md#33-engine-state-contract)); `rebuild_projections` replays by `sequence`; quantity limit settings; example pause reasons; `load_example_site` never changes a started job's planned quantity; `apply_db_privileges` covers new tables; permission tests extended | 1 (enum names) | Migrations apply on an empty database and on a populated Phase 2.1 database (CI `upgrade` job); runtime role can write projections, still cannot UPDATE/DELETE events, cannot change a started job's planned quantity or drop the trigger | Not started |
| 3 | **Command services and jobs projector** | `apps/jobs/services.py` (start with switch, pause, set pause reason, resume, suspend, record quantity, complete, create job), `JOB_CREATION_ROLES` setting (3a-D5), `Actor`, row locking, engine state loaded per [09 §3.3](09-phase-3-design.md#33-engine-state-contract) (an incomplete load is `engine_state_invalid`, HTTP 500), pause event UUIDs generated before `decide`, pause classification resolved from the reason code on the server, multi-event idempotency helper over `record_event`, jobs projector registered with `rebuild_projections` | 1, 2 | Service, concurrency, idempotency and rebuild-equivalence tests pass on PostgreSQL, including replay in `sequence` order and a service test showing a missed current session or a backdated command is rejected | Not started |
| 4 | **REST API** | Endpoints in §7 with serializers, role and site checks, `Idempotency-Key` handling, `Idempotent-Replayed` header, stable error codes (§8), per-user throttle on commands, OpenAPI schema; smoke test extended with a full API job flow through nginx | 3 | API contract tests pass; schema validates; Compose smoke test runs the flow end to end over HTTP and HTTPS | Not started |
| 5 | **Operator UI** | React screens in §10 replacing the operator placeholder; command client with per-action keys and a retry queue; plain-language history | 4 | Vitest + Testing Library tests pass; production build succeeds | Not started |
| 6 | **End-to-end, docs, release check** | Playwright walkthrough against the Compose stack (pinned version; run in the Compose CI job) with a recorded video; admin guide updated with generic examples: creating jobs, configuring products, workstations and pause reasons, how operators record quantities, how completion works (short close, over-production) and current limitations; `docs/12-phase-3a-implementation.md` report with real test results | 5 | All acceptance criteria (§12) demonstrated; CI green including `upgrade` and `arm64` | Not started |

## 4. Models and migrations

All in slice 2. Each migration is reversible except where noted, runs as the migrator role, and keeps existing data.

| App | Migration | Change |
|---|---|---|
| `jobs` | `0002_single_unit_default_quantity` | Drop check constraint `job_single_unit_quantity_is_one` (Decision 1). `planned_quantity ≥ 1` stays. Add `creation_key` (char 120, unique, nullable) for idempotent job creation, and `station` (nullable FK to `masterdata.Station`, protect on delete) for the assigned workstation; nullable so existing jobs survive the upgrade, required by the job creation API. |
| `jobs` | `0003_lock_planned_quantity` | `BEFORE UPDATE OF planned_quantity` trigger on `jobs_productionjob`: raises if the new value differs and any production event exists for the job. Owned by the migrator, so the runtime role cannot disable it (same pattern as the event guard). |
| `masterdata` | `0002_pause_reasons` | `ReasonCode.Kind` gains `PAUSE`. New fields `classification` (char, choices `PLANNED_NON_PRODUCTION`, `UNPLANNED_DOWNTIME`, `TEMPORARY_PAUSE`, `UNKNOWN_INTERRUPTION`; blank for other kinds) and `operator_selectable` (bool, default false). Check constraint: `kind = 'PAUSE'` if and only if `classification` is set. |
| `events` | `0003_session_id_and_sequence` | Nullable `session_id` (UUID) with index `(session_id, occurred_at)`. Adding a nullable column does not rewrite existing rows. `sequence` (`bigint NOT NULL UNIQUE`, default `nextval` of a new database sequence owned by the migrator; the runtime role gets `USAGE` on it): the recording order used for replay ([09 §3.3](09-phase-3-design.md#33-engine-state-contract)). Adding it numbers existing rows in physical order through the column default, so no UPDATE runs and the append-only trigger is untouched; Phase 2 rows carry no `session_id` and the jobs projector ignores them. `EventType` gains `SESSION_SUSPENDED` and `PAUSE_REASON_SET` (choices only; there is no database check on event type). |
| `jobs` | `0004_production_projections` | New tables below. |

**Projection tables** (written only by the jobs projector; emptied and rebuilt by `rebuild_projections` in `sequence` order). Together they hold every field of the engine state contract in [09 §3.3](09-phase-3-design.md#33-engine-state-contract), and every field is derived from events alone:

| Table | Fields | Constraints and indexes |
|---|---|---|
| `JobState` | `job` (PK, FK), `status` (`NOT_STARTED`, `IN_PROGRESS`, `SUSPENDED`, `COMPLETED`), `current_planned_quantity`, `processed_total`, `current_session` (FK, nullable), `first_started_at`, `completed_at`, `last_event` (FK), `last_event_at`, `short_closed`, `short_close_reason`, `over_produced` | `processed_total ≥ 0`; `current_session` set if and only if `status = 'IN_PROGRESS'`; `last_event_at` not null unless `NOT_STARTED` |
| `ProductionSession` | `id` (UUID, PK), `job`, `station`, `cell`, `state` (`ACTIVE`, `PAUSED`, `ENDED`), `started_at`, `ended_at`, `last_event` (FK), `last_event_at`, `end_reason` (`SUSPENDED_SWITCH`, `SUSPENDED_MANUAL`, `COMPLETED`), `started_by` | Partial unique `(station) WHERE state IN ('ACTIVE','PAUSED')` (Decision 4); partial unique `(job) WHERE state IN ('ACTIVE','PAUSED')` |
| `WorkstationState` | `station` (PK, FK), `current_session` (FK, nullable), `last_event` (FK), `last_event_at` | Unique `current_session` |
| `PauseInterval` | `id`, `session`, `pause_event` (FK), `started_at`, `ended_at`, `reason` (FK, nullable), `classification` (default `UNKNOWN_INTERRUPTION`), `reason_set_by`, `reason_set_at`, `classification_status` (only `UNVERIFIED` in 3a; 3a-D2) | Partial unique `(session) WHERE ended_at IS NULL` |

No changes to `masterdata_station` in 3a (no scan-to-start, no session limit).

**Upgrade safety.** The CI `upgrade` job is extended to start the merged Phase 2.1 commit, record jobs and events, upgrade to the slice, and check that data, ownership and grants survive. Index creation locks the event table briefly; at expected sizes (10,000 events ≈ 10 MB) this takes well under a second.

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
| `PAUSED` or `ACTIVE` | set pause reason (operator: once, while the session is current, on a pause with no reason) | unchanged | `PAUSE_REASON_SET` |
| `PAUSED` | resume | `ACTIVE` | `JOB_RESUMED` |
| `ACTIVE` or `PAUSED` | suspend | `ENDED` | `SESSION_SUSPENDED` |
| `ACTIVE` | record quantity | `ACTIVE` | `QUANTITY_RECORDED` |
| `ACTIVE` or `PAUSED` | complete | `ENDED` | `QUANTITY_RECORDED` (if a final quantity is given), `JOB_COMPLETED` |

Recording quantity while paused is rejected (`invalid_state`): resume first. Any quantity entry that takes the total above plan needs `confirm_over_production`. The pause's original events are never changed; the reason is set once and corrections come in 3b (3a-D3). Signing out, shift changes and restarts change nothing (R8, R13).

## 7. Endpoints

All under `/api/v1/`, session authentication with CSRF, Phase 2 error envelope, documented in the OpenAPI schema.

| Method and path | Role | Purpose |
|---|---|---|
| `GET /stations/` | operator+ | Workstations at the user's site |
| `GET /stations/{id}/` | operator+ | Workstation with its current session and unfinished jobs last worked there |
| `GET /jobs/?status=open&station=&cell=&search=` | operator+ | Unfinished jobs (assigned to a workstation with `station=`), filterable and paginated |
| `GET /jobs/lookup/?code=` | operator+ | Resolve a typed or scanned job number to one job |
| `GET /jobs/{id}/` | operator+ | Job with state, current session, open pause, progress |
| `GET /jobs/{id}/events/` | operator+ | Job history, newest first, paginated |
| `GET /reason-codes/?kind=PAUSE` | operator+ | Pause reasons the caller may choose (operators: operator-selectable only) |
| `POST /jobs/` | roles in `JOB_CREATION_ROLES` | Create a job (`job_number`, `product`, `operation`, `station`, `cell?`, `quantity_mode`, `planned_quantity?`, `external_reference?`); single-unit default 1; batch requires a quantity |
| `POST /production/start/` | operator+ | `{station, job, trigger}`; suspends the workstation's current session first if there is one |
| `POST /production/pause/` | operator+ | `{session}` |
| `POST /production/pause-reason/` | operator+ | `{session, pause_event, reason}` |
| `POST /production/resume/` | operator+ | `{session}` |
| `POST /production/suspend/` | operator+ | `{session}` |
| `POST /production/quantity/` | operator+ | `{session, method, value, context?, confirm_over_production?, occurred_at?}` |
| `POST /production/complete/` | operator+ | `{session, final_quantity?: {method, value}, short_close_reason?, confirm_over_production?, occurred_at?}` |

All `POST`s require `Idempotency-Key` (8–120 characters). Every command (except `POST /jobs/`) accepts an optional `occurred_at` for queued retries. Success: `201` with `{events, session, job}`; replay: `200` with the identical body and `Idempotent-Replayed: true`. Station settings and reason codes stay in the Django admin.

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
| Role not permitted, including job creation by a role not in `JOB_CREATION_ROLES` | `permission_denied` (403) |
| Engine state incomplete or contradictory (server fault; logged) | `engine_state_invalid` (500) |

## 9. Transaction and idempotency boundaries

**One command = one database transaction.** Inside `transaction.atomic()`:

1. **Replay check.** Look up the parent key. Same fingerprint: return the stored response (rebuilt from the stored events and current projections). Different fingerprint: 409. The fingerprint covers endpoint, body (minus `occurred_at` for replays of queued commands) and user.
2. **Locks**, always in this order to prevent deadlocks: the `Station` row, then the `ProductionJob` row(s) (by id ascending when a switch touches two jobs), using `SELECT … FOR UPDATE`. Session-addressed commands lock the session's station and job.
3. **Decide** with the pure engine against the state in [09 §3.3](09-phase-3-design.md#33-engine-state-contract), built from `JobState`, `WorkstationState`, `ProductionSession` and `PauseInterval` read under the locks, and the configured `QuantityLimits`.
4. **Append events** with `record_event`. The first event uses the request key; further events use derived keys `{key}:2`, `{key}:3` (a switch is `SESSION_SUSPENDED` then `JOB_STARTED`; a completion with a final quantity is `QUANTITY_RECORDED` then `JOB_COMPLETED`). The 120-character header limit keeps derived keys within the 128-character column.
5. **Project** each event with the jobs projector, in recording order.
6. **Commit.** Any error rolls back the whole command: no event without its projection, no projection without its events, and no partial switch.

The partial unique indexes are a backstop: if a bug skipped the lock, the database would still refuse a second current session at a workstation or for a job, and the command would fail cleanly.

**Job creation** is a master-data row, not an event. `POST /jobs/` stores its key in `creation_key`; a replay with the same body returns the existing job, a different body 409.

**Client side.** The browser generates one key per user action, stores it with the queued command before sending, and reuses it on every retry. Reads never carry keys.

## 10. Minimal operator UI

Replaces the operator placeholder page in the existing React app. Touch-first, large targets, no metrics beyond progress against plan.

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
| Lock ordering mistakes | Deadlocks under load | One documented order (station, then jobs by id); concurrency tests with timeouts; database partial unique indexes as backstop |
| Projection drift from events | Wrong current state | Pure engine shared by services and projector; rebuild-equivalence and property tests |
| Replay in the wrong order (Phase 2 `rebuild_projections` sorts by `occurred_at`; events of one command share a timestamp) | Rebuilt state differs from live state | Event `sequence` added in slice 2 and used by `rebuild_projections`; engine contract states recording order ([09 §3.3](09-phase-3-design.md#33-engine-state-contract)) |
| Engine given partial state by the service | Skipped switch or timestamp checks | Engine refuses incomplete state (`engine_state_invalid`); `WorkstationState` and `last_event_at` columns persist what it needs |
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
