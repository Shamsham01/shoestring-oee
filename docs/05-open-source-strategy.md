# 05 – Open-Source Strategy

Phase 1 deliverable.

## 0. Phase 2 status

Sections 1–6 are the original Phase 1 proposal. Approved changes and what was actually done:

- **Licence: GPL-3.0-only, provisional.** The brief asks for GPL-3.0-only if code requiring it is incorporated, and not to assume GPL-3.0-only code can be relicensed "or later". No upstream code is incorporated yet, so the choice is provisional. It is the conservative option: it is compatible with incorporating code from both GPL-3.0-only modules (for example `sm_SensingDC`) and GPL-3.0-or-later modules (`django_relational_db`, `sm_barcode_dc`). Moving to "or later" later would need the agreement of all contributors at that time. `LICENSE` is the unmodified GPL-3.0 text, identical to the upstream files.
- **Upstream grants verified for the modules considered for reuse:** `django_relational_db` GPL-3.0-or-later (file headers), `react_ui` GPL-3.0 (LICENSE only, no "or later" grant, so treat as GPL-3.0-only), `sm_mqtt_broker` GPL-3.0 (LICENSE only), `sm_barcode_dc` GPL-3.0-or-later (file headers), `sm_ReportGeneration` no licence (excluded).
- **Attribution:** `NOTICE.md` exists. It states that no upstream code has been incorporated, lists the designs consulted with revisions, and defines the fields to record when code is incorporated (repository, file, revision, licence, modifications, attribution).
- **Repository structure as implemented** (replaces §1, which assumed an Assembler recipe):

```
shoestring-oee/
├── backend/             Django project: shoestring_oee/ settings, apps/<domain>, engines/, tests/
├── frontend/            React app (Vite), nginx.conf, tests in src/test/
├── scripts/             generate-env.sh, backup.sh, restore.sh, smoke-test.sh
├── docs/                01–06
├── docker-compose.yml   primary install
├── .env.example         configuration template (no secrets)
├── .github/workflows/   ci.yml
└── LICENSE  NOTICE.md  README.md  CONTRIBUTING.md
```

- **Site independence:** no company data; the only seed data is the fictional "Example Site" (`backend/apps/masterdata/example_data/example_site.json`). Secrets are generated locally into `.env` (git-ignored) by `scripts/generate-env.sh`. The CI secret scan and "forbidden strings" check from §4 are not implemented yet (06 known issues).

## 1. Repository structure (proposed for Phase 2 onwards)

The layout follows the Shoestring Assembler solution convention (as in [DowntimeMonitoring](https://github.com/DigitalShoestringSolutions/DowntimeMonitoring)), so the project can later be listed in the Assembler like any other Shoestring solution.

```
shoestring-oee/
├── recipe.toml                      # service modules at pinned tags (Assembler)
├── solution_config/
│   ├── source_config/
│   │   ├── production_core/         # → django_relational_db
│   │   │   ├── module_settings.py   # apps, URL routing, DATABASES=PostgreSQL, DRF auth
│   │   │   ├── extra_requirements.txt
│   │   │   └── django_apps/         # masterdata, calendar, events, jobs, downtime,
│   │   │                            # quality, standards, engines, reporting, accounts
│   │   ├── operator_ui/             # → react_ui  (src/, overload/, config/)
│   │   ├── dashboards/              # → sm_grafana_ui (dashboards/, datasources/)
│   │   ├── barcode_scanning/        # → sm_barcode_dc (plugin + module_config)
│   │   └── analysis/, sensing/      # optional, reuse Downtime configs
│   └── user_config_templates/       # Assembler prompts: site name, time zone, ports…
├── modules/postgres/                # small local module (meta.toml, Dockerfile, init SQL)
├── config/examples/                 # generic example site: cells, products, reasons, shifts (CSV/YAML)
├── tests/                           # engine unit tests, API tests, fixtures
├── scripts/                         # backup.sh, restore.sh, export helpers
├── docker-compose.dev.yml           # dev/CI only (not the production install path)
├── docs/                            # 01–05 + guides listed in §5
├── LICENSE  NOTICE.md  README.md  CONTRIBUTING.md  CODE_OF_CONDUCT.md  CHANGELOG.md
└── .github/workflows/               # lint, tests (PostgreSQL service), docs link check
```

Upstream modules are **not vendored**. They are fetched by the Assembler at pinned tags. Only logic we *port* (the Downtime interval engine, reason models and identifier patterns) is copied into `django_apps`, with attribution headers.

## 2. Licence assessment

| Component | Licence | How Shoestring OEE uses it | Obligation |
|---|---|---|---|
| LocationTracking, DowntimeMonitoring, ScrapMonitoring | GPL-3.0 (`LICENSE` file only; there are no per-file headers or "or later" statement) | Ported code (Downtime state engine, reason models, identity patterns, UI patterns) | Derivative work, so it must be GPL-compatible (GPL-3.0); keep notices; state changes |
| `django_relational_db` | GPL-3.0-or-later (file headers) | Base image via recipe; our apps run inside it | Combined work under GPL-3.0 |
| `react_ui`, `sm_grafana_ui`, `sm_mqtt_broker`, `sm_analysis`, `Logging`, `PlatformLink` | GPL-3.0 (`LICENSE`) | Via recipe; our solution source compiles into the `react_ui` bundle | Combined work under GPL-3.0 |
| `sm_barcode_dc` | GPL-3.0-or-later (headers) | Via recipe plus our plugin | GPL-3.0 |
| `sm_SensingDC` | GPL-3.0-only (header: "version 3 of the License") | Separate optional container, configuration only | Aggregation; no impact on our licence choice |
| `sm_ReportGeneration` | **No licence** | Not used | All rights reserved, so do not copy |
| Grafana OSS | AGPL-3.0 | Unmodified container | None beyond keeping it unmodified (or publishing modifications) |
| Mosquitto | EPL-2.0 / EDL-1.0 | Unmodified container | None |
| PostgreSQL | PostgreSQL Licence | Unmodified container | None |
| Python/JS dependencies (Django BSD, DRF BSD, React MIT, Bootstrap MIT…) | Permissive | Libraries | Notices in dependency metadata |

**Recommendation: GPL-3.0-or-later** for Shoestring OEE.

- It is required to be GPL-3.0-compatible because we port GPL-3.0 code and build on GPL-3.0 modules.
- "Or later" matches the Shoestring module headers (`django_relational_db`, `sm_barcode_dc`) and maximises future compatibility for the community.
- GPL-3.0-only is also valid if Przem prefers it. **Decision required.**
- AGPL is not recommended: it adds network-use obligations that sites deploying internally may find off-putting, and upstream did not choose it.

## 3. Upstream attribution

- `NOTICE.md` lists every upstream repository used or ported from, with URL, tag or commit, licence, and copyright holder ("Shoestring and University of Cambridge", per module headers).
- Each ported file carries a header: original repository and path, upstream commit, "Modified by Shoestring OEE contributors, <year>", and the GPL notice.
- The README states that Shoestring OEE is a community project built on Digital Shoestring modules and is **not** an official Digital Shoestring product unless and until it is adopted.
- The `recipe.toml` pins make the exact upstream versions auditable.

## 4. Configuration strategy (site-independent)

There are no site names, products, URLs or credentials in the code or the repository. All site specifics come from configuration created at install time or by an admin.

| What | Where | Mechanism |
|---|---|---|
| Site name, slug, time zone, language, ports | Assembler prompts → `user_config_templates/*` | Rendered at setup (upstream pattern) |
| Departments, cells, equipment, operations, products, families, reason codes, shift patterns | Database master data | Admin UI / Django admin / CSV-Excel import; `config/examples/` ships a fictional "Example Site" |
| Barcode formats | `IdentifierPattern` records | Regex with named groups (upstream Job Tracking concept) |
| Learning parameters, OEE rule flags (rework, planned reasons, PPT fallback) | `TargetLearningConfiguration`, settings table | Admin UI with defaults from the brief (min 10, rolling 20) |
| Dashboard settings (refresh, default period, thresholds and colours) | Grafana provisioning variables + settings table | |
| Secrets (Django secret key, admin password, DB passwords, reporting token) | Generated at setup into data volumes | Upstream `setup.py` pattern; never committed |
| Optional modules | `recipe.toml` toggles / prompts | Upstream `module_enabled` pattern |

Guardrails: the CI runs a secrets scan and a "forbidden strings" check (no company names, internal hostnames or IP ranges), and the example data is clearly fictional.

## 5. Documentation plan

Required by the brief, delivered over the phases: `README.md` (what, screenshots, quick start), `LICENSE`, `CONTRIBUTING.md`, installation guide, architecture guide (evolves from 02 and 04), configuration guide, Power BI integration guide, and Raspberry Pi deployment guide. Also planned: `NOTICE.md`, `CHANGELOG.md`, data dictionary for `reporting` views, and an upgrade and backup runbook.

## 6. Community contribution approach

1. **Build in the open** in `Shamsham01/shoestring-oee` with small PRs per phase, conventional commits, semantic versioning (`v0.x` until the data model stabilises), and GitHub Releases.
2. **Stay close to Shoestring conventions** (Assembler recipe, service modules, prompt templates, Django admin for configuration), so the Digital Shoestring team can review and adopt it with little friction.
3. **Upstream small, generic improvements instead of forking**, for example an optional Mosquitto password and ACL configuration, a `/healthz` view and DRF auth defaults in `django_relational_db`, and a scan-event plugin for `sm_barcode_dc`. Each is offered as a PR to the relevant upstream repo, subject to Przem's approval.
4. **Engage early:** once the Phase 2 skeleton exists, open a discussion with the Digital Shoestring maintainers about naming, listing in the Assembler, and the public availability of the `shoestring_assembler` source.
5. **Contributor experience:** dev compose + seed data so contributors can run it on a laptop without a Pi; `good first issue` labels; tests required for engine changes.
6. **Governance:** maintainer is the repository owner initially. A DCO sign-off (not a CLA) keeps contributions simple and GPL-friendly.
