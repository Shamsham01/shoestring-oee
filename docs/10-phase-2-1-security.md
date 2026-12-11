# 10 – Phase 2.1 Security Hardening

Phase 2.1 deliverable. It closes the four security gaps recorded at the end of Phase 2 ([06 §7](06-phase-2-implementation.md#7-known-issues-and-limitations)): the application connected as the PostgreSQL superuser, there was no secret scanning, no TLS configuration and only manual backups.

| Area | Result |
|---|---|
| Database roles | The application runtime connects as an unprivileged role that cannot change, delete or truncate production events, cannot alter or disable the append-only trigger, and cannot create objects. Migrations run as a separate owner role in a one-shot container. Existing Phase 2 installations upgrade automatically. |
| Secret scanning | Gitleaks (pinned, checksum-verified) scans the full git history on every pull request and push to `main`. A self-test proves it catches freshly generated fake secrets without printing them. |
| TLS | Optional Compose overlay: nginx terminates HTTPS with a certificate you provide; Secure cookies, HSTS and an HTTP-to-HTTPS redirect. No cloud service or internet access needed. Local development stays plain HTTP. |
| Backups | Checksummed dumps, readability check on every backup, full verification restore into a scratch database, count-based retention, and an optional systemd timer. No extra container. |

## Contents

1. [PostgreSQL least-privilege access](#1-postgresql-least-privilege-access)
2. [Automated secret scanning](#2-automated-secret-scanning)
3. [TLS and HTTPS](#3-tls-and-https)
4. [Database backups](#4-database-backups)
5. [Tests performed](#5-tests-performed)
6. [Remaining security risks](#6-remaining-security-risks)

## 1. PostgreSQL least-privilege access

### 1.1 Roles

| Role (default name) | Attributes | Owns | Can | Used by |
|---|---|---|---|---|
| Bootstrap administrator (`POSTGRES_USER`, default `shoestring_oee`) | SUPERUSER (created by the PostgreSQL image) | the cluster | everything | `db-init` (role provisioning), `scripts/backup.sh`, `scripts/restore.sh`, `scripts/verify-backup.sh`; never the application |
| Migrator (`DB_MIGRATOR_USER`, default `shoestring_migrator`) | LOGIN, NOSUPERUSER, NOCREATEDB, NOCREATEROLE, NOREPLICATION, NOBYPASSRLS, NOINHERIT | the application database, the `public` schema and every table, sequence and function in it | DDL (migrations), GRANT on its objects, the audited event-maintenance path | the one-shot `migrate` container; `restamp_event_txids` after a restore |
| Runtime (`DB_APP_USER`, default `shoestring_app`) | LOGIN, same NO… attributes | nothing | CONNECT; USAGE on `public`; SELECT/INSERT/UPDATE/DELETE on ordinary application tables; **SELECT and INSERT only** on `events_productionevent`; SELECT only on `django_migrations`; USAGE on sequences | the `backend` container (gunicorn, management commands such as `create_user`) |
| Reporting (`DB_REPORTING_USER`, default `shoestring_reporting`) | NOLOGIN unless `DB_REPORTING_PASSWORD` is set; same NO… attributes | nothing | CONNECT; SELECT on production-data tables (master data, jobs, events, calendar, downtime, quality, standards, reporting). **No access** to `auth_*`, `django_session`, `django_admin_log`. No INSERT, UPDATE, or DELETE | The application does not connect as this role. The supported extract is the versioned API ([16](16-power-bi.md)). The application works with this role unused |

`PUBLIC` has no privileges on the database, the `public` schema or the application functions.

**Why ownership matters.** In PostgreSQL the owner of a table can always disable its triggers, drop them or truncate the table. Phase 2 ran everything as one superuser, so the append-only trigger was the only barrier and anyone with the application's credentials could switch it off. Now the runtime owns nothing, so it cannot run `ALTER TABLE … DISABLE TRIGGER`, `DROP TRIGGER`, `CREATE OR REPLACE FUNCTION` on the guard, or `TRUNCATE`. It cannot `SET session_replication_role = replica` either (superuser only). It has no UPDATE or DELETE privilege on events, so PostgreSQL rejects those statements before the trigger even runs.

**The maintenance flag is not a bypass for the runtime.** Any role can set the custom setting `shoestring_oee.allow_event_maintenance`. That was acceptable as an accident interlock (04 §8.3), but it means the trigger alone cannot stop a determined client. The missing privileges are the real barrier. A test proves it: with UPDATE privilege temporarily granted, the flag *does* let the runtime rewrite events, and without it, PostgreSQL refuses (§5).

### 1.2 How roles and grants are applied

```
docker compose up
  db        PostgreSQL; bootstrap superuser from POSTGRES_USER/POSTGRES_PASSWORD
  db-init   one-shot, postgres image, runs db/provision-roles.sh as the bootstrap admin:
              create missing roles; re-apply attributes and passwords from .env;
              remove role memberships; database and schema owned by the migrator;
              revoke PUBLIC; hand every existing object in public to the migrator
  migrate   one-shot, backend image, connects as the migrator:
              manage.py migrate
              manage.py apply_db_privileges   (reset and re-grant table privileges)
  backend   connects as the runtime role; runs manage.py check_db_role first and
            refuses to start if its role is a superuser or owns the event table
  frontend  nginx
```

- Every step is idempotent and runs on every `docker compose up`. Role drift (for example someone granting SUPERUSER to the runtime role by hand) is undone at the next start, and passwords follow `.env`.
- `apply_db_privileges` revokes everything first and then grants, so tables added by new migrations are covered and no stale privileges survive.
- The backend container never receives the migrator or bootstrap passwords.
- Credentials come only from `.env` (generated by `scripts/generate-env.sh`); nothing is hard-coded.
- `check_db_role` can be bypassed with `DJANGO_ALLOW_PRIVILEGED_DB_ROLE=true` for unusual development setups only; never in production.

Files: `db/provision-roles.sh`, `backend/apps/core/db_privileges.py`, `backend/apps/core/management/commands/apply_db_privileges.py`, `backend/apps/core/management/commands/check_db_role.py`, `backend/docker-entrypoint.sh`, `docker-compose.yml`.

### 1.3 Upgrading a Phase 2 installation

Phase 2 databases were owned by the bootstrap superuser, and the backend connected as that user. To upgrade:

```sh
git pull                              # this release
scripts/generate-env.sh --upgrade     # adds DB_MIGRATOR_PASSWORD, DB_APP_PASSWORD and the new settings
docker compose up -d --build --force-recreate --wait   # db-init hands the tables to the migrator; backend switches role
```

`generate-env.sh --upgrade` appends only missing keys and never changes an existing value. Without it, Compose refuses to start and names the missing variable. Data is untouched: the upgrade only changes ownership and privileges. This exact path runs in CI (the `upgrade` job starts the merged Phase 2 release, records data, upgrades with the same volume and `.env`, and checks that the data and the new ownership are correct).

### 1.4 Rotating passwords

Change the value in `.env` and run `docker compose up -d`. `db-init` sets the new password, and `migrate` and `backend` are recreated with it. To rotate the bootstrap password (`POSTGRES_PASSWORD`), first change it inside PostgreSQL (`docker compose exec db psql -U "$POSTGRES_USER" -c "\password"`), then update `.env`; the PostgreSQL image only reads that variable when the volume is first created.

### 1.5 Effect on migrations

Migrations run as the migrator, a non-superuser. All existing migrations, including the PL/pgSQL trigger in `events/0002`, run unchanged (PL/pgSQL is a trusted language). A future migration needing superuser rights (for example `CREATE EXTENSION` for an untrusted extension) would have to be applied by the bootstrap administrator explicitly. That is deliberate.

## 2. Automated secret scanning

### 2.1 What runs

- **Tool:** [Gitleaks](https://github.com/gitleaks/gitleaks) 8.30.1 (MIT licence), full default rule set (private keys, cloud and SaaS API tokens, generic high-entropy credentials).
- **CI job `Secret scan (Gitleaks)`:** runs on every pull request and every push to `main`. It downloads the release archive, verifies its SHA-256 against a value pinned in the workflow, and runs `scripts/secret-scan.sh`, which scans **every commit in the history** (`gitleaks git --redact --exit-code 1`). Any finding fails the job.
- **Self-test step:** `scripts/secret-scan.sh --self-test` generates a random GitHub-token-shaped string and a fresh EC private key in a temporary directory, commits them to a throwaway git repository, and requires that both the directory scan and the history scan fail, detect both, and do not print the token. Nothing is committed to this repository, and the "secrets" are random, never real credentials.
- **Redaction:** `--redact` is always used, so findings show the file, line and rule, never the value.
- **Pinning:** the Gitleaks binary is pinned by version and checksum, and the container image used locally by digest. All GitHub Actions in the workflow are now pinned to full commit SHAs, with the release tag in a comment.
- **Locally:** `scripts/secret-scan.sh` (history), `scripts/secret-scan.sh --staged` (before committing), `scripts/secret-scan.sh --self-test`. It uses a local `gitleaks` of the pinned version if present, otherwise the pinned container image.

Configuration: `.gitleaks.toml` extends the default rules and allowlists only the literal `ci-only-…` placeholder values used by the CI database service.

### 2.2 False positives

1. Prefer changing the content: use an obvious placeholder (`change-me`, an empty value) or read the value from the environment.
2. If the finding is genuinely not a secret (for example a test fixture that must look like a key), add its fingerprint (printed by Gitleaks as `Fingerprint:`) to a `.gitleaksignore` file, one per line, with a comment explaining why. This ignores that one finding only.
3. Changing `.gitleaks.toml` allowlists needs a maintainer review. Allowlists must be as narrow as possible (one value pattern or one path, never whole directories).

### 2.3 Accidental exposure

Covered in [CONTRIBUTING.md](../CONTRIBUTING.md#secret-scanning-and-accidental-exposure) and [SECURITY.md](../SECURITY.md). In short: **revoke or rotate the credential first**, because removing it from git does not make it secret again. Then remove it from the branch (amend or rewrite the unmerged branch, or a follow-up commit if it reached `main`) and tell the maintainers privately. For this project's own credentials, rotation is `.env` plus `docker compose up -d` (§1.4).

## 3. TLS and HTTPS

### 3.1 Design

- **Who terminates TLS:** the bundled nginx (the `frontend` service), so no extra container. HTTPS is enabled with the overlay file `docker-compose.tls.yml`; without it, everything stays plain HTTP as before. Local development and evaluation therefore need no certificate.
- **No cloud dependency:** certificates are files you provide in `TLS_CERT_DIR` (default `./certs`, git-ignored): `tls.crt` (full chain) and `tls.key`. Nothing contacts the internet. No certificate or key is generated by the stack or committed to the repository.
- **What the overlay changes:**
  - nginx listens for HTTPS on container port 8443, published as `HTTPS_PORT`. TLS 1.2 and 1.3 only, no session tickets, HTTP/2.
  - Plain HTTP on `HTTP_PORT` only serves the container health check and redirects everything else to HTTPS (`TLS_REDIRECT_PORT`, for example `:8443`, keeps non-standard ports in the redirect).
  - `Strict-Transport-Security` is sent with `TLS_HSTS_MAX_AGE` (default 0, which tells browsers not to pin HTTPS; raise it once HTTPS is known to work, because HSTS makes browsers refuse plain HTTP for that host).
  - Django gets `DJANGO_SECURE_COOKIES=true` (session and CSRF cookies marked `Secure`) and `DJANGO_BEHIND_TLS_PROXY=true` (trusts nginx's `X-Forwarded-Proto: https`, so CSRF origin checks use `https://`).
- **Hostnames:** set `DJANGO_ALLOWED_HOSTS` to the names and addresses users type, and add `https://name:port` to `DJANGO_CSRF_TRUSTED_ORIGINS` when using a non-standard port or another proxy in front. The certificate must cover the same names (Subject Alternative Names).
- **Alternative: an existing site reverse proxy.** If a site already runs a TLS proxy (for example a central gateway), leave the overlay off, point the proxy at `HTTP_PORT`, and set `DJANGO_SECURE_COOKIES=true` and `DJANGO_BEHIND_TLS_PROXY=true` in `.env`. nginx passes through `X-Forwarded-Proto: https` from the proxy. Bind `HTTP_BIND` to an address only the proxy can reach.

Files: `docker-compose.tls.yml`, `frontend/nginx-tls.conf.template`, `frontend/nginx/app-locations.conf` (shared by both modes, so HTTP and HTTPS serve identical routes and security headers), `frontend/nginx.conf`.

### 3.2 Enabling HTTPS

```sh
mkdir -p certs
cp /path/to/fullchain.pem certs/tls.crt
cp /path/to/private.key  certs/tls.key
sudo chown 101:101 certs/tls.key && chmod 600 certs/tls.key   # nginx runs as uid 101
# in .env:
#   COMPOSE_FILE=docker-compose.yml:docker-compose.tls.yml
#   HTTPS_PORT=443   TLS_REDIRECT_PORT=        (or 8443 and :8443)
#   DJANGO_ALLOWED_HOSTS=oee.factory.internal
docker compose up -d --wait
```

Setting `COMPOSE_FILE` in `.env` makes every `docker compose` command and every script (backup, restore, smoke test) include the overlay automatically.

### 3.3 Certificate options

| Situation | Recommended option | Notes |
|---|---|---|
| Local development, evaluation, a single PC | **No TLS** (default). Use `http://localhost:8080`. | Browsers treat `localhost` as a secure context. |
| Developer testing of HTTPS | A short-lived self-signed certificate or a local development CA (for example `mkcert`), created on your own machine and never committed | CI does exactly this with a throwaway CA. |
| Internal factory network, no IT-managed PKI | A small **site CA**: create a CA once on a secure machine, issue a server certificate for the OEE host name(s), install the CA certificate on operator tablets and PCs | Keep the CA key offline. Renew server certificates before expiry (for example yearly) and set a calendar reminder. Tablets need the CA installed once per device. |
| Sites with centrally managed certificates (corporate PKI, Active Directory Certificate Services) | Ask IT for a server certificate for the host name; devices already trust the corporate CA | Usually the smoothest option for managed devices. |
| Host has a public DNS name but no inbound internet | ACME with the DNS-01 challenge from another machine, then copy the files | Optional; never required. HTTP-01 does not work without inbound internet access. |

Self-signed certificates without a CA installed on devices produce browser warnings that train operators to click through. Avoid them for production.

## 4. Database backups

### 4.1 Recommended automated strategy

1. **Nightly logical backup** with `scripts/backup.sh DEST --keep N`. It is safe while the system runs (consistent snapshot). Each dump gets a `.sha256` checksum file, and `pg_restore --list` must be able to read it or the backup fails.
2. **Verify every backup cheaply, and restore-test regularly:** `scripts/verify-backup.sh FILE` checks the checksum and readability on every run. `scripts/verify-backup.sh FILE --full` restores into a temporary scratch database, reports event, job and user counts, confirms the append-only triggers exist, and drops the scratch database. Run `--full` weekly, and before any upgrade.
3. **Store backups off the Pi.** `DEST` should be a USB drive or a network share mounted on the Pi, not the SD card (§4.4).
4. **Keep a second copy elsewhere** (another building, or the site's existing backup system picking up the `DEST` directory). No cloud storage is required.

Optional automation (no extra container): `deploy/systemd/shoestring-oee-backup.service` and `.timer` run the backup at 02:30 daily with `--keep 14`, then verify the newest file. `RequiresMountsFor=` stops it writing to the SD card when the backup drive is missing. Edit the paths and user, then:

```sh
sudo cp deploy/systemd/shoestring-oee-backup.* /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now shoestring-oee-backup.timer
systemctl list-timers shoestring-oee-backup.timer      # next run
journalctl -u shoestring-oee-backup.service            # results
```

Cron alternative (as a user in the `docker` group):

```cron
30 2 * * * cd /opt/shoestring-oee && scripts/backup.sh /mnt/oee-backups --keep 14 >> /var/log/oee-backup.log 2>&1
```

Nothing in the backup tooling deletes Docker volumes. `--keep` only removes older `shoestring-oee-*.dump` files (and their checksums) in `DEST`.

### 4.2 Retention options

| Option | Setting | Suits |
|---|---|---|
| Keep everything | no `--keep` | Small sites with plenty of space; prune by hand |
| Last N daily backups | `--keep 14` (default in the timer) | Most sites: two weeks of point-in-time choices |
| Daily plus monthly | Daily timer with `--keep 14`, plus a monthly job writing to a different `DEST` with `--keep 12` | Sites needing a year of history |

Production events are the long-term record; there is no automatic data purge in the application.

### 4.3 Storage requirements

Measured on PostgreSQL 17 with the current schema: 10,000 events take about **10 MB** in the database (table and indexes, roughly 1 KB per event) and about **0.85 MB** in a compressed backup (roughly 85 bytes per event). Master data and users are negligible.

Example: 20 workstations recording 200 events each per working day, 250 days a year, gives 1 million events a year: about 1 GB of database growth and an 85 MB backup file after one year. 14 retained daily dumps then need about 1.2 GB, so a 32 GB USB drive lasts many years. Re-measure on your own data with `ls -l` on recent dumps.

### 4.4 SD-card failure risks

- SD cards wear out with constant small writes (a database is exactly that) and often fail without warning, sometimes after silent corruption.
- Sudden power loss can corrupt SD-card filesystems. PostgreSQL is crash-safe, and data checksums are enabled (`--data-checksums`), but it cannot protect against a card that lies about completed writes.
- A backup on the same card is lost with it.

Recommendations: run the Pi from an SSD over USB where possible. Use a good-quality card and a reliable power supply (ideally a UPS). Keep backups on a separate device, check `journalctl` or the backup log regularly, and run a `--full` verification weekly.

### 4.5 Restore procedure

```sh
scripts/verify-backup.sh backups/shoestring-oee-YYYYMMDDTHHMMSSZ.dump --full   # optional, recommended
scripts/restore.sh       backups/shoestring-oee-YYYYMMDDTHHMMSSZ.dump --yes
```

`restore.sh` checks the checksum (and refuses on a mismatch), stops the backend and frontend, recreates the database, re-runs role provisioning, restores all objects **as the migrator** (so ownership and privileges match a fresh install, whichever version made the dump), applies migrations and grants, re-stamps event transaction ids (rotating the reporting watermark epoch), and starts the stack. **Everything written after the backup is lost.**

To restore onto a new machine: install the same release, copy `.env` (keep it secret; it holds the passwords) and the dump, run `docker compose up -d --wait` once to create an empty database, then run `restore.sh`.

## 5. Tests performed

All of the following were **actually run** on the development VM (Linux amd64, Docker 29.10, Compose 5.8) on 2026-12-09 against this branch. CI results are in the pull request.

| Test | Result |
|---|---|
| Backend `pytest` on PostgreSQL 17.9 (all suites) | **93 passed** (68 from Phase 2 + 25 new database-permission tests) |
| New permission tests (`tests/test_db_privileges.py`), connecting as dedicated runtime and reporting roles | Runtime cannot UPDATE, DELETE or TRUNCATE events; cannot use the maintenance flag to update or delete; cannot disable the guard trigger or all triggers, drop the trigger, drop the table, take ownership, drop or replace the guard function, set `session_replication_role`, or create tables; can INSERT events (trigger still stamps `txid`) and maintain ordinary tables; cannot rewrite `django_migrations`. Reporting reads events and jobs, cannot read `auth_user`, `django_session`, `django_admin_log` or `auth_group`, and cannot write anything. Re-applying grants is safe; missing roles are reported; `check_db_role` refuses a superuser connection. |
| Mutation check of the permission tests | With UPDATE/DELETE temporarily granted on events, 4 tests failed as they should (the maintenance flag then bypassed the trigger), confirming the tests detect a privilege regression. |
| `ruff`, `manage.py check --fail-level WARNING`, `makemigrations --check` | clean |
| **In-place upgrade of the running Phase 2 stack** (existing volume: 1 event, 1 user, 21 tables owned by the superuser) | `generate-env.sh --upgrade` added the new secrets (a second run added nothing). `up --build` provisioned the roles, migrations reported "No migrations to apply", grants were applied to 21 tables, and the backend started as `shoestring_app` (not superuser). Afterwards all 21 tables were owned by `shoestring_migrator`, data was intact, and the reporting role was NOLOGIN. |
| `scripts/smoke-test.sh --persistence` on the upgraded stack | **58 checks passed**: the 49 Phase 2 checks plus 9 new database-role checks through the backend's real connection (unprivileged role; UPDATE, DELETE, TRUNCATE, flag-assisted UPDATE, DISABLE TRIGGER, `session_replication_role` and CREATE TABLE all rejected with SQLSTATE 42501; SELECT allowed). Restart and recreate persistence passed. |
| Backups | Three backups with `--keep 2` left two (oldest removed); checksum files written; `verify-backup.sh --full` restored into a scratch database (21 tables, triggers present); a corrupted copy failed verification. |
| Restore round trip | Marker event added after the backup disappeared on restore; tables owned by the migrator; runtime grants on events = SELECT, INSERT; smoke test passed. |
| **Fresh install with HTTPS** (separate Compose project and volume, throwaway CA and certificate) | All services healthy from an empty volume; `smoke-test.sh --persistence` over `https://localhost:8443` passed, including Secure CSRF and session cookies, HSTS, the HTTP→HTTPS redirect with port, and the HTTP health endpoint; restart and recreate kept the overlay (via `COMPOSE_FILE`). TLS 1.1 refused; TLS 1.2 and 1.3 negotiated with a verified chain. Backup → restore → HTTPS smoke test passed. The test project and its volume were removed afterwards. |
| TLS nginx config | `nginx -t` on the rendered template passed in the built image. |
| Secret scan, clean | `scripts/secret-scan.sh`: full history, no leaks (with the local binary and with the pinned container image). |
| Secret scan, planted secrets | `scripts/secret-scan.sh --self-test`: directory and git-history scans each exited 1, detected the generated GitHub token and private key, and did not print the token (binary and image). A generated token staged in this repository made `--staged` exit 1 without printing it; it was unstaged and deleted, never committed. |
| Frontend `vitest` and `vite build` | 13 tests passed; production build succeeded (frontend code is unchanged; the nginx configuration changes are covered by the smoke and TLS tests above) |
| Watermark and admin tasks as the runtime role | `current_watermark()` and `extract_events()` (which call `pg_control_system()`) worked as `shoestring_app`; `createsuperuser` and `load_example_site` worked through the backend container |
| New and changed documentation | Gitleaks over the committed documents: no leaks |

Not run locally: arm64 emulation of the new TLS configuration (it runs in the CI `arm64` job), and Raspberry Pi hardware (still untested, as in Phase 2).

## 6. Remaining security risks

1. **The migrator can still bypass event immutability.** It owns the event table, so it can disable triggers or rewrite events. This is inherent to PostgreSQL ownership. Mitigations: its password exists only in `.env` and the one-shot `migrate` container, never in the running backend. A stronger separation (a NOLOGIN owner role assumed only for migrations, plus database-level audit logging) is possible later if required.
2. **The bootstrap superuser password is in `.env`.** Anyone with shell access to the host (or membership of the `docker` group, which is root-equivalent) can read it and everything else. Host access control is the boundary. `.env` is created with mode 600.
3. **Network access to PostgreSQL** is limited to the internal Compose network (no published port), but `pg_hba.conf` (from the PostgreSQL image) allows password logins for all roles from that network, including the bootstrap superuser. Restricting the superuser to local socket connections is a possible later hardening.
4. **No audit trail of database-level administrative actions** (who ran a restore or a maintenance update). Application events are audited; operator actions on the host are not.
5. **Gitleaks is pattern-based.** It will not catch every secret format (for example a bespoke password in prose). Reviews remain necessary. Secrets committed before the scan existed would be found by the full-history scan (none were found).
6. **HSTS defaults to 0.** Sites must raise `TLS_HSTS_MAX_AGE` deliberately; until then, a network attacker could strip HTTPS on the first visit. This is a usability trade-off for internal networks where certificates may change.
7. **Certificate lifecycle is manual.** Expiry is not monitored by the stack; an expired certificate stops tablets from connecting. Document a renewal reminder at each site.
8. **Backups are not encrypted.** They contain production data and user password hashes (Django's salted PBKDF2). Store them on access-controlled devices; encrypt the backup drive if it leaves the site.
9. **Plain HTTP remains the default.** On a shared factory network, session cookies can be sniffed without TLS. Enable HTTPS (or restrict `HTTP_BIND` to a dedicated network) for production.
10. **Raspberry Pi hardware is untested** (performance, SD-card behaviour under real load, power-loss tests). This is unchanged from Phase 2.
11. **`gunicorn --forwarded-allow-ips "*"`** trusts forwarding headers from any peer. Only nginx can reach the backend on the internal network, so this is safe in the shipped topology; it must be revisited if the backend port is ever exposed.
