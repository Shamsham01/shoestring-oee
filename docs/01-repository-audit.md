# 01 – Repository Audit

Phase 1 deliverable. Read-only audit of the three Digital Shoestring solutions that Shoestring OEE combines, plus the service modules they pull in. No upstream code was modified.

> **Phase 2 note.** The audit findings below are preserved as written. Phase 2 changed two reuse classifications in §4.1: `django_relational_db` and `react_ui` were classed "Reuse unchanged", but the foundation implements the same stack independently, because both modules force an MQTT connection at start-up and need the Assembler build context, and `django_relational_db` pins an unsupported Django release. `sm_mqtt_broker` and `sm_barcode_dc` remain planned for reuse when MQTT is introduced. The full comparison is in [02 §0.3](02-proposed-architecture.md#03-upstream-reuse-decision-brief-2d).

## 1. Scope and method

Audited revisions (cloned 2026-12-09):

| Repository | Revision | Solution version | Layout |
|---|---|---|---|
| [LocationTracking](https://github.com/DigitalShoestringSolutions/LocationTracking) | `9dc4952` (tag `v2.5.2`) | "Job Tracking" 2.5.2 | Assembler `recipe.toml` |
| [DowntimeMonitoring](https://github.com/DigitalShoestringSolutions/DowntimeMonitoring) | `10f5e05` (tag `v3.2.1`) | "Downtime Monitoring" 3.2.1 | Assembler `recipe.toml` |
| [ScrapMonitoring](https://github.com/DigitalShoestringSolutions/ScrapMonitoring) | `fac3e45` (main) | 1.2.x | Legacy monolithic `docker-compose.yml` |

None of the three uses git submodules. Instead, LocationTracking and DowntimeMonitoring use the **Shoestring Assembler** (`pipx install shoestring-assembler`, PyPI v0.4.4): `recipe.toml` lists service-module source repos at pinned tags, and the solution repo holds only solution-specific code under `solution_config/source_config/<module>/` and prompt-driven templates under `solution_config/user_config_templates/<module>/`. The Assembler clones each module, merges the solution config into its Docker build context (`COPY --from=solution_config ...`) and generates a compose file from each module's `meta.toml` and `snippet.yml`.

Service modules audited at the tags pinned by the recipes:

| Module repo | Tag | Used by | Purpose |
|---|---|---|---|
| [django_relational_db](https://github.com/DigitalShoestringSolutions/django_relational_db) | v1.1.0 | Job Tracking (×2), Downtime | Django 5.0 + DRF REST framework with built-in MQTT↔Django event bridge |
| [react_ui](https://github.com/DigitalShoestringSolutions/react_ui) | v1.1.2 | Job Tracking (×2), Downtime | React 18 + Vite shell with MQTT (paho over websockets), toast and REST helpers, served by nginx |
| [sm_grafana_ui](https://github.com/DigitalShoestringSolutions/sm_grafana_ui) | v2.1.0 | Downtime | Grafana OSS 11.1.3 with provisioning, JSON-API and MQTT datasource plugins |
| [sm_mqtt_broker](https://github.com/DigitalShoestringSolutions/sm_mqtt_broker) | v2.0.0 | all (Scrap has an inline copy) | Eclipse Mosquitto 2.0, TCP 1883 + websockets 9001 |
| [sm_barcode_dc](https://github.com/DigitalShoestringSolutions/sm_barcode_dc) | v1.3.3 | Job Tracking | USB HID barcode scanner capture → MQTT, with plugin hooks |
| [sm_SensingDC](https://github.com/DigitalShoestringSolutions/sm_SensingDC) | v1.5.0 | Downtime | Hardware sensing (current clamps, ADCs, digital inputs) → MQTT |
| [sm_analysis](https://github.com/DigitalShoestringSolutions/sm_analysis) | v0.2.4 | Downtime | Generic analysis runner; Downtime uses it as a threshold → running/stopped adaptor |
| [Logging](https://github.com/DigitalShoestringSolutions/Logging) | v1.0.0 / v1.0.1 | Job Tracking, Downtime | Grafana Alloy + Loki log collection |
| [PlatformLink](https://github.com/DigitalShoestringSolutions/PlatformLink) | v1.0.0 | Job Tracking, Downtime | Link to the Digital Shoestring cloud platform (usage stats, email alert relay) |

Also checked for context: [ShoestringAssembler](https://github.com/DigitalShoestringSolutions/ShoestringAssembler) (the older `recipe.txt` assembler), [shoestring_setup](https://github.com/DigitalShoestringSolutions/shoestring_setup) (host preparation: Docker, rsyslog, logrotate, Assembler install), [sm_timeseries_db](https://github.com/DigitalShoestringSolutions/sm_timeseries_db) (InfluxDB + Telegraf) and [sm_ReportGeneration](https://github.com/DigitalShoestringSolutions/sm_ReportGeneration) (Influx report export).

## 2. Repository comparison

### 2.1 LocationTracking ("Job Tracking")

Containers (from `recipe.toml`): `scanner` (sm_barcode_dc), `job-db` (django_relational_db, port 8010), `identity` (django_relational_db, port 8002), `dashboard` (react_ui, port 8000), `user-input` (react_ui, port 80), `mqtt-broker`, `logging` (alloy + loki), `platform_link`. That is 9 containers.

Data model, from `solution_config/source_config/location_sds/django_apps/state/models.py`:

- `TransferEvent`, `ProductionEvent` and `ProductionEventInput` are append-style event logs (BigAutoField PK, `item_id` and `location_link` as `CharField(32)` strings, optional `quantity`, `timestamp`).
- `State` holds the current and historic location of an item or quantity (`start`/`end`; open state has `end IS NULL`).
- `Status`/`ItemStatus` hold user-defined item status flags, `Note` holds free-text notes, and `Setting` is a key/value store.
- Individual items (unique, one place at a time) and collections (fungible quantity per location) are both handled in `event_handler.py` (`__transfer_individual`, `__increase_collection`, `__reduce_collection`).

Identity model, from `identity_sds/django_apps/identity_manager/models.py`:

- `IdentityType` (tag such as `loc`, `prodtype` or `product`, plus an `individual` flag), `IdentityEntry` (name, description, self-referencing `parent`), `ExtraField`/`ExtraFieldEntry` (EAV extension), `IdentifierType` (barcode, rfid…), `Identifier` (barcode value → entry), and `IdentifierPattern` (regex plus JSON defaults, so unknown barcodes can auto-create entries).
- IDs are strings of the form `<tag>@<auto_id>`, for example `loc@4`.
- Excel/CSV bulk upload via `openpyxl`/`xlrd` (`identity_manager/forms.py`, `templates/upload_form.html`).
- `job_tracking_defaults/apps.py` seeds four default locations ("New", "Location 2", "Location 3", "Complete") on `post_migrate`.

Flow: the barcode scanner calls `id_for_barcode.py` → `GET identity-sds/id/get/barcode?identifier=…` and publishes `transfer_operation/{location_id}`. The operator UI (`user_input_ui/src/pages/transfer.jsx`, `production.jsx`) publishes `transfer_operation/<to>[/<from>]` and `production_operation/<loc>` directly from the browser over MQTT websockets. `location_sds` consumes these, writes events and state, and publishes `location_state/{entered|exited|update}/<loc>`.

REST (`location_sds`): `state/`, `state/for/<item>`, `state/at/<loc>`, `state/history…`, `events/…`, `settings/<key>`, `status/…`, `report/?type=state|transfer|…` (CSV). The CSV report resolves names by calling the identity service over HTTP for every ID (`views.get_all_details`).

Frontends: an operator UI (location list, transfer, production; about 550 lines of JSX) and a React dashboard (overview, item, location, reports, settings; about 1,200 lines, Chart.js, `chroma-js`). There is no Grafana.

### 2.2 DowntimeMonitoring

Containers: `sensing` (sm_SensingDC), `analysis-1` and `analysis-2` (sm_analysis, one per sensor–machine link), `db` (django_relational_db, port 8001), `dashboards` (Grafana, port 3000), `user-input` (react_ui, port 80), `mqtt-broker`, `logging` (alloy + loki), `platform_link`. That is 10 containers.

Data model, from `solution_config/source_config/data_storage/django_apps/`:

- `state.Machine` (UUID PK, name, per-machine permission flags such as `enable_edit_manual_input` and `enable_historic_sensor_input`).
- `state.StatusEvent`: raw running/stopped events with `source` (sensor or user), `timestamp`, a doubly linked `next_entry` chain, and `occured_during` → State.
- `state.State`: derived running/stopped intervals (`start`/`end`, `reason`, `previous_entry`, and `trigger_event` one-to-one with the event).
- `stop_reasons.Reason` (text, `category`, `considered_downtime` flag, M2M to Machine through `MachineReasonMap`) and `Category` (with colour).

Logic (`state/event_handler.py`, `state/views.py`): a mature state machine. Repeated same-state events are absorbed. Out-of-order (historic) events can be inserted with interval splitting when permitted per machine and source. Event timestamps can be edited within neighbour bounds, and events can be deleted with interval merging (7 documented cases). All writes run inside `transaction.atomic()`.

MQTT: it subscribes to `downtime/event/+/start|stop` (QoS 1) and publishes `downtime/state/<machine>/{new|update|remove}`. The sensor path is SensingDC → `sm_analysis` threshold with smoothing, debounce and retransmit → `downtime/event/<uuid>/<start|stop>` (published `retain=True`). The operator UI publishes the same topic from the browser (`DataCapturePage.jsx`, QoS 1).

REST: `machines/`, `reasons/list`, `reasons/<machine>`, `state/`, `state/history[/<machine>]`, `state/set_reason/<id>`, `state/downtime/{machine,reasons,category,machine-reason,machine-category,bucket}` (aggregations), `events/<machine>`, `events/update/<id>`, `events/delete/<id>`, `events/add`.

Dashboards: 7 provisioned Grafana dashboards (`grafana/dashboards/Downtime Monitoring/*.json`: Overview, Live Status, Machine, Reasons, Trends, Event, Sensor). 32 panels use `marcusolsson-json-datasource` against the Django REST API, and 2 use the MQTT datasource for live values.

### 2.3 ScrapMonitoring

This is a legacy layout: one `docker-compose.yml` using `extends:` to pull in per-folder `app.yml`, with syslog logging. Containers: `user-input-dc` (React built in-repo, port 80), `reasons-db` (Django on the old `digitalshoestring/shoestring-django-rest:v0.0.1` base image, port 8001), `timeseries-db` (InfluxDB 2.6, port 8086), `timeseries-db-input` (Telegraf 1.26), `mqtt_broker`, and `dashboard` (Grafana 9.4.7, port 3000).

Data model:

- Configuration lives in SQLite (`reasons_sds/code/scrap_reasons/models.py`): `Operation` (sortable name) and `Reason` (text, type `S` = scrap or `R` = rework, optional FK to Operation).
- Facts live in **InfluxDB only**. The browser publishes `scrap_monitoring/<operation name>/single/<outcome>` (`CapturePage.jsx`) or `scrap_monitoring/<operation name>/batch` (`BatchPage.jsx`), and Telegraf (`timeseries_sds/config/telegraf.conf`) writes measurement `reported_defect` with tags `operation`, `part`, `outcome` and `reason` (all free text) and field `count`. There is no relational record of a scrap event, no event ID, and no job link.
- `part` is free text or a configured list (`user_input_dc/config/ui/config.json` → `part_entry_options`).

Dashboards: 5 Grafana dashboards (Flux queries against InfluxDB).

### 2.4 Cross-cutting comparison

| Concern | Job Tracking | Downtime | Scrap |
|---|---|---|---|
| Event store | SQLite (location_sds) | SQLite (data_storage) | InfluxDB 2.6 |
| Master data | SQLite (identity_sds, separate DB) | SQLite (same DB) | SQLite (reasons_sds) |
| Entity IDs | `tag@n` strings | UUID (machine), bigint | Free-text names |
| Write path from UI | Browser → MQTT (QoS 0) | Browser → MQTT (QoS 1) + REST edits | Browser → MQTT → Telegraf |
| Event idempotency key | none | none (same-state dedupe only) | none |
| Timestamp origin | Browser clock (`react_ui` adds `dayjs()`) | Browser or sensor clock | Browser clock |
| Dashboard | Custom React | Grafana + JSON API | Grafana + Flux |
| Auth on REST | none | none | none |
| Automated tests | empty `tests.py` stubs | none | none |
| Deployment | Assembler | Assembler | Manual compose |

## 3. Technology stack

- **Backend:** Python 3.13, Django 5.0.6, DRF 3.15.1, `djangorestframework-csv`, Daphne 4.1 (ASGI), Channels 4.2 (in-memory layer), paho-mqtt 2.1, pyzmq (internal bridge between the MQTT wrapper thread and Django), `django-admin-sortable`, and `django-cors-headers` (`django_relational_db/code/requirements.txt`).
- **Database:** SQLite file `/app/data/db.sqlite3` per Django container (`django_relational_db/code/site_config/settings.py`). Scrap uses InfluxDB 2.6 with Flux. Settings use `TIME_ZONE = 'UTC'` and `USE_TZ = True`.
- **Frontend:** React 18, Vite 6/7, react-bootstrap 2, bootstrap-icons, @tanstack/react-query 5, react-router 6, Chart.js 4, dayjs, and paho-mqtt (browser websockets). It is built in a `node:26-slim` stage and served by `nginx` (`react_ui/Dockerfile`). Runtime config comes from JSON files in `/config/` (API host and port, MQTT host, port and prefix).
- **Messaging:** Mosquitto 2.0, `allow_anonymous true`, no TLS (`sm_mqtt_broker/config/mosquitto.conf`).
- **Dashboards:** Grafana OSS 11.1.3 (Downtime) and 9.4.7 (Scrap), with plugins `marcusolsson-json-datasource` and `grafana-mqtt-datasource` installed at container start via `GF_INSTALL_PLUGINS`, which needs internet on first start.
- **Ops:** Grafana Alloy 1.2 + Loki 3.1 (Alloy mounts `/var/run/docker.sock`), `restart: unless-stopped`, and named data volumes per module (`volume.data.path`). There are no compose health checks in any module.

## 4. Existing components and reuse classification

Classification key: **Reuse unchanged** means it is used as an upstream module via the recipe at a pinned tag, configured only through supported extension points. **Reuse with modification** means the logic or design is ported into Shoestring OEE code (with attribution) and adapted. **Replace** means the function is needed but a different implementation is better. **Not required** means it is out of scope for Shoestring OEE.

### 4.1 Service modules

| Component | Class | Reason |
|---|---|---|
| `django_relational_db` (framework) | **Reuse unchanged** | It already provides Django + DRF + admin + MQTT event handler registration (`@EventHandler.register`) + CSV renderer. Its supported extension points are enough for us: `module_settings.py` is imported *after* the default `DATABASES`, so a PostgreSQL `DATABASES` override needs no fork, and `extra_requirements.txt` can add `psycopg`. Tightening `ALLOWED_HOSTS`, CORS and DRF auth can also be done in `module_settings.py`. |
| `react_ui` (framework) | **Reuse unchanged** | Gives the build pipeline, MQTT context, toast, react-query and routing overload. The operator and supervisor apps are written as solution `src/` + `overload/`. One caveat: `sendJsonMessage` stamps browser time. We will use REST for operator commands instead (see 02). |
| `sm_mqtt_broker` | **Reuse unchanged** (initially) | Fine for a single Pi on a trusted LAN. Hardening (password file, ACLs) needs either a config overlay or an upstream PR. Flagged as a decision. |
| `sm_grafana_ui` | **Reuse unchanged** | Dashboards and datasources are solution config (`dashboards/`, `datasources/`). We provision Grafana's built-in PostgreSQL datasource against read-only reporting views. The JSON and MQTT plugins become optional. Anonymous Viewer is enabled in its `grafana.ini`; see risks. |
| `sm_barcode_dc` | **Reuse unchanged** | Scanner-to-MQTT with plugin hook. We supply a new plugin and output template that publish a scan event (station, raw barcode) instead of a location transfer. |
| `sm_SensingDC` | **Reuse unchanged** (optional) | Hardware abstraction for current clamps and digital inputs. It is only needed when automatic machine state or counts are wanted. |
| `sm_analysis` + Downtime `run.py` | **Reuse unchanged** (optional) | The threshold adaptor emits `downtime/event/<id>/start|stop`. We keep that topic contract so it plugs in directly. It runs one container per machine link, which is acceptable for a handful of sensored cells. |
| `Logging` (Alloy + Loki) | **Reuse unchanged** (optional) | Useful for support, but costs RAM and mounts the Docker socket. Off by default; decision for Przem. |
| `PlatformLink` | **Not required** | Phones home to `platform.digitalshoestring.net` (usage stats on by default in `config.toml`, email relay). That conflicts with "no mandatory cloud" and offline operation. It can be an opt-in later. |
| `sm_timeseries_db` / InfluxDB + Telegraf | **Not required** | Scrap facts move into the relational event store. A second database adds backup, query-language (Flux) and Power BI complexity for no benefit at these volumes. |
| `sm_ReportGeneration` | **Not required** | Influx-specific, branch-per-solution, and **no licence file**, so it cannot be reused. Replaced by reporting views and CSV export. |

### 4.2 Solution-level code

| Component | Class | Reason |
|---|---|---|
| Downtime `state` app: `StatusEvent`/`State` linked-interval engine, historic insert, edit and delete cases | **Reuse with modification** | This is the most valuable logic upstream. Port it into the OEE `downtime` app with attribution. Change `Machine` → `AssemblyCell` (or equipment within a cell), add `event_uuid`, `job` context and audit fields, and replace hard deletes with compensating events so history is preserved. |
| Downtime `stop_reasons` (`Reason`, `Category`, `considered_downtime`, per-machine mapping) | **Reuse with modification** | Becomes the generic `ReasonCode` (kind: downtime, scrap or rework) with category and colour. `considered_downtime` maps directly onto the planned-vs-unplanned stop rule needed for OEE Availability. |
| Downtime REST aggregations (`state/downtime/*`) and Grafana dashboards | **Reuse with modification** | Use them as the reference design for Pareto, trend and live-status panels. Re-implement as SQL views and Grafana PostgreSQL queries. |
| Downtime operator page (`DataCapturePage.jsx`, `EventHistoryPage.jsx`) | **Reuse with modification** | Its UX patterns (big running/stopped toggle, reason modal, stoppage list) carry into the unified operator app. The write path changes from MQTT to REST. |
| Job Tracking `identity_manager` (identifier + regex pattern resolution, Excel upload) | **Reuse with modification** | Barcode → entity resolution and bulk import are exactly what sites with thousands of products need. Port the `Identifier`/`IdentifierPattern` concepts onto typed master-data tables (Product, Job, Cell, Operator) instead of the generic EAV `IdentityEntry`. |
| Job Tracking `location_sds` transfer/WIP location model | **Not required** (v1) | OEE needs job state at a cell, not item movement between locations. It can be added later as an optional module. The `ProductionEvent` + inputs (consumption) concept is also not required for OEE. |
| Job Tracking operator UI and React dashboard | **Replace** | They are location-centric. The new operator app is job-centric. Some reusable components exist (`table_utils.jsx`, filter modal, page-size and loading components). |
| Scrap `Operation` / `Reason` models | **Reuse with modification** | They fold into `Operation` and `ReasonCode(kind=scrap|rework)`, keeping operation-specific reason filtering. |
| Scrap single and batch capture pages | **Reuse with modification** | Their UX (one-tap single defect; batch pass/scrap/rework counts per reason) is the right model for quality recording. They will submit `QualityEvent`s via REST, linked to the active job. |
| Scrap Telegraf/Influx pipeline and Flux dashboards | **Replace** | Replaced by relational `QualityEvent` and SQL views. |
| Scrap legacy compose / `setup_keys.sh` / `.env` | **Not required** | Superseded by the Assembler layout. |

### 4.3 New components (no upstream equivalent)

There is no upstream code for: production job lifecycle (start, pause, resume, complete with quantities), cycle-time observation capture, the Target Learning Engine, standard versioning and approval, the OEE calculation engine, estimated completion time, shift calendar, reporting views, incremental export, or backup tooling. These are all new work. No upstream solution computes OEE.

## 5. Authentication and security findings

- **REST APIs are unauthenticated.** No view uses `permission_classes`, and DRF's default is `AllowAny`. Write endpoints such as `state/set_reason`, `events/update`, `events/delete` and `events/add` (Downtime) are open to anyone on the network. `ALLOWED_HOSTS=['*']` and `CORS_ALLOW_ALL_ORIGINS=True` (`django_relational_db/code/site_config/settings.py`).
- **The Django admin is the only authenticated surface.** The admin password is prompted at setup (`setup.py` writes `/app/data/admin_pw`) and the secret key is generated into `/app/data/secret_key`. That is good, and we keep it.
- **MQTT is anonymous, with no TLS.** Any LAN client can publish production events.
- **Grafana:** anonymous Viewer is enabled (`sm_grafana_ui/files/grafana.ini`), and the admin login defaults to admin/admin (README).
- **ScrapMonitoring commits a fixed InfluxDB admin token and password** in `.env` (`DB_ADMIN_INITIAL_TOKEN=…`, `DB_ADMIN_INITIAL_PASSWORD=shoestring`). Do not copy this pattern.
- `sm_barcode_dc` and `sm_SensingDC` run `privileged: true` (needed for `/dev/input` and the hardware buses). Alloy mounts the Docker socket.

## 6. ARM64 compatibility

All base images publish `arm64` manifests (checked on Docker Hub 2026-12-09): `python:3.13`, `node:26-slim`, `nginx`, `eclipse-mosquitto:2.0`, `grafana/grafana-oss:11.1.3`, `grafana/loki:3.1.0`, `grafana/alloy:v1.2.0`, `influxdb:2.6`, `telegraf:1.26`, and `postgres:17`/`16`. Points to note:

- `node:26-slim` has **no 32-bit ARM** image, so `react_ui` cannot build on 32-bit Raspberry Pi OS. **64-bit Raspberry Pi OS (Bookworm or later) is required.** The `sm_SensingDC` Dockerfile header still mentions "bullseye 32 bits".
- The Assembler builds every image **on the Pi** (`build: "placeholder"` in each `snippet.yml`). The first build needs internet for `pip install`/`npm install` and Grafana plugin download, and a React build on a Pi 4 takes minutes. True offline installs need pre-built images (see 02 §6).
- Hardware Python packages (`smbus2`, `spidev`) are generated per config by `sm_SensingDC/utilities/generate_local_requirements.py`, and are ARM-native.

## 7. Integration risks

| # | Risk | Evidence | Impact | Mitigation |
|---|---|---|---|---|
| R1 | Three disjoint data stores with no shared identifiers | `tag@n` strings vs UUID vs free-text Influx tags | Cannot join job ↔ downtime ↔ scrap. OEE is impossible without re-keying. | One relational database with typed FKs and stable UUIDs (04). |
| R2 | Lost or duplicated operator events | Browser → MQTT fire-and-forget, QoS 0 for job events; no event ID; QoS 1 redelivery duplicates scrap counts | Wrong quantities and OEE; violates "prevent duplicate records" | Operator commands via REST with a client-generated `event_uuid` (idempotency key) and a synchronous acknowledgement. MQTT only for sensors and live push. |
| R3 | Browser clock used as event time | `react_ui` `sendJsonMessage` adds `dayjs()` | Clock skew on shared PCs corrupts durations | Store both `occurred_at` (device) and `recorded_at` (server). Server time is authoritative for operator UI events. Set up NTP/chrony on the Pi. |
| R4 | Hard deletes and edits of history | Downtime `events/delete`, `events/update` | Breaks the auditability requirement | Corrections as new events with `supersedes` links. Projections are rebuilt. |
| R5 | No auth on writes | §5 | Anyone on the LAN can alter production data | DRF auth with roles; station tokens for kiosks (02 §7). |
| R6 | SQLite under concurrent multi-station writes; SD-card power loss | Per-module SQLite on SD card | Lock contention, corruption risk | PostgreSQL on SSD/USB storage, `restart: unless-stopped`, health checks, backups (04). |
| R7 | Assembler source repository not publicly reachable | `shoestring-assembler` PyPI metadata points to `github.com/DigitalShoestringSolutions/shoestring_assembler` (404 on 2026-12-09); the public `ShoestringAssembler` repo is the older `recipe.txt` tool | Recipe format is documented only by examples; tool changes could break us | Pin the Assembler version in docs. Keep a plain `docker compose` fallback for development and CI. Ask the Shoestring team. |
| R8 | On-device builds need internet | §6 | Offline sites cannot install or upgrade | Publish multi-arch images to GHCR later; document an "export images" procedure. |
| R9 | Upstream module drift | Modules pinned by tag | Low risk, because tags are immutable | Pin tags and review upgrades deliberately. |
| R10 | Grafana anonymous access and admin/admin default | §5 | Dashboard data exposed on the LAN | Override via provisioning and environment; prompt for the admin password at setup. |
| R11 | Per-machine analysis containers do not scale | One `sm_analysis` container per sensor–machine link | RAM on the Pi when many cells are sensored | Acceptable for a few sensored cells. Revisit if many are needed. |
| R12 | No upstream automated tests | Empty `tests.py` | Ported logic (downtime intervals) has no safety net | Write characterisation tests for ported logic before modifying it. |

## 8. Power BI connectivity (summary)

Options evaluated against upstream reality:

- **Direct DB:** not possible today. SQLite files sit inside Docker volumes, and Power BI's SQLite access needs a third-party ODBC driver on the same machine. InfluxDB has no first-party Power BI connector.
- **REST:** the upstream APIs are unauthenticated, unpaginated and not designed as stable reporting contracts. Job Tracking's `report/` CSV is the only export, and it does N HTTP lookups.
- **Recommendation:** PostgreSQL with a read-only `reporting` schema (Power BI has a built-in PostgreSQL connector), plus versioned REST/CSV endpoints with incremental watermarks. Details are in 04 §6.

## 9. Licences

All audited repositories are **GPL-3.0** (`LICENSE` files). `django_relational_db` source headers say "version 3 … or (at your option) any later version". `sm_SensingDC` headers say "version 3 of the License" only. `sm_ReportGeneration` has no licence and is excluded. Third-party runtime images: Grafana OSS (AGPL-3.0), Mosquitto (EPL-2.0/EDL-1.0), PostgreSQL (PostgreSQL Licence), nginx (BSD-2), and Loki/Alloy (AGPL-3.0/Apache-2.0). These are used unmodified as separate containers. See 05 for the project licence recommendation.
