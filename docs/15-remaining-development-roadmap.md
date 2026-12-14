# 15 – Remaining development roadmap

Living roadmap for work after Phase 3. The sequence in §4 was approved on 2026-12-10 (PR #20). **M1, M2a (including catalogue costs), M2b (schedule CSV onto orders; Excel is not in this release), M3a (including the React Orders screen), M3b (transfer a suspended job to another workstation at the same site), M3c (split remaining planned quantity onto a new job), M3d (operator create-from-scan), M4A, M4B, M5 (with v1 auto-activation at 10 observations), M6 (OEE, both ETAs, operator-coded downtime in Availability), M7, M8 (export and Power BI guide), Site organisation setup UI, F1 (Home and dashboard filters), L1 (labour productivity and unit cost reporting), K1 (React shift calendar admin), and R2 (community release packaging)** are **implemented on `main`**. §5 milestone sections below mix historical plan text with **Status** lines; trust each milestone's **Status** and this paragraph for what is done. §10 lists what is still open.

The approved manufacturing rules in [07](07-manufacturing-requirements.md) stay the requirements. This plan says how the remaining work should be sequenced on top of the code that already exists. A proposed amendment to rule R15 is written in §9. It is not a change to that rule. The approved text in [07](07-manufacturing-requirements.md) stays in force until Shamsham01 approves the amendment.

The milestone numbers in this document (M1 through M8) are this remaining-work sequence. They are not the Phase 1 decisions that [03](03-development-roadmap.md) also labels M1.

**Planned** means not built. **Implemented** means the repository already does it. Complexity is the size of the change: **small** (existing commands, screens, and tests, no migration), **medium** (one migration and the API and tests that belong with it), **large** (a new production entity, or integrity rules that span orders, jobs, and events, delivered as more than one pull request).

## Contents

1. [Current status](#1-current-status)
2. [Raspberry Pi pilot finding](#2-raspberry-pi-pilot-finding)
3. [What stays](#3-what-stays)
4. [Recommended sequence](#4-recommended-sequence)
5. [Milestones](#5-milestones)
6. [Calendar, participation, handover, and labour](#6-calendar-participation-handover-and-labour)
7. [Administrator documentation](#7-administrator-documentation)
8. [Community release](#8-community-release)
9. [Decisions](#9-decisions)
10. [First implementation task](#10-first-implementation-task)

## 1. Current status

Reviewed from the models, command services, operator screen, and the Phase 3 design. Empty Django apps (`downtime`, `accounts`, `core`) have no tables. The `calendar` app stores the shift calendar. The `participation` app stores operator participation intervals. The `standards` app stores rework-time intervals, cycle-time observations, proposals, and manually approved versions. It does not resolve a standard. The event-type list already reserves names for downtime and corrections; those names are not a working feature.

### Implemented

| Capability | Where it lives |
|---|---|
| Job creation and lifecycle | `ProductionJob`, `JobState` (`NOT_STARTED`, `IN_PROGRESS`, `SUSPENDED`, `COMPLETED`). Operators, supervisors, and administrators create jobs. `JOB_CREATION_ROLES` default is `operator,supervisor,administrator` (decision 11, 11 Dec 2026). Reporting stays refused |
| Manual selection and barcode-compatible lookup | Job list, search, and a scan field. A scan of an existing job number selects it and does not start it. A scan of an item barcode, item number, or production order can create that job and start it (`GET /jobs/scan/`, `POST /jobs/from-scan/`). `scan_to_start` is not a column |
| Quantity recording | `ADDITIONAL` and `CUMULATIVE` on `QUANTITY_RECORDED`. Idempotency key plus fingerprint. Cumulative below the current total is rejected |
| Job switching | `start` of another job suspends the current session in the same transaction (`SESSION_SUSPENDED` then `JOB_STARTED`) |
| Manual downtime, as a pause | `JOB_PAUSED`, `PAUSE_REASON_SET`, `JOB_RESUMED`, and `PauseInterval`. The operator screen says Report downtime. The stored event is still `JOB_PAUSED`. Classification is stored and `classification_status` is `UNVERIFIED`. Choosing a planned reason does not remove the time |
| Scrap and rework | Quality commands `first_pass_accepted`, `scrap`, `rework_required`, `rework_accepted`, `rework_scrap`. They do not increase processed quantity. Unclassified units are not good |
| Quality dispositions | `job_quality` projection. `quality_definition` is `FPY_V1`: first-pass good ÷ processed. Final yield is reported beside it. No correction command |
| Event history | Append-only `ProductionEvent`, replayed by `sequence` |
| Basic supervisor reporting | Interruption summary and quality summary on the existing dashboard. These are recorded figures, not OEE |
| PostgreSQL persistence | Events, projections, and `pgdata`. Backup, restore, and the transaction-id watermark exist |
| Raspberry Pi Docker deployment | `docker-compose.pi.yml` and [12](12-raspberry-pi-pilot.md): project `shoestring-oee-pi`, localhost nginx, memory caps, no MQTT and no Grafana |
| Shift calendar | Administrator rows in `calendar`: shifts, assignments, breaks, holidays, overtime, temporary exceptions, and planned non-production. Local wall-clock times use `Site.time_zone`. `GET /api/v1/calendar/planned/` returns segments and `ok`, `missing`, or `conflict`. It does not calculate Availability or OEE |
| Operator participation | `ParticipationInterval`: operator, confirmed shift, actual start and end, workstation, job when joined, and data-quality status. START MY SHIFT, join, leave, and END MY SHIFT / HANDOVER. Logout does not close an interval or a production session. Labour minutes are a separate read and are not OEE Performance. The operator screen shows the suggested shift, START MY SHIFT, joins the job when the operator starts or selects it, and END MY SHIFT / HANDOVER. Unattended production and periods that need reconciliation are labelled. Labour minutes are not on that screen |
| OEE and ETA | `engines/oee.py`. Read-only `GET /api/v1/oee/workstations/<id>/` and `GET /api/v1/oee/jobs/<id>/`. The operator job screen shows True OEE, Availability, Performance, Quality, progress, and the two ETAs beside the shift journey and Target Learning. No period cache is stored |
| Supervisor Home and dashboards | `GET /api/v1/dashboards/home/`, `GET /api/v1/dashboards/charts/`, and `GET /api/v1/dashboards/live/`. Home groups recorded counts and engine OEE by department, assembly area, and workstation. Optional costs are blank until an administrator sets them. F1 adds optional `product_id`, `product_family_id`, `operation_id`, and a free date range (`date_from`/`date_to`, `start`/`end`, or `from`/`to`) on Home, charts, the live overview, live jobs, quality summary, interruption summary, and the matching CSV export. Preset windows stay `today`, `current_shift`, `last_7_days`, and `last_30_days`. `GET /api/v1/dashboards/filter-options/` lists active families, products, and operations for the filter bar. The live overview also accepts `zones` (comma-separated area ids, or `none`) and returns scrap, rework, and downtime Pareto series for that same period |
| Site organisation UI | `/admin/setup` and hierarchy API: departments, assembly areas, workstation links (PR #62) |
| Production orders UI | `/admin/orders` for supervisors: orders, jobs, plan revisions |
| Reporting export | `GET /api/v1/export/*`, CSV, [16](16-power-bi.md); `manage.py export` |
| Labour productivity and unit cost | `GET /api/v1/reporting/labour/` and `/reporting/labour`. Labour minutes, final good units, and unit cost. A missing labour rate or catalogue cost stays blank. This is not an OEE figure |
| Shift calendar React admin (K1) | **Administration → Shift calendar** (`/admin/calendar`): shifts, assignments, breaks, holidays, overtime, exceptions (PR #64) |
| Andon TV displays | Saved views and kiosk mode at `/tv` and `/tv/:slug` (PR #74) |
| Location Chat | Operator workstation messages with lightweight fault photos (PR #76) |
| Operator active-job cockpit | Single-screen layout with horizontal panel switcher, loss Pareto, pace KPIs (PRs #71–#72, #75) |
| Community release files (R2) | `CHANGELOG.md`, `CODE_OF_CONDUCT.md`, `.github` issue and PR templates |

Also in place, and reused rather than rebuilt: Django 5.2, Django REST Framework, React, Docker Compose, transactional commands, one current session per workstation and per job, personal login, site time zone (`Site.time_zone`, IANA), departments, assembly cells, workstations, products, families, operations, and reason codes. ARM64 images are already built in CI.

### Remaining work (not on `main` yet)

| Id | Topic | Notes |
|---|---|---|
| R15 | Standard **fallback** resolution | R15 amendment not approved; family equivalence §5.2 still planned |
| E1 | End-to-end test coverage | Extend Playwright beyond current specs |
| Optional | Sensor MQTT downtime, parallel jobs, corrections, materialised `oee_period` cache | Reserved event names; not scheduled in the minimum install |

A physical barcode scanner has not been tested on hardware. [14](14-phase-3c-pilot.md) records that check. Keyboard-wedge behaviour is covered by typing the job number and pressing Enter.

## 2. Raspberry Pi pilot finding

On 2026-12-10 the site operator reported that the first real Raspberry Pi 5 desk test is complete, and that production tracking, downtime, scrap, and rework were demonstrated on the hardware. Shamsham01 accepted that report as user-reported validation.

This agent did not run that test. GitHub CI did not test the hardware. The checks in [12](12-raspberry-pi-pilot.md) and [14](14-phase-3c-pilot.md) stand as written: those sessions did not use a physical Pi. Physical barcode scanning remains unverified. The operator's report did not include a scanner result.

The Pi Compose profile and the install procedure stay as they are. Later milestones do not add services to that profile.

## 3. What stays

- One Django service, one PostgreSQL database, one React application, Docker Compose. No extra microservice.
- Append-only production events, transactional commands, idempotency keys with fingerprints, and projections that can be rebuilt from events in `sequence` order.
- The runtime database role remains insert-and-select on events. Immutability is not weakened.
- ARM64 and amd64. Local first. No mandatory cloud service and no subscription.
- Open source, GPL-3.0-only as already recorded, site-configurable, no company branding.
- Digital Shoestring barcode, MQTT, and sensing stay future inputs. They are not added to the minimum install or to the Pi profile. When they arrive they publish into the same commands and the same interruption record. MQTT is authenticated. A keyboard-wedge scanner keeps working with no broker.
- First Pass Yield (`FPY_V1`) remains the approved default OEE Quality. Reporting views, when they exist, call the same calculations as the React screens. A missing input is a missing figure. It is not shown as 0% or 100%.
- Existing tests stay. A later pull request extends them. It does not delete them or loosen an assertion to make a new screen pass.
- One high-risk schema change per pull request. No new runtime dependency.

## 4. Recommended sequence

The proposed order was M1 operator experience, M2 catalogue and schedule import, M3 orders and jobs and sessions, M4A calendars, M4B participation, M5 Target Learning, M6 engines, M7 dashboards, M8 reporting and the community release.

Shamsham01 approved that order, including the M2 and M3 split below. Small pull requests. The existing architecture stays. One change of implementation timing sits inside the same order: the operator journey is designed and documented in M1, and it is implemented only in M4B. M1 does not add temporary shift tracking.

M1, M4A, M4B, M5, M6, M7, and M8 stay in that order. Two places in the code make a safer split inside M2 and M3.

**Schedule import waits until an order exists.** A product row can be imported first: `Product`, `ProductFamily`, and `Operation` already exist, and an import that only writes master data cannot copy a processed quantity. A schedule row is different. The only place to put one today is `ProductionJob`, with `external_reference` as a string. The planned quantity then locks at the first production event, and the revision command that rule R16 requires is not built. Splitting or re-homing those rows later would be a repair of live jobs. The safer sequence is: catalogue import, then the order table and the audited plan revision, then schedule import onto orders. A schedule file never silently creates or overwrites a job that already has production events.

**A split waits until the plan revision exists.** Transfer of a whole suspended job is a smaller step. `start` already opens a suspended job at the workstation named in the command, and past events keep the workstation they were recorded on. A new transfer event would be a second way to do the same session change. Split is not small: the source job's current plan has to shrink to what was already processed, and a linked job has to carry only the remainder, with processed quantity 0. The database rejects a plan change after the first event. So the revision command is its own pull request, and split comes after it. Both must refuse a plan below the quantity already processed.

**M1 does not introduce a second downtime model.** Manual interruption is the pause (`JOB_PAUSED` and `PauseInterval`). The reserved `DOWNTIME_*` types are unused. A Report Downtime button should call the existing pause command. Sensor input, later, closes the same kind of interval once. Rule R4's union of overlapping losses stays one record.

**Official Availability stays behind a calendar.** M1 suspend and downtime must not mark time as scheduled non-production. `classification_status` stays `UNVERIFIED` until M4A can compare a reason with the calendar. `ReasonCode.is_planned_stop` is not set from the operator screen. Rule R5 and decision 3a-D2 already require this: unverified time is neither confirmed planned nor confirmed unplanned, and official Availability is withheld where that data is missing.

**Participation comes before any stored Target Learning observation.** Rule R11 groups observations by staffing, and staffing comes from participation intervals (rule R7). An observation written before those intervals exist would have no staffing key. Backfilling one later would invent it. M5 may be designed earlier. It does not insert an observation row until M4B is in place, and it does not approve an observation until productive time excludes recorded pauses and identified rework time. Rework duration is stored as `REWORK_TIME_STARTED` and `REWORK_TIME_ENDED`. Those events have no production session id, add no processed quantity, and do not change quality counts. A quality disposition is still not a timed interval. Approval stays manual. Reaching the minimum number of observations proposes a standard and does not approve it. Resolution stays off.

**The OEE engines stay independently testable.** Availability needs the calendar and the pause intervals. Quality for OEE is the existing `FPY_V1` ratio, which is already computed and is not itself an OEE figure. Performance needs an approved standard version. Official OEE also needs valid quality data. The product of the three is official OEE only when the calendar, an approved standard, and valid quality data all exist for that period. Those functions are in `engines/oee.py`. A missing input is not-available, with a reason, and is not replaced with 0 or 1. The supervisor Home and the dashboard trend read those functions. They do not keep a second formula.

**Assembly Area is a label, not a migration, in M1.** The hierarchy Site → Department → Assembly Area → Workstation is already possible: `Department` belongs to a site, `AssemblyCell.department` is optional, and `Station.cell` is optional. Events, sessions, and jobs store `cell` as null when no area was chosen. A shared tablet is a workstation with no cell. That is a valid shape. M1 renames the words the operator and administrator see. It does not rename the `AssemblyCell` model, the `cell` columns, or the table. A Django rename would rewrite constraints and historical foreign keys without changing behaviour. It also does not insert an Assembly Area to fill a null. Site → Department → Workstation, with no area, remains valid. A workstation has no department of its own; the department is the area's department, and a workstation with no area has no department. Filters that need a department use that path and show "no department" when the path is empty.

Nothing in this sequence rebuilds job lifecycle, quantity recording, pause, quality dispositions, auth, or the Compose install.

```
M1  journey specified; screen labels and suspend reason only. No shift tracking
M2a product catalogue CSV
M3a order table (nullable on existing jobs) and the R16 plan revision
M2b schedule CSV onto orders (implemented; Excel not in this release)
M3b transfer of a suspended job (implemented), then split of remaining plan (implemented)
M4A shift calendar, configured by administrators
M4B operator journey: START MY SHIFT, participation, handover, labour time
M5  Target Learning, approval last. Resolution stays off until the R15 amendment
M6  Availability, Performance, Quality, OEE, ETA
M7  React dashboards
M8  versioned API export, CSV, community release docs
```

M2a may be reviewed in parallel with the later M1 pull requests. It must not be merged in a way that writes jobs. M6 Availability tests may start after M4A, before M5 finishes. Official Performance waits for an approved standard. Official OEE also waits for valid quality data.

## 5. Milestones

Each milestone below is **planned**. The "reuse" lines are the implemented pieces the work must call.

### M1 – Operator experience

**Status.** **Implemented** (PRs for M1-a through M1-d, operator UX follow-ups through PR #58, Good by Default PR #51, scan quantity PR #54). Operator job creation is on (decision 11). Shift journey UI is in M4B.

**Business objective.** An operator can see the words for output, downtime, scrap, and rework, and can suspend a job with a reason. The full shift journey is built in M4B.

**Operator journey, specified here and implemented only in M4B.** The steps are: log in; open or join the current shift; select or confirm the workstation; scan or select the job; start production; record output, downtime, and quality; hand over or end the shift. Administrators configure calendars. Operators do not create shift schedules. The system suggests the shift from the workstation calendar, and the operator confirms START MY SHIFT. That suggestion needs M4A, so M1 does not add a shift picker, a shift id, or a participation row. Login time is not shift start and is not labour start.

**Technical scope.**
- Primary actions on the work screen, when the later M1 screen pull requests land: Record Output, Report Downtime, Record Scrap, Record Rework.
- Secondary actions: Suspend Job, Complete Job. Start stays the way a job becomes current.
- Report Downtime is approved. It calls the existing pause command (`JOB_PAUSED`, then a reason, then resume). `JOB_PAUSED` stays the only interruption event. The reserved `DOWNTIME_*` types stay unused.
- Suspend Job is the existing suspend path (`SESSION_SUSPENDED`, job status `SUSPENDED`, session ended, workstation released, history kept). A suspension reason is mandatory. That reason is stored on the event. It is not a planned-stop flag and it does not change `classification_status`. Job switching is unchanged: one transaction, end reason `SUSPENDED_SWITCH`, the job stays open. Suspended jobs stay discoverable and resumable. Resume is start of that same job. Quantities, quality, downtime, and events stay on it.
- Quality policies are implemented. **Good by Default** (`GOOD_BY_DEFAULT_V1`) is the default for new jobs after the pilot migration. Explicit confirmation (`FPY_V1`) remains selectable. Recorded output is good unless scrap or successfully completed rework is reported. Work-tab quality actions apply under Good by Default. A job keeps the policy version in force when it was created.
- Processed is the existing production count. Under explicit confirmation, inspection-confirmed is first-pass accepted, scrap is first-pass scrap plus scrap after rework, and unresolved is unclassified. Under Good by Default, scrap is still first-pass scrap, successfully reworked is one completed-rework record, and the remainder is reported as first-pass good without a stored provisional category. Rule R6's historical explicit-confirmation text is unchanged. Shamsham01 approved the Good by Default wording on 2026-12-10, and it is recorded beside that text in [07 R6](07-manufacturing-requirements.md#r6--scrap-and-rework).
- Scrap and rework on the work screen call the quality command for the job's policy. Explicit confirmation uses Record Rework (`rework_required`), then Rework Completed (`rework_accepted`) and Scrap After Rework (`rework_scrap`). Good by Default uses Record Rework (`rework_completed`): the unit is already reworked and accepted, in one event. The Quality tab shows the figures for that policy.
- Record Output and Complete show the resulting processed total before the command is sent, and they show whether the entry is an addition or a new cumulative total. A second tap of the same command reuses the idempotency key. The quantity engine is unchanged.
- A completed job opens read-only. Its history and quality stay visible. The work actions are absent.
- User-facing "Assembly Cell" becomes "Assembly Area". The internal model stays `AssemblyCell` through M1. Assembly Area stays optional. Site → Department → Workstation and Site → Department → Assembly Area → Workstation both remain valid. No dummy Assembly Area is created. Workstation stays workstation.
- Operator job creation is **enabled** (decision 11, M3d): operators create from item or order scans with batch quantity entry when needed. Selecting an imported schedule is still not built.

**Reuse.** Production commands, quality commands, `JobState`, `PauseInterval`, `job_quality`, the operator shell, `JOB_CREATION_ROLES`, and the existing idempotency behaviour.

**Database changes.** None in M1-a. M1-b stores the suspend reason in the existing event `payload`. M1-c adds an append-only `quality_policy` catalog and stamps `jobs_productionjob.quality_policy_id` when the job is created. It does not add a quantity column and does not rename `AssemblyCell`. M1 does not add a shift table.

**API changes.** The existing command paths stay. M1-b makes the suspend reason required. M1-c adds `POST /api/v1/quality/rework-completed/` for a Good by Default job, and `GET`/`POST /api/v1/quality/policy/` so a supervisor or administrator can select the policy for jobs created from that moment. There is no shift endpoint.

**Frontend changes.** M1-a and M1-d change labels, dialogs, and the suspended and completed presentation. They do not add START MY SHIFT. The Quality tab stays.

**Dependencies.** The screen pull requests depend on the implemented Phase 3 commands. They do not depend on M4A. The shift steps depend on M4A and are built in M4B.

**Pull requests.**

| PR | Scope | Complexity |
|---|---|---|
| M1-a | Work-screen words on the existing commands: Record Output, Report Downtime, Record Scrap, Record Rework. Dialogs show the resulting total. Assembly Area is a label. No shift, no participation row, no migration, no new event. Suspend still uses today's payload. Operator job creation stays off | Small |
| M1-b | Mandatory suspend reason on the existing suspend command, with no availability classification. Job switching unchanged. Suspended jobs stay discoverable and resumable | Small |
| M1-c | Good by Default for new jobs, stamped with its version and effective date. Explicit confirmation stays the default and is unchanged for jobs already created. No provisionally accepted column. The R6 wording Shamsham01 approved is recorded in [07 R6](07-manufacturing-requirements.md#r6--scrap-and-rework) beside the historical explicit-confirmation text | Medium |
| M1-d | Suspended-job grouping, resume, and read-only completed jobs. No shift control | Small |

**Acceptance criteria.**
- M1-a writes Report Downtime as `JOB_PAUSED` and does not write `DOWNTIME_STARTED`. The database has no new shift table after M1-a.
- Record Output of an additional 4, then a cumulative 4, stores one increment of 4. A replay of the same key does not add 4 again.
- Record Scrap and Record Rework do not increase processed quantity. Under explicit confirmation they match the current quality tests. Under Good by Default, Record Rework is one completed-rework event: reported first-pass good is processed minus scrap minus successfully reworked, and reported final good is processed minus scrap. No command writes a provisionally accepted quantity. A later policy selection does not change a job already stamped.
- Suspend Job ends the session, leaves the job `SUSPENDED`, frees the workstation, keeps processed quantity and quality, and stores a reason. Switching jobs still uses `SUSPENDED_SWITCH` and does not ask for that reason. A suspended job can be found and started again.
- A completed job has no Record Output, Report Downtime, Record Scrap, Record Rework, Suspend, or Complete action.
- A workstation with no assembly area still records production. The database gains no new `AssemblyCell` row. The model name is still `AssemblyCell`.
- An operator can create a job from a scan when their role is in `JOB_CREATION_ROLES` (default includes operator).
- Existing backend, frontend, and browser tests still pass, plus the new cases above.

**Automated tests.** Extend `backend/tests/test_quality.py`, `frontend/src/test/operator.test.jsx`, and the quality Playwright spec. Assert Report Downtime still writes `JOB_PAUSED`, and that no M1 pull request inserts a shift row or a provisionally accepted quantity. Rebuild projections and assert the same totals. A Good by Default job and an explicit job in one summary are reported separately.

**Migration risks.** A rename of `AssemblyCell` in this milestone would touch every event and session foreign key for a label change. Leaving the stored name avoids that. A suspend reason must not be written into `is_planned_stop` or into a pause classification. M1-c migrates a policy catalog and a job stamp. It does not migrate a provisional-acceptance category. Existing jobs are stamped with explicit confirmation (`FPY_V1`, effective 1970-01-01 UTC). The stamp cannot be updated.

**Complexity.** M1-a and M1-b are small. M1-c adds the policy catalog, the stamp, and a second reading of the same counters.

### M2 – Administrator bulk import

**Business objective.** An administrator can load a large product catalogue, and later a schedule, see what will change, and commit it without damaging jobs that already have history.

**Technical scope.** Two deliveries, in the order in [§4](#4-recommended-sequence).

**M2a – products. Status: implemented** (including optional `unit_cost` and `selling_price` columns, PR #60). An administrator previews and commits a UTF-8 CSV or Excel file at Administration → Products → Import. Required columns are `item_number` and `description`. Optional columns are `product_family`, `product_family_description`, and `active`. A two-column file is valid. A blank or omitted family leaves a new product unassigned and does not change a family already stored. Families are created only when the file names one. The import does not classify from descriptions or item-code prefixes, and a commercial family is not a Target Learning group. `Product.family` stays optional so a later item-specific standard does not depend on a family. `suggested_family` is the unused hook for a future administrator-approved item-code rule. It is not a classifier.

The item number is `Product.code`. The job number stays the identifier of one execution. `GET /products/item/?code=` lists unfinished jobs for that item so a later milestone can reuse it. It does not start, merge, or cancel jobs, and the operator screen does not scan an item to start work.

Commit is one transaction. Measured on the development machine: 100 rows in 0.026 s, 1,000 in 0.190 s, 10,000 in 1.946 s, and 70,000 in 13.878 s, with peak Python allocations of 199,879, 1,876,764, 13,487,088, and 90,317,934 bytes. None timed out. 70,000 rows fit one transaction, so batching was not added. The measurement was not repeated on a Raspberry Pi. Import history is the `CatalogueImport` row in the same migration set: the schema is one description column and one audit table, so the screen is in this pull request rather than a second one. The audit row stores the file name, checksum, user, times, status, and counts, plus at most 20 sample rows. It does not store the file.

Not in this import: operation mapping, Excel, schedule import, orders, shifts, Target Learning, and OEE. A second import updates description, and updates family or the active flag only when the file sets them. The item number does not change. Nothing deletes a product that the file omits; inactive is the off switch. Changing the family does not rewrite events. A future standard has to use the family in force at `occurred_at`.

The earlier plan below, including a product-to-operation table and a separate history pull request, is the plan this delivery replaced for those two points. M2b is implemented as CSV import onto orders. Excel (M2b-2) is not in this release.

**M2b – schedule. Status: implemented** (CSV only). Columns: `order_number`, `item_number`, `planned_quantity`, and optional `operation`, `workstation`, `planned_start`, `due_date`, `priority`, and `cancelled`. A supervisor or administrator previews and commits a UTF-8 or Windows-1252 CSV at Administration → Production orders. Validation finishes before any row is committed. The default, and only, mode is `reject_file`: one invalid row commits nothing. The natural key is the order number at that site. Re-import is idempotent: the same file does not create a second order. An update changes the order's plan fields (due date, priority, planned start, current quantity, and cancelled status). The original quantity, item, and order number stay fixed. A cancelled flag marks the order cancelled and does not delete jobs. When both operation and workstation are set, and the order has no job, the import creates one `NOT_STARTED` job. It does not start that job and does not write a production event. A job that already has a production event keeps its product, operation, workstation, processed quantity, and quality. The order quantity cannot go below the quantity already processed or below the quantity still allocated to jobs that the import will not resize. Unknown item, operation, and workstation codes are row errors. Duplicate order numbers in one file are row errors. Excel is not part of this release. The file keeps a path for a future ERP feed: the same order number and the same validation, another source later. No ERP client is built here.

**Reuse.** `Product`, `ProductFamily`, `Operation`, `Station`, `Site`, Django admin authentication, and, for M2b only, the order model from M3a. Job creation remains the existing command when an administrator explicitly creates a job.

**Database changes.** M2a, as implemented: `Product.description` (the current `name` stays the short name) and `CatalogueImport` in the same migration set. There is no product-to-operation table. M2b: no job columns. It writes the order rows from M3a, adds `ProductionOrder.planned_start` and the `CANCELLED` status, and stores each attempt on `ScheduleImport`. It does not add a second order identity.

**API changes.** Catalogue preview and commit are administrator-only. Schedule preview, commit, template, and history are supervisor or administrator (`/api/v1/orders/schedule/`). Operators and reporting accounts receive 403. A rejected schedule file is `400` and stores an audit row; the details are the preview body.

**Frontend changes.** Catalogue import stays on the administrator product screen. Schedule import is on **Administration → Production orders**: choose a CSV, preview row status, commit, download the template, and read history. It is not the operator work screen.

**Dependencies.** M2a depends on M1 only for wording of Assembly Area in any new admin copy. It does not depend on M1 being finished. M2b depends on M3a.

**Pull requests.**

| PR | Scope | Complexity |
|---|---|---|
| M2a-1 | Description and optional operation mapping | Medium |
| M2a-2 | CSV preview, validation, commit, duplicates, family create-or-map | Medium |
| M2a-3 | Import history and row errors | Medium |
| M2b-1 | Schedule preview and commit onto orders. Cancellation, idempotent re-import, refusal to rewrite a job that has events. **Implemented** | Large |
| M2b-2 | Excel, only with no new required dependency. **Not in this release** | Skipped |

**Acceptance criteria.**
- A catalogue of several thousand CSV rows previews without committing, then commits once. A duplicate item number in the file is an error row, not two products.
- Re-importing the same item updates the description and does not create a second product. A job that points at that product still points at it.
- A schedule re-import with the same order number updates the order once. Two commits of the same file leave one order.
- A schedule row whose item or operation is unknown is rejected and commits nothing for that file, or commits only the valid rows when the preview said that is the chosen mode. The mode is visible before commit. The recommended default is commit nothing when any row is invalid.
- An order linked to a job that has events keeps that job's processed quantity after a re-import. A lower planned quantity than the processed sum is rejected.
- Synthetic rows only in tests and examples. No customer catalogue is stored in the repository.

**Automated tests.** Django tests with CSV fixtures for create, update, duplicate, unknown family, idempotent re-import, cancellation, and the history-protection rule. A test that a job with a `QUANTITY_RECORDED` event is unchanged by a schedule import. Frontend tests for the preview counts.

**Migration risks.** `Product.code` is already unique per site. The import must use that constraint rather than a second code column. A partial commit that creates families and then fails on products would leave unused families; the commit transaction has to cover the whole file. Import history must not store file contents that include real customer data in the test fixtures.

**Complexity.** M2a medium. M2b large, and only after M3a.

### M3 – Production order, production job, and production session

**Business objective.** A site can track one commercial quantity as an order, do the work as one or more jobs at one or more workstations, and still have a single processed total.

**M3a status.** **Implemented**, including the React **Production orders** screen at `/admin/orders` (PR #61). `ProductionOrder` is new. `ProductionJob.order` is nullable. Existing jobs are not given an order, and no event is rewritten. A job revision is a `PLAN_REVISED` event. An order revision is an append-only row. The original quantities stay. The current plan cannot fall below the quantity already processed, and an order's current plan cannot fall below the sum of its jobs' current plans. Two revisions of the same order lock the order row, so one does not overwrite the other. The same idempotency key stores one result.

The quantity summary is computed, not stored as a second plan. `original_ordered` and `current_ordered` are the order's own columns. `allocated` is the sum of the jobs' current plans. `processed` is the sum of processed quantity and is not accepted quantity. `final_accepted` and `scrap` use each job's own quality policy (explicit confirmation or Good by Default). Scrap is not fulfilled demand. `cancelled` is 0. `outstanding` is `current_ordered - final_accepted - cancelled`. The earlier sketch that outstanding is the current plan minus processed is not the summary.

Not in this pull request: schedule import, transfer, split, merge, automatic close, scan-to-start, calendars, Target Learning, and OEE. The schema leaves room for a later split of remaining plan by allowing many jobs on one order. It does not add a split command or a split column.

**Definitions, matching the code that exists.**
- A **production order** is the planned commercial quantity. It is new.
- A **production job** is one execution of a product and operation with its own planned quantity and its own events. This is today's `ProductionJob`.
- A **production session** is one run of one job at one workstation, from start to suspend or complete. This is today's `ProductionSession`. One current session per job and per workstation stays.

An order has many jobs. A job has many sessions, one current at a time. Outstanding quantity on the order is the order's current plan minus the sum of processed quantity on its jobs. Sessions do not hold a second copy of that quantity.

**Technical scope.**
- M3a adds `ProductionOrder` and a nullable foreign key from job to order. Existing jobs stay valid with a null order. No dummy order is inserted for them. The audited plan revision from rule R16 is the same milestone, in its own pull request before any split: original plan preserved, new plan, time, reason, and user stored as events, rejected when the new plan is below processed quantity. Operators cannot revise.
- **M3b status: implemented.** A suspended job can be started at another authorised workstation. The job id, job number, processed quantity, quality events, and earlier workstation attribution stay. The new session records the new workstation. The assigned workstation on the job is not rewritten. Authorised, for the first version, means an active workstation at the same site: an inactive workstation is `workstation_inactive` (400) and a workstation at another site is `workstation_not_authorised` (403). A job that is not suspended (`IN_PROGRESS` or `COMPLETED`) is `transfer_not_suspended` (409). Resume of a paused session does not move it. `JOB_STARTED` carries `transferred_from_workstation_id` when the workstation changes. There is no second event and no quantity copy. Closed participation intervals stay as they were. The operator is placed on the shift at the destination: an open shift there is joined to the job; otherwise the calendar shift is started and the job is joined. An open shift at another workstation is `already_on_shift` (409). No scheduled shift at the destination is `shift_not_open` (409), and the start is rolled back. The same idempotency key stores one result. Production orders (`/admin/orders`) offers Transfer / Resume at workstation for a suspended job to an operator, supervisor, or administrator. A compatibility list (operation allowed at a workstation) is a later pull request, because that table does not exist.
- **M3c status: implemented.** `POST /api/v1/jobs/<id>/split/` moves remaining planned quantity onto a new job linked to the same order (or to no order, when the source has none). The body requires a reason. `split_quantity` defaults to the full remainder (`current plan − processed`) and must be a whole number from 1 up to that remainder. `target_workstation_id` defaults to the source workstation. An explicit workstation must be active and at the same site: inactive is `workstation_inactive` (400) and another site is `workstation_not_authorised` (403). The source job's current plan is reduced by the split quantity through one `PLAN_REVISED` event, which records the reason, the previous plan, and the new job's id and number. A full split of a suspended or in-progress job sets that current plan to the processed quantity. The original `planned_quantity` column stays. The new job has its own id and job number, planned quantity equal to the split, processed quantity 0, status `NOT_STARTED`, and no scrap, rework, quality events, or production time. A job that has not started can only be split in part, so the source keeps at least 1. A completed job is `split_not_allowed`. No remainder is `nothing_to_split`. A suspended or in-progress job that has not processed anything is `split_not_allowed`. Supervisors and administrators only, the same roles as plan revision. Operators receive 403. The same idempotency key stores one result. The order's allocated quantity does not change. There is no merge.
- Operator scan-to-create is built (decision 11, 11 Dec 2026): scan an item and create a single-unit job (planned quantity defaults to 1), scan an item and enter a batch quantity, or scan an existing order. A repeated scan of the same item or order does not create a second open job. The server's idempotency key is the scan plus the resolved item or order, not the operator's click count. After that job is completed, the same scan can open another job. Selecting an imported schedule is still not built. `JOB_CREATION_ROLES` includes `operator` by a deliberate code change. Decision 8 kept that change out of M1. An environment value cannot add a role that the code does not list.

**Reuse.** `ProductionJob`, `ProductionSession`, `start`, suspend, quantity and quality events, `external_reference` (kept as a free-text note, not as the order key), `creation_key` on jobs, and the plan-lock trigger (the revision command is the only writer that may change a plan after events, and it writes events rather than a silent update).

**Database changes.** One migration for the order and the nullable job link. The revision command uses new event types or the existing event payload under a new `schema_version`; that choice is fixed in the revision pull request and is the only event-shape change in that pull request. Split uses those events plus one new job row. No change to quantity categories.

**API changes.** Order create, read, cancel. Job create can carry an order id. Transfer is the start command with the destination workstation, plus a clear error when the job is not suspended or the workstation is not allowed. Split is its own command, supervisor or administrator only.

**Frontend changes.** Supervisor order screen: jobs under the order, outstanding quantity, and the split and transfer actions. Operator screens gain transfer and split only if the role is allowed. The future scan-to-create policies are a later screen, behind the setting, and they are not part of M3a.

**Dependencies.** M3a before M2b and before split. Revision command before split. Transfer can follow M3a without the revision command. Operator-created jobs wait until D7 is approved and the role guard is changed on purpose. Compatibility rules wait until a workstation-operation table is justified by a real refusal case.

**Pull requests.**

| PR | Scope | Complexity |
|---|---|---|
| M3a-1 | `ProductionOrder`, nullable job link, no backfill | Medium |
| M3a-2 | R16 revision command and events. Original plan kept. Below-processed rejected | Medium |
| M2b | Schedule CSV import onto orders (see M2). **Implemented.** Excel is not in this release | Large |
| M3b | Transfer by extending `start`. Same job id. No quantity copy. **Implemented.** | Medium |
| M3c | Split of remaining plan. Depends on M3a-2. **Implemented.** | Large |
| M3d | Operator create-from-scan — **implemented** (decision 11, scan/from-scan API and operator UI) | Large |

**Acceptance criteria.**
- Existing jobs with a null order still start, record quantity, and complete.
- Two jobs on one order of 10, with processed 4 and 3, show outstanding 3. Completing either job does not change the other's processed quantity.
- Transfer of a suspended job to a second workstation keeps one job id, the same processed total, the same quality counts, and the original events' workstation. The workstation then has one current session.
- Split of a job with plan 10 and processed 4 produces a source plan of 4 and a new job with plan 6 and processed 0. Scrap and rework stay on the source. A second split does not see the 4 again as remaining.
- A split or revision below processed quantity stores nothing.
- Two identical split or transfer requests with one idempotency key store one result.
- No merge command exists.

**Automated tests.** Order totals, null-order regression, revision audit, transfer event identity, split conservation of processed, scrap, rework, and session time, and a concurrency test that two splits cannot both take the same remainder. Projection rebuild reproduces the links.

**Migration risks.** Backfilling orders for old jobs would invent commercial documents. The nullable link avoids that. A revision that updates `planned_quantity` in place would break the lock trigger and the "original plan is preserved" rule; the original stays on the job and the current plan lives on the projection, fed by events. Split that copies `JobQuality` would double-count scrap and rework. Tests have to assert the new job's quality row is empty.

**Complexity.** Large, delivered as the pull requests above. This is the highest-risk schema work in the plan.

### M4A – Shift calendars

**Status.** Implemented in one pull request, stacked on M3a. One migration in the `calendar` app stores shifts, assignments, breaks, holidays, overtime, temporary exceptions, and planned non-production. Start and end are local wall-clock times; `Site.time_zone` is the IANA zone, and UTC instants are computed by the read model. A shift may cross midnight. `GET /api/v1/calendar/planned/?workstation=&start=&end=` returns planned segments and `ok`, `missing`, or `conflict`. Missing and conflict have no planned-minute total. Job duration is not an input. Workstation wins over assembly area, then department, then site, and the response names the winning assignment. Two assignments at the same level that disagree are `conflict`. Availability and OEE are not calculated. Operators cannot edit the calendar. The styled React administrator screen landed as **K1** (`/admin/calendar`, PR #64). The operator screen is unchanged and shows no OEE number. M4A-1, M4A-2, and M4A-3 below are that one pull request, because the milestone is one migration.

**Business objective.** The site can say when it meant to be producing, so later Availability has a denominator that is not "whenever a job happened to be open".

**Technical scope.** Full behaviour is in [§6.1](#61-shift-calendars). The calendar is the only source of planned production time. Active job duration is not a substitute. Missing and conflicting calendars are shown as data-quality problems. Official Availability is not calculated in this milestone; M6 consumes the calendar. Until M6, screens keep showing recorded interruption time and do not show an Availability percentage.

**Reuse.** `Site.time_zone`. Pause rows and their `UNVERIFIED` status. `ReasonCode.is_planned_stop` remains unused by Availability until M6 compares it with the calendar. The interruption summary stays.

**Database changes.** One migration for the shift and calendar-assignment tables in the empty `calendar` app. Exceptions and breaks are rows in that same migration if they are part of the same model; if the review splits them, breaks are the next pull request, not a second concept of planned time.

**API changes.** Administrator CRUD for shifts, assignments, breaks, holidays, overtime, and exceptions. A read model that, given a workstation and a UTC interval, returns the planned segments and a status of `ok`, `missing`, or `conflict`. Operators do not edit the calendar.

**Frontend changes.** Administrator calendar screens. The operator screen does not gain an OEE number.

**Dependencies.** After M3 in the recommended sequence so order migrations and calendar migrations are not in one review. Logically independent of orders. Required before official Availability, before shift attribution of quantities (decision 2 in [07](07-manufacturing-requirements.md)), and before participation rows store a shift id.

**Pull requests.**

| PR | Scope | Complexity |
|---|---|---|
| M4A-1 | Shift definition: id, name, start, end, effective dates, working days, timezone. Cross-midnight and DST fixtures. No assumption that the shift ends on the start date | Medium |
| M4A-2 | Breaks, holidays, overtime, temporary exceptions, planned non-production | Medium |
| M4A-3 | Assignment to site, department, assembly area, and workstation, with the precedence in §6.1. Conflict read model | Medium |

**Acceptance criteria.** See [§6.1](#61-shift-calendars). In addition: a period with no calendar returns `missing` and no planned-minute total that was inferred from jobs. A workstation assignment and a different site assignment for the same instant return `conflict` rather than a silent winner when they disagree on the shift. Where they nest cleanly, the more specific assignment wins and the response names it.

**Automated tests.** Zoneinfo fixtures for a shift that crosses midnight, a Europe/London spring-forward, and a fall-back. Precedence tests for site, department, assembly area, and workstation. A test that job duration is never the planned-time function's input.

**Migration risks.** Storing shifts as UTC clock times would make DST and cross-midnight shifts wrong. Store local start and end with the site's IANA zone, and compute UTC instants in the read model. Editing a calendar must not rewrite events. Later reports use the calendar version effective at the time, so assignments need effective dates (safeguard G).

**Complexity.** Medium.

### M4B – Operator participation

**Status.** Implemented in one pull request, stacked on M4A. One migration stores participation intervals: operator, the scheduled shift the operator confirmed, actual start, workstation, the time the row was stored, and a data-quality status, plus the job and the actual end when the interval closes. The same operator and job cannot have a second open or overlapping interval. Different operators may overlap. `GET /api/v1/participation/suggested-shift/` returns the workstation calendar's shift, or `missing`, `conflict`, or `none`, and does not invent one. START MY SHIFT confirms that shift. Join, leave, and END MY SHIFT / HANDOVER change participation only. Handover does not complete the job and does not change quantities, downtime, or quality. Logout does not close a session or an interval. `GET /api/v1/participation/coverage/` reports unattended production when a session is `ACTIVE` and no operator interval is open on that job, and labels an uncertain interval `needs_reconciliation`. Labour minutes are `GET /api/v1/participation/labour/` and are not OEE Performance. A quantity keeps its `occurred_at`; an unresolved shift is `uncertain_shift_attribution`. Availability and OEE are not calculated. Operators cannot edit the shift calendar. The operator screen shows the suggested shift, START MY SHIFT, automatic join, handover, unattended production, and periods that need reconciliation. Labour minutes are not on that screen. M4B-1, M4B-2, and the quantity flag from M4B-3 are this pull request. A supervisor attribution event that references the original quantity is not built.

**Business objective.** The operator journey specified in M1 is built here, once a calendar can suggest the shift. The site can see who was on a job, hand a job to the next person, and keep labour time separate from the time the job was open.

**Technical scope.** Full behaviour is in [§6.2](#62-participation-handover-and-labour). This is the first milestone that stores a shift on a person. M1 does not do it temporarily. Authentication session, participation interval, workstation production session, and job lifecycle are four different things. Login time is not shift start and is not labour start. Logout does not complete a job, does not end a production session, and is not downtime. Signing out already leaves the session running, and that stays true.

**Reuse.** `recorded_by` on events, personal login, `Actor` and `actor_method`, production sessions, and the rule that signing out leaves the session running.

**Database changes.** One migration for participation intervals. Each interval stores operator id, scheduled shift id, actual participation start, workstation, timestamp, and data-quality status, plus the job and the actual end when the interval closes. A unique constraint prevents a second open or overlapping interval for the same operator and the same job. Different operators may overlap.

**API changes.** START MY SHIFT, join, leave, and END MY SHIFT / HANDOVER. The server suggests the shift from the workstation calendar. The operator confirms it. Operators cannot create a shift schedule. END MY SHIFT / HANDOVER records the actual participation end, leaves the job unfinished, and leaves quantities, downtime, and quality in place. An incoming operator can take over that unfinished production by confirming their own shift and starting or resuming the same job. The job history stays one job.

**Frontend changes.** The journey in [§6.2](#62-participation-handover-and-labour): suggested shift, START MY SHIFT, workstation confirmation, job selection, then the M1 recording actions, then handover. A visible state when production is running and no operator interval is open. Uncertain intervals are labelled for reconciliation. The screen does not show a labour total as if it were OEE Performance.

**Dependencies.** M4A, so a resolved shift can be stored. Before any M5 observation row. Before staffing-aware standards.

**Pull requests.**

| PR | Scope | Complexity |
|---|---|---|
| M4B-1 | START MY SHIFT from the workstation calendar. Participation intervals with operator, scheduled shift, actual start, workstation, timestamp, and data-quality status. No operator-authored schedules | Medium |
| M4B-2 | END MY SHIFT / HANDOVER. Actual participation end. Job stays open. Logout is not downtime. Incoming operator can take over. Unattended production is explicit. Uncertain periods are flagged | Medium |
| M4B-3 | Attribute events to a shift for reporting context. Uncertain quantity attribution keeps `occurred_at` and is flagged. No invented timestamps | Medium |

**Acceptance criteria.** See [§6.2](#62-participation-handover-and-labour).

**Automated tests.** Two operators for 30 minutes yield 30 minutes elapsed and 60 minutes labour. The same operator cannot have two overlapping intervals on one job. A different operator can. Handover leaves one job, one processed total, and two intervals. Logout during an active session leaves the session `ACTIVE` or `PAUSED` as it was. A quantity event keeps its original `occurred_at` when the shift is uncertain.

**Migration risks.** Treating `recorded_by` as an interval would count every command as labour and would miss the time between commands. Intervals are stored on their own and are not derived by guessing between events. A unique constraint that forbids any overlap on a job would make team production impossible; the constraint is per operator and job.

**Complexity.** Medium.

### M5 – Target Learning

**Status.** **Implemented** for capture, flags, proposals, v1 **auto-activation at 10 valid observations** (PR #50, policy `AUTO` on version 1, backdated `effective_from` PR #55), and **manual** supervisor approval for recalibration (v2+). The R15 family/operation fallback amendment is not approved, so resolution beyond product-specific approved versions is not enabled.

**Business objective.** The site can learn a cycle time from its own production, see it beside any approved standard, and adopt a standard only by an explicit decision.

**Technical scope.**
- An observation stores product, family, operation, workstation, assembly area when the job or session had one, staffing arrangement, productive duration, completed quantity, timestamp, and data-quality flags. It does not store a dummy assembly area.
- Sources include single-unit entries, a batch, a partial quantity, work that crosses a shift, a staffing change, identified rework time, excluded downtime, and outliers. A batch of 20 is one observation with quantity 20, not 20 observations (rule R1). An entry of several units on a single-unit job is one observation, flagged, as point P1 in [07](07-manufacturing-requirements.md).
- Productive time is the session time minus recorded pause intervals and minus identified rework time. The same second is not attached to two observations. The accumulation rule in [04 §10](04-data-architecture.md#10-cycle-time-observation-design-documented-not-implemented) is the starting design: a quantity confirmation closes one window.
- Rework time needs a marker before any observation is approved. The marker does not add processed quantity and does not change `job_quality` counts.
- Preferred hierarchy, approved as the direction and not yet a replacement for rule R15: (1) product + operation + Assembly Area + staffing; (2) product + operation + workstation + staffing, only where a workstation-specific override exists; (3) product family + operation + Assembly Area + staffing; (4) operation + Assembly Area + staffing; (5) Learning Mode. Assembly Area is the existing cell. Equivalent workstations share the Assembly Area standard. An override is created only when an administrator approves one. Observations record both the workstation and the Assembly Area when each is available. They do not invent an Assembly Area. The family level stays off until that family is marked comparable. The difference from rule R15, and the smallest amendment, are in §9. Resolution stays off until that amendment is approved.
- Approved standard cycle time and rolling observed cycle time are separate fields. The rolling value never overwrites an approved version. The **first** approved version for an article auto-activates at `LEARNING_MIN_OBSERVATIONS` (default 10). **Recalibration** proposals wait for a supervisor (rule R10 manual path). Versions keep effective dates and the observations they used. A rolling average without approval is not available to official OEE.

**Reuse.** Quantity events, pause intervals, sessions, `FPY_V1` (quality stays out of the cycle time), participation from M4B, calendar exclusions from M4A, and the pure-Python engine layout under `backend/engines/`.

**Database changes.** One migration for the rework-time marker. A later migration for observations. A later migration for proposed and approved standard versions. Three schema changes, three pull requests.

**API changes.** Read observations and their flags. Supervisor review: accept or reject a flag, audited, no delete. Propose and approve a standard version. Read the rolling value and the approved value side by side. No OEE endpoint.

**Frontend changes.** A supervisor review list. Not the M7 dashboard. Target Learning on the operator screen shows observation progress. It does not show a Performance percentage, and a provisional value is not a standard.

**Dependencies.** M4A and M4B. Rework-time marker before approval. The R15 amendment in §9 before resolution is enabled. M5-2 may store workstation and Assembly Area on an observation. It does not resolve a standard.

**Pull requests.**

| PR | Scope | Complexity |
|---|---|---|
| M5-1 | Rework-time marker. No processed-quantity change. No observation row | Medium |
| M5-2 | Observation capture, batch weight 1, no double-counted time, flags. No approval and no resolution | Large |
| M5-3 | Rolling observed time, proposal, manual approval, versions. Resolution only after the R15 amendment is approved | Large |

**Acceptance criteria.**
- A batch of 20 processed in one confirmation is one observation with quantity 20 and weight 1.
- Two quantity confirmations on one job produce two observations whose productive times sum to the job's productive time, pauses excluded.
- Rework time is excluded from the learning duration by default and is still visible on the observation as excluded time.
- An outlier is flagged and kept. Rejecting it records the reviewer and leaves the row in place.
- Approving a standard creates the next version. The previous version's value is unchanged. The rolling average can move while the approved value stays.
- A family fallback is used only when that family is marked comparable. A workstation override is used only when that override has been approved. With no approved standard, the result is Learning Mode and official Performance is absent. Until the R15 amendment is approved, no observation resolves to a standard at all.

**Automated tests.** Engine tests with fixtures for batch weight, partial quantities, pause exclusion, rework exclusion, cross-shift windows, staffing change (two arrangements, two observations), outlier retention, and version immutability. A projection or derivation rebuild reproduces the same observations. No test approves an observation that still has unverified productive time.

**Migration risks.** Creating an observation from every session end would treat unfinished time as a cycle time. The quantity-confirmation rule avoids that. Storing the standard on the product row would let a later approval change last month's value; versions with effective dates avoid that. Combining staffing arrangements by default would break rule R11.

**Complexity.** Large.

### M6 – Independently testable engines

**Status.** Implemented in `engines/oee.py` as pure functions, with read-only `GET /api/v1/oee/workstations/<id>/` and `GET /api/v1/oee/jobs/<id>/`. Availability, Performance, Quality (`FPY_V1`), and OEE are one definition. A missing calendar, a calendar conflict, invalid quality, or a missing approved standard returns not-available with a reason code. The result is never 0 or 1 in place of that missing input. Provisional Target Learning values are not a standard. Only a pause whose classification is no longer `UNVERIFIED`, inside calendar-confirmed planned production, reduces operating time. Overlapping pauses are one loss. Recorded unverified downtime is returned as `unverified_downtime_minutes` and is not subtracted. The operator job screen shows True OEE, the three components, progress, and two ETAs labelled "ETA at standard" and "ETA at current pace". Materialised `oee_period` rows are not stored.

**Operator-coded downtime (decision 12, PR #57).** Pauses with an operator-selectable **unplanned** or **temporary** reason are stored as `OPERATOR_RECORDED` and reduce operating time immediately on run-level True OEE. Pauses without that classification stay unverified until confirmed.

**Business objective.** Availability, Performance, Quality, OEE, and ETA are defined once, in pure functions, and every later screen and export calls those functions.

**Technical scope.**
- Availability = operating time / planned production time.
- Performance = ideal production time / operating time.
- Quality = first-pass good / total processed (`FPY_V1`).
- OEE = Availability × Performance × Quality.
- Operating time and planned production time come from the calendar and from recorded sessions and pauses. Ideal time is processed quantity × the approved standard version effective at that time. Mixed products use each product's own standard. A historical period uses the version effective then, not the version approved later.
- The same function is the only definition used by M7 and M8.
- If the calendar is missing or in conflict, if quality data is missing or not valid, or if an approved standard is missing, the function returns not-available for the figure that needs that input. It does not return 0 or 1. Official OEE requires a calendar, an approved cycle-time standard, and valid quality data. Performance requires an approved standard. Provisional Target Learning values are not that standard. Availability calculation tests may land after M4A, before those other inputs exist.
- ETA uses remaining quantity, the approved standard, the recent observed rate, planned breaks, the calendar, and the current session state. An estimate from an approved standard and an estimate from the recent observed rate are different results and are labelled differently. An ETA is not an OEE figure.
- Downtime inside planned production reduces operating time only once the calendar has confirmed the period and the pause classification is no longer `UNVERIFIED`. A reason an operator selected does not, by itself, remove time. Overlapping pauses at one workstation are one loss. Sensor overlap, when sensors exist, uses that same union (rule R4).

**Reuse.** `engines/quality.py` and `engines/quantities.py` for the Quality ratio. Calendar read model. Approved standard versions. Pause intervals. The engines stay free of Django imports, as the current engines are.

**Database changes.** Optional materialised period rows, in their own pull request, after the functions are tested. They store the definition version, the standard version ids, and the not-available reason. They are a cache. Rebuild deletes and recomputes them. They are not events.

**API changes.** Read-only period endpoint that returns the engine result, including not-available. No write path that "sets" OEE.

**Frontend changes.** The operator job screen shows True OEE, the three components, progress, and the two ETAs, on the same screen as the shift journey and Target Learning. A developer-facing fixture page is unnecessary. M7 is the dashboard.

**Dependencies.** Calendar for Availability. Approved standards for Performance and for official OEE. Existing quality counts for the Quality component. ETA's observed-rate branch needs M5 rolling observations; the approved-standard branch needs M5 approval. M6 does not start Target Learning.

**Pull requests.**

| PR | Scope | Complexity |
|---|---|---|
| M6-1 | Availability function and fixtures, including unverified pauses and missing calendars | Medium |
| M6-2 | Performance function against approved standard versions, mixed products, historical versions | Medium |
| M6-3 | OEE product and the not-available rules. Quality calls the existing FPY ratio | Medium |
| M6-4 | ETA, with the two estimates labelled apart | Medium |

**Acceptance criteria.**
- A shift with 400 planned minutes and 300 operating minutes is Availability 300/400. The same function returns not-available when the calendar is missing.
- Ten units at an approved 2 minutes each, in 25 operating minutes, is Performance 20/25. With no approved standard the result is not-available, even if a rolling average exists.
- 7 first-pass good out of 10 processed is Quality 7/10 under `FPY_V1`. Unclassified units stay in the denominator and out of the numerator.
- Changing today's approved standard does not change a stored result that cited the previous version.
- A 30-minute pause with a planned reason and no confirming calendar entry does not increase Availability.
- ETA from the standard and ETA from the recent rate are both present or explicitly absent, and they are not the same field.

**Automated tests.** Pure-Python tests in the style of `backend/tests/test_quantities.py`: shifts, breaks, mixed products, missing data, standard revisions, unverified pauses, and cross-midnight planned time. No container is required for these tests beyond the database the existing Django suite already uses in CI.

**Migration risks.** A cached OEE row that omits the standard version id cannot be reproduced. The cache either stores those ids or it is not stored. Calculating Availability from the sum of job durations would contradict [04 §11](04-data-architecture.md#11-oee-calculation-principles-approved) and decision 3a-D2.

**Complexity.** Medium. The risk is a wrong definition, which is why the functions land before any dashboard.

### M7 – React dashboards

**Status.** Implemented for the supervisor and administrator Home, and for a Dashboard tab named Trends and losses. `GET /api/v1/dashboards/home/?period=today|current_shift|last_7_days&department=&area=` groups output, scrap, recorded downtime, and OEE by department, then assembly area, then workstation. A workstation with no area is reached with `department=none` and `area=none`. Unknown ids return an empty list and a reason, not a zero. Each workstation row is the M6 read for that window. A group calls `engines.oee.rollup` on those results, so one unavailable factor stays unavailable. `GET /api/v1/dashboards/charts/` returns the same engine per hour or per day, plus recorded downtime and scrap by reason. Recorded downtime is labelled as recorded interruption time, not as an Availability loss. `GET /api/v1/dashboards/live/` returns the current job and open interruption and does not calculate OEE. Target Learning on the dashboard shows valid observations against the configured minimum (default 10) and can be filtered by workstation or assembly area. The units, percent, and cost switch is on Home. Costs use optional `Product.unit_cost`, `Product.selling_price`, `Station.labour_cost_per_hour`, and `Site.labour_cost_per_hour`. Blank stays blank and is shown as "No cost set". Operators do not receive these reads, and the product catalogue does not include the prices. F1 is implemented: Home and the live overview share a filter bar for product, product family, operation, preset windows (including last 30 days), and a free date range. The same parameters are accepted by the home, charts, live, overview, quality summary, interruption summary, and home/charts export reads. An unknown catalogue id is an empty result with a reason. A value that is not an id, or a date the server cannot read, is a validation error. Callers that omit the filters keep the previous preset window. `GET /api/v1/dashboards/filter-options/` returns the dropdown rows. This Home does not replace the operator job screen, which shows the shift journey, Target Learning, True OEE, and My schedule. The live overview (`/dashboard`) accepts `?zones=` and shows three Pareto charts — scrap quantity, rework quantity, and downtime minutes — for the same period and zone selection. The recorded loss lists on Home and on Trends and losses are unchanged.

**Business objective.** A supervisor can see live work, performance, losses, and Target Learning for the site they are responsible for, and can see when a figure is not available.

**Technical scope.** Four views: live operations, performance, losses, and Target Learning. Filters: site, department, assembly area, workstation, product, family, operation, shift, and date range. Every percentage comes from M6 or, for learning status, from M5. A filter combination that lacks a calendar, a standard, or quality data shows the not-available reason. It does not show 0% or 100%. Live operations can show job status, processed quantity, and open interruptions without those inputs, and those figures are labelled as recorded counts.

**Reuse.** The existing dashboard shell, the interruption summary, the quality summary, and the M6 read endpoint.

**Database changes.** None. Reads go through the engines and the existing projections.

**API changes.** Filter parameters on the M6 and M5 reads. Unknown filter values are an empty result with a reason, not an error that looks like zero output.

**Frontend changes.** The four views and the filters. The operator work screen is unchanged.

**Dependencies.** M6 for performance, losses that are OEE losses, and any OEE number. M5 for the Target Learning view. M4A for the shift filter. M4B is required before the Target Learning view shows staffing. Live operations can ship as its own pull request earlier, showing only recorded job and interruption state, with performance and OEE panels absent rather than zero.

**Pull requests.**

| PR | Scope | Complexity |
|---|---|---|
| M7-1 | Live operations and the filters, recorded counts only | Medium |
| M7-2 | Performance and losses from M6, not-available states | Medium |
| M7-3 | Target Learning view from M5 | Medium |

**Acceptance criteria.**
- Each filter narrows the same engine result. Clearing a filter widens it again.
- A workstation with no assembly area still appears when the assembly-area filter is "none", and it is not hidden by a dummy area.
- A period with no approved standard has no Performance percentage and no OEE percentage.
- Loss time matches the M6 operating-time inputs for the same filter. The dashboard does not reimplement the formula.

**Automated tests.** Frontend tests with fixture payloads for not-available, mixed products, and an empty filter. One API test that the dashboard endpoint's numbers equal a direct engine call for the same fixture.

**Migration risks.** None if the views only read. The risk is a client-side formula. The acceptance test that compares the screen payload with the engine is the control.

**Complexity.** Medium.

### M8 – Reporting, export, and the community release

**Status.** Implemented as the versioned API, not as SQL views. `engines.oee` (`OEE_V1`) is the only OEE definition. `GET /api/v1/export/home/`, `GET /api/v1/export/charts/`, and `GET /api/v1/export/events/` call the dashboard reads and `apps/reporting/watermark.py`. CSV uses the same functions. The reporting role stays read-only. The Power BI guide is [16](16-power-bi.md). There is no `reporting` schema.

**Business objective.** A site can analyse its own database, or hand a read-only extract to Power BI, without a subscription and without opening the factory network. A new site can install and operate the system from the docs.

**Technical scope.**
- Read-only PostgreSQL views in a `reporting` schema. They expose the same engine results as M7, plus the underlying recorded counts. View definitions do not contain a second copy of the OEE arithmetic; they call the same SQL functions or the application documents that the supported extract is the versioned API when the arithmetic cannot live in SQL. The choice is made in the first M8 pull request and then used everywhere. Power BI does not recalculate OEE.
- The transaction-id watermark in `apps/reporting/watermark.py` is the incremental extract. Consumers upsert by event `id`. A restore that rotates the generation forces a full reload. That mechanism is implemented; the public export endpoint is not.
- Documented REST for the same resources, CSV export of those reads, and a short Power BI guide that uses the read-only database role already described in [10](10-phase-2-1-security.md). The application works with that role unused. No guide assumes the database port is published.
- Community release documents, listed in [§8](#8-community-release). Synthetic examples only. No company name, logo, or sample drawn from a real factory.

**Reuse.** Watermark, `shoestring_reporting` role, backup and restore scripts, Pi guide, admin guide, operator guide, and the M6 functions.

**Database changes.** Views and grants, in migrations that do not alter event rows. The reporting role stays read-only.

**API changes.** Versioned read and CSV endpoints. They require the same login as the dashboard. Anonymous calls stay 401.

**Frontend changes.** A download action on the dashboard filters. No new operator workflow.

**Dependencies.** M6 and M7, so the views and the screens cannot drift. The install, backup, and security docs already exist and are updated rather than replaced.

**Pull requests.**

| PR | Scope | Complexity |
|---|---|---|
| M8-1 | Reporting contract: views or API, one definition, grants | Medium |
| M8-2 | CSV and incremental extract using the existing watermark | Medium |
| M8-3 | Power BI guide and the community doc set in §8 | Medium |

**Acceptance criteria.**
- A dashboard total and the export for the same filter and the same definition version match.
- The reporting role cannot insert, update, or delete events. The existing privilege tests still pass.
- An incremental extract does not skip a late-committing transaction, using the tests already around the watermark.
- The published Compose file still has no MQTT and no Grafana. The Pi profile is unchanged.
- Docs use fictional names (the Example Site pattern). They mark each feature implemented or planned.

**Automated tests.** Privilege test for the reporting role, a fixture comparison of engine output and export output, and the existing watermark tests. CSV tests use synthetic rows.

**Migration risks.** A view that joins projections to events and sums quantity again would double-count. The export's grain has to be the engine result or the event, not both added together. Grants must be in the migration so a restored database does not leave the reporting role with owner rights.

**Complexity.** Medium.

## 6. Calendar, participation, handover, and labour

These rules are the contract for M4A, M4B, M5, and M6. They restate [07](07-manufacturing-requirements.md) rules R5, R7, R8, R11, and R12 and decisions 2, 3, and 3a-D2. They do not replace those rules.

### 6.1 Shift calendars

A calendar entry has an id, a name, a local start, a local end, effective dates, working days, breaks, a rotation, and the site time zone. Single-shift, two-shift, and three-shift patterns are entries of that shape, including rotating patterns. A shift may cross midnight. The end instant is computed from the local start and the duration. Code must not assume the end falls on the start date. Weekends, holidays, planned breaks, overtime, temporary exceptions, and planned non-production are calendar rows with effective dates.

Assignments may be made at site, department, assembly area (only where an area is configured), and workstation. Precedence, from most specific to least: workstation, then assembly area, then department, then site. A more specific assignment replaces the less specific one for the instants it covers. Two assignments at the same precedence that disagree are a conflict. The read model returns `conflict` and no planned-time total. A workstation with no assignment at any level returns `missing`. Neither result is filled from job duration.

The calendar defines planned production time. It also defines scheduled non-production. Recorded downtime is the pause interval. Operating time is planned production time minus recorded downtime that the calendar and a verified classification both treat as a loss. Unclassified time is a pause that is still `UNVERIFIED`. Unexplained idle time is planned production time in which the workstation had no session and no recorded downtime. Those six are different numbers.

Operating time also excludes idle gaps longer than the workstation's idle-gap threshold (`Site.idle_gap_threshold_minutes`, default 5, overridden by `Station.idle_gap_threshold_minutes`). A gap is judged on its whole length, so a 6-minute gap that straddles an hour boundary is a loss in both hours. A pause with no reason is a verified loss (R12). A declared reason for an idle gap (`IDLE_REASON_SET`) explains it and leaves it a loss. Idle gaps belong to the workstation, not to a product, family or operation, so a dashboard read filtered by product, family or operation leaves them out. Every workstation Availability figure (Home, dashboards, overview, operator panel, Workstation Analytics, Andon and the Power BI CSV export) comes from the same `workstation_parts` read and therefore agrees. Planned time is the shift calendar's planned production (shifts, minus breaks and planned non-production, plus overtime), cut off at now for today. It is never a flat 24 hours: a shift whose start equals its end (00:00–00:00) is a 24-hour shift, and a site with no shift calendar has no planned time and no Availability. The timeline takes its calendar status from the same site-local day, so a conflict on a neighbouring day does not blank today. The workstation timeline (`GET /oee/workstations/<id>/timeline/`) shows the same gaps, flags the ones that count as a loss, and reports `idle_loss_seconds` and `idle_unexplained_seconds`. An operator's choice of a planned reason does not move a pause into scheduled non-production. Decision 3 does that only when the calendar shows scheduled non-production, or when a supervisor confirms it.

Daylight-saving changes use the IANA zone already stored on the site. A spring-forward night is shorter. A fall-back night is longer. Tests use a real zone, not a fixed offset.

Shift-level figures that depend on a missing or conflicting calendar are withheld. Job totals for a whole job can still be shown as recorded counts.

### 6.2 Participation, handover, and labour

Four records stay separate:

| Record | Meaning |
|---|---|
| Authentication session | The person is signed in to the application |
| Participation interval | The person was on a job at a workstation from one time to another |
| Production session | The job was active or paused at one workstation |
| Job lifecycle | Not started, in progress, suspended, or completed |

The implemented journey, in M4B, follows this order.

1. The operator logs in. The login timestamp is the authentication session. It is not the shift start and it is not the labour start.
2. The operator opens or joins the current shift. Administrators have configured the calendar. The operator does not create a shift schedule. The system suggests the shift from the workstation calendar. The operator confirms START MY SHIFT. The stored interval has the operator id, the scheduled shift id, the actual participation start, the workstation, the timestamp, and a data-quality status.
3. The operator selects or confirms the workstation.
4. The operator scans or selects the job, then starts production.
5. The operator records output, downtime, and quality with the actions specified in M1.
6. END MY SHIFT / HANDOVER records the actual participation end. It does not complete the job. Logout is not downtime. The job history continues across shifts. An incoming operator can take over the unfinished production. Unattended production, a job running with no open participation interval, is an explicit state. Uncertain periods are flagged for reconciliation. They are not filled in with guessed productive time.

The API records steps 2 and 6, and the join and leave between them. Steps 3 to 5 stay the existing production commands. The operator screen shows the suggested shift and START MY SHIFT. Join runs when an operator who has started a shift starts or selects a job, including the scan flow, without an extra tap. END MY SHIFT / HANDOVER, unattended production, and a period that needs reconciliation are on that screen. Labour minutes are not shown there.

A person can be signed in and not on a job. The same operator and the same job cannot have overlapping intervals. Two operators on one job may overlap. A staffing change is a join or a leave, not a new job.

Events are attributed to the shift that contains their `occurred_at` when the calendar can resolve that workstation. A job that spans shifts keeps one history and appears in each shift's time. A downtime interval that crosses a boundary is split for the report and kept as one pause. A quantity stays at the timestamp it was recorded. If the shift that produced it is uncertain, the original timestamp remains and the quantity is flagged `uncertain_shift_attribution` (manufacturing decision 2 in [07](07-manufacturing-requirements.md)). No historical output timestamp is invented. A supervisor may later add an attribution event that references the original and does not replace it. Affected shift-level OEE stays provisional until that is resolved. Whole-job totals do not wait for it.

Labour time is the sum of participation intervals, with one operator's own overlaps counted once (rule R7). Two operators for 30 minutes are 30 minutes of production elapsed time and 60 minutes of labour. Labour productivity uses labour time. OEE Performance uses productive production time. It does not use the summed labour minutes.

**L1 status. Implemented.** `GET /api/v1/reporting/labour/` and `GET /api/v1/reporting/labour/export.csv` (also `?format=csv`) return labour minutes, final good units, scrap and rework, units per labour hour, and unit cost. Filters are `from`, `to`, `site_id`, `workstation_id`, `product_id`, `product_family_id`, `operation_id`, and `operator_id`. The summary counts one operator once. A breakdown row counts time on that row, so row totals can be higher than the summary when one person overlaps two jobs. Labour cost uses the workstation rate, or the site rate when the workstation rate is blank. Material cost uses the product catalogue unit cost. A missing rate or cost is null with reason `no_cost_set`. The screen is `/reporting/labour`. These figures are not OEE.

Participation is a prerequisite for staffing-aware Target Learning. Standards are not resolved on staffing until these intervals exist.

## 7. Administrator documentation

Every setting that a milestone adds is documented in [08](08-admin-configuration-guide.md) in the same pull request. The entry states what the setting does, the recommended default, when to change it, the effect on metrics, the risk of a wrong setting, and a practical example. The entry is labelled **Implemented** or **Planned**. A planned entry does not tell the reader the screen already exists.

Examples use fictional data in the style of Example Site. The set of examples the guides have to cover, as those settings appear:

| Situation | What the example must show |
|---|---|
| Manual single-unit assembly | Planned quantity default 1, Record Output of one unit, explicit quality confirmation, one operator |
| Batch manufacturing | A batch quantity, one observation for the batch, cumulative and additional counts that do not double |
| Multi-shift assembly | A job left open across a shift change, handover, no automatic complete |
| Rotating shifts | A rotation and a cross-midnight shift, with the timezone named |
| Team production | Two overlapping participation intervals, 30 minutes elapsed and 60 minutes labour |
| Automated production | A sensor input, when that module exists, feeding the same interruption record as Report Downtime, with MQTT authenticated and the manual screen still usable with the sensor off |

Until the sensor module exists, the automated example stays in this roadmap as planned and is not written up as an install step.

Settings documented in [08](08-admin-configuration-guide.md); key defaults:

| Setting | What it does | Recommended default | When to change | Effect on metrics | Risk if wrong | Example |
|---|---|---|---|---|---|---|
| Quality policy | Chooses explicit confirmation or Good by Default for jobs created from now | **Good by Default** (`GOOD_BY_DEFAULT_V1`) | Select explicit confirmation when first-pass accepted events are required | Each job keeps the version in force when it was created. Figures name that version. A mixed window is not blended | Selecting a policy does not rewrite jobs already stamped | 4 processed, 1 scrap, 1 successfully reworked: reported first-pass good 2, reported final good 3 |
| Catalogue import commit mode | Whether a file with any invalid row is rejected as a whole | Reject the whole file | A large file where partial loads are reviewed one group at a time | None until jobs are created from the imported master data | A partial load can create families the administrator did not notice | A 2,000-row CSV with one unknown family commits nothing |
| Operator job creation | Whether operators may create a job from an item barcode or item number, an order number, or a batch quantity. An imported schedule is still not a source | On. `JOB_CREATION_ROLES` is `operator,supervisor,administrator`. Decision 11, 11 Dec 2026 | Leave it. Reporting stays refused. The code refuses any role that is not in that set | A repeated scan of an open item or order selects the existing job and does not start it again. After completion, the same scan can open another job | A second open job for the same scan would double-count the order | Scan of item `A100` twice, while the first job is open, leaves one job |
| Standard approval | Who may copy a rolling observed time into an approved version | Manual | A later phase may add automatic approval | Official Performance uses only approved versions | Automatic approval would change the meaning of 100% Performance without a person | Rolling 90 seconds, approved standard still 120 seconds |
| Fallback levels | Which standard keys may be used when a more specific approved standard is missing. Resolution stays off until the R15 amendment in §9 is approved | Assembly Area standard first. Workstation override only when one has been approved. Family level off until the family is marked comparable. Otherwise Learning Mode | When a family really shares one assembly method, or one workstation is genuinely different from the others in its area | Performance uses the named level. Equivalent workstations share the Assembly Area standard | An unmarked family fallback, or an automatic per-workstation standard, treats unlike work as the same or splits equivalent work apart | Family `WIDGETS` unmarked: a new product stays in Learning Mode. Two benches in one area share that area's standard unless an override exists |

## 8. Community release

M8 collects the operator-facing and administrator-facing set. Pieces that already exist are updated, not rewritten from scratch.

| Document | Role |
|---|---|
| Install | README quick start and Compose. Already exists |
| Raspberry Pi | [12](12-raspberry-pi-pilot.md). Procedure unchanged by this plan |
| Administrator | [08](08-admin-configuration-guide.md), including every new setting in the form in §7 |
| Operator | [13](13-operator-guide.md), updated when M1 changes the words on the screen |
| Shifts | [08 §7](08-admin-configuration-guide.md#7-shift-calendar-configuration) and **Administration → Shift calendar** (`/admin/calendar`, K1). Calendar rules in §6.1 |
| Site organisation | [08 §4.1](08-admin-configuration-guide.md#41-site-organisation-departments-assembly-areas-and-workstations--implemented), `/admin/setup` |
| Target Learning | New section, written with M5, including manual approval and Learning Mode |
| OEE | New section, written with M6, with the four formulas and the not-available cases |
| Import templates | Synthetic CSV headers for catalogue and schedule, written with M2 |
| Examples | Example Site and further synthetic fixtures. No real plant data |
| Power BI | [16](16-power-bi.md). The versioned API. Synthetic examples only |
| Backup and restore | [10](10-phase-2-1-security.md) and the existing scripts |
| Security | [10](10-phase-2-1-security.md) and `SECURITY.md` |
| Open-source attribution | `LICENSE`, `NOTICE.md`, and [05](05-open-source-strategy.md). No company branding |
| Changelog and conduct | [CHANGELOG.md](../CHANGELOG.md), [CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md) (Contributor Covenant v2.1) |
| GitHub templates | `.github/ISSUE_TEMPLATE/` and `.github/PULL_REQUEST_TEMPLATE.md` — **R2 implemented** |

The release does not require Power BI, a cloud account, MQTT, or Grafana. The minimum Compose file stays the three long-running services plus the existing one-shot setup containers.

## 9. Decisions

Shamsham01 approved the following on 2026-12-10. They are recorded here. They do not by themselves change the approved wording of a manufacturing rule. Implementation still waits until this documentation update is merged.

| # | Approved decision |
|---|---|
| 1 | The sequence in §4. Small pull requests. The existing architecture stays |
| 2 | The operator journey is designed in M1 and implemented only in M4B. M1 adds no temporary shift tracking. Administrators configure calendars. Operators do not create shift schedules. The system suggests the shift; the operator confirms START MY SHIFT. Login time is not shift start or labour start. END MY SHIFT / HANDOVER records the actual end, does not complete the job, and logout is not downtime. Job history continues. An incoming operator can take over unfinished production. Unattended production is explicit. Uncertain periods are flagged for reconciliation |
| 3 | Report Downtime. `JOB_PAUSED` stays the only interruption event |
| 4 | Assembly Area is the user-facing name. Internal `AssemblyCell` stays through M1. Assembly Area stays optional. Both hierarchies remain valid. No dummy areas |
| 5 | Quality policies. The default is explicit confirmation (`FPY_V1`). Good by Default (`GOOD_BY_DEFAULT_V1`) is optional for new jobs: recorded output is good unless scrap or successfully completed rework is reported. Reported first-pass good is processed minus scrap minus successfully reworked. Reported final good is processed minus scrap. No provisionally accepted column. A job keeps the policy version in force when it was created. The historical text of rule R6 stays. Shamsham01 approved the amendment below on 2026-12-10, and it is recorded in [07 R6](07-manufacturing-requirements.md#r6--scrap-and-rework) beside that text |
| 6 | The preferred standard hierarchy in M5. Where it differs from rule R15, the amendment below is the proposal. Resolution stays off until that amendment is approved |
| 7 | Suspension reasons are mandatory. Job switching is unchanged in M1. Suspended jobs stay discoverable and resumable |
| 8 | Operator job creation stays disabled in M1. Future requirements remain: item barcode job creation, production-order barcode lookup, batch quantity entry, and imported schedules. Decision 11 supersedes the role guard. Imported schedules are still not built |
| 11 | The owner (Przem) decided on 11 Dec 2026 that operators must be able to add jobs. Operators take orders from AX and process them in Shoestring, so scanning a job is an instant operation. Automated scheduling comes later. `JOB_CREATION_ROLES` includes `operator` in code. The default is `operator,supervisor,administrator`. Reporting stays refused. An environment value cannot add a role the code does not list. On the operator screen, a scan of an existing job selects it and Start begins it. A scan of an item barcode, item number, or production order creates one job at the current workstation and starts it. A single-unit item plans quantity 1. A batch item asks for the quantity. An unknown code asks the operator to pick the product. The server's idempotency key is the scan plus the resolved item or order. A repeat while that job is open selects it and does not create or start another |
| 9 | Availability calculation tests may land after calendars. Official OEE still needs approved cycle-time standards and valid quality data |
| 10 | The physical Pi desk test is user-reported validation. CI did not test the hardware. Physical barcode scanning remains unverified |
| 12 | **Target Learning v1 auto-activation** (PR #50, merged). When an article has no approved standard, **10** valid observations create version 1 with policy **`AUTO`**. Initial `effective_from` is backdated (PR #55) so mid-job Performance and True OEE can use that standard. Recalibration proposals stay manual |
| 13 | **Operator-coded downtime in Availability** (PR #57, merged). Operator-selectable unplanned or temporary pause reasons set `OPERATOR_RECORDED` and count immediately against Availability and run-level True OEE. Unverified pauses stay excluded |

### Proposed amendment to rule R15

Rule R15, as approved, says the preferred hierarchy is:

1. product + operation + cell + staffing
2. product family + operation + cell + staffing
3. operation + cell + staffing
4. Learning Mode

Observations are stored against product + operation + cell + staffing. The approved text in [07](07-manufacturing-requirements.md) is unchanged.

The preferred hierarchy in decision 6 is:

1. product + operation + Assembly Area + staffing
2. product + operation + workstation + staffing, only where a workstation-specific override exists
3. product family + operation + Assembly Area + staffing
4. operation + Assembly Area + staffing
5. Learning Mode

Assembly Area is the existing cell, so level 1 is the same key as R15's level 1 under a new name. The conflict is the inserted workstation override, which moves the family level, the operation level, and Learning Mode down by one. R15 has no workstation key. The proposal also stores the workstation on the observation as well as the Assembly Area, when each is available. Equivalent workstations share the Assembly Area standard. A workstation with no Assembly Area and no approved override resolves to Learning Mode. No dummy area is created. The family level stays unused until that family is marked comparable, which is the existing R15 safeguard applied to the new level 3.

**Smallest amendment, not yet approved.** Replace only the preferred-hierarchy sentence, and the two behaviour sentences that number the levels and name the observation key, with:

> Preferred hierarchy: (1) product + operation + Assembly Area + staffing; (2) product + operation + workstation + staffing, only where an administrator has approved a workstation-specific override; (3) product family + operation + Assembly Area + staffing; (4) operation + Assembly Area + staffing; (5) Learning Mode. Assembly Area is the existing cell. Try levels 1 → 4 in order and use the first approved standard; if none, the job runs in Learning Mode. Observations store the workstation and the Assembly Area when each is available, including when a fallback standard was used. Equivalent workstations share the Assembly Area standard.

Everything else in R15 stays: administrators may disable fallback levels, fallback standards must be approved, the source level is identified, item-specific observations continue, and products in a family are not assumed to be equally complex. Standard resolution is not implemented until Shamsham01 approves this amendment.

### Amendment to rule R6

Shamsham01 approved the second quotation on 2026-12-10. It is in [07 R6](07-manufacturing-requirements.md#r6--scrap-and-rework), beside the historical explicit-confirmation text. That historical text is unchanged.

Rule R6, as first approved, says default OEE Quality uses First Pass Yield from recorded first-pass good, and that units still awaiting a first disposition are unclassified, not good.

Good by Default is an optional policy, version `GOOD_BY_DEFAULT_V1`, chosen for new jobs and stamped with its effective date. Recorded output is good unless scrap or successfully completed rework is reported. Reported first-pass good is processed minus scrap minus successfully reworked. Reported final good is processed minus scrap. First-pass yield is reported first-pass good divided by processed. Final yield is reported final good divided by processed. These figures are not inspection-confirmed `FIRST_PASS_GOOD` events. Explicit confirmation (`FPY_V1`) is unchanged: unclassified units are not good, first-pass yield uses recorded first-pass good, and final accepted is first-pass good plus reworked-and-accepted. A job keeps the policy version in force when it was created. Selecting a policy does not change figures already recorded for another version. The detailed rework lifecycle remains the explicit-confirmation policy.

**Proposal submitted with M1-c.** This quotation was the wording proposed before approval. It is kept here. It is not the text in 07. It says the figures are not inspection-confirmed `FIRST_PASS_GOOD` events.

> Optional policy Good by Default (`GOOD_BY_DEFAULT_V1`), chosen for new jobs and stamped with its effective date. Recorded output is good unless scrap or successfully completed rework is reported. Reported first-pass good = processed − scrap − successfully reworked. Reported final good = processed − scrap. First-pass yield = reported first-pass good ÷ processed. Final yield = reported final good ÷ processed. These figures are not inspection-confirmed `FIRST_PASS_GOOD` events. Explicit confirmation (`FPY_V1`) is unchanged: unclassified units are not good, first-pass yield uses recorded first-pass good, and final accepted is first-pass good plus reworked-and-accepted. A job keeps the policy version in force when it was created. Selecting a policy does not change figures already recorded for another version. The detailed rework lifecycle remains the explicit-confirmation policy.

**Approved wording.** Shamsham01 approved this on 2026-12-10, to be added beside explicit confirmation and not instead of it. The approved sentence says the figures are reported manufacturing outcomes, not inspection-confirmed FIRST_PASS_GOOD events.

> Optional policy Good by Default (GOOD_BY_DEFAULT_V1), chosen for new jobs and stamped with its effective date. Recorded output is good unless scrap or successfully completed rework is reported. Reported first-pass good = processed − scrap − successfully reworked. Reported final good = processed − scrap. First-pass yield = reported first-pass good ÷ processed. Final yield = reported final good ÷ processed. These figures are reported manufacturing outcomes, not inspection-confirmed FIRST_PASS_GOOD events. Explicit confirmation (FPY_V1) is unchanged: unclassified units are not good, first-pass yield uses recorded first-pass good, and final accepted is first-pass good plus reworked-and-accepted. A job keeps the policy version in force when it was created. Selecting a policy does not change figures already recorded for another version. The detailed rework lifecycle remains the explicit-confirmation policy.

### Still needs approval

| Item | Why it is still open |
|---|---|
| The R15 amendment above | Decision 6 adopts the hierarchy as the plan and keeps resolution off until the rule text is approved. [07](07-manufacturing-requirements.md) must not be edited to match until then |

## 10. Next implementation tasks

The M1–M8 core on this roadmap is **done on `main`**, along with **K1**, **F1**, **L1**, **M3b**, **M3c**, and **R2** community release packaging. Pick up remaining items in an order that matches site risk:

1. **R15 amendment** – If approved, enable fallback resolution and family equivalence (§5.2).
2. **E1** – Broader end-to-end coverage.
3. **M2b-2** – Excel schedule import, only if a later release accepts a dependency. CSV import is implemented.

The Raspberry Pi Compose profile stays unchanged unless a remaining item explicitly requires it.
