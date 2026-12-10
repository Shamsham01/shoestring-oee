# 15 – Remaining development roadmap

Planning document only. It was written against `main` at `410864ff858323db8f624d414c7122471584f006` (PR #19). It does not add application code, migrations, APIs, or screens. It does not deploy, and it does not change the Raspberry Pi install in [12](12-raspberry-pi-pilot.md).

The approved manufacturing rules in [07](07-manufacturing-requirements.md) stay the requirements. This plan says how the remaining work should be sequenced on top of the code that already exists. Where this plan asks for a behaviour the approved rule does not already state, it is marked **needs approval** and is not a change to that rule.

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
9. [Decisions needed](#9-decisions-needed)
10. [First implementation task](#10-first-implementation-task)

## 1. Current status

Reviewed from the models, command services, operator screen, and the Phase 3 design. Empty Django apps (`calendar`, `standards`, `downtime`, `accounts`, `core`) have no tables. The event-type list already reserves names for downtime, standards, and corrections; those names are not a working feature.

### Implemented

| Capability | Where it lives |
|---|---|
| Job creation and lifecycle | `ProductionJob`, `JobState` (`NOT_STARTED`, `IN_PROGRESS`, `SUSPENDED`, `COMPLETED`). Supervisors and administrators create jobs. `JOB_CREATION_ROLES` refuses to include `operator` at startup |
| Manual selection and barcode-compatible lookup | Job list, search, and a scan field. A scan types the job number and Enter selects it. It does not start the job. `scan_to_start` is not a column |
| Quantity recording | `ADDITIONAL` and `CUMULATIVE` on `QUANTITY_RECORDED`. Idempotency key plus fingerprint. Cumulative below the current total is rejected |
| Job switching | `start` of another job suspends the current session in the same transaction (`SESSION_SUSPENDED` then `JOB_STARTED`) |
| Manual downtime, as a pause | `JOB_PAUSED`, `PAUSE_REASON_SET`, `JOB_RESUMED`, and `PauseInterval`. The screen says Pause. Classification is stored and `classification_status` is `UNVERIFIED`. Choosing a planned reason does not remove the time |
| Scrap and rework | Quality commands `first_pass_accepted`, `scrap`, `rework_required`, `rework_accepted`, `rework_scrap`. They do not increase processed quantity. Unclassified units are not good |
| Quality dispositions | `job_quality` projection. `quality_definition` is `FPY_V1`: first-pass good ÷ processed. Final yield is reported beside it. No correction command |
| Event history | Append-only `ProductionEvent`, replayed by `sequence` |
| Basic supervisor reporting | Interruption summary and quality summary on the existing dashboard. These are recorded figures, not OEE |
| PostgreSQL persistence | Events, projections, and `pgdata`. Backup, restore, and the transaction-id watermark exist |
| Raspberry Pi Docker deployment | `docker-compose.pi.yml` and [12](12-raspberry-pi-pilot.md): project `shoestring-oee-pi`, localhost nginx, memory caps, no MQTT and no Grafana |

Also in place, and reused rather than rebuilt: Django 5.2, Django REST Framework, React, Docker Compose, transactional commands, one current session per workstation and per job, personal login, site time zone (`Site.time_zone`, IANA), departments, assembly cells, workstations, products, families, operations, and reason codes. ARM64 images are already built in CI.

### Not fully implemented

Simplified operator workflows, product-catalogue bulk import, schedule import, production-order management, job splitting, a named workstation-transfer policy, shift calendars, operator handover and participation, labour productivity, dynamic Target Learning, the OEE engine, ETA, advanced dashboards, and Power BI.

These names exist only as reserved event types or empty apps: `DOWNTIME_STARTED`, `DOWNTIME_ENDED`, `DOWNTIME_REASON_SET`, `STANDARD_PROPOSED`, `STANDARD_APPROVED`, `STANDARD_REVISED`, `EVENT_CORRECTED`, `EVENT_VOIDED`. The audited planned-quantity revision (rule R16, decision 3a-D1) is not built. After the first production event the planned quantity is locked. There is no `ProductionOrder` table. A job has an optional `external_reference` string and nothing else that groups jobs into an order.

A physical barcode scanner has not been tested. [14](14-phase-3c-pilot.md) records that check. Keyboard-wedge behaviour is covered by typing the job number and pressing Enter.

## 2. Raspberry Pi pilot finding

On 2026-12-10 the site operator reported that the first real Raspberry Pi 5 desk test is complete, and that production tracking, downtime, scrap, and rework were demonstrated on the hardware.

That sentence is the operator's report. This agent did not run that test. GitHub CI did not run it. The checks in [12](12-raspberry-pi-pilot.md) and [14](14-phase-3c-pilot.md) stand as written: those sessions did not use a physical Pi. A physical barcode scanner remains not tested. The operator's report did not include a scanner result.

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

M1, M4A, M4B, M5, M6, M7, and M8 stay in that order. Two places in the code make a safer split inside M2 and M3.

**Schedule import waits until an order exists.** A product row can be imported first: `Product`, `ProductFamily`, and `Operation` already exist, and an import that only writes master data cannot copy a processed quantity. A schedule row is different. The only place to put one today is `ProductionJob`, with `external_reference` as a string. The planned quantity then locks at the first production event, and the revision command that rule R16 requires is not built. Splitting or re-homing those rows later would be a repair of live jobs. The safer sequence is: catalogue import, then the order table and the audited plan revision, then schedule import onto orders. A schedule file never silently creates or overwrites a job that already has production events.

**A split waits until the plan revision exists.** Transfer of a whole suspended job is a smaller step. `start` already opens a suspended job at the workstation named in the command, and past events keep the workstation they were recorded on. A new transfer event would be a second way to do the same session change. Split is not small: the source job's current plan has to shrink to what was already processed, and a linked job has to carry only the remainder, with processed quantity 0. The database rejects a plan change after the first event. So the revision command is its own pull request, and split comes after it. Both must refuse a plan below the quantity already processed.

**M1 does not introduce a second downtime model.** Manual interruption is the pause (`JOB_PAUSED` and `PauseInterval`). The reserved `DOWNTIME_*` types are unused. A Report Downtime button should call the existing pause command. Sensor input, later, closes the same kind of interval once. Rule R4's union of overlapping losses stays one record.

**Official Availability stays behind a calendar.** M1 suspend and downtime must not mark time as scheduled non-production. `classification_status` stays `UNVERIFIED` until M4A can compare a reason with the calendar. `ReasonCode.is_planned_stop` is not set from the operator screen. Rule R5 and decision 3a-D2 already require this: unverified time is neither confirmed planned nor confirmed unplanned, and official Availability is withheld where that data is missing.

**Participation comes before any stored Target Learning observation.** Rule R11 groups observations by staffing, and staffing comes from participation intervals (rule R7). An observation written before those intervals exist would have no staffing key. Backfilling one later would invent it. M5 may be designed earlier. It does not insert an observation row until M4B is in place, and it does not approve an observation until productive time excludes recorded pauses and identified rework time. Rework duration is not stored today. A quality event has no session and does not move the production clock. The first M5 schema change is a rework-time marker that adds no processed quantity. Approval stays manual and stays off until that accounting exists.

**The OEE engines stay independently testable.** Availability needs the calendar and the pause intervals. Quality for OEE is the existing `FPY_V1` ratio, which is already computed and is not itself an OEE figure. Performance needs an approved standard version. The product of the three is official OEE only when all three inputs exist for that period. M6 may land the Availability function as soon as M4A is accepted, with fixture tests and no screen. The dashboard milestone still waits until the engines return an explicit "not available" result.

**Assembly Area is a label, not a migration, in M1.** The hierarchy Site → Department → Assembly Area → Workstation is already possible: `Department` belongs to a site, `AssemblyCell.department` is optional, and `Station.cell` is optional. Events, sessions, and jobs store `cell` as null when no area was chosen. A shared tablet is a workstation with no cell. That is a valid shape. M1 renames the words the operator and administrator see. It does not rename the `AssemblyCell` model, the `cell` columns, or the table. A Django rename would rewrite constraints and historical foreign keys without changing behaviour. It also does not insert an Assembly Area to fill a null. Site → Department → Workstation, with no area, remains valid. A workstation has no department of its own; the department is the area's department, and a workstation with no area has no department. Filters that need a department use that path and show "no department" when the path is empty.

Nothing in this sequence rebuilds job lifecycle, quantity recording, pause, quality dispositions, auth, or the Compose install.

```
M1  operator wording and workflow, on the commands that exist
M2a product catalogue CSV
M3a order table (nullable on existing jobs) and the R16 plan revision
M2b schedule CSV onto orders
M3b transfer of a suspended job, then split of remaining plan
M4A shift calendar
M4B participation, handover, labour time
M5  Target Learning, approval last
M6  Availability, Performance, Quality, OEE, ETA
M7  React dashboards
M8  reporting views, export, community release docs
```

M2a may be reviewed in parallel with the later M1 pull requests. It must not be merged in a way that writes jobs. M6 Availability tests may start after M4A, before M5 finishes. Official Performance and official OEE wait for approved standards.

## 5. Milestones

Each milestone below is **planned**. The "reuse" lines are the implemented pieces the work must call.

### M1 – Operator experience

**Business objective.** An operator records output, downtime, scrap, and rework from the job they are on, and can suspend or finish that job without losing what was already recorded.

**Technical scope.**
- Primary actions on the work screen: Record Output, Report Downtime, Record Scrap, Record Rework.
- Secondary actions: Suspend Job, Complete Job. Start stays the way a job becomes current.
- The words change. Report Downtime calls the existing pause command (`JOB_PAUSED`, then a reason, then resume). The pause event stays. The reserved `DOWNTIME_*` types stay unused.
- Suspend Job is the existing suspend path (`SESSION_SUSPENDED`, job status `SUSPENDED`, session ended, workstation released, history kept). It gains a required reason. That reason is stored on the event. It is not a planned-stop flag and it does not change `classification_status`. Switching jobs keeps the current behaviour: one transaction, end reason `SUSPENDED_SWITCH`, the job stays open. Whether a switch also asks for a typed reason is decision D6.
- Resume is start of a suspended job. Quantities, quality, downtime, and events stay on the same job.
- Quality policy is a site setting. **B, explicit confirmation, is the recommended default**, because that is what the screen and `FPY_V1` do now. **A, good by default**, lets the operator move on without tapping first-pass accepted. Units left that way stay unclassified. They are not written as `FIRST_PASS_ACCEPTED` and they are not inspection-confirmed. Official first-pass yield ignores them. This needs approval (decision D4) because rule R6 does not define an assumed-good policy.
- Scrap and rework are offered on the work screen and call the existing quality commands. The words are Record Rework (`rework_required`), Rework Completed (`rework_accepted`), and Scrap After Rework (`rework_scrap`). First-pass scrap stays the Scrap action. The Quality tab remains as the disposition summary so the current tests still have that screen. Both entry points use one API.
- Record Output and Complete show the resulting processed total before the command is sent, and they show whether the entry is an addition or a new cumulative total. A second tap of the same command reuses the idempotency key. The quantity engine is unchanged.
- A completed job opens read-only. Its history and quality stay visible. The work actions are absent.
- Suspended jobs are easier to find and start again: the open-job list already returns `SUSPENDED` jobs; the screen gains a clear suspended group and a resume action that calls `start`.
- User-facing "Assembly Cell" becomes "Assembly Area" in the operator and administrator copy. Workstation stays workstation. No Assembly Area row is created for a workstation that does not have one.

**Reuse.** Production commands, quality commands, `JobState`, `PauseInterval`, `job_quality`, the operator shell, `JOB_CREATION_ROLES`, and the existing idempotency behaviour.

**Database changes.** None in the first pull request. A later M1 pull request may add one site setting for the quality policy if it cannot live in the existing environment configuration. It does not add a quantity category. It does not rename `AssemblyCell`. Suspend stores its reason in the existing event `payload` unless a review shows the payload cannot be rebuilt into the projection; only then does a single column get its own pull request.

**API changes.** The existing command paths stay. Suspend accepts a required reason field. A read of site settings exposes the quality policy. No new disposition endpoint.

**Frontend changes.** Work-screen actions, dialogs, suspended and completed presentation, and the visible Assembly Area label. The Quality tab stays.

**Dependencies.** None on M2–M8. Depends on the implemented Phase 3 commands.

**Pull requests.**

| PR | Scope | Complexity |
|---|---|---|
| M1-a | Work-screen actions and words, mapped to existing commands. Dialogs show the resulting total. Suspend still uses today's payload. Assembly Area is a label. Tests extended | Small |
| M1-b | Required suspend reason on the existing suspend command, with no availability classification. Switch behaviour unchanged unless D6 says otherwise | Small |
| M1-c | Quality policy setting. Default B. Policy A does not write `FIRST_PASS_ACCEPTED`. Administrator section in [08](08-admin-configuration-guide.md) | Medium if it needs a column, otherwise small |
| M1-d | Suspended-job grouping, resume, and read-only completed jobs | Small |

**Acceptance criteria.**
- Record Output of an additional 4, then a cumulative 4, stores one increment of 4 and a rejected or zero-increment second interpretation is visible before save. A replay of the same key does not add 4 again.
- Report Downtime writes `JOB_PAUSED`. Resume writes `JOB_RESUMED`. The interruption still appears on the supervisor interruption summary. The summary still does not call it Availability.
- Record Scrap, Record Rework, Rework Completed, and Scrap After Rework match the current quality tests for `scrap`, `rework_required`, `rework_accepted`, and `rework_scrap`. Processed quantity is unchanged. Unclassified units remain unclassified under policy A and under policy B.
- Suspend Job ends the session, leaves the job `SUSPENDED`, frees the workstation, keeps processed quantity and quality, and stores a reason. A following start at that workstation is allowed. No pause row is reclassified as planned non-production.
- A completed job has no Record Output, Report Downtime, Record Scrap, Record Rework, Suspend, or Complete action.
- A workstation with no assembly area still records production. The database gains no new `AssemblyCell` row from opening that screen.
- Existing backend, frontend, and browser tests still pass, plus the new cases above.

**Automated tests.** Extend `backend/tests/test_production_commands.py`, `backend/tests/test_quality.py`, `frontend/src/test/operator.test.jsx`, and the relevant Playwright specs. Add a policy A test that asserts `first_pass_good` stays 0 when the operator does not confirm. Rebuild projections and assert the same totals.

**Migration risks.** A rename of `AssemblyCell` in this milestone would touch every event and session foreign key for a label change. Leaving the stored name avoids that. A quality-policy column must default to explicit confirmation so existing sites do not change meaning on migrate. A suspend reason must not be written into `is_planned_stop` or into a pause classification.

**Complexity.** Small overall, medium only if the policy needs a column.

### M2 – Administrator bulk import

**Business objective.** An administrator can load a large product catalogue, and later a schedule, see what will change, and commit it without damaging jobs that already have history.

**Technical scope.** Two deliveries, in the order in [§4](#4-recommended-sequence).

**M2a – products.** Columns: item number (`Product.code`), description, family, active flag, and an optional operation mapping. CSV first. Excel is a later pull request, and only if it can use a library already approved; otherwise it stays out rather than adding a dependency. The file is previewed: rows to create, rows to update, duplicates inside the file, unknown families, and rows that will be rejected. Commit is one transaction. Families are created or matched by code. Import history stores who imported which file, the counts, and the row errors. A second import of the same item updates description, family, active flag, and operation mapping. The item number does not change once a job references that product. Nothing deletes a product that jobs reference; inactive is the off switch.

**M2b – schedule.** Columns: production order number, item, planned quantity, operation, workstation, optional start, due date, and priority. CSV first. Validation finishes before any row is committed. The natural key is the order number at that site. Re-import is idempotent: the same file does not create a second order. An update changes the order's plan fields. A cancelled flag marks the order cancelled and does not delete jobs. If any linked job has a production event, the import will not change that job's product, operation, processed quantity, or quality, and it will not lower the order quantity below the sum already processed. Creating the execution jobs from an order is a separate, explicit action, not a side effect of the file. The file keeps a path for a future ERP feed: the same order number and the same validation, another source later. No ERP client is built here.

**Reuse.** `Product`, `ProductFamily`, `Operation`, `Station`, `Site`, Django admin authentication, and, for M2b only, the order model from M3a. Job creation remains the existing command when an administrator explicitly creates a job.

**Database changes.** M2a: one migration for a product description (the current `name` stays the short name; description is new) and one optional product-to-operation table. A second migration, its own pull request, for import-history tables. M2b: no job columns. It writes the order rows from M3a. It does not add a second order identity.

**API changes.** Administrator-only preview and commit endpoints for each file type. Operators receive the same 403 they receive for other admin actions. Reads of import history are administrator-only.

**Frontend changes.** An administrator import screen: choose file, preview, commit, and a history list. It can be a simple React page. It is not the operator work screen.

**Dependencies.** M2a depends on M1 only for wording of Assembly Area in any new admin copy. It does not depend on M1 being finished. M2b depends on M3a.

**Pull requests.**

| PR | Scope | Complexity |
|---|---|---|
| M2a-1 | Description and optional operation mapping | Medium |
| M2a-2 | CSV preview, validation, commit, duplicates, family create-or-map | Medium |
| M2a-3 | Import history and row errors | Medium |
| M2b-1 | Schedule preview and commit onto orders, after M3a. Cancellation, idempotent re-import, refusal to rewrite a job that has events | Large |
| M2b-2 | Excel, only with no new required dependency, otherwise left documented as not in this release | Small or skipped |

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

**Definitions, matching the code that exists.**
- A **production order** is the planned commercial quantity. It is new.
- A **production job** is one execution of a product and operation with its own planned quantity and its own events. This is today's `ProductionJob`.
- A **production session** is one run of one job at one workstation, from start to suspend or complete. This is today's `ProductionSession`. One current session per job and per workstation stays.

An order has many jobs. A job has many sessions, one current at a time. Outstanding quantity on the order is the order's current plan minus the sum of processed quantity on its jobs. Sessions do not hold a second copy of that quantity.

**Technical scope.**
- M3a adds `ProductionOrder` and a nullable foreign key from job to order. Existing jobs stay valid with a null order. No dummy order is inserted for them. The audited plan revision from rule R16 is the same milestone, in its own pull request before any split: original plan preserved, new plan, time, reason, and user stored as events, rejected when the new plan is below processed quantity. Operators cannot revise.
- M3b transfer. A suspended job can be started at another authorised workstation. The job id, processed quantity, quality events, and earlier workstation attribution stay. The new session records the new workstation. Operator participation, once M4B exists, stays on the intervals already closed. Until M4B, transfer does not invent participation. Authorised, for the first version, means an active workstation at the same site. A compatibility list (operation allowed at a workstation) is a later pull request, because that table does not exist. The implementation extends `start` with those checks. It does not add a parallel transfer event that also moves quantity.
- M3c split. Remaining planned quantity becomes a new job linked to the same order. The source job's current plan becomes its processed quantity, through the revision command, with a recorded reason. The new job has processed quantity 0, its own id, and its own job number. Processed quantity, scrap, rework, and production time are not copied. There is no merge.
- Future operator policies, after the order model and only when an administrator turns them on: scan an item and create a single-unit job (planned quantity defaults to 1), scan an item and enter a batch quantity, scan an existing order, or select an imported job. A repeated scan does not create a second job. The server's idempotency key is the scan plus the resolved item or order, not the operator's click count. `JOB_CREATION_ROLES` today refuses `operator` at process start. Allowing operators to create jobs is an explicit code change to that guard, reviewed on its own, not a silent environment edit. This needs approval (decision D7).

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
| M2b | Schedule import (see M2). Sequenced here, after M3a-1 | Large |
| M3b | Transfer by extending `start`. Same job id. No quantity copy | Medium |
| M3c | Split of remaining plan. Depends on M3a-2 | Large |
| M3d | Operator create-from-scan policies, only after D7 and the role-guard change | Large |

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

**Business objective.** The site can see who was on a job, hand a job to the next person, and keep labour time separate from the time the job was open.

**Technical scope.** Full behaviour is in [§6.2](#62-participation-handover-and-labour). Authentication session, participation interval, workstation production session, and job lifecycle are four different things. Login time is not labour time. Logout does not complete a job and does not end a production session. That last part is already true and must stay true.

**Reuse.** `recorded_by` on events, personal login, `Actor` and `actor_method`, production sessions, and the rule that signing out leaves the session running.

**Database changes.** One migration for participation intervals: operator, job, workstation, start, end, shift (nullable until a calendar resolves it, then required when M4A returned `ok`), status, and data-quality flags. A unique constraint prevents a second open or overlapping interval for the same operator and the same job. Different operators may overlap.

**API changes.** Join, leave, and END MY SHIFT / HANDOVER. Handover closes the outgoing interval, leaves the job, quantities, downtime, and quality in place, and opens the incoming interval when the incoming operator signs in and takes over. The job history stays one job.

**Frontend changes.** Join, leave, and the handover action on the work screen. A visible state when production is running and no operator interval is open. Uncertain intervals are labelled. The screen does not show a labour total as if it were OEE Performance.

**Dependencies.** M4A, so a resolved shift can be stored. Before any M5 observation row. Before staffing-aware standards.

**Pull requests.**

| PR | Scope | Complexity |
|---|---|---|
| M4B-1 | Participation intervals, join and leave, overlap rules, production-with-no-operator state | Medium |
| M4B-2 | END MY SHIFT / HANDOVER. Job stays open. Logout still does not stop production | Medium |
| M4B-3 | Attribute events to a shift for reporting context. Uncertain quantity attribution keeps `occurred_at` and is flagged. No invented timestamps | Medium |

**Acceptance criteria.** See [§6.2](#62-participation-handover-and-labour).

**Automated tests.** Two operators for 30 minutes yield 30 minutes elapsed and 60 minutes labour. The same operator cannot have two overlapping intervals on one job. A different operator can. Handover leaves one job, one processed total, and two intervals. Logout during an active session leaves the session `ACTIVE` or `PAUSED` as it was. A quantity event keeps its original `occurred_at` when the shift is uncertain.

**Migration risks.** Treating `recorded_by` as an interval would count every command as labour and would miss the time between commands. Intervals are stored on their own and are not derived by guessing between events. A unique constraint that forbids any overlap on a job would make team production impossible; the constraint is per operator and job.

**Complexity.** Medium.

### M5 – Target Learning

**Business objective.** The site can learn a cycle time from its own production, see it beside any approved standard, and adopt a standard only by an explicit decision.

**Technical scope.**
- An observation stores product, family, operation, workstation, assembly area when the job or session had one, staffing arrangement, productive duration, completed quantity, timestamp, and data-quality flags. It does not store a dummy assembly area.
- Sources include single-unit entries, a batch, a partial quantity, work that crosses a shift, a staffing change, identified rework time, excluded downtime, and outliers. A batch of 20 is one observation with quantity 20, not 20 observations (rule R1). An entry of several units on a single-unit job is one observation, flagged, as point P1 in [07](07-manufacturing-requirements.md).
- Productive time is the session time minus recorded pause intervals and minus identified rework time. The same second is not attached to two observations. The accumulation rule in [04 §10](04-data-architecture.md#10-cycle-time-observation-design-documented-not-implemented) is the starting design: a quantity confirmation closes one window.
- Rework time needs a marker before any observation is approved. The marker does not add processed quantity and does not change `job_quality` counts.
- Resolution hierarchy requested for this plan: (1) product + operation + workstation + staffing, (2) family + operation + workstation + staffing, (3) operation + workstation + staffing, (4) Learning Mode. Levels can be turned off. Fallback standards are approved standards. The source level is stored on the resolution. Item-specific observations keep being stored when a fallback is used. Family members are not assumed to be equally complex (rule R15's default: level 2 is off until a family is marked comparable).
- This hierarchy uses the workstation. Approved rule R15 uses the assembly cell. Those keys differ, and many workstations have no cell. Decision D5 has to confirm the key before M5-2 is merged. Until then, observations store both the workstation and the assembly area when one exists, and no standard is resolved.
- Approved standard cycle time and rolling observed cycle time are separate fields. The rolling value never overwrites an approved version. Minimum observations, rolling window, and data-quality thresholds are settings. A proposed standard is a row waiting for a person. Default approval policy is manual (rule R10). Automatic approval is a later setting, default off. Versions keep effective dates and the observations they used. An unapproved or provisional standard is not available to official OEE.

**Reuse.** Quantity events, pause intervals, sessions, `FPY_V1` (quality stays out of the cycle time), participation from M4B, calendar exclusions from M4A, and the pure-Python engine layout under `backend/engines/`.

**Database changes.** One migration for the rework-time marker. A later migration for observations. A later migration for proposed and approved standard versions. Three schema changes, three pull requests.

**API changes.** Read observations and their flags. Supervisor review: accept or reject a flag, audited, no delete. Propose and approve a standard version. Read the rolling value and the approved value side by side. No OEE endpoint.

**Frontend changes.** A supervisor review list. Not the M7 dashboard. The operator screen does not show a Performance percentage.

**Dependencies.** M4A and M4B. Rework-time marker before approval. Decision D5 before resolution is enabled.

**Pull requests.**

| PR | Scope | Complexity |
|---|---|---|
| M5-1 | Rework-time marker. No processed-quantity change. No observation row | Medium |
| M5-2 | Observation capture, batch weight 1, no double-counted time, flags. No approval and no resolution | Large |
| M5-3 | Rolling observed time, proposal, manual approval, versions. Resolution only after D5 | Large |

**Acceptance criteria.**
- A batch of 20 processed in one confirmation is one observation with quantity 20 and weight 1.
- Two quantity confirmations on one job produce two observations whose productive times sum to the job's productive time, pauses excluded.
- Rework time is excluded from the learning duration by default and is still visible on the observation as excluded time.
- An outlier is flagged and kept. Rejecting it records the reviewer and leaves the row in place.
- Approving a standard creates the next version. The previous version's value is unchanged. The rolling average can move while the approved value stays.
- With no approved standard, resolution is Learning Mode and official Performance is absent.
- A family fallback is used only when that family is marked comparable and level 2 is enabled.

**Automated tests.** Engine tests with fixtures for batch weight, partial quantities, pause exclusion, rework exclusion, cross-shift windows, staffing change (two arrangements, two observations), outlier retention, and version immutability. A projection or derivation rebuild reproduces the same observations. No test approves an observation that still has unverified productive time.

**Migration risks.** Creating an observation from every session end would treat unfinished time as a cycle time. The quantity-confirmation rule avoids that. Storing the standard on the product row would let a later approval change last month's value; versions with effective dates avoid that. Combining staffing arrangements by default would break rule R11.

**Complexity.** Large.

### M6 – Independently testable engines

**Business objective.** Availability, Performance, Quality, OEE, and ETA are defined once, in pure functions, and every later screen and export calls those functions.

**Technical scope.**
- Availability = operating time / planned production time.
- Performance = ideal production time / operating time.
- Quality = first-pass good / total processed (`FPY_V1`).
- OEE = Availability × Performance × Quality.
- Operating time and planned production time come from the calendar and from recorded sessions and pauses. Ideal time is processed quantity × the approved standard version effective at that time. Mixed products use each product's own standard. A historical period uses the version effective then, not the version approved later.
- The same function is the only definition used by M7 and M8.
- If the calendar is missing or in conflict, if quality inputs are missing, or if an approved standard is missing, the function returns not-available for the figure that needs that input. It does not return 0 or 1. Official OEE requires all three. Performance requires an approved standard. Provisional Target Learning values are not that standard.
- ETA uses remaining quantity, the approved standard, the recent observed rate, planned breaks, the calendar, and the current session state. An estimate from an approved standard and an estimate from the recent observed rate are different results and are labelled differently. An ETA is not an OEE figure.
- Downtime inside planned production reduces operating time only once the calendar has confirmed the period and the pause classification is no longer `UNVERIFIED`. A reason an operator selected does not, by itself, remove time. Overlapping pauses at one workstation are one loss. Sensor overlap, when sensors exist, uses that same union (rule R4).

**Reuse.** `engines/quality.py` and `engines/quantities.py` for the Quality ratio. Calendar read model. Approved standard versions. Pause intervals. The engines stay free of Django imports, as the current engines are.

**Database changes.** Optional materialised period rows, in their own pull request, after the functions are tested. They store the definition version, the standard version ids, and the not-available reason. They are a cache. Rebuild deletes and recomputes them. They are not events.

**API changes.** Read-only period endpoint that returns the engine result, including not-available. No write path that "sets" OEE.

**Frontend changes.** None required to finish the engines. A developer-facing fixture page is unnecessary. M7 is the screen.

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

**Migration risks.** A cached OEE row that omits the standard version id cannot be reproduced. The cache either stores those ids or it is not stored. Calculating Availability from the sum of job durations would contradict [04 §11](04-data-architecture.md#11-oee-calculation-principles-approved-engine-not-implemented) and decision 3a-D2.

**Complexity.** Medium. The risk is a wrong definition, which is why the functions land before any dashboard.

### M7 – React dashboards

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

The calendar defines planned production time. It also defines scheduled non-production. Recorded downtime is the pause interval. Operating time is planned production time minus recorded downtime that the calendar and a verified classification both treat as a loss. Unclassified time is a pause that is still `UNVERIFIED`. Unexplained idle time is planned production time in which the workstation had no session and no recorded downtime. Those six are different numbers. An operator's choice of a planned reason does not move a pause into scheduled non-production. Decision 3 does that only when the calendar shows scheduled non-production, or when a supervisor confirms it.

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

Login time is not labour time. A person can be signed in and not on a job. A job can be in progress with no participation interval; that state is shown as production with no operator, not as a guessed operator. Logout does not end the production session and does not complete the job.

Join and leave record the interval. A staffing change is a join or a leave, not a new job. The same operator and the same job cannot have overlapping intervals. Two operators on one job may overlap. Uncertain intervals are flagged and are not converted into productive time.

END MY SHIFT / HANDOVER closes the outgoing participation, leaves the job unfinished, and leaves quantities, downtime, and quality on that job. The incoming person signs in and takes over, which opens their interval. The job history is one job. A shift boundary does not complete the job and does not start a second job by itself.

Events are attributed to the shift that contains their `occurred_at` when the calendar can resolve that workstation. A job that spans shifts keeps one history and appears in each shift's time. A downtime interval that crosses a boundary is split for the report and kept as one pause. A quantity stays at the timestamp it was recorded. If the shift that produced it is uncertain, the original timestamp remains and the quantity is flagged `uncertain_shift_attribution` (decision 2). No historical output timestamp is invented. A supervisor may later add an attribution event that references the original and does not replace it. Affected shift-level OEE stays provisional until that is resolved. Whole-job totals do not wait for it.

Labour time is the sum of participation intervals, with one operator's own overlaps counted once (rule R7). Two operators for 30 minutes are 30 minutes of production elapsed time and 60 minutes of labour. Labour productivity uses labour time. OEE Performance uses productive production time. It does not use the summed labour minutes.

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

Settings already specified here, all **planned**:

| Setting | What it does | Recommended default | When to change | Effect on metrics | Risk if wrong | Example |
|---|---|---|---|---|---|---|
| Quality policy | Chooses whether the work screen treats untouched units as needing an explicit good confirmation | B, explicit confirmation | A site that records scrap and rework only, and does not tap good for every unit | Policy A leaves those units unclassified. First-pass yield does not count them as good | Treating policy A as first-pass good would overstate Quality | Example Site, policy B: 4 processed and 3 confirmed good is FPY 3/4. The last unit stays unclassified |
| Catalogue import commit mode | Whether a file with any invalid row is rejected as a whole | Reject the whole file | A large file where partial loads are reviewed one group at a time | None until jobs are created from the imported master data | A partial load can create families the administrator did not notice | A 2,000-row CSV with one unknown family commits nothing |
| Operator job creation | Whether operators may create a job from a scan or a selection | Off. The process refuses `operator` in `JOB_CREATION_ROLES` | Only after decision D7, and only by the reviewed code change | Extra jobs become extra processed totals if scans repeat | A repeated scan creating a second job double-counts the order | Scan of item `A100` twice creates one single-unit job |
| Standard approval | Who may copy a rolling observed time into an approved version | Manual | A later phase may add automatic approval | Official Performance uses only approved versions | Automatic approval would change the meaning of 100% Performance without a person | Rolling 90 seconds, approved standard still 120 seconds |
| Fallback levels | Which standard keys may be used when a more specific key has no approved standard | Level 2 off until the family is marked comparable. Levels 1 and 3 on. Level 4 is Learning Mode | When a family really shares one assembly method | Performance uses the named level | An unmarked family fallback treats unlike products as the same | Family `WIDGETS` unmarked: a new product stays in Learning Mode |

## 8. Community release

M8 collects the operator-facing and administrator-facing set. Pieces that already exist are updated, not rewritten from scratch.

| Document | Role |
|---|---|
| Install | README quick start and Compose. Already exists |
| Raspberry Pi | [12](12-raspberry-pi-pilot.md). Procedure unchanged by this plan |
| Administrator | [08](08-admin-configuration-guide.md), including every new setting in the form in §7 |
| Operator | [13](13-operator-guide.md), updated when M1 changes the words on the screen |
| Shifts | New section, written with M4A, labelled with the calendar rules in §6.1 |
| Target Learning | New section, written with M5, including manual approval and Learning Mode |
| OEE | New section, written with M6, with the four formulas and the not-available cases |
| Import templates | Synthetic CSV headers for catalogue and schedule, written with M2 |
| Examples | Example Site and further synthetic fixtures. No real plant data |
| Backup and restore | [10](10-phase-2-1-security.md) and the existing scripts |
| Security | [10](10-phase-2-1-security.md) and `SECURITY.md` |
| Open-source attribution | `LICENSE`, `NOTICE.md`, and [05](05-open-source-strategy.md). No company branding |

The release does not require Power BI, a cloud account, MQTT, or Grafana. The minimum Compose file stays the three long-running services plus the existing one-shot setup containers.

## 9. Decisions needed

These need Shamsham01's approval before the pull request that depends on them is opened. This roadmap does not implement them.

| Id | Decision | Recommendation |
|---|---|---|
| D1 | Confirm the sequence in §4, in particular schedule import after the order table, and split after the R16 revision command | Adopt it. Importing schedules as jobs now would lock plans that the code cannot legally revise |
| D2 | User-facing Report Downtime while the stored event remains `JOB_PAUSED` | Adopt it. A second downtime event type would split the interruption record rule R12 and rule R4 already describe |
| D3 | User-facing Assembly Area, stored model still `AssemblyCell`, no dummy areas, no table rename in M1 | Adopt it. The optional hierarchy is already in the foreign keys |
| D4 | Quality policy A never writes `FIRST_PASS_ACCEPTED`. Default remains policy B | Adopt it. It keeps `FPY_V1` and the current "unclassified is not good" behaviour |
| D5 | Standard resolution key: workstation, as this plan states, or assembly cell, as rule R15 states | Approve a key before M5-3. Observations can store both. Resolution stays off until the choice is made. A cell-only key cannot serve a workstation that has no assembly area without a dummy area |
| D6 | A required reason on explicit Suspend Job. Switch keeps today's confirmation and `SUSPENDED_SWITCH` | Adopt the suspend reason. Leave switch as it is unless a typed reason on every switch is wanted |
| D7 | Operators creating jobs from a scan or a selection | Leave off until a later reviewed change to `JOB_CREATION_ROLES`. The current process refuses `operator` |
| D8 | M6 Availability tests may merge after M4A, before Target Learning is finished. Official OEE still waits for approved standards | Adopt it. The function is independently testable and it keeps the dashboard honest |
| D9 | The operator's Pi report in §2 is accepted as a report, and the earlier "physical Pi not tested by CI" lines stay | Adopt it. The scanner stays not tested |

## 10. First implementation task

After this plan is approved, the first code change is **M1-a**: the work-screen actions and words, calling the commands that already exist, with no migration and no new event type. Record Output, Report Downtime, Record Scrap, and Record Rework become the primary actions. Suspend Job and Complete Job stay secondary. Report Downtime calls pause. The scrap and rework actions call the existing quality commands. Dialogs show the total the command would store. Assembly Area is a label. The Pi profile is not edited.

That task is not part of this pull request.
