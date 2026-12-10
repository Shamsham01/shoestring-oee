# 03 – Development Roadmap

Phase 1 deliverable. It follows the 11 phases in the project brief. Each phase ends with a summary, the list of modified files, test results, open issues and a recommended next step, and then **waits for approval** before the next phase starts.

## 0. Status after Phase 2

Sections 1–4 are the original Phase 1 roadmap, kept for reference. Changes approved at M1 and delivered in Phase 2:

| Phase | Status |
|---|---|
| 1 Repository audit | Done (PR #1) |
| 2 Architecture and foundation | Done (PR #2): Compose stack, PostgreSQL, Django apps, event store, watermark, quantity model, auth, React shell, CI (see 06) |
| 2.1 Security hardening and requirements baseline | Done (PR #4): least-privilege database roles, secret scanning, optional HTTPS, verified backups (10); 16 approved manufacturing rules (07); admin guide (08); Phase 3 design (09) |
| 3a | Done (PRs #5–#14). Production commands, pause projection, operator screen, pilot checks. Specified by [09](09-phase-3-design.md) and [11](11-phase-3a-implementation-plan.md) |
| 3b | Done (PRs #15 and #16). Downtime read model, operator pause screen and supervisor summary of recorded interruptions. Official Availability and OEE are not part of it |
| 3c | Done (PRs #17 and #18). Quality commands, the operator Quality tab, and the supervisor quality summary. First-pass yield is the labelled quality definition. A correction command, rework duration, and OEE are not part of it |

Work after those phases is planned in [15](15-remaining-development-roadmap.md). Sections 1–4 below remain the Phase 1 roadmap.

M1 decisions (§4) as answered in the Phase 2 brief:

| # | Decision | Answer |
|---|---|---|
| 1 | Database | PostgreSQL, approved |
| 2 | Licence | GPL-3.0-only, provisional (05 §0) |
| 3 | Dashboards | React only; Grafana optional and not deployed |
| 4 | Deployment | Docker Compose primary; Assembler kept possible |
| 5 | Operator identity on shared PCs | **Decided** (07 Decision 5): personal login in Phase 3a; badge, PIN and shared-workstation sessions later |
| 6 | OEE rule defaults | Principles approved (04 §11); detailed rules approved as the 16 manufacturing rules in [07](07-manufacturing-requirements.md), with five conflicts decided on 2026-12-09 (07 §4) |
| 7 | MQTT and Grafana hardening | Not deployed in Phase 2; MQTT must be authenticated when introduced |
| 8 | Optional modules in v1 | Deferred |
| 9 | Upstream contributions | **Open** (02 §0.3 suggests two) |

Adjustments to the phase plan: Phase 2's "solution skeleton (`recipe.toml`)" was replaced by Docker Compose. Phase 9 becomes a React dashboard instead of Grafana. Phase 11's backup and restore scripts already exist in basic form (`scripts/backup.sh`, `scripts/restore.sh`).

### Recommended Phase 3 scope (integrated production workflow)

> Superseded by [09-phase-3-design.md](09-phase-3-design.md) after the manufacturing rules were approved. Kept for history.

1. Job-state projector (the first real projector): job lifecycle state machine, open segments, quantity totals by category using `engines/quantities.py`, one active job per cell (U9).
2. Event ingest API: `POST /api/v1/events/` (or per-command endpoints) with `Idempotency-Key`, role checks (operators record, supervisors correct), validation of state transitions, 409 for key reuse, and multi-category commands (U7).
3. Read APIs for the operator app: stations, cells, open jobs, job detail with totals.
4. Master-data read APIs, plus a minimal admin for jobs (Django admin remains for the rest).
5. Operator identification decision (U13) and station attribution.
6. Correction flow (`EVENT_CORRECTED`, `EVENT_VOIDED`) for supervisors.
7. Tests: API contract tests, state-machine tests, concurrency tests for duplicate commands, projection rebuild equivalence.

Out of scope for Phase 3: downtime and quality projections (Phase 4), observations, standards and OEE, MQTT, and the final operator UI design.

## 1. Phase plan

| # | Phase | Main outputs | Depends on | Exit criteria (milestone) |
|---|---|---|---|---|
| 1 | Repository audit | `docs/01`–`05` | – | **M1: architecture approved** (decisions in §4 answered) |
| 2 | Architecture and data model | Solution skeleton (`recipe.toml`, module layout), Django models and migrations for masterdata, calendar, events and projections; `reporting` views stubbed; example site config; CI (lint + pytest); dev compose | M1 | `migrate` runs on PostgreSQL arm64 and amd64; model docs generated; CI green |
| 3 | Integrated production workflow | Event ingest API (idempotent), job lifecycle projection, station tokens and roles, MQTT live publish | 2 | Job start, pause, resume, complete with quantities via API; duplicate-retry tests pass |
| 4 | Downtime and quality integration | Port of the Downtime interval engine (characterisation tests first), reason codes, scrap/rework events, sensor MQTT handler compatible with `sm_analysis` | 3 | Upstream Downtime behaviour reproduced by tests; scrap and rework linked to jobs |
| 5 | Cycle-time observation collection | Segment → observation derivation, downtime and break exclusion, validity flags | 4 | Observations match hand-calculated fixtures |
| 6 | Target Learning Engine | Pure-Python learning engine, hierarchy resolution, proposal and approval workflow, standard versioning | 5 | Property-based and fixture tests; no automatic overwrite of the approved standard |
| 7 | OEE calculation engine | Pure-Python OEE and ETA calculators, `OeePeriod` materialisation, "no standard means no OEE" rule | 6 | Calculation test suite (shift, breaks, mixed products, missing data, standard revisions) |
| 8 | Operator interface | `react_ui` solution app: job scan/select, start/pause/resume, downtime, scrap/rework, complete, progress, ETA, learning status; touch-first, keyboard-wedge scanner; offline queue | 3, 4, 7 | Usability walk-through on a touchscreen; barcode-only flow without typing |
| 9 | Unified dashboard | Grafana dashboards over `reporting` views (live ops, OEE, downtime Pareto, quality, learning); supervisor approval screens in the React app | 7, 8 | All brief §8 views and filters present |
| 10 | Power BI integration | Read-only role, export API with watermarks, CSV export command, Power BI guide with sample `.pbit` | 7 | Incremental refresh demonstrated from Power BI Desktop |
| 11 | Deployment and testing | Pi install guide, health checks, backup and restore scripts, resource measurement, security hardening, release `v0.1.0` | all | Fresh-Pi install, power-pull test, restore test, 8-hour soak |

## 2. Recommended implementation order and rationale

1. **Data model and event store first (2–3).** Everything else derives from events, so getting IDs, timestamps and idempotency right early avoids rework.
2. **Port the Downtime engine before writing new downtime code (4).** It handles out-of-order inserts and interval splitting that took upstream several versions to get right. Write characterisation tests against the upstream behaviour first, then adapt.
3. **Engines as pure Python with tests before the UI (5–7).** The OEE and learning rules are the differentiator and the riskiest logic. Tests here are cheap and catch definition disagreements early.
4. **Operator UI after the API is stable (8).** It can start in parallel with 5–7 once the Phase 3 API contract is frozen, but per the brief we keep to one phase at a time unless Przem approves overlap.
5. **Dashboards and Power BI last (9–10),** because they only read the `reporting` views.

## 3. Risks to the roadmap

| Risk | Phase | Mitigation |
|---|---|---|
| OEE definitions disputed late (rework, planned stops, PPT without a shift calendar) | 7 | Confirm the rules in 04 §4 during Phase 2; make them configurable flags |
| Ported Downtime logic is complex and untested upstream | 4 | Characterisation tests; keep the algorithm structure and add audit fields around it |
| Assembler behaviour or format changes (source not public) | 2, 11 | Pin the version; keep the dev compose path; contact the Shoestring team |
| Pi resource limits with Grafana + Postgres + Daphne | 11 | Measure early in Phase 2 on real hardware; logging off by default |
| Barcode formats vary per site | 3, 8 | Regex `IdentifierPattern` configuration (proven upstream) |
| Shared-workstation identity (who did it) | 3 | Station token plus optional badge/PIN, decided in M1 |
| Scope creep (location tracking, BOM, ERP integration) | all | Explicitly out of scope for v1 (02 §8) |
| Grafana vs React dashboard choice changes late | 9 | Decide at M1. `reporting` views serve either. |

## 4. Decisions required for M1 (Przem)

1. **Database:** approve PostgreSQL as the single store (02 §4).
2. **Licence:** GPL-3.0-or-later vs GPL-3.0-only (05 §2).
3. **Dashboard technology:** Grafana for the unified dashboard plus React for supervisor actions (recommended), or a fully custom React dashboard.
4. **Deployment path:** Shoestring Assembler recipe as the primary install (recommended, for community fit) plus a dev compose, or plain compose only.
5. **Operator identity on shared PCs:** station-only attribution, badge scan, or PIN.
6. **OEE rule defaults:** does rework count as good? Which reasons are planned stops? What is PPT when no shift calendar exists?
7. **MQTT and Grafana hardening defaults:** anonymous on a trusted LAN (upstream behaviour) vs authenticated by default.
8. **Optional modules in v1:** Pi-attached barcode scanner container, machine sensing, logging stack.
9. **Upstream contributions:** whether to offer small PRs upstream (for example, Mosquitto auth config and a health-check endpoint in `django_relational_db`) instead of working around them locally.
