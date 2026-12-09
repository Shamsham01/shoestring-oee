# 04 – Data Architecture

Phase 1 deliverable. This is the logical model only. Physical schema and migrations are Phase 2, after approval.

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
| `event_id` | UUID PK | Client-generated idempotency key (UI) or deterministic hash (sensors) |
| `seq` | bigserial, unique | Monotonic insertion order; **incremental extraction watermark** |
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

Power BI cannot run on the Pi, and it must not be a dependency. The application works fully when Power BI is unavailable.

| Method | How | When to use | Notes |
|---|---|---|---|
| **Direct PostgreSQL** | Power BI Desktop → PostgreSQL connector → `host:5432`, database `shoestring_oee`, user `reporting_ro`, schema `reporting` | Analysts on the same LAN | Port 5432 is exposed only when enabled in config. Import or DirectQuery. TLS optional (self-signed). |
| **On-premises data gateway** | Gateway installed on a site Windows PC that can reach the Pi; Power BI Service schedules refreshes through it | Published reports with scheduled refresh | The gateway cannot run on ARM Linux. Needs outbound internet from the gateway PC only. |
| **REST API** | `GET /api/v1/export/<dataset>?since_seq=…&format=json` with a reporting token; Power BI "Web" connector | No direct DB access allowed by IT; or DLMS tools | Paginated, `next_since_seq` returned, for incremental refresh |
| **Scheduled export** | Nightly CSV per dataset to a share or USB (`export` management command) | Air-gapped sites; Excel users | File names include date and dataset version |

**Incremental extraction:** event-derived datasets expose `seq` (monotonic) and `recorded_at`. Corrections appear as new rows with `supersedes_event_id`, so incremental loads are append-only and consumers apply voids. Aggregated datasets (`OEE_*`) expose `computed_at` and are fully refreshed per period (small).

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
