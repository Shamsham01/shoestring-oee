# 06 – Phase 2 Implementation (Foundation)

Phase 2 deliverable. It describes what was built, how to run it, what was tested and what is still open. Architecture decisions are in [02 §0](02-proposed-architecture.md#0-approved-architecture-phase-2) and data rules in [04 §7–12](04-data-architecture.md#phase-2-approved-and-implemented-rules).

## 1. Implemented components

| Component | What exists |
|---|---|
| Docker Compose | `db` (PostgreSQL 17.9), `backend` (Django/gunicorn), `frontend` (nginx + React). Health checks, `restart: unless-stopped`, required secrets via `${VAR:?}`, persistent `pgdata` volume, internal network without egress for db and backend, only nginx published (127.0.0.1:8080 by default), read-only root filesystems for backend and frontend, `no-new-privileges`, non-root backend (uid 10001) and nginx (uid 101) processes. |
| Backend platform | Django 5.2 LTS, DRF 3.18, settings entirely from environment, refuses to start without `DJANGO_SECRET_KEY` and `POSTGRES_PASSWORD`, `DEBUG` off by default, WhiteNoise for static files, migrations run on container start. |
| Django apps | `accounts`, `masterdata`, `jobs`, `events`, `reporting` with models; `calendar`, `downtime`, `quality`, `standards` as documented placeholders (structure only). `engines/` is a pure-Python package with no Django imports. |
| Master data | Site (IANA time zone), Department, AssemblyCell, Station, ProductFamily, Product, Operation, ReasonCode (downtime/scrap/rework, planned-stop flag). UUID keys; codes unique per site. Fictional example site loader (`load_example_site`). |
| Jobs | `ProductionJob` (single-unit or batch, planned quantity, product, operation, planned cell). |
| Event store | `ProductionEvent` with separate event id, idempotency key, fingerprint, occurrence and receipt times, source, context FKs, quantity + category, `supersedes`, payload. Concurrency-safe `record_event()`, append-only trigger, maintenance context manager, synchronous projection registry, `rebuild_projections` command. |
| Reporting watermark | Transaction-id watermark with epoch (`apps/reporting/watermark.py`), `restamp_event_txids` command for restores. Export API not built. |
| Quantity model | `engines/quantities.py`: counts, derived totals, FPY, data-quality flags. |
| Auth | Session authentication with CSRF (including on login), four role groups created by migration (operator, supervisor, administrator, reporting), `IsAuthenticated` by default, role permission helpers, login throttling (10/min), `create_user` command that never takes a password on the command line. |
| API `/api/v1/` | `health/` (public, checks the database), `auth/csrf/`, `auth/login/`, `auth/logout/`, `auth/me/` (minimal authenticated endpoint), `system/status/` (administrators only), `schema/` and `docs/` (OpenAPI + Swagger UI, login required). One JSON error envelope: `{"error": {"code", "message", "details"}}`, including 404 and 500. |
| Frontend | React 19 app: routes `/`, `/login`, `/operator`, `/dashboard`, `/admin`; responsive navbar filtered by role; API client with CSRF handling and error normalisation; auth context; route guards by role; loading and error components; health and system-status views. The area pages are placeholders. |
| nginx | Serves the SPA with a strict Content-Security-Policy and SPA fallback; proxies `/api/`, `/django-admin/`, `/static/` to the backend on the same origin. |
| Scripts | `generate-env.sh` (random secrets, mode 600, never overwrites), `backup.sh`, `restore.sh`, `smoke-test.sh` (`--persistence` adds restart and recreate checks). |
| CI | `.github/workflows/ci.yml`: backend lint, checks and tests against a PostgreSQL 17.9 service; frontend tests and build; Compose smoke, persistence and backup/restore round trip; arm64 image build under QEMU with checks run inside the arm64 images. |

## 2. Directory structure

```
backend/
  shoestring_oee/        settings.py, urls.py, wsgi.py
  apps/
    core/                health, error envelope, API routing
    accounts/            roles, permissions, auth views, create_user, schema extension
    masterdata/          site, cells, products, reasons; example_data/; load_example_site
    jobs/                ProductionJob
    events/              ProductionEvent, services.py, projections.py, maintenance.py,
                         migrations/0002_append_only_guard.py, rebuild_projections
    reporting/           watermark.py, WatermarkGeneration, restamp_event_txids
    calendar/ downtime/ quality/ standards/   placeholders
  engines/quantities.py  pure Python
  tests/                 pytest (PostgreSQL)
  Dockerfile  docker-entrypoint.sh  requirements*.txt  pyproject.toml
frontend/
  src/api/client.js  src/auth/  src/components/  src/pages/  src/test/
  nginx.conf  Dockerfile  vite.config.js  package.json  package-lock.json
scripts/   generate-env.sh  backup.sh  restore.sh  smoke-test.sh
docker-compose.yml  .env.example  .github/workflows/ci.yml
```

## 3. Technical decisions

| Decision | Rationale |
|---|---|
| Same-origin reverse proxy, no CORS | The browser blocks every cross-origin API call by default; nothing to misconfigure. Cookies stay same-site. |
| Session + CSRF auth (not tokens) for the browser | HttpOnly session cookie cannot be read by scripts; CSRF enforced explicitly on login as well (DRF only enforces it for authenticated sessions). Reporting tokens and station tokens come later. |
| 401 (not 403) for unauthenticated requests | Lets the SPA distinguish "log in" from "not allowed". |
| Gunicorn (WSGI) instead of Daphne (ASGI) | No websockets in Phase 2. Two workers × four threads by default, tunable for a Pi. |
| Idempotency key separate from event id | A client chooses keys; the server owns identities. A fingerprint detects reuse of a key for a different command (409). |
| Database trigger for immutability | Protects against accidental `UPDATE`/`DELETE`/`TRUNCATE` from any code path; maintenance stays possible via a transaction-local flag. |
| Transaction-id watermark | Sequence and timestamp watermarks can skip late commits (04 §9). |
| Epoch generation rotated on restore | A logical restore re-stamps rows; old tokens must force a full reload. |
| Independent backend/frontend images instead of upstream base images | 02 §0.3. |
| Pinned versions everywhere | Python and npm dependencies pinned exactly (`package-lock.json` for transitive npm dependencies); images pinned to patch tags, all multi-arch. |

Pinned versions: Django 5.2.20, DRF 3.18.3, drf-spectacular 0.30.0, gunicorn 27.0.1, psycopg 3.3.10, WhiteNoise 6.12.0; React 19.3.1, React Router 7.18.7, TanStack Query 5.108.7, react-bootstrap 2.10.10, Bootstrap 5.3.9, Vite 8.4.2; images `postgres:17.9-bookworm`, `python:3.13.18-slim-bookworm`, `node:22.22.3-alpine` (build only), `nginx:1.28.3-alpine`.

## 4. Database configuration

- PostgreSQL 17.9, initialised with data checksums, data in the named volume `pgdata` (`/var/lib/postgresql/data`).
- Credentials: `POSTGRES_PASSWORD` is required and generated by `scripts/generate-env.sh`; `POSTGRES_DB` and `POSTGRES_USER` default to `shoestring_oee`. Shell variables override `.env` in Compose, so do not export these in an interactive shell that runs `docker compose`.
- Not published on the host; reachable only on the internal Compose network. Power BI direct access (a published port and a read-only role) is a later, opt-in phase.
- Health: `pg_isready` in Compose; the backend waits for it, and `/api/v1/health/` runs `SELECT 1`.
- Django connects with `CONN_MAX_AGE=60` and connection health checks.
- The Compose database user is the image's superuser and is also the application user. Separate owner/application/reporting roles are future hardening.

### Backup and restore

```sh
scripts/backup.sh                       # → backups/shoestring-oee-<UTC time>.dump (pg_dump custom format, mode 600)
scripts/restore.sh backups/<file>.dump --yes
```

`restore.sh` stops the backend and frontend, drops and recreates the database, runs `pg_restore`, applies migrations, runs `restamp_event_txids` (04 §9), and starts everything again. All data written after the backup is lost. Dumps are architecture-independent (an arm64 dump restores on amd64). Copy backups off the device; scheduling and rotation are not automated yet.

## 5. How to run

Production-style (any 64-bit Linux with Docker Engine and the Compose plugin):

```sh
scripts/generate-env.sh
docker compose up -d --build --wait
docker compose exec backend python manage.py create_user admin --role administrator   # prompts for password
docker compose exec backend python manage.py load_example_site                        # optional
# open http://localhost:8080
docker compose logs -f backend           # logs
docker compose restart                   # restart
docker compose down                      # stop (keeps data)
docker compose down -v                   # stop and DELETE all data
scripts/smoke-test.sh --persistence      # end-to-end checks
```

For tablets on the LAN: set `HTTP_BIND=0.0.0.0`, add the Pi's host name/IP to `DJANGO_ALLOWED_HOSTS` (and `DJANGO_CSRF_TRUSTED_ORIGINS` if served on another port or behind a proxy), then `docker compose up -d`.

Development commands are in [CONTRIBUTING.md](../CONTRIBUTING.md).

## 6. Test results

All of the following were **actually executed** on the development VM (Linux amd64, Docker 29) on 2026-12-09, against the final code in this PR.

| Suite | Result | What it covers |
|---|---|---|
| Backend `pytest` against PostgreSQL 17.9 | **68 passed** | Django startup and settings guards (7), API auth, CSRF, roles, error envelope, docs protection, health and outage (16), event store: idempotency incl. real concurrent connections, fingerprint conflicts, immutability trigger for UPDATE/DELETE/TRUNCATE, maintenance path, check constraints, projections and rebuild, transactional rollback (22), quantity engine (11), master data and job constraints (5), watermark: late commit delayed not skipped, epoch check, restore re-stamp (3), management commands (4) |
| `ruff check`, `manage.py check --fail-level WARNING`, `makemigrations --check` | clean | Lint, Django system checks, migrations match models |
| Frontend `vitest` | **13 passed** | API client (CSRF bootstrap, error envelope, network errors, non-JSON errors, degraded health), routing, login error and redirect, logout, role gating, admin system status |
| Frontend `vite build` | passed | |
| `docker compose config` | valid | |
| Compose stack from an empty volume | all three services healthy | Migrations on start, health checks |
| `scripts/smoke-test.sh --persistence` through nginx | **49 checks passed** | Health, 401 envelope, docs protection, JSON 404, SPA routing and CSP, static files, CSRF cookie, login rejected without CSRF token and from a foreign `Origin`, wrong password, login, `/me` roles, admin status, schema/docs, logout with CSRF; an event recorded and still present after `docker compose restart` and after `docker compose down` + `up` (container recreation) |
| Backup → restore → smoke | passed | Event added after the backup disappears, earlier data returns, triggers present, epoch rotated, 49 checks pass again |
| Browser walkthrough (Playwright, headless Chromium, through nginx) | passed 3 consecutive runs | Health on home page, redirect to login, wrong-password error, operator login lands on `/operator`, operator blocked from `/admin`, session survives reload, logout, administrator sees live PostgreSQL status, dashboard route. No CSP violations or unexpected console errors. Video: `phase2-login-roles-walkthrough.webm` (PR attachment). |
| arm64 under QEMU (local) | passed | Both images built for `linux/arm64`; the **entire stack** (PostgreSQL, backend, nginx all reporting `aarch64`) ran under emulation and passed the full `smoke-test.sh --persistence` |

Not verified: **no run on real Raspberry Pi hardware** (performance, memory on 4 GB, SD/SSD I/O, power-loss behaviour). Emulation proves the images and code work on arm64, not their speed. Memory on amd64 at idle: PostgreSQL ≈ 39 MiB, backend ≈ 128 MiB, nginx ≈ 5 MiB.

Bugs found and fixed by this testing: the quantity check constraint accepted a NULL quantity with a category; the maintenance flag outlived a nested savepoint; login did not enforce CSRF; nginx dropped the port from `Host`, which made every browser login fail Django's Origin check (curl-based checks could not see this, so the smoke test now sends `Origin`); two React Query timing races in login and logout navigation; `create_user` left a password-less user behind when password validation failed; restored events could be hidden from the watermark.

## 7. Known issues and limitations

> Phase 2.1 resolved items 2, 4, 5 and 6 (restricted database roles, optional HTTPS, backup retention, verification and a scheduled job, CI secret scanning) and narrowed item 3. See [10](10-phase-2-1-security.md) for what remains.

1. Real Raspberry Pi hardware has not been tested (see §6).
2. The database application user is the PostgreSQL superuser. A restricted application role (no `TRUNCATE`/`UPDATE`/`DELETE` on events, no superuser) plus a separate owner role for migrations is needed before production use; the watermark's `pg_control_system()` call then needs an explicit grant.
3. The event-maintenance flag is an interlock, not a security boundary (04 §8.3).
4. No TLS in the stack. For use beyond a trusted LAN, put a TLS proxy in front and set `DJANGO_SECURE_COOKIES=true` and `DJANGO_BEHIND_TLS_PROXY=true`.
5. Backups are manual; no rotation, off-device copy or scheduled job yet.
6. The CI secret scan and "forbidden strings" check proposed in 05 §4 are not implemented.
7. The development VM needed a host-level firewall rule (`iptables-legacy -I FORWARD -i br-+ -o br-+ -j ACCEPT`) because its image ships a legacy ruleset with `FORWARD DROP`. This is specific to that VM; the project needs no host changes and CI runners are unaffected.
8. Swagger UI returns a plain 401 (not a login page) when not logged in; log in through the app first.
9. The frontend bundle includes all of Bootstrap's CSS (≈ 31 kB gzipped); acceptable for now.
10. Placeholder apps (`calendar`, `downtime`, `quality`, `standards`) have no models yet.

## 8. Next milestone

Phase 3, integrated production workflow: job-state projector, event ingest API with idempotency keys, operator read APIs, corrections, and the operator-identification decision. Details and exclusions are in [03 §0](03-development-roadmap.md#recommended-phase-3-scope-integrated-production-workflow). Updated by Phase 2.1: the approved rules are in [07](07-manufacturing-requirements.md) and the Phase 3 design in [09](09-phase-3-design.md).
