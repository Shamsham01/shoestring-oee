# 04 – Data Architecture

Phase 1 deliverable. This is the logical model only. Physical schema and migrations are Phase 2, after approval.

## 0. Phase 2 status (read first)

Sections 1–6 are the **original Phase 1 proposal**, kept unchanged except for short "superseded" markers. The Phase 2 review approved the event-sourced design with changes. The **approved and implemented** rules are in sections 7–12, which take precedence wherever they disagree with sections 1–6.

| Topic | Original proposal | Approved (Phase 2) | Where |
|---|---|---|---|
| Event identity | `event_id` doubles as the client idempotency key | Server-generated UUID `id`, separate client `idempotency_key` plus request fingerprint | §8.1 |
| Receipt time | `recorded_at` | `received_at`, set by the database clock | §8.1 |
| Extraction watermark | `seq` bigserial | Inserting transaction id (`txid`) bounded by the snapshot `xmin`, plus an epoch | §9 |
| Counts | Total = good + scrap + rework | Processed count plus disjoint quality dispositions | §7 |
| PPT without a shift calendar | Fall back to active-job time (flagged) | **Not allowed.** Availability and OEE are unavailable without a calendar or approved schedule | §11 |
| Rework as good | Configurable `rework_counts_as_good` | First-pass good excludes rework; final accepted includes reworked-and-accepted. Both reported. | §7, §11 |
| Observation trigger | Every segment end creates an observation | Observations need confirmed quantity; a segment end alone does not create one | §10 |
| Reporting consumers | Grafana and Power BI | Power BI and versioned APIs; Grafana optional and not deployed | 02 §0 |

Implemented in Phase 2: master data, production jobs, the event store with idempotency, immutability trigger and projection registry, the watermark mechanism and the pure-Python quantity model. Not implemented in Phase 2: the event ingest API, projections, a calendar, standards, observations, OEE, reporting views and the export API.

M8 chooses the versioned API as the reporting contract. `GET /api/v1/export/` returns the Home and trend reads from `engines.oee` (`OEE_V1`) and the watermark event extract. A `reporting` schema is not created. Power BI reads that extract. See [16](16-power-bi.md).

Phase 3a added the production command API and the job, session and pause projections. A manual interruption is that pause (`jobs_pauseinterval`): one row per `JOB_PAUSED`, closed by resume, by suspending the session, or by completing it. The row is rebuilt from the events. It is not a second event and not a second table. The read API separates production elapsed time, recorded interruption time and net productive time. Scheduled non-production is 0 until a calendar can confirm a planned reason. Choosing a planned reason does not remove the time. Official Availability and OEE are not calculated.

Phase 3c records quality dispositions of units already processed. `job_quality` is one projection row per job (processed total and the five disposition counts). It is rebuilt from events and is not a second production count. A quality event has no production session, so it does not change production time and does not make a workstation look as if it has unfolded production history. The operator Quality tab and the supervisor quality summary are implemented. Calendars, participation intervals, a timed rework marker, cycle-time observations, and manually approved standard versions are implemented. An observation is derived when processed quantity is confirmed. It does not resolve to a standard. Still not implemented, and planned in [15](15-remaining-development-roadmap.md): sensor or MQTT downtime, a quality correction command, serial tracking, and standard resolution. Official OEE is `engines.oee` (`OEE_V1`). The export is the versioned API in [16](16-power-bi.md).

Catalogue import (M2a) adds `Product.description` and one `catalogue_catalogueimport` audit row per attempt. `Product.code` stays the item number and stays unique per site. The job number stays a separate identifier on `ProductionJob`. The import updates description, commercial family, and the active flag. It does not change `product_id` on events or jobs, and it does not rewrite a historical calculation when a product's family changes. A future cycle-time standard has to use the family in force at `occurred_at`, not the product's current family. `Product.family` stays optional. A commercial family is not a Target Learning group, and a product without a family can still have an item-specific standard later. `apps.catalogue.rules.suggested_family` is the only place a future administrator-approved item-code rule would be read. It returns nothing, and the import does not call it. `GET /api/v1/products/item/?code=` returns the product and its unfinished jobs for a later milestone. It does not start, merge, or cancel jobs, and the operator screen still scans job numbers only.

M3a adds `ProductionOrder` and a nullable `ProductionJob.order`. An order has a stable UUID, an order number unique at the site, one product, an original planned quantity, a current planned quantity, status `OPEN`, a source of `MANUAL` or `SYSTEM`, the creator, and optional external reference, due date, and priority. One order can have many jobs. Each job keeps its own id, product, operation, workstation, original plan, current plan, processed quantity, and event history. Jobs that already exist stay with a null order. No order is inserted for them, and the link cannot be changed after the job is created. The original quantities are not updated. An order revision is an append-only `ProductionOrderRevision` row. A job revision is a `PLAN_REVISED` event whose payload holds the new plan, the previous plan, the reason, and the user; the event's quantity columns stay empty, so it is not a production count. `JobState.current_planned_quantity` follows the latest of those events, or the original column when there is none. Nothing in this change rewrites an existing event. Split, transfer, merge, and automatic close are not stored. The nullable link is what a later split of remaining plan would add another job to.

## 1. Data ownership and authoritative sources

All production data is stored on site, in the site's PostgreSQL instance, in Docker volumes on site hardware. No cloud service is needed to write, read or report.

| Data | Authoritative source | Written by | Upstream equivalent today |
|---|---|---|---|
| Master data (site, cells, equipment, products, families, operations, reason codes, identifiers) | `masterdata` tables | Admin UI / Django admin / bulk import | Job Tracking identity SQLite; Downtime machines/reasons SQLite; Scrap reasons SQLite |
| Shift calendar, planned breaks | `calendar` tables | Admin | none |
| Everything that happened (job, downtime, quality, standard lifecycle) | **`production_event`** (append-only) | REST ingest, MQTT ingest | Spread across Job Tracking SQLite, Downtime SQLite and Scrap InfluxDB |
| Current job state, downtime intervals, quality totals | Projection tables (derived; rebuildable from events) | `production-core` in the same transaction as the event | Downtime `State`, Job Tracking `State` |
| Cycle-time observations | `cycle_time_observation` (derived; rebuildable) | Standards app on segment close | none |
| Approved standards (versioned) | `cycle_time_standard` | Approval workflow only | none |
| OEE daily and shift aggregates | `oee_period` (derived cache; recomputable) | Scheduled job | none |
| Reporting datasets | `reporting.*` views | Migrations | none |

Rule: **events are the record and everything else is derived.** Derived tables can be truncated and rebuilt by a management command (`rebuild_projections --from <date>`), which is also how corrections propagate.

## 2. Unified data model (logical)

```
Site 1─* Department 1─* AssemblyCell 1─* Equipment
                         AssemblyCell *─* Operation   (CellOperation: allowed ops, default)
ProductFamily 1─* Product
Product *─* Identifier (barcode/RFID) ; IdentifierPattern (regex → entity)
ReasonCode (kind: DOWNTIME|SCRAP|REWORK, category, considered_downtime, planned)
ReasonCode *─* AssemblyCell / Operation (optional scoping, like upstream MachineReasonMap)
ShiftPattern 1─* ShiftCalendar entries (shift instances, planned breaks, non-working days)

ProductionJob (job_number, product, operation, cell?, planned_qty, batch|single, status)
   1─* ProductionEvent (append-only)
   1─* JobSegment        (projection: productive runs between start/pause/resume/complete)
   1─* DowntimeInterval  (projection, ported from Downtime State)
   1─* QualityRecord     (projection of SCRAP/REWORK events)
   1─* CycleTimeObservation
CycleTimeStandard (scope: product|family|none × operation × cell, version, status, value, stats)
TargetLearningConfiguration (global default + optional per cell/operation/family override)
OeePeriod (cell × period[shift|day] × computed metrics × data-quality flags)
```

Entity notes:

- **AssemblyCell** replaces the upstream Downtime `Machine` and Job Tracking "location". **Equipment** is optional (one cell can have several sensored machines). If equipment is used, downtime attaches to equipment and rolls up to the cell.
- **Product** must stay lightweight. Sites may have tens of thousands of products, so bulk CSV/Excel import (ported from `identity_manager` upload) and auto-create from an `IdentifierPattern` (for example, job barcode `J12345-P998877` → job + product) are first-class. No per-product target is required.
- **ProductionJob** supports single-unit (planned_qty = 1, or serial-tracked) and batch jobs. A job runs one operation on one cell at a time. Multi-operation routings are modelled as one job per operation, linked by `parent_job`/`order_ref`.
- All primary keys are **UUIDs** (stable across export/import and multi-Pi futures). Human codes (`code`, `job_number`) are unique per site.
- All timestamps are `timestamptz` in UTC. The site time zone (config) is used only for shift boundaries and display.

## 3. Production event model

### 3.1 Event record

| Field | Type | Purpose |
|---|---|---|
| `event_id` | UUID PK | Client-generated idempotency key (UI) or deterministic hash (sensors). *Superseded: §8.1 separates `id` and `idempotency_key`.* |
| `seq` | bigserial, unique | Monotonic insertion order; **incremental extraction watermark**. *Superseded: unsafe, because insertion order is not commit order. See §9.* |
| `event_type` | enum | See 3.2 |
| `occurred_at` | timestamptz | When it happened (device or sensor clock) |
| `recorded_at` | timestamptz | Server receipt time (authoritative for UI-originated events) |
| `job_id`, `product_id`, `cell_id`, `operation_id`, `equipment_id` | FK, nullable per type | Context denormalised at record time (immutable history even if the job is later edited) |
| `quantity` | integer, nullable | Good / scrap / rework / completed quantity |
| `reason_code_id` | FK, nullable | Downtime / scrap / rework reason |
| `standard_id`, `standard_version` | nullable | Standard lifecycle events |
| `source` | enum `operator_ui`, `supervisor_ui`, `sensor`, `scanner`, `api`, `system` | |
| `station_id`, `user_id` | nullable | Audit: who and where |
| `supersedes_event_id` | FK self, nullable | Correction: this event replaces or voids an earlier one |
| `is_void` | bool | Voiding event (with `supersedes`) |
| `payload` | jsonb | Type-specific extras (comment, serial numbers, raw barcode) |
| `schema_version` | smallint | Payload evolution |

There are no updates and no deletes on `production_event`. This is enforced in the application layer, and also by a database trigger that rejects UPDATE and DELETE. A trigger is used rather than role grants because upstream `django_relational_db` runs `migrate` with the same credentials as the app. This differs deliberately from upstream Downtime's edit and delete endpoints, whose behaviour is preserved by issuing correction events and rebuilding the affected projection.

### 3.2 Event types

Job: `JOB_CREATED`, `JOB_STARTED`, `JOB_PAUSED`, `JOB_RESUMED`, `QUANTITY_RECORDED` (incremental good output), `JOB_COMPLETED`, `JOB_CANCELLED`.
Downtime: `DOWNTIME_STARTED`, `DOWNTIME_ENDED`, `DOWNTIME_REASON_SET` (reasons are often assigned after the stop, as in upstream `set_reason`).
Quality: `SCRAP_RECORDED`, `REWORK_RECORDED`.
Standards: `STANDARD_PROPOSED`, `STANDARD_APPROVED`, `STANDARD_REVISED`, `STANDARD_RETIRED`.
Corrections: `EVENT_CORRECTED`, `EVENT_VOIDED` (or `supersedes_event_id` on a same-type event).

### 3.3 Duplicate prevention

1. `event_id` primary key: retries with the same UUID return the stored result (HTTP 200 with the original), never a second row.
2. Sensor events use `event_id = uuid5(namespace, equipment|occurred_at|state)`. Retained or redelivered MQTT messages collapse.
3. State-transition validation in the projection (for example, `JOB_STARTED` on an already running job is rejected; repeated `DOWNTIME_STARTED` is absorbed, as upstream Downtime does).
4. A unique partial index guarantees at most one open job segment per job and one open downtime interval per cell or equipment.

### 3.4 Upstream mapping

| Upstream record | Becomes |
|---|---|
| Downtime `StatusEvent(running=False)` / `(running=True)` | `DOWNTIME_STARTED` / `DOWNTIME_ENDED` |
| Downtime `State` | `DowntimeInterval` projection (same linked-interval algorithm) |
| Downtime `State.reason` via `set_reason` | `DOWNTIME_REASON_SET` |
| Scrap MQTT `single/<outcome>` | `SCRAP_RECORDED` or `REWORK_RECORDED`, quantity 1 |
| Scrap MQTT `batch` results | one event per reason with quantity; pass count → `QUANTITY_RECORDED` |
| Job Tracking `ProductionEvent` (item produced at location) | `QUANTITY_RECORDED` / `JOB_COMPLETED` |
| Job Tracking `TransferEvent` | not used in v1 |

## 4. Calculation rules (to be confirmed in Phase 2, implemented in Phases 5–7)

> *Partly superseded.* The PPT fallback in 4.1 and the count definitions in 4.2 were not approved. See §7 (quantities) and §11 (OEE principles).

### 4.1 Time definitions

- **Planned Production Time (PPT)** = shift time in the period − planned breaks − planned stops (downtime with a reason flagged `planned=true`, for example changeover if the site chooses, or meetings) − non-production days. If no shift calendar exists for a cell, PPT falls back to "time with an active job" and the result is flagged `ppt_basis=job_time`.
- **Operating Time** = PPT − unplanned downtime (intervals whose reason has `considered_downtime=true` and is not planned; intervals with no reason yet count as unplanned and are flagged `unassigned_downtime`).
- **Productive time for a job segment** = segment duration − overlapping downtime − overlapping planned breaks.

### 4.2 Counts

- **Total Count** = good + scrap + rework, for parts first produced in the period.
- **Good Count** = Total − scrap − rework. Rework counts as not-good-first-time (standard OEE First Pass Yield). This is configurable (`rework_counts_as_good: false` by default), and the choice is shown on dashboards.
- **Batch jobs:** quantities come from `QUANTITY_RECORDED` and `JOB_COMPLETED`. Partial counts are allowed at pause.

### 4.3 Performance with mixed products

Ideal Production Time = Σ over observations of (total count × approved standard cycle time effective at `occurred_at`, resolved via the hierarchy: product+op+cell, family+op+cell, op+cell). Performance = Ideal / Operating Time.

- If **any** production in the period lacks an approved standard, Performance and OEE are reported as **not available** (`NULL`) with `performance_coverage = covered_count / total_count`. An optional supervisor setting may show "Performance (partial, 87% coverage)", but the system never shows an invented OEE figure.
- Availability and Quality are always computed when their inputs exist.
- Each `OeePeriod` row stores which standard versions were used, so history can be reproduced after a standard is revised.

### 4.4 Target learning

Observations are valid when: quantity > 0; productive time > 0; the segment is not flagged by the operator as abnormal; there is no unassigned downtime above a configurable fraction; and the value is within outlier bounds (configurable IQR × k, or median ± MAD). Configuration parameters: `min_observations` (default 10), `rolling_sample_size` (20), `window_days`, `statistic` (median by default because of robustness; mean selectable), `outlier_method`, `min_quantity_per_observation`, and `max_cv_for_proposal`. States: NO_STANDARD, LEARNING, READY_FOR_REVIEW, STANDARD_APPROVED, and REVIEW_REQUIRED (when the rolling value drifts beyond a threshold from the approved standard for N observations). Learning keys follow the hierarchy, and observations feed product, family and op+cell keys at once, so that a family-level standard can be proposed without creating thousands of item standards. Only supervisor approval creates a `CycleTimeStandard` version.

### 4.5 ETA

Remaining quantity × (approved standard, or rolling observed with a `provisional` label during learning, or recent run rate if neither exists, labelled `low_confidence`) = productive time remaining. Projecting that onto the shift calendar (skipping breaks and non-working time) gives the clock-time completion estimate. Both values are returned.

## 5. Backup, restore, retention and recovery

- **Backup:** a nightly `pg_dump --format=custom` to a `backup` volume, rotated (default 14 daily + 8 weekly), with an optional copy to a USB disk or NAS path configured by the site. The site config file and generated secrets are backed up with it. Logical dumps are architecture-independent, so a Pi backup restores onto x86.
- **Restore:** a documented `restore.sh <file>` script: stop core, `pg_restore --clean`, start core (migrations run), then `rebuild_projections` if requested. A restore test is part of Phase 11 acceptance.
- **Power interruption:** PostgreSQL WAL crash recovery; containers restart (`unless-stopped`). Open jobs and downtime remain open, and on boot a `SYSTEM` event marks a suspected outage gap (flagged for supervisor review, not auto-classified). SSD storage is strongly recommended.
- **Retention:** events are kept indefinitely by default (small: about 1 KB per event; 2,000 events per day is under 1 GB per year). An optional retention policy archives events older than N years to CSV/Parquet and deletes them only after an export is confirmed. Derived tables follow the events.
- **Export:** every reporting dataset is available as CSV via REST and by `manage.py export --dataset X --since …` for USB transfer.
- **Schema documentation:** generated table and view docs live in `docs/` alongside each schema change, and reporting views carry `COMMENT ON` descriptions.

## 6. Power BI and reporting connectivity

> **Superseded by M8.** The supported extract is the versioned API in [16](16-power-bi.md), not the `reporting` schema described below. OEE stays in `engines.oee`. The database port stays unpublished. The tables in §6.1 are the Phase 1 proposal and are not created.

Power BI cannot run on the Pi, and it must not be a dependency. The application works fully when Power BI is unavailable.

| Method | How | When to use | Notes |
|---|---|---|---|
| **Direct PostgreSQL** | Power BI Desktop → PostgreSQL connector → `host:5432`, database `shoestring_oee`, user `reporting_ro`, schema `reporting` | Analysts on the same LAN | Port 5432 is exposed only when enabled in config. Import or DirectQuery. TLS optional (self-signed). |
| **On-premises data gateway** | Gateway installed on a site Windows PC that can reach the Pi; Power BI Service schedules refreshes through it | Published reports with scheduled refresh | The gateway cannot run on ARM Linux. Needs outbound internet from the gateway PC only. |
| **REST API** | `GET /api/v1/export/<dataset>?since_seq=…&format=json` with a reporting token; Power BI "Web" connector | No direct DB access allowed by IT; or DLMS tools | Paginated, `next_since_seq` returned, for incremental refresh |
| **Scheduled export** | Nightly CSV per dataset to a share or USB (`export` management command) | Air-gapped sites; Excel users | File names include date and dataset version |

**Incremental extraction** (*superseded by §9: the watermark is a transaction-id token, not `seq`*): event-derived datasets expose `seq` (monotonic) and `recorded_at`. Corrections appear as new rows with `supersedes_event_id`, so incremental loads are append-only and consumers apply voids. Aggregated datasets (`OEE_*`) expose `computed_at` and are fully refreshed per period (small).

### 6.1 Reporting datasets (`reporting` schema views, versioned `v1`)

| View | Grain | Key columns |
|---|---|---|
| `production_jobs_v1` | job | job_id, job_number, product_id/code, family_id, operation_id, cell_id, planned_qty, good_qty, scrap_qty, rework_qty, status, started_at, completed_at, productive_seconds, standard_version_used |
| `production_events_v1` | event | seq, event_id, event_type, occurred_at, recorded_at, job/product/cell/operation ids, quantity, reason_code, source, station, user, supersedes_event_id, is_void |
| `downtime_v1` | interval | interval_id, cell_id, equipment_id, job_id, start, end, duration_s, reason_code, category, planned, considered_downtime, source, data_quality |
| `quality_v1` | quality event | event_id, job_id, product_id, cell_id, operation_id, kind (scrap/rework), reason_code, quantity, occurred_at |
| `cycle_time_observations_v1` | observation | observation_id, job_id, product/family/operation/cell ids, productive_seconds, quantity, cycle_time_s, is_valid, exclusion_reason, standard_key |
| `approved_standards_v1` | standard version | standard_id, version, scope_level (product/family/operation), key ids, cycle_time_s, sample_size, cv, approved_by, approved_at, effective_from, effective_to |
| `oee_daily_v1`, `oee_shift_v1` | cell × day / shift | ppt_s, operating_s, ideal_s, total, good, availability, performance, quality, oee, performance_coverage, ppt_basis, data_quality_flags, standard_versions, computed_at |

Every view includes stable UUIDs plus human codes, UTC timestamps (with a site-local date and shift column for slicing), and explicit data-quality indicators.

---

# Phase 2: approved and implemented rules

## 7. Production quantity model

**Principle: a unit is counted once, when it is processed. Quality outcomes classify units that were already counted; they are never extra production.** This replaces "Total = Good + Scrap + Rework" (4.2), which double-counts a unit that is reworked and then accepted.

```
processed (independent production count)
  ├── first-pass good ───────────────────────────────┐
  ├── rework required ──┬── reworked and accepted ───┴──► final accepted
  │                     ├── rework scrapped ─────────┐
  │                     └── (rework outcome pending) │
  ├── first-pass scrap ──────────────────────────────┴──► scrapped
  └── (awaiting first disposition)
```

| Quantity | Kind | Definition | Recorded as (`quantity_category`) |
|---|---|---|---|
| Total processed | **Independent production count** | Units that completed this job's operation for the first time | `PROCESSED` |
| First-pass good | Quality disposition of processed units | Accepted first time, without rework | `FIRST_PASS_GOOD` |
| Rework required | Quality disposition of processed units | Failed first inspection but recoverable | `REWORK_REQUIRED` |
| Reworked and accepted | Disposition of rework-required units | Accepted after rework | `REWORK_ACCEPTED` |
| Scrapped | Derived | First-pass scrap + rework scrap | `FIRST_PASS_SCRAP`, `REWORK_SCRAP` |
| Final accepted | Derived | First-pass good + reworked and accepted | (not recorded directly) |

Identities, which the pure-Python engine (`backend/engines/quantities.py`) enforces and tests:

- processed = first-pass good + rework required + first-pass scrap + awaiting first disposition
- rework required = reworked and accepted + rework scrap + rework outcome pending
- final accepted = first-pass good + reworked and accepted ≤ processed
- first-pass yield (FPY) = first-pass good ÷ processed; final yield = final accepted ÷ processed

Rework never increases processed, and a reworked unit never appears in first-pass good. A quality command rejects a disposition that would exceed the units still unclassified, or a rework outcome that would exceed rework still required, and stores nothing. The pure summary still flags those shapes and withholds the rates when a filtered window does not balance, because a report must not show a confident FPY from inconsistent counts. Units with no disposition stay unclassified. They are not treated as good.

The stored category names are the ones in the table. First-pass accepted on the API is `FIRST_PASS_GOOD`. Scrap on the API is first-pass scrap plus rework scrap. Unclassified and unresolved rework are remainders, not events. There is no in-progress event: those units stay in rework required until they are accepted or scrapped, so the original rework event is kept and the unit is not counted twice.

A quality event is `FIRST_PASS_ACCEPTED`, `REWORK_RECORDED` or `SCRAP_RECORDED`. It carries the job, workstation, quantity, category, reason, operator, server timestamp and idempotency key. It does not carry a production session or a job or station sequence. Recording it does not change the production clock. Rework duration is not invented. A later event can mark a rework interval without adding processed quantity. A wrong quality event cannot be edited or deleted. A correction command (`EVENT_CORRECTED` / `EVENT_VOIDED` for quality) is not built yet.

How the model covers the required cases:

- **Single-unit jobs** (`quantity_mode=SINGLE_UNIT`, planned quantity fixed at 1 by a check constraint): processed is 0 or 1, followed by one disposition.
- **Batch jobs and partial recording:** any number of quantity events per job; totals are sums per category. Processed can be recorded before quality is known; the difference shows as "awaiting disposition".
- **Multiple production segments:** each quantity event carries its own `occurred_at` and cell, so quantities belong to the segment and shift in which they were recorded.
- **Corrections:** a wrong quantity is fixed by an `EVENT_CORRECTED` event that supersedes it (or `EVENT_VOIDED`); projections ignore superseded events.

## 8. Production event model (as implemented)

### 8.1 Identity and time

| Field | Meaning |
|---|---|
| `id` (UUID) | The event identifier, generated by the server. Stable for export and de-duplication. |
| `idempotency_key` (unique, ≤128 chars) | Chosen by the client per command; a retried command reuses it. Sensors will derive it deterministically from (equipment, time, state). |
| `request_fingerprint` | SHA-256 of the canonical command fields; detects a key being reused for a different command. |
| `occurred_at` | When it happened on the shop floor (device or sensor clock), timezone-aware. |
| `received_at` | When the server stored it, from the **database** clock (`DEFAULT now()`). |
| `source` | `OPERATOR_UI`, `SUPERVISOR_UI`, `SENSOR`, `SCANNER`, `API`, `SYSTEM`. |
| `txid` | Inserting transaction id, set by trigger, used only by the watermark (§9). |
| `site`, `station`, `recorded_by`, `job`, `product`, `operation`, `cell`, `reason` | Context captured at record time (immutable even if the job is edited later). |
| `quantity`, `quantity_category` | Both present (quantity ≥ 1) or both absent; enforced by a check constraint. |
| `supersedes` | The earlier event a correction replaces; required for `EVENT_CORRECTED` and `EVENT_VOIDED`. |
| `payload`, `schema_version` | Type-specific extras and their version. |

### 8.2 Idempotency under concurrency

`record_event()` (`apps/events/services.py`) inserts inside a savepoint. Two concurrent requests with the same key race on the unique index. PostgreSQL makes the second insert wait until the first transaction finishes. If the first commits, the second gets a unique violation on exactly that constraint, and the service returns the stored event when the fingerprints match, or raises `IdempotencyConflict` (HTTP 409) when the key was reused for a different command. If the first rolls back, the second insert simply succeeds. This is tested with real concurrent connections against PostgreSQL.

### 8.3 Immutability and the privileged maintenance path

A trigger on `events_productionevent` rejects `UPDATE`, `DELETE` and `TRUNCATE` with an integrity error. Schema migrations (`ALTER TABLE`, indexes) are unaffected because they are not row operations.

Legitimate maintenance (a data migration that must rewrite events, an approved retention purge, the post-restore re-stamp in §9) uses `apps.events.maintenance.event_maintenance()`. It opens a transaction and sets the transaction-local flag `shoestring_oee.allow_event_maintenance = on`, which is switched off again when the block exits. Procedure: take a backup first, run the change from a reviewed data migration or management command (never ad hoc SQL), and record the reason in the PR or change log.

The flag is a **safety interlock against accidental mutation, not a security boundary**: any database role that can connect could set it. Since Phase 2.1 the boundary is privileges: the application runs as a role that has only `SELECT` and `INSERT` on the event table and does not own it, so it cannot update, delete, truncate or disable the trigger even with the flag set. Maintenance runs as the owner (migrator) role. See [10 §1](10-phase-2-1-security.md#1-postgresql-least-privilege-access).

### 8.4 Transactions and projections

Projectors register in `apps/events/projections.py` and run inside the same transaction as the event insert, so current state and history cannot disagree: if a projector fails, the event is rolled back too. Projections hold nothing that is not in the event store. `manage.py rebuild_projections` resets every projector and replays all events ordered by (`occurred_at`, `received_at`, `id`) in one transaction. Phase 2 provides the mechanism and tests it with a test projector; the first real projector (job state) is Phase 3.

## 9. Reporting watermark (replaces the `seq` bigserial)

**Problem.** Sequence values (and `received_at`) are assigned at insert time, but rows become visible at commit time. If transaction A inserts `seq=101`, transaction B inserts `seq=102` and commits first, an export that reads `102` and stores "last seen = 102" will never see 101. That is a silent, permanent gap.

**Mechanism** (`apps/reporting/watermark.py`):

1. A `BEFORE INSERT` trigger stores the inserting transaction id: `txid = pg_current_xact_id()` (64-bit, does not wrap around).
2. An extraction reads `xmin = pg_snapshot_xmin(pg_current_snapshot())`. Every transaction with an id below `xmin` has finished (committed or aborted), so no new rows can ever appear with `txid < xmin`.
3. The extraction returns rows with `previous_xmin ≤ txid < current_xmin` and hands back `current_xmin` as the next token. Rows from transactions still in flight have `txid ≥ xmin` and are picked up by a later extraction: **late commits are delayed, never skipped.**
4. The token is `"<epoch>:<xmin>"`. The epoch combines the cluster's `system_identifier` with a stored generation (`WatermarkGeneration`). A token from another cluster or from before a restore raises `WatermarkEpochChanged`, and the consumer must reload fully, de-duplicating by event `id`.

**Restore.** `pg_restore` creates triggers after loading data, so restored rows keep their old transaction ids, which may be ahead of the new cluster's counter and therefore invisible. `scripts/restore.sh` runs `manage.py restamp_event_txids`, which (under the maintenance path) re-stamps every event with the restore transaction's id and rotates the generation. Both behaviours are covered by tests, and the round trip was run against the Compose stack.

**Consumer rules.** Upsert by `id`. Batches are ordered by `txid`, not `occurred_at`, so a late-arriving event can have an old `occurred_at`; consumers recompute any aggregate period it touches. Corrections arrive as new rows with `supersedes`.

**Limits.** A long-running or idle-in-transaction session holds `xmin` back and delays (but does not break) extraction. `pg_control_system()` is executable by ordinary roles on PostgreSQL 17 (verified in Phase 2.1 with the restricted application role); if a future PostgreSQL release restricts it, the application role will need an explicit `GRANT EXECUTE`. The public extract is `GET /api/v1/export/events/` and `manage.py export --dataset events`. Both call this watermark. See [16](16-power-bi.md).

## 10. Cycle-time observation design (capture implemented; resolution not implemented)

A processed quantity confirmation writes `CycleTimeObservation` rows through `apps.standards`. `engines.learning` holds the arithmetic and has no function that resolves a standard. A pause, a suspension, or a completed session with no new quantity does not write one. Official OEE and Performance are not calculated from these rows.

**Definitions.**

- A **segment** is one continuous productive run of a job at a cell, opened by `JOB_STARTED` or `JOB_RESUMED` and closed by `JOB_PAUSED` or `JOB_COMPLETED`.
- **Productive time** of a segment is its duration minus overlapping downtime intervals (planned or unplanned) minus planned breaks and non-working time from the calendar.
- A **cycle-time observation** links: confirmed processed quantity, the productive time attributed to that quantity, product, operation, cell, job, the segments it spans, the number of operators logged on, and data-quality flags. The remaining roadmap proposes also storing the workstation when one was used, and it leaves standard resolution off until a rule R15 amendment is approved ([15 §9](15-remaining-development-roadmap.md#proposed-amendment-to-rule-r15)). This section's design is otherwise unchanged.

**Generation rule.** A segment ending does **not** create an observation. An observation is created when processed quantity is confirmed (a `PROCESSED` quantity event, or `JOB_COMPLETED` carrying a quantity). Each job keeps one **accumulation window** of productive time since its previous observation (or since the job started). Confirming quantity closes the window into an observation, and a new window starts. Every productive second therefore belongs to exactly one window, so **time is never counted twice**, and partial quantities split time without losing any. Cycle time per unit = attributed productive time ÷ processed quantity. Quality is handled by the quality factor, not by inflating cycle time.

| Scenario | Behaviour |
|---|---|
| Single-unit job | One observation when the unit is recorded as processed; time = sum of the job's productive segments. |
| Batch job | One observation per partial-quantity record (time since the previous record), or one at completion if only a final count is given. Total time and quantity are conserved either way. |
| Job spanning shifts | Segments may be left open across a shift end; non-working time from the calendar is excluded. Without a calendar, the observation is flagged `no_calendar_exclusion`. |
| Paused job | Paused time is not productive. A pause without a quantity carries the window forward; a pause with a quantity creates an observation. |
| Job with downtime | Overlapping downtime is subtracted. Downtime with no reason yet is still subtracted, and the observation is flagged `unassigned_downtime`. |
| Job with rework | Rework does not add processed units. Time spent on rework segments is excluded from learning by default (flag `contains_rework_time`); see unresolved rule U5. |
| Multiple operators | Cycle time is cell time, not labour time; several operators do not multiply time. The operator count is stored as context; see U10. |
| Completed with zero output | No observation. Productive time is kept as `unattributed_productive_time` for reporting. |

Observations are always stored. Learning uses only those without exclusion flags (abnormal-segment marker, unassigned downtime above a threshold, outlier, quantity below a minimum, rework time, concurrent jobs at the cell). The Target Learning Engine is not part of Phase 2.

## 11. OEE calculation principles (approved)

The engine is `engines/oee.py`. It reads planned time from the calendar read model and approved standard versions. It does not store `oee_period` rows. A missing input is not-available, with a reason, and is not replaced with 0 or 1. Unverified pauses do not reduce operating time. Their minutes are reported separately.

- **Availability** = operating time ÷ planned production time (PPT). PPT comes only from a shift calendar or an approved production schedule, minus planned breaks and planned stops (reason codes with `is_planned_stop`). Active-job time is **never** substituted. Without a calendar or schedule, availability and OEE are reported as *unavailable* (reason `no_planned_production_time`); production tracking still works.
- **Performance** = ideal time ÷ operating time, where ideal time = Σ processed quantity × the approved cycle-time standard effective at the time of production. A missing standard is **never** treated as 100%: performance is unavailable for that scope, or shown as explicitly partial with its coverage percentage.
- **Quality** distinguishes first-pass good, rework and scrap using §7. Reworked units are not double-counted. Proposed default for the OEE quality factor is FPY, with final yield reported alongside (rule U4).
- **Standards** are versioned with effective-from and effective-to dates and keep their history. Each stored OEE result records the standard versions it used, so historical OEE is reproducible after a revision.
- **OEE** = availability × performance × quality, published only when all three are available.

## 12. Unresolved manufacturing rules

> **Superseded.** The 16 approved manufacturing rules in [07](07-manufacturing-requirements.md) answer these questions; [07 §5](07-manufacturing-requirements.md#5-phase-2-open-questions-04-12-resolved-by-these-rules) maps each U-number to the rule that resolves it. The table is kept for history.

These need a decision from the site or project owner before the phase that depends on them. The data model can represent each option.

| # | Question | Why it matters | Proposed default | Needed by |
|---|---|---|---|---|
| U1 | Which reason codes are planned stops (changeover, planned maintenance, meetings, cleaning)? | Planned stops reduce PPT; unplanned ones reduce availability | Site-configured via `is_planned_stop`; changeover unplanned by default | Phase 4 |
| U2 | Is PPT taken from the shift calendar or from an approved production schedule? How are overtime and unscheduled weekend work treated? | Defines availability | Shift calendar; production outside it is tracked but flagged `outside_planned_time` | Phase 7 |
| U3 | Does downtime outside planned time count at all? | Availability denominator | Excluded from availability, still reported | Phase 7 |
| U4 | OEE quality factor: FPY or final yield? | Rework sites can differ a lot | FPY in OEE; final yield shown alongside | Phase 7 |
| U5 | Is rework done as a separate rework job or operation, or inside the original job? Does rework time count against the original operation's cycle time? | Cycle-time learning and performance | Separate rework operation; rework time excluded from learning | Phase 4 |
| U6 | Rework performed at a different cell or operation | Attribution of time and dispositions | Dispositions stay on the original job; time goes to the rework job | Phase 4 |
| U7 | Can one operator command record several categories at once (for example 10 processed, 9 good, 1 rework)? | Idempotency is per command; the event has one category | One command creates several events with keys derived from the command key | Phase 3 |
| U8 | How long may processed units wait for a quality disposition before being flagged? | Data-quality flags and FPY timing | Flag at job completion | Phase 4 |
| U9 | Can two jobs run at the same cell at the same time? | Concurrent jobs would double-count cell time | One active job per cell, enforced by the job projection | Phase 3 |
| U10 | Do standards depend on crew size? | Learning keys | No; crew size stored as context only | Phase 6 |
| U11 | A batch counted only at completion after several shifts: attribute output to shifts proportionally? | Shift-level performance | Attribute to the shift of the quantity event; flag `late_count` | Phase 7 |
| U12 | Short stops below N seconds: downtime or performance loss? | Availability vs performance split | Below a site threshold (default 120 s) counted as performance loss | Phase 4 |
| U13 | Operator identification on shared workstations (station only, badge, PIN) | Attribution and audit | Station attribution plus optional badge | Phase 3 |
| U14 | Shifts crossing midnight and daylight-saving changes | PPT and shift reports | Calendar stored in the site time zone, computed in UTC | Phase 7 |
| U15 | Short-closed jobs (fewer than planned) and over-production | Job completion and ETA | Allowed; flagged, not blocked | Phase 3 |
| U16 | Scrap found later downstream: which period does it belong to? | Quality by period | Period of discovery, linked to the original job | Phase 4 |
