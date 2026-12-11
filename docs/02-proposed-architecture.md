# 02 – Proposed Architecture

Phase 1 deliverable. This is a design proposal for approval. No code has been written.

## 0. Approved architecture (Phase 2)

Sections 1–8 below are the **original Phase 1 proposal**, preserved unchanged. The project owner approved the direction with the changes in this section, which take precedence. The foundation described here is implemented; see [06](06-phase-2-implementation.md).

### 0.1 What changed from the proposal

| Area | Original proposal | Approved and implemented | Reason |
|---|---|---|---|
| Install path | Shoestring Assembler recipe primary; dev compose secondary | **Docker Compose primary.** Assembler support kept possible, not required | The Assembler source repository was not publicly reachable during the audit (01 R7); no mandatory dependency on unavailable infrastructure |
| Dashboards | Grafana over reporting views; React for supervisor actions | **React only** for operator app and dashboard. Grafana optional, not deployed. Dashboard features deferred | Owner decision; one UI stack |
| MQTT | Broker in the minimum install for live push and sensor ingest | **Not deployed in Phase 2.** Stays in the target architecture for sensors, scanners and live updates; never authoritative. Operator commands use authenticated REST | No Phase 2 component needs it, and no adopted upstream module forces it (see 0.3) |
| Backend runtime | `django_relational_db` base image (Django 5.0, Daphne, MQTT thread) | Own Django 5.2 LTS + DRF image, gunicorn (WSGI), same stack and layout | See 0.3 |
| Frontend runtime | `react_ui` base image | Own React 19 + Vite + react-bootstrap + react-query build, nginx | See 0.3 |
| Database | PostgreSQL 16/17 | PostgreSQL 17.9, internal network only, not published | As proposed, pinned |
| Watermark | `seq` bigserial | Transaction-id watermark with epoch | Sequence order ≠ commit order (04 §9) |
| Licence | GPL-3.0-or-later recommended | GPL-3.0-only, provisional | 05 §0 |

### 0.2 Deployed components (Phase 2)

```
 browsers (operator PCs, tablets, supervisors)
        │  HTTP :8080 (127.0.0.1 by default; LAN when HTTP_BIND=0.0.0.0)
 ┌──────▼─────────────────────────────────────────────────────────┐
 │ frontend   nginx 1.28: React SPA, CSP; proxies /api/,          │  edge network
 │            /django-admin/, /static/ to backend (same origin)   │
 ├──────┬─────────────────────────────────────────────────────────┤
 │      ▼                                          internal network (no egress)
 │ backend    Django 5.2 + DRF, gunicorn; migrations on start     │
 │      │     apps: accounts masterdata calendar jobs events      │
 │      │           downtime quality standards reporting          │
 │      │     engines/ (pure Python, no Django imports)           │
 │      ▼                                                         │
 │ db         PostgreSQL 17.9, volume pgdata, data checksums      │
 └────────────────────────────────────────────────────────────────┘
```

Only nginx publishes a port. The SPA and API share one origin, so CORS is not enabled at all (the most restrictive setting) and session and CSRF cookies stay same-site. All three images are multi-arch (amd64 and arm64).

### 0.3 Upstream reuse decision (brief §2D)

Each audited extension point was compared against implementing the same stack directly.

| Upstream module (revision) | What it offers | Why not used as the base now | Status |
|---|---|---|---|
| `django_relational_db` v1.1.0 | Django + DRF + admin, MQTT event-handler registration, CSV renderer | Its `asgi.py` always starts the MQTT wrapper and a zmq event-handler thread, so it cannot run without a broker (contradicts "no MQTT in Phase 2"). It pins Django 5.0.6, which is out of security support. Its Dockerfile needs the Assembler's `solution_config` build context. Settings default to `ALLOWED_HOSTS=['*']` and open CORS. | **Implemented independently** on the same stack (Django, DRF, admin) and the same app-per-domain layout. No code copied. |
| `react_ui` v1.1.2 | Vite build, react-bootstrap, react-query, routing overload, MQTT context | `core/App.jsx` always wraps the app in `MQTTProvider`, which connects to a broker websocket. Its Dockerfile also needs the `solution_config` build context. | **Implemented independently** with the same libraries (React, react-bootstrap, react-query, React Router). No code copied. |
| `sm_mqtt_broker` v2.0.0 | Mosquitto with Shoestring config | Not needed until sensors, scanners or live push arrive. Anonymous by default. | **Deferred.** Intended for reuse when MQTT is introduced, with authentication. |
| `sm_barcode_dc` v1.3.3 | Pi-attached scanner to MQTT, plugin hook | Depends on MQTT. Keyboard-wedge scanners need no container. | **Deferred.** Intended for reuse with a scan-event plugin. |

Why this is preferable now: it removes the forced MQTT dependency and an unsupported Django release, and it builds with plain `docker compose`. The cost is that the backend and frontend are not literally the upstream images. The integration opportunities are preserved, because the stack, the app layout and the topic contract (`downtime/event/<id>/start|stop`, 02 §3.2) are unchanged. Two routes back to closer alignment stay open: contributing an "MQTT optional" switch and a Django LTS update to `django_relational_db`, or wrapping these images as Assembler service modules later.

### 0.4 Mapping onto Shoestring service modules

| Shoestring OEE service | Closest Shoestring module | Relationship |
|---|---|---|
| `backend` | `django_relational_db` | Same framework and role (domain service plus admin); independent image |
| `frontend` | `react_ui` | Same framework and role (UI build served by nginx); independent image |
| `db` | none (upstream uses SQLite per service) | New; PostgreSQL |
| future `mqtt` | `sm_mqtt_broker` | Planned reuse |
| future scanner | `sm_barcode_dc` | Planned reuse with a plugin |
| future sensing | `sm_SensingDC`, `sm_analysis` | Planned reuse via the existing downtime topic contract |
| dashboards | `sm_grafana_ui` | Optional and not deployed; React dashboard instead |

A future Assembler recipe would declare these three services with their environment variables; nothing in the images depends on Compose-specific features beyond service names.

### 0.5 Deferred features

MQTT broker and live push, barcode-scanner container, machine sensing, Grafana, logging stack, event ingest API, job/downtime/quality projections, shift calendar, standards and target learning, OEE and ETA engines, operator screens, dashboard, reporting views and export API, station tokens and operator badge/PIN, multi-site central management, published multi-arch images.

The list above is the Phase 2 deferral, kept as history. Operator screens, production commands, pause projections, and quality recording have since been built. The reporting extract is the versioned API in [16](16-power-bi.md), not a `reporting` schema. What remains is planned in [15](15-remaining-development-roadmap.md).

## 1. Design summary

Shoestring OEE is **one Shoestring Assembler solution** (`recipe.toml`) built from existing service modules, with **one authoritative production service** backed by **one PostgreSQL database**.

- **Keep** the Shoestring module pattern: `django_relational_db` for the backend, `react_ui` for the frontends, `sm_grafana_ui` for dashboards, `sm_mqtt_broker` for messaging, and `sm_barcode_dc`/`sm_SensingDC`/`sm_analysis` for automatic data capture. This keeps the project contributable back to Digital Shoestring and avoids rewriting working modules.
- **Merge** the three solutions' data into a single Django project (several apps, one database) instead of three cooperating databases. That removes cross-service joins, duplicate master data and the integration risks in 01 §7.
- **Change the write path.** Operator actions go through authenticated REST calls with idempotency keys. MQTT stays for machine and scanner input and for live UI push.
- **Domain engines as plain Python.** Target learning, OEE and ETA are pure functions and classes with no Django or I/O imports, so they can be unit-tested without a database.

## 2. Components

```
                         Site LAN (no internet required)
 ┌──────────────────────────────────────────────────────────────────────┐
 │  Shared workstation / tablet browsers         Power BI (Windows PC / │
 │   ├─ Operator app  (http://pi/)               on-prem data gateway)  │
 │   ├─ Supervisor app (http://pi/supervisor)        │  read-only SQL    │
 │   └─ Dashboard     (http://pi:3000)               │  or REST/CSV      │
 └──────┬──────────────┬───────────────┬─────────────┼──────────────────┘
        │REST (auth)   │MQTT-ws (live) │HTTP         │
 ┌──────▼──────────────▼───────────────▼─────────────▼──────────────────┐
 │ Raspberry Pi 4/5 (64-bit OS, SSD)          Docker, restart policies  │
 │                                                                      │
 │  operator-ui (react_ui/nginx) ──► production-core (django_relational │
 │                                      _db + OEE apps, Daphne)         │
 │                                        │  ▲  publishes live updates  │
 │                                        │  │  consumes sensor/scan    │
 │                                        ▼  │                          │
 │  postgres (single DB) ◄─────────── mqtt-broker (mosquitto) ◄──┐      │
 │      ▲  reporting schema (views)                              │      │
 │      │                                    barcode-scanner(s) ─┤      │
 │  dashboards (grafana, PostgreSQL DS)      sensing + analysis ─┘      │
 │                                           (optional, per machine)    │
 │  backup (scheduled pg_dump → /backup volume / USB / NAS)             │
 └──────────────────────────────────────────────────────────────────────┘
```

| Container | Source module | Required | Notes |
|---|---|---|---|
| `production-core` | `django_relational_db` (pinned tag) + our `django_apps` | yes | All domain logic, REST API, MQTT handlers, Django admin for master data, CSV export, scheduled jobs (management commands) |
| `postgres` | new small module (`postgres:16`/`17` image, data volume, init SQL for roles) | yes | The only authoritative store |
| `operator-ui` | `react_ui` + our `src/` | yes | Operator and supervisor apps as two route trees in one build (one container) |
| `mqtt-broker` | `sm_mqtt_broker` | yes | Live push to UIs and sensor/scanner ingest |
| `dashboards` | `sm_grafana_ui` + our dashboards/datasources | yes | Grafana PostgreSQL datasource over `reporting.*` views |
| `barcode-scanner` | `sm_barcode_dc` + our plugin | optional | One per Pi-attached scanner. Browser-side scanners (keyboard wedge into the operator app) need no container. |
| `sensing`, `analysis-N` | `sm_SensingDC`, `sm_analysis` | optional | Automatic running/stopped events and, later, part counts |
| `backup` | Phase 11 decision: a cron'd `pg_dump` in the postgres container, or a host systemd timer | yes (function) | Avoid an extra long-running container where possible |
| `logging` | `Logging` | optional, off by default | |

The minimum install is 5 containers (core, postgres, ui, broker, grafana), compared with 9–10 for each upstream solution today.

### 2.1 Why one Django project and not three services

Downtime, scrap and job events all need the same job/product/cell context at the moment they are recorded, and OEE needs them joined in time. Separate services would mean cross-service HTTP lookups (as Job Tracking's identity calls do today), duplicated master data and distributed consistency problems. The brief asks to "avoid unnecessary microservices". One process with clear app boundaries meets every requirement. Apps can still be split later because they communicate through the event table, not through shared in-memory state.

### 2.2 Django apps inside `production-core`

| App | Responsibility | Upstream origin |
|---|---|---|
| `masterdata` | Site, Department, AssemblyCell, Equipment, Product, ProductFamily, Operation, ReasonCode, Identifier/IdentifierPattern, Station, bulk import | Job Tracking `identity_manager`, Downtime `stop_reasons`, Scrap `scrap_reasons` |
| `calendar` | ShiftPattern, ShiftCalendar, planned breaks, non-production days, site time zone | new |
| `events` | Append-only `ProductionEvent` store, idempotent ingest (REST + MQTT), correction/supersede handling | new (design informed by Downtime `StatusEvent`) |
| `jobs` | ProductionJob lifecycle projection (state, quantities, active segments) | new |
| `downtime` | Running/stopped interval projection, reasons, historic insert | port of Downtime `state` engine |
| `quality` | Scrap and rework projection | Scrap reasons/capture model |
| `standards` | CycleTimeObservation, CycleTimeStandard (versioned), TargetLearningConfiguration, approval workflow | new |
| `engines` (pure Python package) | `learning`, `oee`, `eta` calculators | new |
| `reporting` | SQL views (created via migrations in the Phase 2+ schema), CSV/REST export endpoints, incremental watermarks | new |
| `accounts` | Roles (operator, supervisor, admin, reporting), station tokens | new on Django auth |

## 3. Data flows

### 3.1 Operator records production (primary flow)

1. The operator scans or picks a job at a station. The browser calls `POST /api/v1/events` with `{event_uuid, type: JOB_STARTED, job, cell, operation, client_ts}`, authenticated by station token plus optional operator badge.
2. `production-core`, in one DB transaction: it validates the state transition, inserts the `ProductionEvent` (a unique `event_uuid` means a retry returns the original result rather than creating a duplicate), and updates the projections (`jobs`, `downtime`, `quality`).
3. After commit, it publishes `oee/<site>/cell/<cell>/state` and `…/job/<job>` on MQTT (retained) so every UI and Grafana live panel updates.
4. The UI shows the acknowledged result. If offline, the UI queues the command locally and retries with the same `event_uuid` (no duplicates).

### 3.2 Machine sensor (optional)

`sm_SensingDC` → `sm_analysis` threshold → MQTT `downtime/event/<equipment_uuid>/start|stop` (the existing upstream contract, kept unchanged) → MQTT handler in `production-core` (`@EventHandler.register`) → the same ingest path as REST with `source=sensor`. A deterministic `event_uuid` is derived from (equipment, timestamp, state), so retained or redelivered messages are de-duplicated.

Not deployed. When it is, a sensor start or stop must open or close the same pause a person records with pause and resume. It must not insert a second interval for a stop that already has a pause, because both would be counted. Reason codes of kind `DOWNTIME` stay records until that ingest exists. MQTT is not the system of record.

### 3.3 Barcode scanner on the Pi (optional)

`sm_barcode_dc` with a new plugin publishes `oee/<site>/station/<station>/scan {raw, ts}`. Core resolves the code through `Identifier`/`IdentifierPattern` (job, product, operator or reason) and pushes the result to that station's UI over MQTT. The UI then issues the REST command. Keyboard-wedge scanners plugged into a workstation simply type into the focused operator-app field.

### 3.4 Cycle-time observation and learning

When a job segment ends (pause or complete) the `standards` app derives a `CycleTimeObservation`: productive time (segment time minus overlapping downtime intervals flagged `considered_downtime`, minus planned breaks) ÷ good + scrap quantity, with quality flags. The learning engine updates the rolling statistics for the resolved standard key (product+operation+cell, then family, then operation+cell) and moves the target state (`NO_STANDARD → LEARNING → READY_FOR_REVIEW`). It emits `STANDARD_PROPOSED`. Supervisors approve in the supervisor app (`STANDARD_APPROVED`, which creates a new standard version). The rolling observed value never overwrites the approved standard.

### 3.5 OEE and dashboards

OEE is computed **on read** from events and projections, for a given cell and period, using the standard version effective at the time of each observation. Daily and shift aggregates are materialised by a scheduled job into `oee_period` rows for fast dashboards and Power BI, and can be recomputed for any period. Grafana and Power BI read only `reporting.*` views through a read-only role.

## 4. Database recommendation

**Recommendation: PostgreSQL 16 or 17 (official arm64 image) as the single authoritative database, used through Django's ORM via `django_relational_db`.**

| Criterion | SQLite (upstream default) | PostgreSQL |
|---|---|---|
| Concurrent writers (multiple stations, MQTT handler, scheduled jobs) | Single writer lock | MVCC |
| Power BI | Needs a 3rd-party ODBC driver plus file access; not viable over the network | Built-in Power BI connector; works through the on-prem gateway |
| Read-only reporting user and views | No users or roles | `GRANT SELECT` on a `reporting` schema |
| Power-loss durability | Good with WAL, but the file sits on an SD card | WAL + fsync; crash recovery is standard |
| Backup while running | File copy risk; `.backup` API needed | `pg_dump` (logical, consistent, restorable on any arch) |
| Future central site DB with multiple Pis | Not possible | Point `DATABASES` at a central host |
| Extra cost | none | ~60–150 MB RAM, one container |

Migration complexity is minimal, because there is **no data migration**: this is a new solution with a new schema. `django_relational_db` lets `module_settings.py` override `DATABASES` and add `psycopg[binary]` through `extra_requirements.txt`, so the upstream module is not forked. InfluxDB is dropped (01 §4.1).

Fallback: the ORM keeps the code DB-agnostic, so unit and integration tests can run on SQLite in CI. Reporting views, however, will use PostgreSQL SQL, so PostgreSQL is the supported production target.

## 5. Interfaces

- **REST API** (`/api/v1/…`, DRF, versioned): events (POST, idempotent), jobs, cells, products, reasons, standards (propose, approve, revise), OEE queries, ETA, and export endpoints (`/api/v1/export/<dataset>?since=<watermark>&format=csv|json`). Default permission is `IsAuthenticated`. Health endpoint `/healthz`.
- **MQTT topics** (namespaced under a configurable `oee/<site_slug>/` prefix), plus the existing `downtime/event/+/start|stop` contract for upstream analysis modules. These are inbound only for sensors and scanners. Outbound topics are retained state for UIs. MQTT is never the system of record.
- **SQL:** a `reporting` schema of documented, versioned views for Grafana and Power BI.

## 6. Deployment architecture

- **Target:** Raspberry Pi 5 (or 4) with 4–8 GB RAM, **64-bit Raspberry Pi OS**, booting from or storing data on an **SSD**. SD cards are acceptable for evaluation only. Static IP or DHCP reservation, and NTP (chrony) for correct timestamps.
- **Install:** `shoestring-setup` then the Assembler, as the upstream solutions do. A plain `docker-compose.dev.yml` is kept for development and CI (see the decision in 03).
- **Resilience:** `restart: unless-stopped` on all services (Assembler default). Add health checks: `pg_isready`, `/healthz` for core, and broker port checks. Core waits for postgres (`depends_on: condition: service_healthy`) and runs migrations on start (upstream snippet behaviour).
- **Estimated footprint** (to be measured in Phase 11): postgres 60–150 MB, core (Daphne + MQTT thread) 120–200 MB, Grafana 100–200 MB, nginx 10 MB, mosquitto 5 MB. That is roughly 0.4–0.6 GB plus optional logging (~200–300 MB), comfortable on 4 GB.
- **Offline:** after the first build the system runs entirely on the LAN. For sites with no internet at install time, a later phase should publish multi-arch images (GHCR) and document `docker save`/`load`.
- **Scale path:** several Pis or workstations can point browsers at one Pi. Later, several edge Pis (scanners and sensors only) can publish to one central broker and core. Because `DATABASES` and the MQTT broker host are configuration, a central site server needs no code change.

## 7. Security model (proposed; decision required)

- Django auth with groups: **Operator** (record events at assigned cells), **Supervisor** (corrections, standard approval, job admin), **Admin** (master data, configuration), and **Reporting** (read-only API token). The Postgres `reporting_ro` role is separate from the application role.
- **Shared workstations:** each station registers once (admin issues a station token stored in the browser). Operators identify by badge scan or short PIN, without a full login, if the site wants per-operator attribution. Otherwise events are attributed to the station.
- Restrict `ALLOWED_HOSTS` and CORS via site config. Grafana: anonymous Viewer optional (kiosk TVs) but off by default; admin password prompted at setup. Mosquitto: anonymous by default on a trusted LAN, with an optional password file and ACL (decision required).
- No credentials in the repository. All secrets are generated at setup into data volumes, following the upstream `setup.py` pattern.

## 8. What is deliberately excluded

Item location tracking between WIP locations, BOM consumption, the cloud platform link, InfluxDB, a separate React dashboard alongside Grafana, Kubernetes, and message queues other than Mosquitto.
