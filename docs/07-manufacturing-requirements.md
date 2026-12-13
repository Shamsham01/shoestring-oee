# 07 – Manufacturing Requirements Baseline

Phase 2.1 deliverable. This is the formal requirements baseline for Shoestring OEE: the 16 manufacturing rules approved by Przem on 2026-12-09, plus the cross-cutting data safeguards. They are **permanent requirements**. Later phases implement them; they do not reinterpret them. If an implementation finds a technical conflict, it records it in §4 and asks for a decision instead of choosing silently. The five conflicts found in Phase 2.1 were decided by Przem on 2026-12-09; §4 records those decisions, which are approved requirements with the same standing as the rules.

How to read each rule:

| Field | Meaning |
|---|---|
| Approved rule | The approved text, verbatim. This is the source of truth. |
| Business purpose | Why the rule exists, in plain manufacturing terms. |
| Approved behaviour | What the system does, restated as testable behaviour. Nothing here goes beyond the approved text; where detail is a design proposal it says so and points to [09](09-phase-3-design.md). |
| Configuration options | Settings an administrator can change, with the default. All are **planned** until the admin guide ([08](08-admin-configuration-guide.md)) marks them implemented. |
| Data requirements | What must be stored to deliver and audit the behaviour. |
| Validation safeguards | What the system must reject, flag or prevent. |
| Acceptance criteria | Checks that must pass (as automated tests where possible) before the rule counts as delivered. |
| Implementation phase | Phase(s) from the [roadmap](03-development-roadmap.md) that deliver it. |

Terms: a **job** is a planned piece of work (product, operation, planned quantity). A **session** is a period when a job is actively being worked at a workstation. A **workstation** is the `Station` record (a shared PC or tablet, usually at one assembly cell). **Processed** units are units that went through the operation, whatever their quality outcome (see [04 §7](04-data-architecture.md#7-production-quantity-model)).

## Contents

1. [The 16 rules](#1-the-16-rules)
2. [Additional data safeguards](#2-additional-data-safeguards-ah)
3. [Traceability: rules to phases](#3-traceability-rules-to-phases)
4. [Approved decisions on technical conflicts](#4-approved-decisions-on-technical-conflicts)
5. [Phase 2 open questions (04 §12) resolved by these rules](#5-phase-2-open-questions-04-12-resolved-by-these-rules)

## 1. The 16 rules

### R1 – Production job types

**Approved rule.** Support single-unit and batch production with one consistent production model. Single-unit jobs default to quantity 1. Batch jobs support configurable quantities. A batch-level cycle-time observation must not be counted as multiple independent observations.

**Business purpose.** Many cells build one item at a time; others build batches. Both must flow through the same screens, events and reports so results are comparable. Learning from a batch of 50 as if it were 50 separate timings would make the standard look far more certain than it is.

**Approved behaviour.**
- One job model with a quantity mode: `SINGLE_UNIT` or `BATCH`.
- A new single-unit job gets planned quantity 1 unless the user enters another value. 1 is a default, not a restriction (Decision 1, §4). Phase 2's database constraint forcing exactly 1 is removed in Phase 3a.
- A batch job takes the planned quantity entered by the user.
- A batch produces **one** cycle-time observation (elapsed productive time divided by units gives time per unit, but the observation carries a weight of one, not N).

**Configuration options.** Default quantity mode per product or operation (planned; default `SINGLE_UNIT`). Default batch size per product (planned; no default, must be entered).

**Data requirements.** Job: quantity mode, planned quantity. Observation (Phase 5): job, units covered, observation count = 1 for a batch.

**Validation safeguards.** Planned quantity ≥ 1. Learning code must never multiply a batch observation by its quantity when counting samples. Changes to the planned quantity after production starts follow R16 (Decision 1).

**Acceptance criteria.**
1. Creating a single-unit job without a quantity stores planned quantity 1; creating one with planned quantity 3 is accepted (Decision 1).
2. A batch job stores the entered quantity.
3. Both job types use the same start, pause, quantity and complete commands.
4. A completed batch of N units yields exactly one observation with `units = N` and a sample weight of 1.

**Implementation phase.** Job model and commands: Phase 3. Observation weighting: Phase 5.

### R2 – Production start methods

**Approved rule.** Support manual job selection, barcode job selection, manual Start button, configurable scan-to-start. Barcode scanning is optional; manual operation works without scanners. Both methods use the same backend production-start command. Scan-to-start must be explicitly enabled by workstation configuration.

**Business purpose.** Some sites have barcode travellers, many do not. The system must be usable with a mouse or touchscreen alone, and scanners must not create a second, differently behaving path.

**Approved behaviour.**
- The operator can pick a job from a list or search box, or scan its barcode; both just *select* the job.
- Starting always requires pressing Start, unless the workstation has scan-to-start enabled, in which case a successful scan both selects and starts.
- Every start, whichever way it was triggered, calls the same backend start command; the event records how it was triggered (`source` = `OPERATOR_UI` or `SCANNER`).

**Configuration options.** Per workstation: `scan_to_start` (planned; default **off**). Per site: barcode patterns used to recognise a job number (planned; default: the scanned text is the job number).

**Data requirements.** Workstation setting `scan_to_start`. Start event: job, workstation, source, operator, occurred time.

**Validation safeguards.** A scan for an unknown job, a completed job or a job at another site is rejected with a clear message and starts nothing. Scan-to-start on a workstation that has not enabled it only selects.

**Acceptance criteria.**
1. With no scanner, an operator can select and start a job.
2. A scan selects a job and does not start it while `scan_to_start` is off.
3. With `scan_to_start` on, one scan starts the job.
4. API tests prove that UI and scanner starts produce identical event shapes apart from `source`.

**Implementation phase.** Phase 3 (the start command, keyboard-wedge barcode input and the workstation setting). Pi-attached scanner service: later (optional module).

### R3 – Quantity reporting

**Approved rule.** Support completion-only and incremental quantity recording. Operators may enter additional quantity or cumulative completed quantity; the backend distinguishes these methods. Prevent duplicate quantity reporting. Preserve all quantity events.

**Business purpose.** Some operators count as they go, others only at the end. Some think "I did 5 more", others "I have done 35 so far". Both are natural; neither may double-count, and the record must show exactly what was entered.

**Approved behaviour.**
- Quantity can be entered during the job (incremental) or only when completing it (completion-only).
- Each entry states its method: `ADDITIONAL` ("5 more") or `CUMULATIVE` ("35 in total").
- The backend converts a cumulative entry into the increment since the last known total and stores both the entered value and the derived increment.
- A retried submission (same idempotency key) returns the original result and creates nothing.
- Quantity events are never deleted or edited; mistakes are corrected with a correcting event.

**Configuration options.** Per site or operation: allowed entry methods (planned; default both) and default method shown to operators (planned; default `ADDITIONAL`). Per site: whether completion requires a final quantity (planned; default yes).

**Data requirements.** Quantity event: entry method, entered value, derived increment, running total after the event, idempotency key, operator, workstation, time.

**Validation safeguards.** A cumulative value lower than the current total is rejected (it is a correction, which a supervisor records). Zero increments are rejected. Repeated keys never create a second event; a reused key with different content is rejected (HTTP 409).

**Acceptance criteria.**
1. Entering ADDITIONAL 5 then CUMULATIVE 12 gives a total of 12 and increments 5 and 7.
2. Submitting the same command twice yields one event.
3. A cumulative value below the current total is rejected with an explanatory error.
4. Every entry is visible in the job's event history with its method and entered value.

**Implementation phase.** Phase 3.

### R4 – Downtime capture

**Approved rule.** Support manual downtime recording and optional automatic sensor detection. Manual is the initial implementation. Automatic detection may integrate with Digital Shoestring sensing modules. Both use one authoritative downtime event model. Overlapping detections must not duplicate downtime losses.

**Business purpose.** Lost time is the biggest OEE loss at most small sites. Operators can always record it; sensors, where fitted, catch what people miss. Counting the same stoppage twice (operator plus sensor) would overstate losses.

**Approved behaviour.**
- Operators record downtime start, end and reason.
- Sensor events (later) arrive as the same downtime event types with `source = SENSOR`.
- Downtime loss for any period is the **union** of overlapping downtime intervals at a cell, so overlapping operator and sensor records count once.

**Configuration options.** Per cell: sensor source enabled (planned; default off). Per site: whether a sensor-detected stop needs an operator reason (planned; default yes).

**Data requirements.** Downtime events: cell, start, end, reason, source, operator or sensor id. Interval engine output with links to contributing events.

**Validation safeguards.** End before start is rejected. Overlaps are merged, never summed. Open-ended downtime is flagged rather than silently closed.

**Acceptance criteria.**
1. Manual downtime 10:00–10:20 plus sensor downtime 10:10–10:30 reports 30 minutes of loss.
2. Both original records are retained and traceable.
3. With sensors disabled, all downtime functions work manually.

**Implementation phase.** Manual: Phase 4. Sensor integration: Phase 4 as an optional module, or later.

### R5 – Planned and unplanned time

**Approved rule.** Configurable production calendars and downtime classifications. Scheduled non-production periods may be excluded from Planned Production Time. Downtime during scheduled production normally reduces Availability. Operators must not be able to improve OEE by arbitrarily reclassifying downtime. Classification corrections require appropriate permissions and audit history.

**Business purpose.** OEE is only fair if breaks and unscheduled periods are excluded, and only trustworthy if people cannot make a bad shift look good by relabelling stoppages.

**Approved behaviour.**
- A production calendar per site (and optionally per cell) defines scheduled production and scheduled non-production periods (breaks, meetings, closed days).
- Scheduled non-production periods may be excluded from Planned Production Time (PPT).
- Downtime inside scheduled production reduces Availability unless its classification says otherwise.
- Changing a classification after it was recorded is a correction: it needs the supervisor (or higher) role and is stored as a new event referencing the original.

**Configuration options.** Calendar patterns and exceptions (planned). Downtime classifications and their OEE treatment (planned; Phase 2 already stores `is_planned_stop` on downtime reason codes, default false). Which roles may correct classifications (planned; default supervisor and administrator).

**Data requirements.** Calendar periods in the site time zone. Reason code classification and OEE treatment. Correction events with who, when and why.

**Validation safeguards.** Operators cannot change an existing classification. Operators choose a pause reason only from reasons approved as operator-selectable, and a scheduled non-production classification is validated against the production calendar (Decision 3, §4). Calendar edits must not silently change already-reported periods (see safeguard G).

**Acceptance criteria.**
1. A 30-minute scheduled break is excluded from PPT.
2. 30 minutes of unplanned downtime in scheduled time reduces Availability by that amount.
3. An operator attempt to reclassify downtime is rejected (HTTP 403); a supervisor correction is stored with audit fields and the original is kept.

**Implementation phase.** Classification and corrections: Phase 4. Calendars and PPT: Phase 4 (model) and Phase 7 (OEE).

### R6 – Scrap and rework

**Approved rule.** Support first-pass good quantity, final accepted quantity, scrap quantity, rework-required quantity, reworked-and-accepted quantity. Default OEE Quality uses First Pass Yield. Report final yield separately. Do not double-count reworked units. Preserve quality event history. Alternative quality definitions must be clearly labelled and versioned.

**Business purpose.** Rework hides lost capacity. Counting a reworked unit as good first time flatters quality; counting it twice inflates output.

**Approved behaviour.** Implemented as the Phase 2 quantity model ([04 §7](04-data-architecture.md#7-production-quantity-model), `engines/quantities.py`) and recorded by the Phase 3c quality commands:
- processed = first-pass good + rework required + first-pass scrap + awaiting disposition;
- final accepted = first-pass good + reworked-and-accepted;
- scrap = first-pass scrap + rework scrap;
- OEE Quality (default) = First Pass Yield = first-pass good ÷ processed;
- final yield = final accepted ÷ processed, reported separately.

The words used on the API match the categories already stored. First-pass accepted is `FIRST_PASS_GOOD`. Scrap is the sum of `FIRST_PASS_SCRAP` and `REWORK_SCRAP`. Units still awaiting a first disposition are unclassified, not good, and are not an event. Rework that is required but not yet accepted or scrapped is unresolved rework. There is no separate in-progress event: moving those units out of "required" before the outcome would drop them from the rework count or count them twice.

**Amendment, approved by Shamsham01 on 2026-12-10.** Added beside the explicit-confirmation behaviour above. The approved rule and that behaviour are unchanged. The same wording is recorded in [15](15-remaining-development-roadmap.md#amendment-to-rule-r6).

> Optional policy Good by Default (GOOD_BY_DEFAULT_V1), chosen for new jobs and stamped with its effective date. Recorded output is good unless scrap or successfully completed rework is reported. Reported first-pass good = processed − scrap − successfully reworked. Reported final good = processed − scrap. First-pass yield = reported first-pass good ÷ processed. Final yield = reported final good ÷ processed. These figures are reported manufacturing outcomes, not inspection-confirmed FIRST_PASS_GOOD events. Explicit confirmation (FPY_V1) is unchanged: unclassified units are not good, first-pass yield uses recorded first-pass good, and final accepted is first-pass good plus reworked-and-accepted. A job keeps the policy version in force when it was created. Selecting a policy does not change figures already recorded for another version. The detailed rework lifecycle remains the explicit-confirmation policy.

**Configuration options.** Quality definition used for OEE (planned; default `FPY_V1`; alternatives must have a distinct label and version, for example `FINAL_YIELD_V1`). Scrap and rework reasons are master data: code, name, description, category, active, operator-selectable, and the dispositions they apply to. An optional parent is stored for a later hierarchy and is not used when recording.

**Data requirements.** One append-only event per disposition, with job, workstation, quantity, category, reason (required for scrap, rework required and rework scrap), operator, server time and an idempotency key. The event does not carry a production session and does not change processed quantity. OEE results, when they exist, store the quality definition and version used. The figures reported now are labelled `FPY_V1`.

**Validation safeguards.** A command that would scrap or accept more units than are still unclassified, or accept or scrap more rework than is still required, is rejected inside the transaction and stores nothing. The same unit cannot be both scrapped and finally accepted. A retry of the same idempotency key does not count the unit twice. Two commands cannot take the same remaining unit. The pure summary still flags a window that does not balance (`dispositions_exceed_processed`, `rework_outcomes_exceed_rework_required`) and withholds the rates. A reworked unit never adds to processed. Missing quality data stays unresolved.

**Acceptance criteria.**
1. 10 processed, 8 good, 2 rework, then 1 rework accepted and 1 rework scrap gives FPY 80 %, final yield 90 %, scrap 1, processed 10. (Covered by `tests/test_quantities.py`.)
2. 10 processed, 7 first-pass good, 2 rework required, 1 first-pass scrap, then both rework units accepted: processed stays 10, final accepted is 9, scrap is 1, FPY is 7/10, final yield is 9/10. (Covered by `tests/test_quality.py`.)
3. Every OEE figure shows which quality definition produced it. The quality API reports `quality_definition: FPY_V1` and does not calculate OEE.

**Implementation phase.** Model: Phase 2 (done). Recording API and the operator Quality tab: Phase 3c. A correction command for a wrong quality event, a separate rework duration, serial tracking and OEE: not in this release. Operators cannot edit or delete a quality event. A wrong event needs a later correction command. Rework time is not invented; production time accounting is unchanged. A later event can mark a rework interval without adding processed quantity.

### R7 – Multiple operators

**Approved rule.** Support single-operator and team-based production. Record job elapsed time, net productive time, operator participation intervals, labour minutes where available. OEE Performance uses productive elapsed time, not accumulated labour minutes. Labour Productivity is reported separately. Prevent overlapping operator intervals from being double-counted.

**Business purpose.** Two people working for one hour on a job is one hour of cell time but two hours of labour. Mixing these up doubles apparent time and halves apparent performance.

**Approved behaviour.**
- A job records elapsed time (first start to completion), net productive time (time in active sessions minus downtime and pauses), and who took part when.
- Operators join and leave a session; each gives a participation interval.
- Labour minutes = sum of participation intervals, where operators are identified.
- OEE Performance uses net productive elapsed time. Labour Productivity is a separate figure.
- If one operator has overlapping intervals (for example recorded on two workstations), the overlap counts once for that operator.

**Configuration options.** Per site: whether operator participation is recorded (planned; default on when operators are identified). Operators identify themselves by personal login in Phase 3a; badge, PIN and shared-workstation sessions are later extensions (Decision 5, §4).

**Data requirements.** Session intervals, participation intervals (operator, session, start, end), derived elapsed, productive and labour minutes.

**Validation safeguards.** Labour minutes are never used as the Performance time base. Per-operator overlaps are merged.

**Acceptance criteria.**
1. Two operators on one job for 60 minutes give 60 productive minutes and 120 labour minutes.
2. An operator recorded on two overlapping sessions for 30 minutes contributes 30 labour minutes, not 60.
3. Performance for that hour uses 60 minutes.

**Implementation phase.** Participation capture: Phase 3 (first milestone uses the signed-in operator only; team join/leave is milestone 3b in [09](09-phase-3-design.md)). Labour productivity reporting: Phase 7.

### R8 – Multiple shifts

**Approved rule.** Jobs may remain open across shifts; do not auto-close at shift end. Record production activity separately per shift. Support operator handovers, shift-based productive time, downtime and output, and shift-level OEE. Split reporting intervals at shift boundaries. Exclude scheduled non-production periods according to the production calendar.

**Business purpose.** Long jobs span shifts. Each shift needs its own fair picture without anyone having to close and reopen jobs.

**Approved behaviour.**
- Shift end never closes or completes a job. An active session continues until someone pauses, switches or completes.
- Reports split time, downtime and output at shift boundaries from the calendar.
- A handover is recorded when the next shift's operator takes over the session.

**Configuration options.** Shift patterns in the calendar (planned). Whether to prompt for a cumulative count at handover (planned; default off; Decision 2). Roles allowed to attribute quantities to shifts (planned; default supervisor and administrator; Decision 2).

**Data requirements.** Shift definitions in the site time zone. Session and quantity events with times precise enough to split, including the actual time each quantity was entered (Decision 2). Handover events (operator change). Shift-attribution events that reference, and never replace, the original quantity event.

**Validation safeguards.** Intervals crossing midnight or a daylight-saving change are split correctly (calendar stored in local time, computed in UTC). Output whose production shift is uncertain (for example entered only at completion of a cross-shift job) is flagged, and affected shift-level OEE is not published as final until the uncertainty is resolved (Decision 2).

**Acceptance criteria.**
1. A job running 06:00–18:00 across a 14:00 shift change remains open and appears in both shifts' productive time (8 h and 4 h).
2. Downtime 13:50–14:10 is split 10/10 minutes between shifts.
3. A night shift crossing a daylight-saving change has the correct length.

**Implementation phase.** No auto-close and handover events: Phase 3. Calendar and shift splitting: Phase 4 (model) and Phase 7 (reports).

### R9 – Learning observation quality

**Approved rule.** Target Learning uses configurable data-quality rules. Support valid productive-time observations, recorded downtime exclusions, rework-time identification, statistical outlier detection, suspected interruption flags, authorised observation review, audit history. Flag unusually fast and slow observations. Do not automatically delete outliers. Do not treat batch quantity as independent observation count.

**Business purpose.** Standards learned from bad data are worse than none. Unusual timings should be questioned by a person, not silently used or silently thrown away.

**Approved behaviour.**
- Observations are built from productive time with recorded downtime removed.
- Time spent on rework is identified and excluded from learning by default.
- Statistical outliers (fast and slow) and suspected interruptions are flagged, not deleted.
- An authorised user can accept or reject flagged observations; every decision is audited.
- A batch is one observation (R1).

**Configuration options.** Outlier method and thresholds (planned; default robust median/MAD bands). Suspected-interruption threshold (planned). Whether rework time is excluded (planned; default excluded). Who may review (planned; default supervisor).

**Data requirements.** Observation records with validity flags, reasons, reviewer, decision, timestamps; links to source events.

**Validation safeguards.** No hard delete of observations. Flagged observations are excluded from learning until reviewed, unless configuration says otherwise.

**Acceptance criteria.**
1. An observation five times the median is flagged slow and excluded pending review.
2. Rejecting it records reviewer and reason; the observation still exists.
3. A batch of 20 contributes one sample.

**Implementation phase.** Phase 5 (observations and flags), Phase 6 (review workflow in learning).

### R10 – Standard approval policy

**Approved rule.** Configurable approval policies: manual, automatic, hybrid. Initial default: manual. Automatic and hybrid may come in later phases. All approved standards are versioned. Maintain approved standard cycle time and rolling observed cycle time. The rolling average must not silently overwrite an approved standard. Historical OEE must remain reproducible.

**Business purpose.** The standard defines what "100 % performance" means. Changing it must be a deliberate, recorded decision, and last month's OEE must not change because this month's standard did.

**Approved behaviour.**
- Each standard has numbered versions with effective dates; approval creates a new version.
- The rolling observed cycle time is shown next to the approved standard, never copied into it automatically under the manual policy.
- OEE for a period uses the standard version effective at that time.

**Configuration options.** Approval policy (planned; default `MANUAL`; `AUTOMATIC` and `HYBRID` in later phases). Rolling window size (planned).

**Data requirements.** Standard versions (value, effective from, approved by, approved at, source observations, policy). OEE results reference the standard version used.

**Validation safeguards.** No code path updates an approved standard value in place. Recomputing past OEE uses historical versions.

**Acceptance criteria.**
1. Approving a new standard creates version N+1; version N is unchanged.
2. OEE for last week is identical before and after the approval.
3. Under `MANUAL`, the rolling average changes but the approved standard does not.

**Implementation phase.** Phase 6 (standards and approval), Phase 7 (OEE references).

### R11 – Staffing-aware learning

**Approved rule.** Support standards for single-operator, multiple-operator and configurable shared staffing arrangements. Staffing-aware learning is enabled by default. Record actual staffing intervals. Do not combine incompatible staffing observations without explicit configuration. Avoid unnecessary separate standards for every staffing combination.

**Business purpose.** A job built by two people is faster than by one. Mixing the two produces a standard right for neither.

**Approved behaviour.**
- Staffing (how many operators took part) is recorded from participation intervals (R7).
- Observations are grouped by staffing arrangement; by default each arrangement learns separately.
- Administrators define arrangements (for example "1 operator", "2–3 operators", "shared with another cell") so similar staffing shares a standard without one per exact head count.

**Configuration options.** Staffing-aware learning (planned; default **on**). Staffing arrangement definitions (planned; default "1 operator" and "2 or more operators").

**Data requirements.** Staffing per observation (derived from participation intervals). Arrangement definitions and their version.

**Validation safeguards.** Observations from different arrangements are combined only if an arrangement definition explicitly groups them.

**Acceptance criteria.**
1. With defaults, single- and two-operator observations for the same product and operation produce two separate learning streams.
2. After an administrator groups 2 and 3 operators, those observations share one stream.

**Implementation phase.** Staffing capture: Phase 3 (participation). Learning: Phase 6.

### R12 – Production pauses

**Approved rule.** Configurable pause classifications including planned non-production, unplanned downtime, temporary pause, unknown interruption. Initial operator workflow: Pause, then Select Reason, then Resume. The backend determines the OEE treatment. Unclassified pauses during planned production must not silently disappear from Availability losses. Preserve audit history.

**Business purpose.** Operators need a quick, honest way to stop the clock. Unexplained stops are still lost time and must show up.

**Approved behaviour.**
- The operator presses Pause (recorded immediately), then chooses a reason (can be done later), then presses Resume.
- Each reason belongs to a classification; the backend maps the classification to its OEE treatment. The operator never chooses an OEE treatment directly.
- A pause without a reason is classified `UNKNOWN_INTERRUPTION` and, during planned production, counts as an Availability loss. This is implemented: `counts_as_immediate_availability_loss` treats a pause with no reason as a loss. Only a planned non-production reason stays out of the loss until a calendar or supervisor confirms it.
- **Idle gaps.** Planned production in which the workstation has no production session (for example, between completing job A and starting job B) is an idle gap. A gap longer than the workstation's idle-gap threshold (site default 5 minutes, overridable per workstation) counts as an Availability loss for its whole length, whether or not a reason is declared. A break or planned non-production ends a gap and is never a loss. Gaps are derived from the calendar and the sessions on every read; they are not stored.
- **Declaring a gap.** After starting a job that follows an unexplained gap above the threshold, the operator is asked what happened and may split the gap across several pause reasons, or choose *Declare later*. A declaration (`IDLE_REASON_SET` event, `GapDeclaration` rows) explains the loss; it does not remove it. Undeclared gaps stay visible as unexplained for the supervisor. The supervisor queue at **Unexplained idle time** (`/interruptions/unexplained`, API `GET /api/v1/interruptions/unexplained/`) lists those gaps by workstation and date and declares reasons with the same dialog and command.

- **Ownership and alerts.** Each department has one Department Manager and each area (assembly area) one or more Area Supervisors, set by an administrator at **Administration → Master data → Supervisors and managers** (`/admin/ownership`) or in Django admin. An operator's declared reason stands; supervisors do not approve it. Alerts are only for unexplained gaps (above the threshold with at least 1 minute unexplained, including gaps the operator left with *Declare later*). The Area Supervisors of the workstation's area get an in-app notification; an area with no supervisor alerts its Department Manager straight away. When the shift the gap belongs to (from the shift calendar; a night shift belongs to the day it starts) has ended and the gap is still unexplained, the Department Manager gets an escalated notification. Each person gets at most one notification per gap. Declaring the whole gap resolves its notifications. Detection is idempotent and runs every minute in the `alerts` Compose service (`manage.py detect_idle_alerts --loop 60`), right after a job start, and after *Declare later*. Channels are in-app only: the bell in the top bar (unread badge, polled about every 60 s) and the *Needs your attention* card on Home. No email is sent.
- **Queue scope.** The supervisor queue (`/interruptions/unexplained`) shows *My areas* by default: workstations in areas the supervisor supervises plus every area in departments they manage, with *Show all areas* to see everything. Administrators see everything. A supervisor with no assignments sees everything with a hint to ask for an assignment.

**Configuration options.** Pause reasons and their classification (planned; four classifications fixed: `PLANNED_NON_PRODUCTION`, `UNPLANNED_DOWNTIME`, `TEMPORARY_PAUSE`, `UNKNOWN_INTERRUPTION`). OEE treatment per classification (planned; proposed defaults in [09 §6](09-phase-3-design.md)). Which reasons operators may choose (planned; an administrator approves each reason as operator-selectable; Decision 3).

**Data requirements.** Pause events (start, end), reason-set events, classification and treatment version applied.

**Validation safeguards.** A pause cannot be resumed twice; a reason cannot be set on a pause that does not exist. Later reason changes are corrections with audit history.

**Acceptance criteria.**
1. Pause, no reason, resume after 10 minutes during scheduled production: 10 minutes of Availability loss flagged unclassified.
2. Setting a reason later changes the classification and keeps both events.
3. The API rejects a request that tries to set an OEE treatment directly.

**Implementation phase.** Pause/reason/resume workflow: Phase 3. OEE treatment: Phase 7.

### R13 – System failure recovery

**Approved rule.** Implement Recovery Mode: preserve active jobs; detect interrupted sessions; flag uncertain production intervals; allow authorised reconciliation; preserve original events; prevent duplicate submissions; exclude unresolved intervals from trusted learning observations; flag affected OEE as provisional. Do not assume connectivity loss means production stopped. Do not assume production continued throughout an outage.

**Business purpose.** Power cuts, Wi-Fi drops and restarts happen. Afterwards nobody should lose their job state, and nobody should have to pretend they know exactly what happened during the gap.

**Approved behaviour.**
- After a restart, active and paused sessions are exactly as they were (they are derived from stored events).
- A session with no activity for longer than a threshold, or spanning a server outage, is marked **interrupted**; the gap is an **uncertain interval**.
- A supervisor reconciles the interval (for example "production continued", "stopped at 10:40", "unknown"); the reconciliation is a new event and the originals stay.
- Client retries after reconnecting reuse their idempotency keys, so nothing is recorded twice.
- Unresolved intervals are excluded from learning and make affected OEE figures provisional.

**Configuration options.** Inactivity threshold for "interrupted" (planned; proposed default 30 minutes during an active session). Who may reconcile (planned; default supervisor).

**Data requirements.** Server heartbeat or start-up records to detect outages; interruption and reconciliation events; provisional flags on derived intervals.

**Validation safeguards.** The system never auto-fills an outage as running or as stopped. Reconciliation cannot delete events.

**Acceptance criteria.**
1. Restarting the stack mid-session leaves the session active, and the outage gap is flagged uncertain.
2. Resubmitting a command after reconnect returns the original event.
3. Until reconciled, the interval is excluded from observations and the OEE result is marked provisional.

**Implementation phase.** Preservation and duplicate prevention: Phase 2 (event store, idempotency; done). Detection and reconciliation: Phase 3 (milestone 3c). Learning and OEE flags: Phases 5 and 7.

### R14 – Multiple open jobs

**Approved rule.** Support multiple unfinished jobs at one workstation. Default: one active production session per workstation. Allow switching between jobs; automatically suspend the previous active session; do not automatically complete the job. Support configurable parallel production where genuinely required. Prevent double-counting workstation time.

**Business purpose.** Operators often wait on parts and swap to another job. Switching must be one action, must not lose or complete the first job, and must not count the same minutes twice.

**Approved behaviour.**
- A workstation may have many open (started, unfinished) jobs, but by default only one **active** session.
- Starting or resuming another job at that workstation suspends the active session in the same transaction (a `SESSION_SUSPENDED` event with reason "switched"), leaving its job open.
- Parallel production (several active sessions at one workstation) is not part of Phase 3a. When it is introduced, it must use an explicitly configured allocation policy; the system never invents a productive-time allocation, and there is no automatic equal split (Decision 4).

**Configuration options.** None in Phase 3a: one active session per workstation is fixed. Later: per workstation, parallel production on/off and an explicitly chosen allocation policy (no default policy; Decision 4).

**Data requirements.** Session events with workstation, job and suspension reason.

**Validation safeguards.** Two concurrent start commands at one workstation cannot both succeed (database-level locking). Total productive time attributed across sessions at a workstation never exceeds the workstation's elapsed time.

**Acceptance criteria.**
1. Start job A, then start job B on the same workstation: A is suspended and still open, B is active.
2. Two simultaneous starts of different jobs at one workstation leave exactly one active session.
3. (When parallel production is introduced.) Parallel production cannot be enabled without an explicitly configured allocation policy, and under any policy two sessions active for 60 minutes are attributed at most 60 workstation minutes in total.

**Implementation phase.** Phase 3a: one active session per workstation, multiple unfinished jobs, switching with automatic suspension. Parallel production: not scheduled; needs an approved allocation policy first (Decision 4).

### R15 – Standard hierarchy

**Approved rule.** Configurable standard resolution. Preferred hierarchy: (1) product + operation + cell + staffing; (2) product family + operation + cell + staffing; (3) operation + cell + staffing; (4) Learning Mode. Administrators may disable fallback levels. Fallback standards must be approved. Clearly identify the standard source. Continue collecting item-specific observations when using fallback standards. Do not assume all products in a family have equivalent assembly complexity.

The paragraph above is the approved rule. [15 §9](15-remaining-development-roadmap.md#proposed-amendment-to-rule-r15) proposes a later amendment that inserts a workstation override and uses the name Assembly Area for the cell. That proposal is not approved. It does not replace this rule. Standard resolution stays off until an amendment is approved.

**Business purpose.** New products need a target from day one, but a family-level guess must be visible as a guess and must not stop the system learning the real value.

**Approved behaviour.**
- To find the standard for a job, try levels 1 → 3 in order and use the first **approved** standard found; if none, the job runs in Learning Mode (no Performance figure).
- Each result says which level it came from.
- Observations are always stored against the full product + operation + cell + staffing key, even when a fallback was used.

**Configuration options.** Enabled fallback levels (planned; default all enabled). Per product family: "products are equivalent for standards" (planned; default **no**, so level 2 is only used for families an administrator has marked as comparable).

**Data requirements.** Standards keyed at each level; resolution result (level, standard version) stored with OEE results.

**Validation safeguards.** Unapproved standards are never used. Disabled levels are skipped.

**Acceptance criteria.**
1. With only an approved family standard and the family marked comparable, a new product resolves to level 2 and says so.
2. Disabling level 2 makes the same job resolve to level 3 or Learning Mode.
3. Observations from that job are stored under the product-level key.

**Implementation phase.** Phase 6.

### R16 – Planned quantity

**Approved rule.** Every job requires a planned quantity. Single-unit default 1; batch quantity configurable. Allow authorised quantity revisions during production: preserve original planned quantity; record revised planned quantity, revision timestamp, revision reason, authorised user; recalculate progress and ETA. Prevent planned quantity being reduced below already processed quantity. No open-ended jobs in the initial release.

**Business purpose.** Progress and ETA need a target. Orders change, so the target can change, but only deliberately and with a record.

**Approved behaviour.**
- A job cannot be created without a planned quantity (≥ 1).
- A supervisor or administrator can revise it during production; each revision keeps the original and records new value, time, reason and user.
- Progress (and ETA, once it exists in Phase 7) use the current planned quantity.
- A revision below the processed quantity is rejected.

**Configuration options.** Roles allowed to revise (planned; default supervisor and administrator). Whether a revision reason is mandatory (fixed: yes).

**Data requirements.** Job original planned quantity; revision records or events (old value, new value, reason, user, time).

**Validation safeguards.** Planned quantity ≥ 1 and ≥ processed quantity. Operators cannot revise. No job type without a planned quantity.

**Acceptance criteria.**
1. Revising 10 → 12 with a reason keeps 10 as original and shows 12 as current, with audit fields.
2. Revising below processed is rejected (HTTP 409 with an explanation).
3. An operator revision attempt is rejected (HTTP 403).

**Implementation phase.** Phase 3 (Phase 2 already enforces a planned quantity ≥ 1). Phase 3a locks the planned quantity once production starts, so it cannot be changed without an audit record; the authorised revision command arrives in milestone 3b (Decision 1).

**Status.** The revision command shipped in M3a. The original `planned_quantity` column still cannot be edited after any event. The current plan is the latest `PLAN_REVISED` event, and the same rule applies to a production order's current quantity. A revision below the quantity already processed is rejected. Operators cannot revise.

## 2. Additional data safeguards (A–H)

These apply to every rule and every phase.

| Id | Safeguard | How it is (or will be) enforced |
|---|---|---|
| A | Event integrity: append-only production events; corrections auditable. | Phase 2: database trigger rejects UPDATE/DELETE/TRUNCATE. Phase 2.1: the runtime database role has no UPDATE/DELETE/TRUNCATE privilege on events and cannot alter or disable the trigger (tested in `tests/test_db_privileges.py`). Corrections are `EVENT_CORRECTED`/`EVENT_VOIDED` events referencing the original. |
| B | Idempotency: repeated commands must not create duplicate events. | Phase 2: unique `idempotency_key` with request fingerprint; reuse with different content returns 409. Phase 3 command endpoints require an `Idempotency-Key` header. |
| C | Quantity integrity: do not double-count production, scrap or rework. | Phase 2 quantity engine (dispositions never add to processed). Phase 3 cumulative/additional handling (R3). |
| D | Time integrity: do not double-count overlapping productive intervals. | Phase 3: one active session per workstation by default and transactional switching (R14); per-operator interval merging (R7). Phase 4: downtime interval union (R4). |
| E | Data quality: missing or uncertain information must not silently produce valid-looking KPIs. | Quantity engine flags; unknown interruptions (R12); provisional OEE (R13); "no standard means no Performance" (R15). |
| F | OEE definitions: Availability, Performance and Quality use documented definitions. | [04 §11](04-data-architecture.md#11-oee-calculation-principles-approved); quality definition versioned (R6). |
| G | Historical consistency: standard revisions must not silently rewrite historical performance. | Versioned standards and calendars with effective dates (R10). |
| H | Reporting consistency: Power BI and the Shoestring dashboard use consistent calculation definitions. | Home and `GET /api/v1/export/` both call `engines.oee` (`OEE_V1`). Power BI reads that extract ([16](16-power-bi.md)). |

## 3. Traceability: rules to phases

| Rule | Phase 3 | Phase 4 | Phase 5 | Phase 6 | Phase 7 |
|---|---|---|---|---|---|
| R1 Job types | Model, commands | | Observation weighting | | |
| R2 Start methods | All | | | | |
| R3 Quantity | All | | | | |
| R4 Downtime | | Manual (+ optional sensor) | | | |
| R5 Planned/unplanned | | Classifications, calendar model | | | PPT |
| R6 Scrap and rework | Recording API (3c) | | | | OEE Quality |
| R7 Multiple operators | Participation | | | | Labour productivity |
| R8 Multiple shifts | No auto-close, handover, entry timestamps | Calendar, shift attribution | | | Shift reports, provisional flags |
| R9 Observation quality | | | Flags | Review | |
| R10 Approval policy | | | | All | Version references |
| R11 Staffing-aware | Staffing capture | | | Learning | |
| R12 Pauses | Workflow | | | | OEE treatment |
| R13 Recovery | Detection, reconciliation | | Exclusion | | Provisional flags |
| R14 Multiple open jobs | Default, switching (parallel deferred, Decision 4) | | | | |
| R15 Standard hierarchy | | | | All | |
| R16 Planned quantity | Revisions | | | | ETA |

## 4. Approved decisions on technical conflicts

Phase 2.1 found five places where two rules, or a rule and the Phase 2 implementation, could not both be satisfied literally, or where the rules left a choice that affects data (originally numbered C1–C4 and D1). **Przem decided all five on 2026-12-09.** The decisions below are approved requirements. They do not change any rule's approved text in §1; they settle how the rules are applied. The earlier IDs are kept in brackets for traceability.

Each entry gives the original conflict briefly, the approved decision as given, and what it means for implementation.

### Decision 1 – Single-unit planned quantity (was C1; R1, R16)

**Conflict.** R1 and R16 say single-unit jobs *default* to quantity 1, but Phase 2 added a database constraint (`job_single_unit_quantity_is_one`) forcing *exactly* 1.

**Approved decision.** The recommendation is accepted. Quantity 1 is the default, not an immutable restriction. Planned quantity revisions stay auditable and comply with Rule 16.

**Implementation.**
- Phase 3a removes the constraint `job_single_unit_quantity_is_one`. Job creation (API and admin) fills in 1 for single-unit jobs when no quantity is given; the `planned_quantity ≥ 1` constraint stays.
- Single-unit and batch differ in how timings are learned, not in what quantity is allowed: single-unit work is timed unit by unit, a batch gives one observation (R1). See point P1 below for single-unit jobs with a planned quantity above 1.
- The planned quantity becomes read-only once the job has its first production event, everywhere (API and Django admin), so the original value is preserved (R16). Changing it after that is only possible through the audited revision command (milestone 3b), which records the new value, time, reason and user and rejects values below the processed quantity.

**Phase.** 3a (constraint, default, lock); 3b (revision command).

**Status.** The revision command is in M3a. The original column stays locked after the first event. The current plan is a separate value, fed by an append-only revision, and it still cannot fall below the quantity already processed.

### Decision 2 – Cross-shift quantities (was C2; R3, R8)

**Conflict.** R3 allows quantities to be entered only at completion; R8 requires output recorded per shift. A batch spanning three shifts and counted only at the end does not say which shift made which units.

**Approved decision.** The recommendation is accepted with extra safeguards:
- Record the actual quantity-entry timestamp.
- Allow authorised shift attribution when the production shift is known.
- Support optional handover counts.
- Flag uncertain attribution.
- Do not publish affected shift-level OEE as final until the uncertainty is resolved.
- Preserve the original event.

**Implementation.**
- Every quantity event records when the operator entered it (`occurred_at`: the moment of entry, from the client for commands queued during a network drop, within the limits in [09 §8](09-phase-3-design.md#8-validation-rules)) as well as when the server received it (`received_at`). Neither is ever edited. *(Phase 3a.)*
- Optional handover counts are cumulative quantity entries made at a handover; they need no new event type. The handover prompt is a configurable UI feature (default off). *(Entry: 3a. Prompt: 3b, with handover.)*
- When the production shift is known, a supervisor or administrator (configurable) records a **shift-attribution event** referencing the original quantity event. It may split the quantity across shifts; the parts must add up to the original quantity and fall within shifts in which the job was actually being worked. The original quantity event is never changed. *(Phase 4, with the calendar; attribution needs shifts to exist.)*
- Output whose shift cannot be determined from the data (for example entered only at completion of a job that ran across shifts, with no handover count and no attribution) is flagged `uncertain_shift_attribution`. *(Phase 7 reporting; the data needed is captured from 3a.)*
- Shift-level OEE for affected shifts is shown as **provisional**, never as final, until the uncertainty is resolved by attribution. No proportional estimate is used in its place. *(Phase 7.)*

### Decision 3 – Operator pause reasons (was C3; R12, R5)

**Conflict.** R12 has operators pick a pause reason, from which the backend derives the OEE treatment. R5 says operators must not improve OEE by reclassifying downtime. Choosing a "planned non-production" reason for a breakdown would remove a real loss from Availability.

**Approved decision.** The recommendation is accepted:
- Operators may select only approved operator-selectable reasons.
- Scheduled non-production is validated against the production calendar.
- Supervisor corrections require an audit trail.

**Implementation.**
- Each pause reason has an `operator_selectable` flag set by an administrator. It defaults to **off**, so a reason is only offered to operators once it has been approved. Operators submitting any other reason get `reason_not_permitted` (HTTP 403). *(3a.)*
- An operator sets the reason for a pause once. Changing a reason that has been set is a supervisor correction: a new event referencing the original, with who, when and why. *(Recording: 3a. Corrections: 3b; 3a-D3.)*
- A pause classified `PLANNED_NON_PRODUCTION` only counts as scheduled non-production where the production calendar (version in effect at the time) has scheduled non-production, or after a supervisor confirms it; where a calendar exists and shows scheduled production instead, it is an unplanned loss. Where no calendar exists, the classification is `UNVERIFIED` and is treated as neither planned nor unplanned (3a-D2, §4.7). The operator's choice is always kept as recorded. *(Recording: 3a. Calendar validation: Phases 4 and 7.)*

### Decision 4 – Parallel jobs (was C4; R7, R14)

**Conflict.** R7 bases Performance on productive elapsed time; R14 allows configurable parallel production and forbids double-counting workstation time. Two jobs active together for an hour cannot both receive the full hour.

**Approved decision.** Automatic equal time splitting is **rejected**.
- Default to one active production session per workstation.
- Allow multiple unfinished jobs, and support switching between them.
- Do not implement simultaneous active jobs at one workstation in Phase 3a.
- Future parallel production must use an explicitly configured allocation policy.
- Never invent productive-time allocation.

**Implementation.**
- Phase 3a enforces exactly one current session (active or paused) per workstation, in the service layer and with a database partial unique index. There is no `max_active_sessions` setting in 3a.
- A workstation may have any number of unfinished jobs. Starting another job suspends the current session in the same transaction; the suspended job stays open (R14).
- Parallel production is removed from milestone 3b and is **not scheduled**. Before it is built, the allocation policies on offer must be defined and approved (see P5). No default policy will exist; a workstation cannot run parallel sessions until an administrator has explicitly chosen one.
- No code path, report or learning step may split or estimate productive time between jobs except under such an explicitly configured policy.

### Decision 5 – Operator identification (was D1; R7, R11, R13)

**Conflict.** Participation intervals need to know who is working; the rules do not say how operators identify themselves on a shared workstation.

**Approved decision.** Personal login for Phase 3a is accepted. Preserve extension points for badge identification, operator PIN and shared-workstation sessions, but do not implement them yet.

**Implementation.**
- In Phase 3a each operator signs in with their own account (the existing session login). Every event's `recorded_by` is the signed-in user, taken from the session, never from the request body.
- The workstation is chosen once per device and stored in the browser; it is not tied to a user account, and the server validates it on every command.
- Extension points, built in 3a without the features themselves:
  - Production commands receive an *actor* (user plus identification method), not the raw request, so badge or PIN identification can supply the actor later without changing the commands.
  - Events record the identification method in their payload (`actor_method`, value `SESSION_LOGIN` in 3a), so later methods (`BADGE`, `PIN`) are distinguishable in history without a schema change.
  - Signing out never ends a production session (R8), so a later shared-workstation session that switches operators can sit on top of the same model.
- Badge identification, operator PINs and shared-workstation sessions are **not implemented** in Phase 3.

### 4.6 Points raised by the decisions (for confirmation)

The decisions create no conflict with any rule's approved text. They do raise the following points of interpretation or sequencing. Each has a recommendation. P2, P3 and P6 were decided by the Phase 3a decisions in §4.7, which take precedence over the recommendations shown here (P3's recommendation was modified).

| Id | Point | Recommendation | Needed by |
|---|---|---|---|
| P1 | **Single-unit jobs with planned quantity above 1** (Decision 1 with R1). If an operator of a single-unit job of 3 enters "3" in one go, the three units were not timed separately. | One observation per quantity entry. An entry of more than one unit is a single observation with weight 1, exactly as R1 requires for batches, flagged `multi_unit_entry`. The 3a operator screen offers a one-tap "+1" for single-unit jobs to encourage per-unit entry. | Phase 5 (3a only records) |
| P2 *(decided: 3a-D1)* | **No revision command until 3b** (Decision 1 with R16). In 3a the planned quantity is locked once production starts, so an order change during 3a cannot be reflected. | Accept for 3a: complete short (flagged) or create a follow-up job. The 3b revision command is small and could be moved into 3a if wanted. | 3a approval |
| P3 *(decided, modified: 3a-D2)* | **No calendar until Phase 4** (Decisions 2 and 3). Shift attribution and calendar validation of planned non-production cannot happen in 3a. | 3a records everything they need (entry timestamps, the reason as chosen, its classification). Planned non-production selections are stored as unvalidated and treated as unplanned loss until validated. The example data does not mark planned non-production reasons operator-selectable. | 3a approval |
| P4 | **Attribution that can never be resolved** (Decision 2). Sometimes nobody knows which shift made the units. | A supervisor can record "cannot be determined". Affected shift figures then stay provisional permanently and are labelled as such. Job totals, and totals for any period that contains the job's whole production window, are unaffected and can be final. | Phase 7 |
| P5 | **What counts as an explicitly configured allocation policy** (Decision 4 with R14). Any policy that divides one period between jobs is a rule, not a measurement. R14's "configurable parallel production" part therefore has no delivery phase. | Allow only policies an administrator selects per workstation. Every result computed under one is labelled with the policy and version as *allocated*, not *measured*. Observations from allocated time are excluded from learning by default (R9). Policy options to be proposed and approved before parallel production is scheduled. | Before parallel production is scheduled |
| P6 *(decided: 3a-D3)* | **Correcting a wrong pause reason before 3b** (Decision 3). In 3a an operator cannot change a reason once set, and supervisor corrections arrive in 3b. | Accept: OEE is not calculated until Phase 7, so no figure is published from an uncorrected reason in the meantime. Corrections in 3b apply to 3a data. | 3a approval |

### 4.7 Phase 3a decisions (approved 2026-12-09)

When authorising Phase 3a, Przem decided the points left open for it. They are labelled 3a-D1 to 3a-D5 here, to keep them apart from Decisions 1–5 above. Like those, they are approved requirements and do not change any rule's approved text.

| Id | Approved decision | Implementation |
|---|---|---|
| 3a-D1 Planned quantity (resolves P2) | The 3a proposal is accepted. Planned quantity is locked once a job starts. Authorised revisions come in 3b. This is a **temporary implementation limitation, not a change to Rule 16.** | From the job's first production event, the planned quantity cannot be changed by any route (service, API, Django admin, example-data loader, database trigger). R16's authorised revisions, with original value, new value, time, reason and user, arrive in milestone 3b and are unaffected by this limitation. Until then an order change is handled by completing short (with a reason) or creating a follow-up job. The temporary limitation ended in M3a: the original column stays locked, and the authorised revision is the only way to change the current plan. |
| 3a-D2 Planned pauses (resolves P3; **modifies** the 3a proposal) | Do not classify scheduled pauses as unplanned downtime just because calendars do not exist yet. Record the original pause reason, the start and end timestamps, the operator, and a classification status. With no production calendar available, the classification is UNVERIFIED. Never silently treat unverified time as confirmed planned or unplanned downtime. Official Availability and OEE must stay unavailable wherever the required classification data is missing. | Every pause records its start and end, the operator (`recorded_by`), the reason exactly as chosen, the classification derived from it, and `classification_status`. In Phase 3a there is no calendar, so the status is `UNVERIFIED` for every pause, whatever its reason. No code treats unverified time as planned or as unplanned downtime. When Availability and OEE are built (Phase 7), a period containing unverified or unclassified pause time has no official Availability or OEE figure; it is reported as unavailable, with the reason, not estimated. |
| 3a-D3 Pause corrections (resolves P6) | Deferred to 3b. Preserve the original events so corrections can be added later without data loss. | 3a stores every pause and reason event unchanged (append-only). Nobody, including supervisors, can change a set reason in 3a. The 3b correction events will reference the originals. |
| 3a-D4 Short close and over-production (resolves U15) | Short close: allowed, requires a reason, preserves the original planned quantity, and flags the job as completed below plan. Overproduction: allowed only after an explicit warning and confirmation. It preserves the original planned quantity, is flagged, and never auto-revises the planned quantity. | Completing below plan without a reason is rejected (`short_close_reason_required`); the reason (up to 200 characters) is stored on the completion event and the job is flagged `short_closed`. Any quantity entry, including a final quantity at completion, that takes the total above plan is rejected (`over_production_unconfirmed`) unless the request explicitly confirms it after the warning; the entry is flagged `over_plan` and the job `over_produced`. The planned quantity is never changed by either. |
| 3a-D5 Job creation | Supervisors and administrators can create jobs; operators cannot in 3a. Keep the permission configurable for future community needs. | A setting `JOB_CREATION_ROLES` (default in 3a `supervisor,administrator`) controls who may create jobs. In 3a the backend refuses to start if the setting includes `operator`, so the 3a rule holds; allowing other roles later is a code change to the permitted set, not a new mechanism. The owner (Przem) superseded the operator refusal on 11 Dec 2026: operators may create jobs. That decision is [15 decision 11](15-remaining-development-roadmap.md#9-decisions). The historical 3a refusal is unchanged as the record of what 3a approved. |

**Phase 3a end state.** A supervisor (or administrator) creates a job with product, operation, assigned workstation and planned quantity. An operator sees the jobs assigned to their workstation, starts one, pauses it with a reason, resumes, records quantities, switches between unfinished jobs, completes, and sees each job's status and history. Append-only events, idempotency, transactional consistency, history, and quantity and time integrity are preserved throughout. Excluded: OEE, target learning, ETA, automatic sensor downtime, multi-operator production, shift attribution, parallel active jobs, planned quantity revisions and pause reason corrections.

## 5. Phase 2 open questions (04 §12) resolved by these rules

| Phase 2 item | Status after this baseline |
|---|---|
| U1 Which reasons are planned stops | Resolved by R5/R12 and Decision 3: configurable classifications; operators choose only approved reasons |
| U2 Source of PPT | Resolved by R5: production calendar |
| U3 Downtime outside planned time | Resolved by R5: excluded per calendar, still reported |
| U4 FPY or final yield | Resolved by R6: FPY default, final yield separate, versioned alternatives |
| U5 Rework job or in-job; rework time | Partly resolved by R9 (rework time identified and excluded from learning). *How* rework is recorded (separate job or within the original) is still open; Phase 4 |
| U6 Rework at another cell | Open; Phase 4 |
| U7 One command, several categories | Compatible with R3/R6; design in [09 §5](09-phase-3-design.md) (one command, several events with derived keys) |
| U8 Disposition waiting time | Open; Phase 4 |
| U9 Concurrent jobs at a cell | **Superseded by R14 and Decision 4**: the unit is the workstation, not the cell; one active session by default; switching suspends; parallel only with an explicit allocation policy |
| U10 Standards by crew size | **Superseded by R11**: staffing-aware learning on by default |
| U11 Late counts across shifts | Resolved by Decision 2 |
| U12 Short stops threshold | Open; Phase 4 |
| U13 Operator identification | Resolved by Decision 5: personal login in Phase 3a |
| U14 Midnight and daylight saving | Covered by R8 (split at boundaries); computation approach as proposed in 04 |
| U15 Short-closed and over-produced jobs | Resolved by 3a-D4: short close needs a reason; over-production needs explicit confirmation; both flagged; planned quantity never changed |
| U16 Scrap found later | Open; Phase 4 |
