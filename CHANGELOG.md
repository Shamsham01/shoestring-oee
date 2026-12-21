# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html)
once tagged releases begin. Until then, **`main`** is the community release line
described below.

## [Unreleased]

### Added

- **Pull-flow production cells.** Opt-in routes add a cell between the assembly
  area and its workstations. Supervisors can schedule items at the entry step;
  downstream operators pull released units without rescanning. Each step learns
  its own target. Reports count the final step once and keep scrap from all steps.

### Fixed

- **Reason code setup.** One business-facing reason type now derives the technical
  downtime classification and flags, with default quality outcomes and clear
  duplicate-code errors. Existing reason records and OEE accounting stay intact.

- **Make up shortages on the same cell order.** A completed step can start a
  new session for the outstanding quantity. Recorded scrap at any step frees
  capacity at entry, while downstream stations still require good upstream WIP.
  The original order quantity and completed sessions are preserved.

- **Pull-cell scrap replacements.** Step 1 can record make-up units for confirmed
  scrap without changing the order quantity. Downstream steps still consume only
  good units released by the previous workstation.

### Changed

- **Cell-first staffing and reporting.** Manning plans are grouped by area and
  production cell, with visible slots for unstaffed workstations and matching
  light/dark themes. Manning TV can rotate through chosen areas. Andon TV, the
  Dashboard and the Site Board put cell results first while retaining
  workstation detail and standalone stations.

- **Cell Overview.** Multi-workstation cells have one shared chat with photo
  attachments and a shift timeline across all workstations. Historic bench
  messages retain their station labels. The overview and pull queues use the
  same theme colours as the rest of Operator.

- **Cell-first Operator cockpit.** Switch by production cell. Multi-workstation
  cells open a live shift and flow overview, with one-tap entry to any workstation
  bench. Single-workstation cells keep their direct cockpit. Dedicated screens
  can pin a bench without changing anyone's shift.

- **Site organisation.** Manage sites, departments, assembly areas, production
  cells and workstations in one setup screen. Adding from a parent row fills in
  the location and appends the next pull step. Reorder before production; the
  last step is automatically the output station, and route history is protected.

### Fixed

- **Target Learning.** Operator overlap and same-station handovers no longer split
  or exclude a staffed confirmation. All staffed confirmations for a product,
  operation and assembly area count toward the same learned target. Unstaffed
  windows still require review. Existing history is retained; the latest
  effective approved target applies to every crew.

### Added

- **Manning Board.** Supervisors and administrators can plan workstation staffing
  by local date and optional calendar shift, copy an earlier plan, or split a
  block into a timed move. The planner rejects double-booking, including across
  shifts. Operators can open the read-only Andon Manning Board at
  `/tv/manning?kiosk=1` to see who is on station, upcoming moves, and the full
  timeline. It shows planned staffing only and contains no costs.

- **Shift assignments for a department or an assembly area.** The Shift calendar
  Assignments tab now has a Scope choice on New assignment: whole site, one
  department, one assembly area, or one workstation. Before, the form could only
  cover the whole site or a single workstation, so an administrator had to add
  one assignment per workstation. The assignments table names the department or
  assembly area a row covers, and the help text notes that a workstation with no
  assembly area does not inherit a department or area assignment. Whole-site and
  workstation assignments behave as before.
- Andon TV department and zone views. A saved view can now cover any mix of whole
  departments and single zones (assembly areas), filtered on the server, so a
  shop-floor screen can show one department or zone from its own kiosk URL
  (`/tv/<slug>?kiosk=1`). The screen header shows the view name and its scope, and
  the summary strip counts only the workstations in scope. Manage views lists every
  saved view with New view, Open and Edit, and shows each kiosk URL. Older single
  department or zone views keep working and open with that item ticked.
- Andon TV carousel locations per page. Focus carousel views can show 4, 6, 8 or 12
  locations per page, or a custom number from 1 to 24, laid out to fill the screen.
  Before, the carousel always showed at most 2.
- Live overview zone filter. Choose one or more zones, or All zones, beside the
  workstation status chips. The choice is stored in the address bar as
  `?zones=` (area ids, plus `none` for workstations with no area) so an Andon
  screen can bookmark it. It scopes the zone cards, workstation grid, KPIs, and
  the Pareto charts. Scrap, rework, and downtime on that board are Pareto charts
  (top eight reasons, then Other, with a cumulative share and an 80% line).
- Live overview hero. The top of `/dashboard` is one headline card: a large site,
  department, or zone OEE figure with its Availability, Performance, and Quality
  bars, then Good output, Sales value, and Manning as large cards, and the
  workstation status counts beneath them. Good output, sales value, and manning
  are the Home board's own figures. Sales value is shown only to the roles that
  already see costs elsewhere. The period and catalogue filters are now a
  secondary row that starts collapsed, so the figures lead the page.

### Changed

- The department and zone line on Live overview location cards and Andon TV tiles is
  smaller and stays on one line, with the full text as a tooltip, so cards in a row
  line up.
- The live overview refreshes every 30 seconds instead of every 15. Every figure on
  it is a period total, so a twice-a-minute refresh bought nothing; the Pi now
  answers half as many of these reads.
- The live overview is far cheaper to read. Each workstation's sessions, pauses,
  outputs, quality history, and calendar are read once for the window and clipped
  per hourly or daily bucket, instead of being re-read for every bucket. On a
  six-station site with a day of production, one overview read went from about
  3,100 queries and 3.7 s to about 120 queries and 0.18 s. The figures are
  unchanged; the test suite compares every bucket against a from-scratch read.
- Fewer SD-card writes on the Pi profile: change-only idle-gap alert updates, alerts
  closed as stale after about 48 hours, daily notification retention
  (`NOTIFICATION_RETENTION_DAYS`, default 90), capped `local` container logs,
  SD-friendly PostgreSQL settings and no gunicorn access log.

- **Shift timeline redesign** — hour axis with a "now" marker, named shift bands,
  state colours (running, downtime by reason category, unexplained idle hatched,
  declared idle, breaks, no shift), hover and keyboard tooltips, summary chips
  with Availability, a Shift / Whole day zoom, and aligned event icons. Works at
  380 px and in both themes.

### Fixed

- **Workstation analytics loss cards follow the selected day.** Scrap, downtime
  and rework were asked for the overview's "today" window, so a supervisor who
  stepped the shift timeline back to an earlier day still saw today's figures
  beside that day's timeline and job list. The three cards now use the same day
  window the timeline and the "Jobs on this day" list use, including a shift
  that crossed midnight, so all three agree about which day is selected. The
  cards' empty text says "on this day" rather than "today".

- **The operator cockpit keeps its side-by-side layout on a laptop at 100% zoom.**
  The one-screen cockpit needed 700 CSS px of viewport height, which a 1366x768
  or 1280x720 laptop misses once browser chrome and the taskbar take their share,
  so it fell back to the stacked layout until the browser zoom was set to 80%.
  The operator workstation now fits one screen from 560px of height, and the
  dashboard and home pages keep their 700px threshold. The cockpit also pins the
  slide viewport to the stage's one row: before, the panel grew to its content
  height even in the side-by-side layout, so on a laptop the action buttons and
  the Suspend/Complete footer sat below the fold. Short screens compact the
  controls and cards rather than stacking, and phones and portrait tablets still
  stack because the width threshold is unchanged.

- **Two "good" counts on the operator cockpit now say what they count.** The Job
  progress card counts parts that complete the plan, which includes parts accepted
  after rework (each was processed once and is saleable). The audit line beside
  Suspend / Complete shows the quality ledger, where first-pass good leaves
  reworked parts out, so first-pass good + scrap + rework equals processed. On a
  job with 36 processed, 3 scrap, 5 rework accepted and 28 first-pass good the card
  read 33 good and the line read 28 good, and the gap was always the rework count.
  Both figures were correct; only the shared word "good" was wrong. The audit line
  now reads "first-pass good" (or "first-pass accepted" on an explicit-confirmation
  job) and both counts carry a tooltip naming what they include.

- **Find job always answers.** Scanning or typing a new item code on the operator
  screen did nothing at all once a job had been opened earlier in the session:
  the scan resolved, but the quantity keypad was only rendered when no job was
  selected, so the draft was set and never shown. The keypad now opens over the
  cockpit as well, and an empty scan or a failed lookup shows a message instead
  of doing nothing.

- The live overview on a laptop-width screen uses the full content width. Zone
  and workstation cards flow across that width, and the Pareto charts sit below
  them, instead of leaving the cards in a narrow left column.

- **Calendar readers agree** — the shift timeline now takes its calendar status
  from the same site-local day Availability uses. A conflict on a neighbouring
  day no longer blanks today's timeline while Availability still shows planned
  time. Overtime that names no shift gets an "Overtime" lane, and the operator
  shift prompt says when overtime is planned without a shift or when two shifts
  overlap, instead of always saying no shift is scheduled.

## [0.1.0] - 2026-12-12

Community release snapshot of everything currently on `main`: Phase 3 production
tracking, OEE engines, supervisor reporting, and the follow-on slices through
R2 packaging. Synthetic Example Site data only; no customer catalogue in the
repository.

### Added

- **Phase 2 foundation** — Django/DRF backend, PostgreSQL, React SPA, Docker
  Compose, append-only production events, and manufacturing requirements
  baseline ([07](docs/07-manufacturing-requirements.md)).
- **M1 operator experience** — Record output, report downtime, scrap/rework on
  the work screen; mandatory suspend reasons; Good by Default quality policy;
  suspended and completed job presentation (PRs through #51, #58).
- **M2a product catalogue import** — CSV preview/commit, optional families,
  import audit, optional `unit_cost` and `selling_price` (PR #60).
- **M3a production orders** — `ProductionOrder`, nullable job link, audited
  plan revisions (PR #28); React **Production orders** at `/admin/orders`
  (PR #61).
- **M3d operator create-from-scan** — Item/order scans create and start jobs;
  `JOB_CREATION_ROLES` includes operator (PR #35).
- **M4A shift calendars** — Shifts, assignments, breaks, holidays, overtime,
  exceptions; `GET /api/v1/calendar/planned/` (PR #33).
- **K1 React shift calendar admin** — **Administration → Shift calendar**
  (`/admin/calendar`) for the same calendar API (PR #64).
- **M4B operator participation** — Suggested shift, START MY SHIFT, join/leave,
  END MY SHIFT / HANDOVER, unattended production and reconciliation labels
  (PR #36); shift required before starting jobs (PR #77).
- **M5 Target Learning** — Observations, flags, proposals, manual approval;
  v1 **auto-activation at 10** valid observations with backdated `effective_from`
  (PRs #50, #55).
- **M6 OEE engines** — Availability, Performance, Quality (`FPY_V1`), OEE, two
  ETAs in `engines/oee.py`; read APIs and operator display (PR #41); operator-coded
  downtime counts immediately in Availability (PR #57).
- **M7 React dashboards** — Home, live site overview with department/zone routes,
  trends and losses, Target Learning review, optional cost view (PRs #45, #69);
  **F1 filters** for product, family, operation, presets, and free date range on
  Home, charts, live overview, record summaries, and matching exports (PR #83).
- **M8 reporting export** — Versioned `GET /api/v1/export/*`, CSV, watermark,
  `manage.py export`, [Power BI guide](docs/16-power-bi.md) (PR #47).
- **M2b schedule CSV import** — Preview/commit onto production orders at
  `/admin/orders` (PR #80).
- **M3b transfer suspended job** — Start a suspended job at another workstation
  on the same site from Production orders (PR #82).
- **M3c split remaining plan** — Move remaining planned quantity to a new job
  with audited plan revision on the source (PR #84).
- **Site organisation UI** — `/admin/setup` hierarchy (PR #62).
- **L1 labour productivity and unit cost** — `GET /api/v1/reporting/labour/` and
  `/reporting/labour` (PR #81).
- **Operator active-job cockpit** — Single-screen layout with horizontal panel
  switcher (`SlideViewport`), loss Pareto, pace KPIs, Standard vs Actual race
  track (PRs #71, #72, #68, #75).
- **Location Chat** — Workstation messages with lightweight fault photos on the
  operator screen (PR #76).
- **Andon TV** — Saved kiosk views at `/tv` and `/tv/:slug` (PR #74).
- **Single-screen Home and Dashboard layouts** — Shared filter bar and responsive
  shells (PR #79).
- **Community release packaging (R2)** — This changelog, Contributor Covenant
  code of conduct, and GitHub issue/PR templates.

### Changed

- Navigation and supervisor tooling: modern nav tabs, uncoded downtime coding,
  reason corrections (PR #78).
- Catalogue import accepts longer product family names (PR #70) and ERP-style
  item numbers (PR #53).

### Security

- Phase 2.1 hardening, least-privilege database roles, secret scanning in CI,
  backup/restore scripts ([docs/10](docs/10-phase-2-1-security.md)).

### Deployment

- Docker Compose for amd64/arm64; Raspberry Pi pilot profile in
  [docs/12-raspberry-pi-pilot.md](docs/12-raspberry-pi-pilot.md) (unchanged).

### Known gaps (not on `main`)

- R15 standard **fallback** resolution awaits owner approval of the amendment in
  [docs/15 §9](docs/15-remaining-development-roadmap.md#9-decisions).
- Excel schedule import (M2b-2), MQTT sensor downtime, materialised OEE period
  cache, and broader Playwright coverage (E1) remain future work.
- Physical USB barcode scanning has not been verified on hardware
  ([docs/13](docs/13-operator-guide.md), [docs/14](docs/14-phase-3c-pilot.md)).