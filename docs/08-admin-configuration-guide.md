# 08 – Administrator Configuration Guide

For the person who installs and looks after Shoestring OEE at a site. No programming knowledge is needed. Commands are typed in a terminal on the machine running the system (usually a Raspberry Pi), in the folder where Shoestring OEE was installed.

> **Read this first: what works today.** You can install the system, secure it, back it up, create users, and maintain master data in the Django admin and in **Administration** screens. **Site organisation** at **Administration → Site organisation** (`/admin/setup`) links **Site → Department → Assembly area → Production cell → Workstation** (§4.1). Operators sign in at **`/operator`**. A supervisor or administrator chooses the workstation for that device. Operators create jobs by default (`JOB_CREATION_ROLES`, §6.1): scan an item or order to create and start (with batch quantity when needed), or scan a job number to select it and press **Start**. They must confirm **Start my shift** before starting or resuming a job. They record output, operator-coded downtime, scrap, rework, suspend, and completion on a single-screen active-job cockpit with a horizontal panel switcher, loss summaries, and **Location Chat** for lightweight fault photos. **Report downtime** with an operator-selectable **unplanned** reason counts immediately against Availability and True OEE (`OPERATOR_RECORDED`, §8.2). Pauses with no reason or with a reason that is not operator-selectable unplanned downtime stay unverified until a supervisor or calendar confirms them. The job screen shows True OEE, Availability, Performance, Quality, progress, two ETAs, Target Learning, and a **Run** / **shift** KPI toggle with an hourly OEE strip and compact downtime and scrap loss bars. Missing calendar, standard, or quality inputs show **not available**, not 0% or 100%. **Target Learning** auto-activates the first approved standard at 10 valid observations (policy `AUTO`, §11–§12); later recalibration stays manual. Initial v1 `effective_from` is backdated so mid-job Performance and True OEE can use that standard. Supervisors use **Home** and **Dashboard** with filters for product, family, operation, preset windows, and a free date range; **Andon TV** at `/tv`; **labour productivity and unit cost** at `/reporting/labour`; and **Administration → Production orders** (`/admin/orders`) for orders, schedule CSV import, transfer, and split. Shift calendars are maintained at **Administration → Shift calendar** (`/admin/calendar`, §7) or through the API/Django admin. Product catalogue import can set optional **unit_cost** and **selling_price** (§5.3). New jobs default to **Good by Default** quality (`GOOD_BY_DEFAULT_V1`); explicit confirmation (`FPY_V1`) remains available (§9). Sensor MQTT downtime is not built (§8.4). Items labelled **Planned** in this guide are not configurable yet.

Status labels used throughout:

| Label | Meaning |
|---|---|
| **Implemented** | Works in this release. Instructions are complete. |
| **Planned (Phase N)** | Approved requirement, not built yet. The text describes the intended setting and recommended default from the [requirements baseline](07-manufacturing-requirements.md) so you can prepare. It may change in detail when built. |

Each configurable option is described with the same six points: **What it does**, **Recommended default**, **When to change it**, **Effect on production metrics**, **Risks if set wrongly**, **Example**.

## Contents

1. [Getting Started](#1-getting-started)
2. [Installation](#2-installation)
3. [First-Time Site Setup](#3-first-time-site-setup)
4. [Assembly Cell Configuration](#4-assembly-cell-configuration)
5. [Product and Product Family Configuration](#5-product-and-product-family-configuration)
6. [Production Job Configuration](#6-production-job-configuration)
7. [Shift Calendar Configuration](#7-shift-calendar-configuration)
8. [Downtime Configuration](#8-downtime-configuration)
9. [Scrap and Rework Configuration](#9-scrap-and-rework-configuration)
10. [Staffing Configuration](#10-staffing-configuration)
11. [Target Learning Configuration](#11-target-learning-configuration)
12. [Standard Approval](#12-standard-approval)
13. [OEE Calculation Rules](#13-oee-calculation-rules)
14. [Power BI Integration](#14-power-bi-integration)
15. [Backup and Restore](#15-backup-and-restore)
16. [Troubleshooting](#16-troubleshooting)
- [Appendix A: Example configurations](#appendix-a-example-configurations)
- [Appendix B: Recommended defaults at a glance](#appendix-b-recommended-defaults-at-a-glance)

---

## 1. Getting Started

**Implemented.**

Shoestring OEE records what happens on assembly cells (jobs started, paused, quantities made, stoppages, scrap and rework) and turns it into progress, OEE and learned cycle-time targets. It runs on one small computer on your own network. It does not need the internet or any cloud service.

**Who does what (user roles).**

| Role | Intended for | Can (today) |
|---|---|---|
| Operator | People on the shop floor | Sign in at `/operator`, create jobs from scans when enabled (§6.1), select jobs, run production, record downtime and quality, manage **My schedule**, and read True OEE on the job screen |
| Supervisor | Team leaders | Sign in, create jobs and production orders, open **Home**, **Dashboard**, **Andon TV** (`/tv`), and **Reporting → Labour** (`/reporting/labour`), approve Target Learning recalibrations, and set the quality policy for new jobs. Home and Dashboard share product/family/operation and date filters. Home shows output, scrap, downtime, OEE, and optional cost when prices are set. The live overview at `/dashboard` also has zone chips, stored as `?zones=` (area ids, or `none`), and Pareto charts for scrap quantity, rework quantity, and downtime minutes. The operator screen does not show cost |
| Administrator | Whoever configures the system | Sign in; **Site organisation** (`/admin/setup`); import a product catalogue; maintain shift calendars at **`/admin/calendar`**, through the API, or in Django admin; configure master data in the Django admin |
| Reporting | People who only read reports | Open **Dashboard** and **Reporting → Labour** (including cost figures). Power BI extracts use their separate access policy ([§14](08-admin-configuration-guide.md#14-power-bi-integration), [16](16-power-bi.md)). |

**Supervisors, managers and alerts.** An administrator assigns one **Department Manager** per department and any number of **Area Supervisors** per assembly area at **Administration → Master data → Supervisors and managers** (`/admin/ownership`), or on the Department and Assembly area pages in Django admin. Only active users with the supervisor or administrator role can be chosen. Area Supervisors get an in-app alert (the bell in the top bar and the *Needs your attention* card on Home) when one of their workstations has unexplained idle time; anything still unexplained at the end of the shift is escalated to the Department Manager, who is also alerted straight away for an area with no supervisor. The unexplained idle queue opens on *My areas* for an assigned supervisor. Every signed-in user has the bell. Alerts come from the `alerts` Compose service, which runs every `IDLE_ALERT_INTERVAL_SECONDS` (default 60); it needs no extra settings ([07 R12](07-manufacturing-requirements.md#r12--production-pauses)).

A product catalogue is imported at **Administration → Products → Import** (§5.3). Other master data (cells, operations, users and so on) is entered in the **Django admin** screens at `/django-admin/`, which need a separate admin account (§3.2).

**Where things are.** The web app is at `http://<machine>:8080` (or `https://…` once HTTPS is set up, §2.4). Settings live in a file called `.env` in the installation folder. Keep it private: it holds the passwords.

## 2. Installation

**Implemented.** Requirements: a 64-bit Linux machine (Raspberry Pi 4 or 5 with a 64-bit OS, or any amd64/arm64 PC) with Docker Engine and the Docker Compose plugin.

### 2.1 First installation

```sh
scripts/generate-env.sh              # creates .env with random passwords
docker compose up -d --build --wait  # builds and starts everything (first time takes a while)
```

When the command finishes, open `http://localhost:8080` on that machine. Two short-lived set-up steps run on every start: `db-init` (prepares database accounts) and `migrate` (updates the database structure). They show as "Exited (0)" in `docker compose ps -a`, which is normal.

### 2.2 Upgrading from the previous release (Phase 2)

```sh
scripts/generate-env.sh --upgrade    # adds the new settings to .env; never changes existing values
docker compose up -d --build --force-recreate --wait
```

Your data is kept. `--force-recreate` runs the database update in a new `migrate` container; without it an already-finished `migrate` container would start again and skip the update. The upgrade also changes which database account the application uses (§2.3).

### 2.3 Settings in `.env`

Change a setting by editing `.env`, then run `docker compose up -d`. Settings not listed here should be left alone.

#### Host names: `DJANGO_ALLOWED_HOSTS` — Implemented

| | |
|---|---|
| What it does | Lists the names and addresses people type into the browser to reach the system. Requests using any other name are refused. |
| Recommended default | `localhost,127.0.0.1` |
| When to change it | When tablets or PCs on the network will use the system: add the machine's name and IP address. |
| Effect on production metrics | None. |
| Risks if set wrongly | A missing name makes the browser show "Bad Request (400)". Using `*` lets the system answer to any name, which weakens protection against some web attacks; avoid it. |
| Example | `DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,oee-pi.local,192.168.10.20` |

#### Trusted origins: `DJANGO_CSRF_TRUSTED_ORIGINS` — Implemented

| | |
|---|---|
| What it does | Lists full web addresses (with `http://` or `https://` and port) allowed to submit forms, such as the login form. |
| Recommended default | Empty. |
| When to change it | When people reach the system on a non-standard port through another proxy, or when sign-in fails with "403 Forbidden" after setting up a proxy. |
| Effect on production metrics | None. |
| Risks if set wrongly | Too few entries: logins fail with 403. Adding unrelated sites allows them to submit forms on users' behalf. |
| Example | `DJANGO_CSRF_TRUSTED_ORIGINS=https://oee-pi.local:8443` |

#### Network exposure: `HTTP_BIND` and `HTTP_PORT` — Implemented

| | |
|---|---|
| What it does | `HTTP_BIND` chooses who can connect: `127.0.0.1` means only this machine, `0.0.0.0` means any device on the network. `HTTP_PORT` is the port number in the address. |
| Recommended default | `HTTP_BIND=127.0.0.1`, `HTTP_PORT=8080` |
| When to change it | Set `HTTP_BIND=0.0.0.0` when operator tablets need access (and add the host name to `DJANGO_ALLOWED_HOSTS`). Change the port only if 8080 is already used. |
| Effect on production metrics | None. |
| Risks if set wrongly | `0.0.0.0` on an untrusted network exposes the login page to everyone on it; use HTTPS (§2.4) and a firewall. |
| Example | `HTTP_BIND=0.0.0.0` and `HTTP_PORT=8080` gives `http://oee-pi.local:8080` |

#### Database accounts: `POSTGRES_PASSWORD`, `DB_MIGRATOR_PASSWORD`, `DB_APP_PASSWORD`, `DB_REPORTING_PASSWORD` and the matching `…_USER` names — Implemented

| | |
|---|---|
| What it does | Passwords for the four database accounts: an administrator account (backups, set-up), an owner account (database structure changes), the application account (day-to-day use, cannot alter or delete production records) and an optional read-only reporting account. |
| Recommended default | Random values created by `scripts/generate-env.sh`. Reporting password empty (account disabled). Keep the default user names. |
| When to change it | If `.env` may have been seen by someone who should not have it, change the values and run `docker compose up -d` (the administrator password needs an extra step; see [docs/10 §1.4](10-phase-2-1-security.md#14-rotating-passwords)). Leave the reporting password empty. The supported extract is the signed-in API in §14. |
| Effect on production metrics | None. |
| Risks if set wrongly | Weak passwords make the database easier to break into. Losing `.env` without a copy makes restoring backups on a new machine harder; keep a copy somewhere safe and private. |
| Example | Generated automatically; nothing to type. |

#### HTTPS settings: `COMPOSE_FILE`, `HTTPS_PORT`, `TLS_CERT_DIR`, `TLS_REDIRECT_PORT`, `TLS_HSTS_MAX_AGE` — Implemented (optional)

See §2.4.

#### Behind another HTTPS proxy: `DJANGO_SECURE_COOKIES`, `DJANGO_BEHIND_TLS_PROXY` — Implemented

| | |
|---|---|
| What it does | Tells the application that browsers reach it over HTTPS through a separate proxy, so sign-in cookies are only sent over HTTPS. |
| Recommended default | `false` (set automatically when using the bundled HTTPS of §2.4). |
| When to change it | Set both to `true` only if your IT department's own HTTPS proxy sits in front of the system. |
| Effect on production metrics | None. |
| Risks if set wrongly | `true` without HTTPS: nobody can sign in. `false` behind an HTTPS proxy: sign-in cookies are not protected as well as they could be. |
| Example | `DJANGO_SECURE_COOKIES=true` and `DJANGO_BEHIND_TLS_PROXY=true` |

#### Capacity: `GUNICORN_WORKERS`, `GUNICORN_THREADS` — Implemented

| | |
|---|---|
| What it does | How many requests the application handles at once. |
| Recommended default | 2 workers, 4 threads (enough for dozens of tablets). |
| When to change it | Only if screens become slow with many users on a larger machine. Each extra worker uses roughly 40–60 MB of memory. |
| Effect on production metrics | None. |
| Risks if set wrongly | Too many workers on a 2–4 GB Raspberry Pi can run it out of memory. |
| Example | `GUNICORN_WORKERS=3` on a Pi 5 with 8 GB |

#### Diagnostics: `DJANGO_LOG_LEVEL` — Implemented

| | |
|---|---|
| What it does | How much detail appears in `docker compose logs backend`. |
| Recommended default | `INFO` |
| When to change it | `DEBUG` briefly while investigating a problem, then back to `INFO`. |
| Effect on production metrics | None. |
| Risks if set wrongly | `DEBUG` left on fills logs and the SD card faster. |
| Example | `DJANGO_LOG_LEVEL=WARNING` on a very quiet installation |

#### Sign-in limit: `DJANGO_LOGIN_THROTTLE` — Implemented

| | |
|---|---|
| What it does | How many sign-in attempts one address may make per minute. |
| Recommended default | `10/min`. Leave it unset. |
| When to change it | Almost never. The automated browser check raises it so that check can sign in for each case. |
| Effect on production metrics | None. |
| Risks if set wrongly | A very high limit makes password guessing easier. A very low limit locks people out after a few mistakes. |
| Example | `DJANGO_LOGIN_THROTTLE=10/min` |

### 2.4 Setting up HTTPS (optional) — Implemented

Use HTTPS whenever operator tablets connect over Wi-Fi or a shared network. You need a certificate for the machine's name: ask your IT department, or follow the options in [docs/10 §3.3](10-phase-2-1-security.md#33-certificate-options).

1. Put the certificate in `certs/tls.crt` and its private key in `certs/tls.key`. Then run `sudo chown 101:101 certs/tls.key && chmod 600 certs/tls.key`.
2. In `.env`, set:
   - `COMPOSE_FILE=docker-compose.yml:docker-compose.tls.yml` (turns HTTPS on for every command)
   - `HTTPS_PORT=443` and `TLS_REDIRECT_PORT=` (empty). For a non-standard port use `HTTPS_PORT=8443` and `TLS_REDIRECT_PORT=:8443`.
   - `DJANGO_ALLOWED_HOSTS` with the name in the certificate.
3. Run `docker compose up -d --wait` and open `https://<name>`.

| Option | What it does | Default | When to change | Effect on metrics | Risk if wrong | Example |
|---|---|---|---|---|---|---|
| `TLS_HSTS_MAX_AGE` | Tells browsers to always use HTTPS for this name, for this many seconds | `0` (off) | After HTTPS has worked reliably for a week, set `31536000` (one year) | None | Turning it on before HTTPS is reliable locks users out until fixed | `TLS_HSTS_MAX_AGE=31536000` |
| `TLS_CERT_DIR` | Folder holding `tls.crt` and `tls.key` | `./certs` | If certificates are kept elsewhere | None | Wrong folder: the web server does not start | `TLS_CERT_DIR=/etc/oee-certs` |

Renew the certificate before it expires (put a reminder in a calendar): replace the two files and run `docker compose restart frontend`.

### 2.5 Raspberry Pi 5 on the site network — Implemented

This is the intended machine for a site. The steps below are the same Compose stack as §2.1. They were checked on an amd64 machine. The arm64 images are built in CI under emulation. A physical Raspberry Pi was not used for this check, so do not treat that as a measured Pi install.

1. Use a Raspberry Pi 5 with **64-bit Raspberry Pi OS Lite** (the desktop image is not required). Connect it to the site network with Ethernet. Do not set the Pi up as a Wi-Fi hotspot. Tablets use the site's own network.
2. Install Docker Engine and the Docker Compose plugin from Docker's own instructions for Debian. The `docker compose` command (with a space) is the one this guide uses.
3. Copy this project onto the Pi, run `scripts/generate-env.sh`, then edit `.env`:
   - `HTTP_BIND=0.0.0.0` so tablets can open the page.
   - `DJANGO_ALLOWED_HOSTS` includes the Pi's name and address, for example `oee-pi.local,192.168.10.20`.
   - Turn on HTTPS (§2.4) before tablets use a shared network. Keep it on.
4. Run `docker compose up -d --build --wait`. Open `https://<the Pi's name>` from a tablet.
5. Only the web server (nginx, the `frontend` service) publishes a port. PostgreSQL is not published. The database and the API are on an internal network with no route out; browsers reach them only through nginx.
6. Put backups on a USB drive or a network share, not on the Pi's SD card (§15).
7. The workstation remembered on a tablet is stored in that browser, not on the server. A supervisor or administrator resets it on the device with **Change workstation**. Clearing the browser's saved data for the site does the same (the saved name is `shoestring.workstation`). An operator cannot change it. There is no list of devices on the server to edit.

`GUNICORN_WORKERS=2` is the right starting point on a Pi 5 with memory to spare. Raise it only if the screens are slow (§2.3).

A 2 GB Pi that already runs Digital Shoestring ScrapMonitoring is a different install. Use [12-raspberry-pi-pilot.md](12-raspberry-pi-pilot.md): its own Compose project, one Gunicorn worker, localhost only, and no extra services. Do not follow the `HTTP_BIND=0.0.0.0` step above for that first desk test. That guide was not run on the Pi.

## 3. First-Time Site Setup

### 3.1 User accounts — Implemented

Create one account per person, with the role(s) they need:

```sh
docker compose exec backend python manage.py create_user alex --role operator
docker compose exec backend python manage.py create_user sam --role supervisor --role reporting
docker compose exec backend python manage.py create_user it-admin --role administrator
```

You are asked for the password twice. Passwords must be at least 8 characters and not too common. Running the command again for an existing name updates the password and roles.

| | |
|---|---|
| What it does | Creates a person's sign-in and decides what they can do. |
| Recommended default | One personal account per person; the fewest roles they need. |
| When to change it | When someone joins, changes job or leaves. To remove access, use the Django admin (§3.2): open the user and untick "Active". |
| Effect on production metrics | From Phase 3, records show who did what; shared accounts make that meaningless. |
| Risks if set wrongly | Shared or generic accounts hide who made changes; extra roles let people change things they should not. |
| Example | Operators get `--role operator`; a team leader gets `--role supervisor --role reporting`. |

### 3.2 Admin account for master data — Implemented

Master data is entered in the Django admin at `/django-admin/`. It needs a separate admin account:

```sh
docker compose exec backend python manage.py createsuperuser
```

Use this account only for configuration. It has full rights.

### 3.3 Your site — Implemented

In the Django admin, open **Master data → Sites → Add**. This release runs one site. If a second site is added, the production API refuses every production read and command until only one site is left. It does not show both. People are not assigned to a site.

| Field | What it does | Default | When to change | Effect on metrics | Risk if wrong | Example |
|---|---|---|---|---|---|---|
| Code | Short identifier used in imports and reports | – | Set once | None | Changing it later breaks references in your own spreadsheets | `main-works` |
| Name | Display name | – | Any time | None | None | `Main Works` |
| Time zone | Local time for shift times and displays | `UTC` | Always set to your location | From Phase 7: shift boundaries and daily totals use it | Wrong zone shifts every shift boundary and daily total by hours | `Europe/London` |

To try the system with fictional data first: `docker compose exec backend python manage.py load_example_site` (creates one site, "Example Site", with cells, products, downtime reasons and four pause reasons; safe to run repeatedly). It does not create a second site. Loading it beside a site you already added leaves two sites, and the production API then refuses to run until one of them is removed. Once a job has production events, running it again does not change that job's planned quantity or quantity mode.

## 4. Assembly Cell Configuration

The stored record is still an assembly cell. [15](15-remaining-development-roadmap.md) plans to show the words Assembly Area on screen, and to leave this table's name and any missing cell as they are. No placeholder cell is added. The steps below describe the records that exist today.

### 4.1 Site organisation, departments, assembly areas, and workstations — Implemented

**Administration → Site organisation** (`/admin/setup`) is the main workspace for
**Site → Department → Assembly area → Production cell → Workstation**.
The sidebar links for Sites, Departments, Assembly areas, Production cells, and
Workstations open their sections in that same workspace. A workstation can still
sit directly under an area or have no area. The stored model names for assembly
areas and workstations are still `AssemblyCell` and `Station`.

Create a department or assembly area in its own section. When you add an
assembly area, select its department if applicable. For standalone stations,
use **Workstations → Add standalone workstation** and choose an area if needed.
Use **System / Advanced → Django administration** for low-level record tools,
not for everyday hierarchy setup.

| | |
|---|---|
| What it does | Describes where production happens. Every production record (Phase 3) is tied to a cell and a workstation. |
| Recommended default | One cell per physical assembly area; one station per device. Give a station its usual cell. |
| When to change it | When the layout changes. Mark old records inactive instead of deleting them. |
| Effect on production metrics | OEE and output are reported per cell (Phase 7). Splitting or merging cells changes how results group. |
| Risks if set wrongly | Two devices sharing one station record make it impossible to tell their work apart. Deleting cells with history is blocked on purpose. |
| Example | Area `CELL-01` "Assembly area A1"; station `ST-01` "Line A1 bench" with area `CELL-01`; station `ST-02` "Line A2 bench" with area `CELL-02`; station `ST-03` "Shared tablet" with no fixed area. |

### 4.1.1 Labour cost per hour — Implemented

In the Django admin, on the site and on each workstation. Both fields are optional. A workstation value is used for that workstation. If the workstation is blank, the site value is used. If both are blank, downtime on Home has no cost.

| | |
|---|---|
| What it does | Supplies the labour cost per hour used for recorded downtime on the supervisor Home. Downtime hours are the recorded pause time, not the Availability loss. |
| Recommended default | Leave both blank. Do not enter 0. |
| When to change it | When you want Home to show a downtime cost and you know the rate. |
| Effect on production metrics | OEE is unchanged. The cost view multiplies this rate by recorded downtime hours. |
| Risks if set wrongly | A rate that is too high or too low changes only the cost figure. It does not change output, scrap, or OEE. Entering 0 is rejected. |
| Example | Example Site labour cost `36` per hour. Workstation `ST-02` left blank, so it uses `36`. Workstation `ST-01` set to `42`, so it uses `42`. |

### 4.2 Workstation options — Planned (Phase 3)

| Option | What it will do | Recommended default | When to change | Effect on metrics | Risk if wrong | Example |
|---|---|---|---|---|---|---|
| Scan-to-start | Scanning a job barcode also starts it, instead of only selecting it | **Off** | Stations with reliable barcode travellers where a scan always means "start now" | None directly; fewer forgotten starts improve time accuracy | Accidental scans start jobs | On for `ST-01` with a fixed scanner |
| Parallel production *(not scheduled)* | Would let several jobs be active at once at one workstation | Off. One active job per workstation is fixed in Phase 3; operators switch between unfinished jobs instead | Not available yet. If added, it will require an administrator to choose a time-allocation policy explicitly; time is never split automatically ([07 Decision 4](07-manufacturing-requirements.md#decision-4--parallel-jobs-was-c4-r7-r14)) | Results under a policy will be labelled as allocated, not measured | – | – |

## 5. Product and Product Family Configuration

### 5.1 Products, families and operations — Implemented (records only)

In the Django admin: **Product families** (groups of similar products), **Products** and **Operations** (process steps such as "Final assembly").

| | |
|---|---|
| What it does | Lists what you make and the steps you perform. Jobs (§6) combine a product, an operation and a quantity. |
| Recommended default | One product per item you track separately; families only for genuinely similar items. Operations at the level you want targets for. |
| When to change it | When products are introduced or retired (mark retired items inactive). |
| Effect on production metrics | Targets (Phase 6) are learned per product and operation, so too-coarse operations blur targets, and too-fine ones take longer to learn. |
| Risks if set wrongly | Putting unlike products in one family can give misleading fallback targets (see §5.2). |
| Example | Family `FAM-A` "Widget family A" with products `WIDGET-A100` and `WIDGET-A200`; operations `OP10` "Sub-assembly", `OP20` "Final assembly". |

### 5.2 Product family equivalence — Planned (Phase 6)

| | |
|---|---|
| What it will do | Allows a new product to borrow its family's approved target until it has its own (rule R15). A proposed extra workstation-override level is described in [15 §9](15-remaining-development-roadmap.md#proposed-amendment-to-rule-r15). It is not part of this setting, and it does not change rule R15. |
| Recommended default | **Off** for every family (products are not assumed to be equally complex). |
| When to change it | Only for families whose products really take about the same time. |
| Effect on production metrics | Performance for new products is calculated from the family target instead of being blank. |
| Risks if set wrongly | A simple and a complex product sharing a target makes one look slow and the other fast. |
| Example | Turn on for "Cable assemblies, 1 m and 2 m"; leave off for "Control panels". |

### 5.3 Product catalogue import — Implemented

An administrator opens **Administration**, then **Products**, then **Import**. Operators and supervisors do not see this screen. The import writes products only. It does not start a job, and it does not merge or cancel jobs.

An **item number** identifies the product. It is stored as the product code, which is unique at the site. A **job number** identifies one execution of a product. The two stay separate. Scanning a job number on the operator screen still only selects that job. A later milestone can look up an item and list the unfinished jobs for that item. That lookup is `GET /api/v1/products/item/?code=`. It does not start, merge, or cancel anything, and it is not on the operator screen.

**Template and example.** Download the template from the Import screen, or copy [docs/examples/synthetic-product-catalogue.csv](examples/synthetic-product-catalogue.csv). The example is synthetic. Do not put a customer catalogue in the repository.

| Column | Required | What it does |
|---|---|---|
| `item_number` | Yes | The product code. 1–64 printable characters (letters, digits, spaces, and common ERP symbols such as `+` `/` `&` `#` `(` `)` `*`). No line breaks or other control characters. It is never changed by a later import. |
| `description` | Yes | Up to 500 characters. The short name shown on the operator screen is the first 160 characters. A longer description is a warning, not an error. |
| `product_family` | No | A commercial family label (spaces and common punctuation such as `&` and parentheses are allowed). A missing column, or a blank cell, leaves a new product unassigned and does not change a family already stored on a product. |
| `product_family_description` | No | Used only when this file creates that family. An existing family's name is not rewritten. A description with no family code is ignored. |
| `active` | No | `true`, `false`, `yes`, `no`, `y`, `n`, `1`, or `0`. Blank means active for a new product, and leaves the current flag alone for a product that already exists. |
| `unit_cost` | No | Positive number, up to four decimal places. Blank on import leaves the cost unchanged. Does not accept 0. |
| `selling_price` | No | Positive number, up to four decimal places. Blank on import leaves the price unchanged. Does not accept 0. |

A file with only `item_number` and `description` is valid. The header names must match exactly. Upload a `.csv` (UTF-8 with optional BOM, or Windows-encoded CSV from Excel) or an `.xlsx` workbook, at most 32 MB. Unknown columns, a missing required column, a repeated item number, and two different descriptions for one family code in the same file are errors. Empty lines are skipped. The header is row 1. The preview shows the row number of each error and warning, and up to 20 examples of new products, updates, unchanged products, and new families. The browser does not load the rest of the file into the page.

**Update behaviour.** Preview writes nothing. **Import this file** commits the whole file in one transaction, or commits nothing. A product that already has that item number keeps its identifier. Its description, family, and active flag are the only fields this import changes, and the family changes only when the file names one. Products missing from the file stay. Events and completed jobs are not touched. Changing a family does not rewrite historical calculations. A future cycle-time standard has to use the family that was in force when the event happened, not whatever family the product has now. This import does not write that version. When `unit_cost` or `selling_price` is present, the import updates that field; when the column is omitted or the cell is blank, the stored value is unchanged.

A commercial family is a grouping for the catalogue. It is not a Target Learning group. A product does not need a family. Nothing in this import requires a family before a future standard can be learned for that item alone. The import does not classify products from descriptions or from the start of the item number, and it does not create a stand-in family. A family is created only when the file names a family that does not exist yet. A later file can assign families; that assignment is reviewed in the preview before it is committed.

**Retry.** The screen sends one idempotency key for a chosen file and reuses it if the response is lost. Sending the same file with the same key again returns the first result and does not write a second copy. A different file with that same key is refused. Importing the same unchanged file under a new key is also safe: the products stay as they are, and a new history row records zero updates.

**History.** Each attempt stores an identifier, the file name, a checksum, who imported it, when it started and finished, the status (`completed` or `rejected`), and the counts. The file itself is not stored. A rejected file is still recorded, and no products change. The same history is visible read-only in the Django admin.

**Large catalogues.** Measured on the development machine against PostgreSQL, one transaction, synthetic two-column rows. No size timed out. The figures are the values printed by `test_catalogue_sizes`: duration, peak Python allocations, process resident memory before and after that size, and `pg_total_relation_size` of the product, family, and import-history tables before and after.

| Rows | Duration | Peak Python | RSS before | RSS after | Tables before | Tables after |
|---|---|---|---|---|---|---|
| 100 | 0.026 s | 199,879 bytes | 94,396,416 | 94,396,416 | 163,840 | 237,568 |
| 1,000 | 0.190 s | 1,876,764 bytes | 94,396,416 | 94,396,416 | 237,568 | 516,096 |
| 10,000 | 1.946 s | 13,487,088 bytes | 94,396,416 | 108,249,088 | 516,096 | 3,694,592 |
| 70,000 | 13.878 s | 90,317,934 bytes | 110,596,096 | 242,135,040 | 3,694,592 | 22,601,728 |

Each size was run. 70,000 rows completed in one transaction, in 13.878 seconds, so the import is not batched. The measurement is not a run on a Raspberry Pi. The worker still stops a request at 30 seconds. A file over 32 MB is refused before it is parsed. The table sizes include the smaller imports already committed in that same test, so the last row's growth is 22,601,728 − 3,694,592 = 18,907,136 bytes.

**Troubleshooting.**

| What you see | What to do |
|---|---|
| The file is missing required columns | Use the template. `item_number` and `description` must both be in the header. |
| Item number is repeated | One item number, one row. Fix the file and preview again. Nothing was written. |
| The file is not readable as text | Save as CSV UTF-8, Windows CSV, or upload the original `.xlsx` workbook. |
| The file is larger than 32 MB | Split is not available. Reduce the file. A catalogue of 70,000 short rows is about 2–3 MB and fits. |
| Family already exists and its description was not changed | Expected. Edit the family in the Django admin if the name itself should change. |
| This file was already imported | The browser retried a commit that had already succeeded. The catalogue was not written twice. |
| An operator cannot open Administration | Import is administrator-only. |

### 5.4 Unit cost and selling price — Implemented

In the Django admin, on each product. Both fields are optional. The catalogue import does not write them. Home uses unit cost for output value and scrap cost, and selling price for potential sales (output × selling price), shown next to the output count when Cost is selected. Operators do not see these fields.

| | |
|---|---|
| What it does | Prices one unit for the supervisor cost view. |
| Recommended default | Leave both blank. Do not enter 0. Blank is shown as "No cost set". |
| When to change it | When you want output value, scrap cost, or potential sales on Home. |
| Effect on production metrics | OEE, output, and scrap counts stay the same. Only the cost view changes. |
| Risks if set wrongly | A wrong price changes the cost figure for every unit of that product in the selected period. It does not change the units. |
| Example | Example Site product `WIDGET-A100` unit cost `2.50` and selling price `4`. Ten units are an output value of 25 and potential sales of 40. A product with no unit cost shows "No cost set" for that value. |

## 6. Production Job Configuration

### 6.1 Jobs — Implemented

In the Django admin: **Production jobs → Add**. An operator, supervisor, or administrator can also create a job through `/api/v1/jobs/`, which requires an assigned workstation. On the operator screen, scanning an item barcode, an item number, or an order number creates the job and starts it. Recording work against a job is on the operator screen (`/operator`) and through `/api/v1/production/`.

| Field | What it does | Default | When to change | Effect on metrics | Risk if wrong | Example |
|---|---|---|---|---|---|---|
| Job number | Identifier printed on the traveller or barcode | – | – | None | Duplicates are refused per site | `J-24017` |
| Product, operation | What is made and which step | – | – | Determines the target used (Phase 6) | Wrong product gives the wrong target | `WIDGET-A100`, `OP20` |
| Planned cell | Where the job is expected to run | empty | Optional | None (the actual cell is recorded on each action) | – | `CELL-01` |
| Assigned workstation | The workstation whose operators will see this job first | empty | When the job belongs to one workstation. It can still be started at another | None until production tracking | – | `ST-01` |
| Quantity mode | Single unit (one item at a time) or batch | – | – | A batch gives one cycle-time sample; single units each give one (rule R1) | Batches entered as single units overstate the number of samples. After the job's first production event this field is read-only | `BATCH` |
| Planned quantity | How many to make. This stored value is the original plan | 1, including for a single-unit job. 1 is the default, not a limit ([07 Decision 1](07-manufacturing-requirements.md#decision-1--single-unit-planned-quantity-was-c1-r1-r16)) | Before any production event. After that, a supervisor revises the current plan (§6.4). The original stays | Progress uses the current plan | Must be at least 1. After the first event the original is read-only. A revision below the quantity already processed is refused | `40` |
| Production order | The commercial quantity this job belongs to, if any | empty | Set only when the job is created, and only through the API. Existing jobs stay unassigned | The order's allocated quantity includes this job's current plan | The job's product must be the order's product. The link cannot be moved later | `ORD-100` |
| External reference | A free-text note. It is not the production order | empty | Optional | None | – | `SO-55120` |

### 6.2 Job behaviour options — Implemented

| Option | What it does | Recommended default | When to change | Effect on metrics | Risk if wrong | Example |
|---|---|---|---|---|---|---|
| Operator job creation | Whether operators may create a job from a scan | **On.** `JOB_CREATION_ROLES` includes `operator`, `supervisor`, and `administrator` in code. Reporting stays refused | Almost never. Changing roles requires a code change, not only `.env` | A repeat scan while a job is open selects that job; it does not create a second | Turning operators off blocks scan-to-create on the floor | Item scan creates one job; order scan links the job |
| Quantity entry method | Whether operators enter "units added" or "total so far" | Both allowed; **Add units** first on the operator screen | Sites with a totaliser may prefer **Total so far** | None; both produce the same totals | None (the system converts between them) | Cumulative 12 after add 5 stores 12 total |
| Scan-to-create quantity | When a scan creates a batch job, the operator enters planned quantity on a number pad | Batch products ask for quantity; single-unit defaults to 1 | – | Plan drives progress and learning batch weight | Entering a batch quantity as single-unit jobs overstates sample count | Batch item: enter 50, then **Create and start** |
| Planned quantity revisions | Supervisors and administrators change the current plan during production, with a reason. The original is kept (rule R16). See §6.4 | Supervisors and administrators | When the commercial quantity changes | Progress uses the new target | A plan below processed quantity is refused | Order increased from 40 to 48 |
| Completing below plan | The operator screen asks for a reason when the recorded quantity is below the plan. The job is flagged short-closed. The plan itself does not change | Allowed with a reason | – | Flagged jobs are visible in reports | – | Material shortage: 38 of 40 |

Changing the current plan is the supervisor revision in §6.4 or on **Production orders**, not an edit of the original quantity stored on the job.

### 6.3 Operator screen — Implemented

People sign in at `/operator` with their own account. The signed-in name stays on the screen. Signing out does not stop a job.

1. A supervisor or administrator chooses the workstation for that device. The choice is stored in the browser and can be changed from **Change workstation**. An operator cannot choose it. The server still checks the workstation on every action.
2. The list groups **Active**, **Suspended**, and **Completed**. Active means not started or in progress. With an assembly area, the groups show jobs for that area. The stored record is still an assembly cell. A workstation with no assembly area shows the jobs assigned to it. **Search jobs** searches every job, 50 at a time, with **Next** and **Previous**. Each row shows the job number, product, operation, workstation, planned quantity, processed quantity, remaining quantity, and status. **Job number or scan** accepts a typed number or a USB keyboard scanner. A job number selects that job and does not start it, including a suspended or completed job. A scan of an item or an order can create the job and start it. **Start** on a suspended job resumes it. A completed job has no production, downtime, or quality actions, and it cannot be reopened.
3. **Start** begins the job. If another job is running or downtime is in progress at this workstation, the screen says that job will be suspended and asks before starting the new one. Only one job is current.
4. **Report downtime** is the interruption. It writes the same pause record. There is no second downtime button. Choosing a reason does not remove the time. It offers the operator-selectable reasons. **Skip for now** leaves the reason unset. **Choose a reason** can set it once. After that the reason is shown and cannot be changed here. While downtime is in progress, the screen says so, shows the reason or that none is recorded, how long it has run, and **Resume production**.
5. **Resume production** continues the job and shows the duration of that recorded interruption. **Record output** has **Add units** ("I have completed this many more") and **Total so far** ("I have completed this many altogether"), and a number pad. The dialog shows the plan, the quantity already recorded, the number entered and the expected new total. A single-unit job also has **+1**. A total that is not higher than the quantity already recorded is refused on the screen. Going above the plan asks for confirmation before anything is saved. **Record scrap** and **Record rework** are on the work screen. The Quality tab keeps the figures and the other quality records.
6. **Suspend job** ends the session, frees the workstation, and leaves the job unfinished. The dialog shows the job number and the processed quantity, requires a suspend reason, and says the job can be resumed later. Cancel sends nothing. The same job stays searchable. **Start** on that job resumes it. Processed quantity, downtime history and quality history stay. Suspension does not mark time as scheduled non-production and does not remove scheduled time from future Availability. **Report downtime** is the other choice: the job stays current, the record is a pause, and **Resume production** continues that session. Starting a different job at a busy workstation still asks once, then suspends the current job and starts the new one together. That switch does not ask for the suspend reason. **Complete job** shows the plan, the quantity already processed, any additional quantity, and the expected final processed quantity. A blank additional quantity does not remove recorded output. Below the plan, a reason is required. Above the plan, the screen asks for confirmation. A job with nothing recorded cannot be completed from this screen. The planned quantity does not change. A finished job cannot be changed here.
7. **History** lists what happened in plain words, including who, the workstation, a downtime reason, a suspension reason, and the quantity that was entered. It cannot be edited.
8. If the network drops, the action stays on the device. A banner says how many actions are waiting. **Try again** sends the same action again. It is not sent as a new action. After a signed-out session, the waiting action is sent only if the same person signs in. Someone else signing in drops it, and the screen says so.

Operators build **My schedule** on that workstation. The list is theirs for the local day, or for the local date a confirmed shift started while that shift is still open. **Add**, **Add to schedule**, and **Create and add** put a job on the list and do not start it or change its status. **Open** and **Start next** use the same start and shift-join actions as the rest of the screen. A completed job is marked done until the operator removes it. Nothing reorders the list except the operator. An imported schedule is still not built.

The screen shows progress against the plan and recorded time: session elapsed, recorded interruption and net productive time. Net productive time leaves out the recorded interruption and does not grow while the job is suspended. A supervisor or administrator opens **Dashboard** to see the total recorded interruption, the number of interruptions, duration by reason, how many have no reason, and how many are still open. Filters are workstation, job number, reason and a date range. These figures are recorded interruptions. Supervisor totals still include operator-coded downtime; Availability on the job screen uses **`OPERATOR_RECORDED`** unplanned pauses immediately (§8.2). The same Dashboard has a Quality tab. It shows only the figures returned by `/api/v1/quality/summary/`: processed, first-pass accepted, scrap, rework required, rework accepted, final accepted, unresolved, the four rates, and quantity by reason. Its filters are workstation, job number, product, operation, reason and a date range. The operator screen records those dispositions on the job's Quality tab after units are processed. The screen shows the suggested shift, Start my shift, and handover, and Target Learning shows how many valid observations are in. The same job screen shows True OEE, Availability, Performance, Quality, progress, and two ETAs labelled ETA at standard and ETA at current pace. A missing calendar, approved standard, or valid quality is not available, and is not shown as 0% or 100%. Provisional Target Learning is not a standard. Unverified downtime stays out of operating time and is shown separately. The screen does not show labour minutes, costs, sensors, or parallel jobs.

Jobs are created in the Django admin, through `/api/v1/jobs/`, or on the operator screen by scanning an item or an order. Day-to-day use is written out in [13-operator-guide.md](13-operator-guide.md).

To give a tablet a different workstation, a supervisor or administrator signs in on that tablet and presses **Change workstation**. An operator does not see that button. Clearing the browser's saved data for the site also clears it (§2.5). There is nothing to reset in the database.

### 6.4 Production orders and plan revisions — Implemented

A production order is one commercial quantity for one product. Example: order `ORD-100` for product `WIDGET-A100`, original quantity 40, due date optional, priority optional. A supervisor or administrator creates it with `POST /api/v1/orders/`. `source` is `MANUAL` for an order typed here, or `SYSTEM` when the caller is recording an order that came from another system. The signed-in person is still the creator. There is no anonymous create.

Jobs are the work. `POST /api/v1/jobs/` may include the order id. The job keeps its own number, operation, workstation, and plan. Two jobs, `J-24017` at `OP20` on `ST-01` and `J-24018` at another operation, can sit on `ORD-100`. Their plans are allocated quantity. They are not copies of the order's plan. A job created earlier, with no order, stays that way. Do not invent an order for it.

The order's original quantity does not change. To change the current quantity, a supervisor or administrator sends `POST /api/v1/orders/{id}/planned-quantity/` with the new quantity and a reason, for example "Release increased" from 40 to 48. The same shape on `POST /api/v1/jobs/{id}/planned-quantity/` revises that job's current plan. Both calls need a signed-in session, the CSRF token, and an `Idempotency-Key`. Sending the same key again does not store a second revision. A plan below the quantity already processed is refused and stores nothing. An order cannot be revised below the sum of its jobs' current plans. Operators can read an order. They cannot create one or revise a plan. Reporting accounts cannot use these paths.

`GET /api/v1/orders/{id}/quantity/` reports eight numbers. Original ordered and current ordered are the order's own quantities. Allocated is the sum of the jobs' current plans. Processed is what was made. Final accepted and scrap follow each job's quality policy, so a job on explicit confirmation and a job on Good by Default are not added as if they used one policy. Scrap is not treated as demand that has been met. Cancelled is 0 while the order is open. When a schedule import marks the order cancelled (§6.5), cancelled is the current ordered quantity minus final accepted, so the unfulfilled remainder is no longer outstanding. Outstanding is the current ordered quantity minus final accepted minus cancelled. Processed is shown beside that, and it is not the accepted figure. There is no separate cancel button and no automatic close. Cancelling an order does not delete its jobs.

Supervisors and administrators maintain orders on **Administration → Production orders** (`/admin/orders`): create an order, import a schedule CSV (§6.5), see allocated and outstanding quantity, list jobs on the order, and revise order or job plans with a reason. The same screen can transfer a suspended job to another workstation at the site, and can split remaining planned quantity onto a new job. Split asks for a reason, the quantity to move (the remainder, or less), and an optional workstation. The source job's current plan is reduced by that quantity. The new job starts with that quantity and nothing processed. Scrap, rework, and production time stay on the source job. There is no merge. Django admin lists orders, revisions, and schedule imports read-only.

### 6.5 Schedule CSV import — Implemented

A supervisor or administrator imports production orders from a CSV on **Administration → Production orders**. Download the template, choose the file, preview, then import. Preview writes nothing. Import is one transaction. The same `Idempotency-Key` with the same file replays the stored result. A different file with that key is refused.

The example file is [synthetic-schedule.csv](examples/synthetic-schedule.csv). Headers are exact.

| Column | Required | Meaning |
|---|---|---|
| `order_number` | Yes | The order at this site. Re-import updates that order. A repeated number in one file is an error |
| `item_number` | Yes | An existing product code. The item on an existing order cannot change |
| `planned_quantity` | Yes | A whole number of at least 1. On update this is the new current plan. The original quantity stays |
| `operation` | With workstation | An existing operation. Both this and `workstation`, or neither |
| `workstation` | With operation | An existing workstation. Both set plans one job. Both blank leaves jobs alone |
| `planned_start` | No | A date (`YYYY-MM-DD`, local midnight in the site time zone) or an ISO-8601 time with `Z` or an offset. It does not start a job. Blank on update leaves the stored time |
| `due_date` | No | `YYYY-MM-DD`. Blank on update leaves the stored date |
| `priority` | No | A whole number. Blank on create is 0. Blank on update leaves the stored priority |
| `cancelled` | No | `true`, `false`, `yes`, `no`, `y`, `n`, `1`, or `0`. `true` marks the order cancelled and does not delete jobs. `false` reopens it. Blank leaves the status |

| Setting | What it does | Recommended default | When to change | Effect on metrics | Risk if wrong | Example |
|---|---|---|---|---|---|---|
| Schedule commit mode | What happens when any row is invalid | `reject_file`. This is the only mode. It is not a setting you can change | — | A rejected file stores an audit row and no orders | Importing a file that mixes a bad row with good ones saves nothing, including the good rows | Unknown item `MISSING` on row 3 rejects the file |
| Excel schedule | Workbook import | Not in this release. Use CSV | A later release | None | An `.xlsx` file is a file error | Save the sheet as CSV |

Unknown item, operation, and workstation codes are row errors, including inactive codes when they would be newly assigned. An inactive code that already matches the order or the job is left as it is. When both operation and workstation are set and the order has no job, the import creates one job in `NOT_STARTED`. The job number is the order number, or a short suffix when that number is already a job. The import does not start the job and does not write a production event. Starting it remains a separate action on the operator screen.

A job that already has a production event keeps its product, operation, workstation, processed quantity, and quality. The import will not lower the order quantity below the quantity already processed, or below the quantity still allocated to jobs it will not resize. One job with no events, whose plan matches the order, can be resized with the order. Several jobs on one order are left unchanged.

Operators and reporting accounts receive 403 on the template, preview, commit, and history. Anonymous requests are 401.

| Path | Who | What it does |
|---|---|---|
| `GET /api/v1/orders/schedule/template/` | Supervisor or administrator | The CSV template |
| `POST /api/v1/orders/schedule/import/preview/` | Supervisor or administrator | Multipart field `file`. Writes nothing |
| `POST /api/v1/orders/schedule/import/commit/` | Supervisor or administrator | The same file plus `Idempotency-Key`. `201` the first time, `200` when that key is retried with the same bytes |
| `GET /api/v1/orders/schedule/imports/` | Supervisor or administrator | History, one page at a time. The file bytes are not stored |
| `GET /api/v1/orders/schedule/imports/{id}/` | Supervisor or administrator | One history row, including the stored samples |

## 7. Shift Calendar Configuration

**Implemented** for the calendar an administrator maintains, for the React screen at **Administration → Shift calendar** (`/admin/calendar`, K1), and for Start my shift and handover on the operator screen. Availability and OEE are calculated by the read-only engine, which uses this calendar and is not available when it is missing or in conflict. **Planned** for a supervisor event that attributes a quantity to a shift. Rules R5 and R8. Configure rows in the React screen, through the API, or in the Django admin at `/django-admin/`. The operator screen does not edit the calendar.

Times are local wall-clock times in the site's time zone (`Site.time_zone`, an IANA name such as `Europe/London`). They are not stored as UTC clock times. A shift may finish on the next local date: a night shift from 22:00 to 06:00 ends at 06:00 the next morning. A spring-forward night is shorter. A fall-back night is longer. Effective dates say which version was in force. Editing a row does not rewrite production events.

An assignment places one shift on the whole site, one department, one assembly area that already exists, or one workstation. A workstation with no assembly area is not given one. On **New assignment**, the **Scope** choice offers exactly those four, and only the matching id is sent. Precedence is workstation, then assembly area, then department, then site. A workstation with no assembly area does not inherit a department or area assignment. The more specific assignment replaces the others for the local dates it covers, and the planned-time response names that assignment. Two assignments at the same level that disagree for the same instant are a conflict. A workstation with no assignment at any level is missing. Neither result invents planned minutes from a job.

`GET /api/v1/calendar/planned/?workstation=<id>&start=<utc>&end=<utc>` returns `status` of `ok`, `missing`, or `conflict`, the winning `assignments`, and `segments`. `planned_minutes` is a number only when `status` is `ok`. It counts planned production and overtime. Breaks, holidays, and planned non-production are segments and are not included in that total. A signed-in operator, supervisor, or administrator may read it. Only an administrator may create or change calendar rows. The calls need a signed-in session and the CSRF token.

| Path | What it stores |
|---|---|
| `POST /api/v1/calendar/shifts/` | Name, local start, local end, effective dates, working days (Monday is 1), and an optional rotation |
| `POST /api/v1/calendar/assignments/` | The shift, and at most one of department, assembly area, or workstation. Empty means the whole site |
| `POST /api/v1/calendar/breaks/` | A break inside one shift |
| `POST /api/v1/calendar/holidays/` | Local dates with no planned production from the shift |
| `POST /api/v1/calendar/overtime/` | Extra planned production in local time |
| `POST /api/v1/calendar/non-production/` | Scheduled non-production. It is not a pause |
| `POST /api/v1/calendar/exceptions/` | `CANCEL` or `REPLACE` for a temporary change. `REPLACE` needs a local start and end |

The same paths accept `GET`, `PATCH`, and `DELETE`. `GET` on a collection returns `results`.

| Setting | What it does | Recommended default | When to change | Effect on metrics | Risk if wrong | Example |
|---|---|---|---|---|---|---|
| Shift | Names the local window the site meant to be producing | None until an administrator creates one | When the pattern changes. Close the effective end and add a new row rather than rewriting history | Planned minutes come from this window. Availability is not calculated yet | Storing a UTC clock, or assuming a night shift ends on the start date, makes the length wrong on a daylight-saving night | Example Site, `Europe/London`, Night 22:00–06:00 |
| Working days | ISO weekdays the shift can run. Monday is 1 | Monday to Friday, `[1, 2, 3, 4, 5]` | A site that works weekends | A Saturday with no working day is zero planned minutes, not a missing calendar | Leaving Sunday on by mistake plans production the site is closed | Days, Mon–Fri 06:00–14:00 |
| Rotation | A simple cycle: an anchor date, a length in days, and the offsets that work, starting at 0 | Off. Working days alone | A crew that rotates, such as four days on and four off | Only the offsets in the cycle are planned | An anchor on the wrong weekday swaps the crews | Anchor Monday, length 8, on `[0, 1, 2, 3]` |
| Assignment | Where the shift applies | One site assignment until a line differs | A bench that does not follow the site pattern | The named assignment wins. A missing workstation has no planned-minute total | Two different shifts on the same bench for the same hour is a conflict, and the total is withheld | Bench 1 uses 09:00–17:00; the site's 06:00–14:00 does not fill the morning |
| Break | Time inside the shift that is not planned production | None | When meal or rest times change | Subtracted from planned minutes. It does not by itself change a recorded pause | A break outside the shift is refused | Lunch 12:00–12:30 |
| Holiday | Whole local dates with no shift production | None | Once a year, and for a shutdown | The shift window is a holiday segment and planned minutes are 0 | Forgetting a shutdown makes that day look planned | 25–26 December |
| Overtime | Extra planned production outside the usual shift | None | A scheduled Saturday or an extended evening | Added to planned minutes. It does not come from a job that happened to run long | Using it to describe a job that overran invents a plan the site did not make | Saturday 08:00–12:00 |
| Planned non-production | A scheduled gap, such as a briefing | None | When the gap is on the calendar rather than a pause reason | Removed from planned minutes. An operator's pause reason still does not remove recorded time | Marking a breakdown here hides a loss once Availability exists | Briefing 10:00–10:15 |
| Exception | Cancels a shift, or replaces its local hours, for a date range | None | Training, stocktake, or a one-off change of hours | `CANCEL` plans nothing that day. `REPLACE` uses the new local times | A cancel left open-ended removes the shift until someone notices | Stocktake cancels 2 February. Training replaces 06:00–14:00 with 08:00–12:00 |
| Handover count prompt | Ask the incoming shift for the running total | Off | Not built. END MY SHIFT does not ask for a count and does not change quantities | Will make per-shift output exact instead of "reported at completion" | Extra step for operators | On for a batch-heavy cell. **Planned** |
| Who may attribute quantities to shifts | When it is known which shift made units entered later, these roles record it; the original entry is kept ([07 Decision 2](07-manufacturing-requirements.md#decision-2--cross-shift-quantities-was-c2-r3-r8)) | Supervisors and administrators | The read flag is implemented. The supervisor event that references the original quantity is not built | An unresolved shift is labelled and the original timestamp stays. Shift OEE is not calculated | A later write that replaced the original timestamp would invent history | A batch of 40 counted at completion: 25 to the early shift, 15 to the late shift. **Planned** for the write |

Jobs are never closed automatically at the end of a shift.

### 7.1 Manning Board — Implemented

Open **Administration → Production → Manning board** (`/admin/manning`) or select
**Edit manning plan** in the Andon TV toolbar. Supervisors and administrators can
edit plans. Operators can view the live board, but cannot edit plans or read the
planning API. The planner uses active user accounts with the **Operator** role;
there is no separate list of names to maintain.

1. Choose the **local date** and, if applicable, a **shift** from the shift
   calendar. Choose **Whole day** for an unlinked plan. Department and assembly
   area filters help find workstations without changing the plan itself. The board
   shows production cells by assembly area with ordered workstation slots, even
   when staffing has not been planned. Use the cell filter to focus on one cell.
2. Add an assignment by choosing a workstation, operator, start and end, and an
   optional short note such as *Lead*, *Trainee* or *Relief*. Times use the site's
   timezone. An overnight shift uses the date it starts. If the calendar assigns
   the selected shift to specific locations, the planner follows that scope.
3. Use **Split & move** to shorten a block and move the remaining time to another
   workstation at a chosen handover time. Back-to-back blocks and multiple
   operators on one workstation are valid. One operator cannot have overlapping
   blocks, even across stations or plans. A conflict rejects the whole change and
   names the conflicting station.
4. Use **Copy previous day or shift** to start from the latest earlier populated
   plan for the same shift, or choose a specific source date and earlier shift.
   The blocks keep their position relative to the start of the shift. An existing
   plan with assignments is never overwritten, and a failed copy adds nothing.

In **Andon TV**, choose **Manning board**, or open
`/tv/manning?kiosk=1` for a full-screen board. It refreshes every ten seconds
while visible. The board shows who is **On station now**, **Upcoming moves**, and
the plan timeline. Put `department=<id>`, `area=<id>`, or `workstation=<id>` in
the URL to scope a screen; an optional `date=YYYY-MM-DD` and `shift=<id>` pin it to
one plan. A pinned date is useful for previewing a plan; leave the date out on
a shop-floor TV so it follows the current or next shift.

To show several areas on one screen, open the Manning Board without an area
filter, choose **Area carousel** in the toolbar, tick the areas to show and
set the seconds per page. **Start carousel** keeps those settings in the URL:
bookmark it or copy it to another TV, and enable **Kiosk** to hide the toolbar.
Leave all areas unticked to rotate through all areas in scope. Larger areas
are split across pages without splitting a production cell's workstations.
Single-station cells and standalone stations remain single cards. This only
changes the display, never the staffing plan.

This is a **plan**, not attendance. Editing the board never signs an operator
in or out, moves a running job, changes booked labour, or calculates cost.
Django admin can inspect the plan and assignments; use the planner to change
them so the same conflict checks apply.

## 8. Downtime Configuration

### 8.1 Downtime reason codes — Implemented (records only)

In the Django admin: **Reason codes**, kind "Downtime". These rows are not interruptions. A manual interruption is a pause (§8.2). Sensor recording is not built (§8.4).

| Field | What it does | Default | When to change | Effect on metrics | Risk if wrong | Example |
|---|---|---|---|---|---|---|
| Code, name | Reason shown to operators | – | – | Reports group losses by reason | Too many similar reasons make reports noisy; aim for 8–15 | `MAT` "Waiting for material" |
| Category | Groups reasons in reports | empty | – | Pareto charts by category (Phase 9) | – | `Material` |
| Is planned stop | Marks a reason as a planned stop | Off | For agreed, scheduled stops only | Planned stops will be excluded from Planned Production Time (Phase 7) instead of reducing Availability | Marking real breakdowns as planned hides losses and inflates OEE | `PM` "Planned maintenance" = on |

### 8.2 Pause reason codes — Implemented

In the Django admin: **Reason codes**, kind "Pause". On the operator screen, **Report downtime** lists the reasons you have marked operator-selectable. The operator can skip and choose once later. The chosen reason is then fixed. The same rows are what `GET /api/v1/interruptions/` groups by. Each reason belongs to one of four fixed classifications. When the operator chooses an operator-selectable reason classified as **unplanned downtime** or **temporary pause**, the pause is stored as **`OPERATOR_RECORDED`** and counts immediately against Availability and True OEE (§13). Pauses with no reason, with **unknown** classification, or with **planned non-production** stay **`UNVERIFIED`** until the calendar or a supervisor confirms them; unverified time is excluded from operating time and is returned separately. Choosing a planned reason does not remove the time from supervisor interruption totals. A shift calendar does not by itself reclassify an already-recorded pause.

| Field | What it does | Default | When to change | Effect on metrics | Risk if wrong | Example |
|---|---|---|---|---|---|---|
| Code, name | The reason operators see, and the code reports use | – | Rarely. Keep existing codes; do not recycle one for a different meaning | The interruption summary groups by this reason | Renaming a code that is already on pauses makes old and new rows look like different reasons | `P-MAT` "Waiting for material" |
| Description | A sentence saying when to pick it | empty | When the name is not enough | None. It is shown with the reason | A description that disagrees with the classification confuses the choice | "The equipment has stopped or cannot be used." |
| Category | An optional parent group for several reasons. It is not itself a reason | empty | When you want a Pareto heading later | None until reports use it | Using it as a second classification | `Material` |
| Classification | Which of the four classes this pause belongs to. Required for a pause reason, and not available for other kinds | – | When the reason is created | Stored on the pause. It does not exclude time in this release | A breakdown classified as planned non-production will be reviewed under the planned label, but the time is still counted | `UNPLANNED_DOWNTIME` |
| Operator-selectable | Whether operators will be offered this reason | **Off** | When you have checked the reason and want operators to use it ([07 Decision 3](07-manufacturing-requirements.md#decision-3--operator-pause-reasons-was-c3-r12-r5)) | The chosen reason is stored on the pause. OEE is not calculated | Leaving it off means operators cannot pick it. Turning it on for a planned reason lets an operator attach that label. The time is still counted | On for "Waiting for material"; off for "Planned team briefing" |

Generic examples already loaded with the example site, keeping the original four codes: Waiting for material (`P-MAT`), Equipment fault (`P-FLT`), Short personal break (`P-BRK`), Planned team briefing (`P-MTG`, not operator-selectable), Tooling issue (`P-TOOL`), Quality investigation (`P-QLT`), Waiting for instructions (`P-INS`), Other / Unknown (`P-UNK`). `P-UNK` stays in the unverified review label even after it is chosen. Add site reasons in the admin. Do not replace these codes with a site's own names in the example file.

The four classifications and how they affect OEE today:

| Classification | Typical reasons | Treatment during scheduled production |
|---|---|---|
| Planned non-production | Team meeting, planned cleaning | Stays unverified if the operator selects it; excluded from operating time only when the calendar or a supervisor confirms it |
| Unplanned downtime | Breakdown, waiting for parts | **`OPERATOR_RECORDED`** when operator-selectable; reduces Availability immediately |
| Temporary pause | Short personal break | **`OPERATOR_RECORDED`** when operator-selectable; reduces Availability immediately |
| Unknown interruption | No reason given, or **Skip for now** | Stays **`UNVERIFIED`**; excluded from operating time until classified |

Recommend approving unplanned-downtime and temporary-pause reasons for operators, and leaving planned non-production off the operator list unless you want operators to attach that label without immediate calendar confirmation.

### 8.3 Suspend reason codes — Implemented

In the Django admin: **Reason codes**, kind "Suspend". These are not pause reasons and they are not downtime reasons. **Report downtime** uses kind "Pause". **Suspend job** uses kind "Suspend". A pause reason cannot be chosen to suspend a job, and a suspend reason does not open a pause.

A suspend reason has no pause classification and it is not a planned stop. The operator screen stores the chosen reason on the existing suspension event. It does not write a second downtime event, and it does not set a classification. `classification_status` stays unset on that event. The time is not scheduled non-production, and it is not removed from future Availability. Availability is not calculated from it.

Operators see only the rows marked operator-selectable. Supervisors and administrators may use any active suspend reason. A missing, inactive, or wrong-kind reason is refused. The same submission, including the same reason and the same time, is accepted once. A retry does not suspend the job again.

The example site loads five generic reasons: Awaiting components (`S-CMP`), Workstation unavailable (`S-WST`), Shift handover (`S-HND`), Work reassigned (`S-RSN`), and Other (`S-OTH`). Add site reasons in the admin. Do not replace these codes with a customer's names in the example file. "Shift handover" is only a reason. It does not start a shift.

| Field | What it does | Default | When to change | Effect on metrics | Risk if wrong | Example |
|---|---|---|---|---|---|---|
| Code, name | The reason operators see | – | When a new reason for leaving a job open should be offered | Stored on the suspension. It does not change Availability | Using a pause reason here would mix an interruption with leaving the job | `S-CMP` "Awaiting components" |
| Operator-selectable | Whether operators are offered this reason | Off | After the wording is agreed | None for Availability | Leaving every reason off means operators cannot suspend | On for "Other" |
| Is planned stop | Not used for this kind | Off | Do not turn it on | A suspend reason cannot be a planned stop | Marking it planned would claim the time was scheduled non-production | Leave off |

### 8.4 Sensor-detected downtime — Planned (Phase 4, optional)

Automatic stop detection from Digital Shoestring sensing modules, over MQTT, is not built. Manual pause and resume remain the interruption. When a sensor message is added, it must open or close that same pause. A second interval for a stop the operator has already paused would count the stop twice. Kind "Downtime" reason codes stay records until then.

## 9. Scrap and Rework Configuration

### 9.1 Scrap and rework reason codes — Implemented

In the Django admin: **Reason codes**, kinds "Scrap" and "Rework". There is no separate configuration screen. An operator, supervisor or administrator records a disposition at `/api/v1/quality/` and on the operator screen's Quality tab. Scrap and rework scrap ask for a reason and a confirmation before they are saved. First-pass accepted and rework accepted do not require a reason. The example catalogue has no first-pass reason, so the screen does not ask for one. There is no correction workflow: a saved quality record cannot be edited or deleted.

A scrap or rework reason has a code, name, description, category, an active flag, an operator-selectable flag, and the dispositions it applies to (`applies_to`). Pause, downtime and suspend reasons leave that list empty. An optional parent can be set for a later hierarchy; recording does not use it. Operators only see reasons marked operator-selectable. Supervisors and administrators may use any active reason of the right kind.

The example site uses generic names, not a customer's codes: Damaged component, Assembly defect, Incorrect component, Failed inspection, Material defect, and Other. Categories in that example are Material, Assembly, Inspection and Other. Scrap reasons apply to first-pass scrap and rework scrap. Rework reasons apply to rework required.

| | |
|---|---|
| What it does | Lists why units are scrapped or need rework, and which disposition each reason may record. |
| Recommended default | A short generic list, including Other. |
| When to change it | When a new failure mode should be offered to operators. |
| Effect on production metrics | The quality summary groups disposition quantity by reason. It does not calculate OEE. |
| Risks if set wrongly | "Other" used for most entries makes the data useless. A reason pointed at the wrong disposition is refused when someone tries to use it. |
| Example | Scrap `DMG` "Damaged component", category Material. |

### 9.2 Quality definition for OEE — Implemented

| | |
|---|---|
| What it does | Chooses how the Quality part of OEE is calculated (rule R6). The engine definition is **`FPY_V1`**: first-pass good ÷ processed, using each job's quality policy version for the good count. **`GOOD_BY_DEFAULT_V1`** jobs contribute reported first-pass good (processed − scrap − successfully reworked). **`FPY_V1`** (explicit confirmation) jobs use recorded first-pass accepted; unclassified units are not good. Final yield is always shown alongside where quality is shown. |
| Recommended default | **Good by Default** for new jobs (§9.3). Explicit confirmation remains available for sites that require inspection-confirmed first-pass events. |
| When to change it | Select explicit confirmation on **Dashboard → Quality** when new jobs should wait for first-pass accepted records. Existing jobs keep the policy stamped at creation. |
| Effect on production metrics | Good by Default raises Quality on jobs that record output without separate first-pass confirmations. Mixed filters show each policy separately; they are not blended. |
| Risks if set wrongly | Comparing explicit and Good by Default jobs as one yield misstates quality; the policy version is printed beside the figures. |
| Example | Explicit: 10 processed, 8 first-pass accepted → Quality 80 %. Good by Default: 10 processed, 1 scrap, 1 successfully reworked → reported first-pass good 8 → Quality 80 %. |

### 9.3 Quality policy — Implemented

A supervisor or administrator chooses the policy for **jobs created from now**. The screen is **Dashboard**, then **Quality**, under "Policy for new jobs". The same choice is `POST /api/v1/quality/policy/` with `{"code": "EXPLICIT_CONFIRMATION"}` or `{"code": "GOOD_BY_DEFAULT"}`. The server sets the effective time. A client cannot backdate it. Django admin lists the rows and cannot add, edit, or delete them.

The installation began with explicit confirmation (`FPY_V1`, effective 1970-01-01 UTC). **Good by Default** (`GOOD_BY_DEFAULT_V1`) is now the default for jobs created after that policy was selected (migration and supervisor selection). Every job keeps the policy version stamped at creation. Selecting a policy inserts a new row with the server time. It does not change an existing job or recalculate recorded quality.

| | |
|---|---|
| What it does | Chooses how a new job's quality figures are read. Explicit confirmation waits for first-pass accepted, rework required, and the rework outcome. Good by Default treats recorded output as good unless scrap or successfully completed rework is reported, with inline **Record scrap** and **Record rework** on the operator Work tab. |
| Recommended default | **Good by Default** (`GOOD_BY_DEFAULT_V1`). Select explicit confirmation when inspection-confirmed first-pass events are required. |
| When to change it | When the site wants output to count as good without a separate first-pass accepted record. |
| Effect on production metrics | Good by Default reports first-pass good as processed minus scrap minus successfully reworked, and final good as processed minus scrap. The screen names the version. A filter that contains both policies shows each policy on its own and does not blend the yields. OEE is not calculated. |
| Risks if set wrongly | A job keeps the policy it was created under. Changing the selection does not correct an existing job. Comparing the two versions as if they were one yield misstates quality. |
| Example | 4 processed, 1 scrap, 1 successfully reworked, under Good by Default: reported first-pass good 2, reported final good 3. The stored first-pass accepted count stays 0. |

Good by Default does not add a provisionally accepted column. Record Rework on that policy means the unit is already reworked and accepted. The detailed rework lifecycle stays available on jobs stamped with explicit confirmation.

## 10. Staffing Configuration

**Implemented** for recording who was on a job, and for grouping a Target Learning observation as one operator or two or more. Rules R7 and R11. The operator screen shows the suggested shift, Start my shift, automatic join, handover, unattended production, and periods that need reconciliation. It does not edit an arrangement, and it does not show labour minutes. Operators do not edit the shift calendar. Building a job list for a day is job scheduling, and it is not this calendar.

An operator signs in, then confirms the shift the workstation calendar suggests. `GET /api/v1/participation/suggested-shift/?workstation=<id>` returns `ok` and the shift, or `missing`, `conflict`, or `none`. It does not invent a shift, and it does not return a planned-minute total. `POST /api/v1/participation/start/` with that shift id is START MY SHIFT. `POST /api/v1/participation/join/` and `POST /api/v1/participation/leave/` attach and detach the job. `POST /api/v1/participation/end/` is END MY SHIFT / HANDOVER: it stores the actual end, leaves the job unfinished, and does not change quantities, downtime, or quality. The next operator confirms their own shift and joins the same job. Signing in does not open an interval. Signing out does not close one, does not finish the job, and is not downtime.

`GET /api/v1/participation/coverage/?workstation=<id>` is `unattended` when production is running (`ACTIVE`) and no operator interval is open on that job. An interval the calendar cannot place inside the confirmed shift is `needs_reconciliation`. `GET /api/v1/participation/labour/?job=<id>` returns elapsed minutes and labour minutes for closed intervals. One operator's overlaps are counted once. Two operators for 30 minutes are 30 elapsed and 60 labour. Those minutes are not OEE Performance. `GET /api/v1/participation/attribution/?job=<id>` keeps each quantity's `occurred_at` and flags `uncertain_shift_attribution` when the shift is unresolved. A supervisor cannot yet add an attribution event. The coverage and attribution calls remain available to operators, supervisors and administrators. The labour totals read is available to supervisors, administrators and reporting users, not operator-only users.

| Setting | What it does | Recommended default | When to change | Effect on metrics | Risk if wrong | Example |
|---|---|---|---|---|---|---|
| Record operator participation | Stores who was on a job from one actual time to another | On, once the operator confirms START MY SHIFT | Do not turn the calendar into a guess when it is missing or in conflict | Labour minutes are available. OEE Performance is not calculated from them | Treating login, or every command, as labour counts the wrong time | Example Site, two operators, 10:00–10:30: 30 minutes elapsed, 60 minutes labour |
| Staffing-aware learning | Learn separate targets for different team sizes | **On** | Off only where team size truly makes no difference | Targets match the team actually present | Off where it matters: one target that is wrong for everyone | **Planned.** Not built |
| Staffing arrangements | Group team sizes that work alike | "1 operator", "2 or more operators" | When, for example, 2 and 3 people work at the same speed | Fewer, faster-learning targets | Grouping unlike team sizes blurs targets | "1", "2–3", "4+". **Planned.** Not built |

OEE Performance uses the job's working time, never total labour minutes. Labour is reported separately. Availability and OEE are not calculated from participation.

## 11. Target Learning Configuration

**Implemented** for capture, flags, proposals, and the operator progress bar (rule R9). The operator job screen shows **Learning mode** and valid observations out of **`LEARNING_MIN_OBSERVATIONS`** (default **10**) while no approved standard applies to that job's article (product, operation, assembly area, staffing). A running job can mark rework time; that marker adds no processed quantity and does not change quality counts. Supervisors accept or reject flagged timings on **Dashboard → Target Learning**; rejected flags stay stored.

| Option | What it does | Recommended default | When to change | Effect on metrics | Risk if wrong | Example |
|---|---|---|---|---|---|---|
| `LEARNING_MIN_OBSERVATIONS` | Valid observations required before a **first** standard can activate | **10** | Stable processes may need more before trusting a median | Until v1 exists, Performance and ETA at standard stay in Learning | Too low: a noisy median becomes the standard | 10 valid batch or unit observations |
| `LEARNING_STATISTIC` | How the proposed cycle time is calculated | **median** | Very stable lines may use **mean** | Affects the proposed milliseconds | Mean is sensitive to outliers even when flagged | median of last valid observations |
| Outlier detection | Flags unusually fast or slow timings (MAD bands) | On (`LEARNING_OUTLIER_METHOD=mad`) | Adjust `LEARNING_OUTLIER_K` if needed | Flagged timings are excluded from the proposal until accepted | Too tight: many timings wait for review | – |
| Exclude rework time | Leaves marked rework out of learned duration | On | – | Targets reflect normal work | – | – |
| Who may review flags | Accept or reject flagged timings | Supervisors | – | – | – | – |

Flagged timings are never deleted automatically. A batch counts as one observation, however many units it contains.

## 12. Standard Approval

**Implemented** for v1 auto-activation and manual recalibration (rules R10 and R15). When **10** valid observations exist for an article with **no** approved standard yet, the system creates **version 1** with policy **`AUTO`** (no supervisor click). That version's **`effective_from`** is backdated to the earliest relevant production on open jobs for that product and operation so quantities already recorded on the same job can resolve Performance and True OEE. **Later** proposals (recalibration) stay **manual**: a supervisor approves or rejects at **Dashboard → Target Learning**. The rolling observed time never overwrites an approved version. Family and operation fallbacks (§5.2, R15 amendment) are not enabled unless approved separately.

| Option | What it does | Recommended default | When to change | Effect on metrics | Risk if wrong | Example |
|---|---|---|---|---|---|---|
| First standard (v1) | Becomes official after enough valid observations | **Auto** (`AUTO` on version 1) | Only by changing product behaviour in code; env `LEARNING_APPROVAL_POLICY` must stay `MANUAL` for recalibration paths | Performance and ETA at standard use the approved milliseconds | Approving a bad v1 manually before review is still possible if a proposal was wrong | 10 valid observations → v1 at 95 s/unit |
| Recalibration (v2+) | New proposed cycle time after more production | **Manual** supervisor approval | When the process genuinely changes | OEE for past periods keeps the version effective then | Approving without reviewing flags skews Performance | Supervisor approves 88 s/unit as v2 |
| Fallback levels | Where to look when no product-specific standard exists | Not enabled (Learning mode) | After R15 amendment approval (§5.2) | More jobs would get Performance from a fallback | Wrong fallback hides that the product was never measured | – |

Approved targets are versioned. Approving a new version never changes historical OEE that already cited an older version.

## 13. OEE Calculation Rules

**Implemented** in `engines/oee.py`, on the operator job screen, on the supervisor Home, and in the export ([16](16-power-bi.md)). Definitions are fixed and documented so that those reads agree (safeguards F and H in [07](07-manufacturing-requirements.md#2-additional-data-safeguards-ah)):

- **Planned Production Time** = scheduled shift time minus scheduled breaks and agreed planned stops.
- **Availability** = time actually producing ÷ Planned Production Time.
- **Performance** = (approved standard time × units processed) ÷ time actually producing. It is blank when there is no approved target (no guessing).
- **Quality** = First Pass Yield definition `FPY_V1`, using each job's policy for the good count (§9.2).
- **OEE** = Availability × Performance × Quality.

Results affected by unresolved system outages are marked **provisional** (rule R13). There are no settings here other than those in §§7–12.

## 14. Power BI Integration

**Implemented.** Power BI uses the versioned extract in [16](16-power-bi.md). The OEE definition is `OEE_V1` from `engines/oee`, the same read as Home. A supervisor downloads the current filter as CSV, or an administrator runs `manage.py export` for a USB copy.

| | |
|---|---|
| What it does | Hands the Home total, the trend slices, and the event history to a spreadsheet or to Power BI. |
| Recommended default | Leave `DB_REPORTING_PASSWORD` empty. Download from Home while signed in as a supervisor. |
| When to change it | Run `manage.py export --dataset events --since <watermark>` when a tool upserts events by id. After a restore, reload with no `--since`. |
| Effect on metrics | None. The file copies the engine result. It does not store a second OEE figure. |
| Risks if set wrongly | Publishing port 5432, or building an OEE measure from raw minutes, gives a figure the screen will not match. A blank cell is a missing input. Filling it with 0 changes the result. Adding event quantities to the Home total counts output twice. |
| Example | Example Site, period Today. The CSV row `row_role=total` shows the same `OEE_V1` numerator and denominator as the Home total for that filter. |

The reporting database account can read production tables and cannot insert, update, or delete. The application works with that account unused. The database port stays closed.

## 15. Backup and Restore

**Implemented.** Details and background: [docs/10 §4](10-phase-2-1-security.md#4-database-backups).

### 15.1 Making backups

```sh
scripts/backup.sh /mnt/oee-backups --keep 14
```

| Option | What it does | Recommended default | When to change | Effect on metrics | Risk if wrong | Example |
|---|---|---|---|---|---|---|
| Destination folder | Where backup files go | `./backups` if not given | Always point it at a USB drive or network share, **not the Pi's SD card** | None | Backups on the SD card are lost when the card fails | `/mnt/oee-backups` |
| `--keep N` | Keeps only the newest N backups in that folder | Not set (keep all) | Set it for automatic backups so the drive does not fill | None | Too small: no older copy to go back to after a problem noticed late | `--keep 14` (two weeks of daily backups) |

### 15.2 Automatic daily backups

Copy and enable the timer described in [docs/10 §4.1](10-phase-2-1-security.md#41-recommended-automated-strategy). Edit the user, installation folder and backup folder in `deploy/systemd/shoestring-oee-backup.service` first. It will not write to the SD card if the backup drive is missing.

### 15.3 Checking backups

```sh
scripts/verify-backup.sh /mnt/oee-backups/shoestring-oee-20261209T023000Z.dump          # quick
scripts/verify-backup.sh /mnt/oee-backups/shoestring-oee-20261209T023000Z.dump --full   # test restore
```

The full check restores into a temporary database next to the live one and removes it afterwards; your live data is not touched. Do it weekly.

### 15.4 Restoring

```sh
scripts/restore.sh /mnt/oee-backups/shoestring-oee-20261209T023000Z.dump --yes
```

**Everything recorded after that backup is lost.** The system is unavailable for the minute or two this takes. Keep a copy of `.env` with your backups (somewhere private): a new machine needs it to restore.

## 16. Troubleshooting

**Implemented.** Useful commands: `docker compose ps -a` (status), `docker compose logs <service>` (messages from `db`, `db-init`, `migrate`, `backend` or `frontend`).

| Symptom | Likely cause | Fix |
|---|---|---|
| `docker compose up` says `required variable DB_APP_PASSWORD is missing` | Upgraded without updating `.env` | `scripts/generate-env.sh --upgrade`, then start again |
| `db-init` exits with "password authentication failed" | `POSTGRES_PASSWORD` in `.env` differs from the one the database was created with | Put the original value back in `.env` (from your private copy). Also check that no `POSTGRES_PASSWORD` is set in the terminal environment, which overrides `.env` |
| Backend keeps restarting, log says "Refusing to serve: database role … is a superuser" | The backend is configured with the administrator account | Do not point `DB_APP_USER` at the administrator account; keep the defaults |
| Browser shows "Bad Request (400)" | The name typed is not in `DJANGO_ALLOWED_HOSTS` | Add it (§2.3) and run `docker compose up -d` |
| Sign-in fails with "403 Forbidden" | Address not trusted (proxy or non-standard port) | Add the full address to `DJANGO_CSRF_TRUSTED_ORIGINS` (§2.3) |
| Tablets cannot reach the system | `HTTP_BIND=127.0.0.1` or a firewall | Set `HTTP_BIND=0.0.0.0`, add the host name, check the firewall |
| HTTPS: `frontend` restarts, log mentions `tls.key` | Key missing or not readable | Check `certs/tls.crt` and `certs/tls.key` exist; `sudo chown 101:101 certs/tls.key` |
| Browser warns the certificate is not trusted | Devices do not trust the issuing CA, or the name does not match | Install your site CA on the devices, or use a certificate for the exact name |
| Backup says "pg_restore cannot read the dump" | Disk full or interrupted | Free space on the backup drive and run it again |
| Restore refuses with "Checksum mismatch" | The backup file is damaged | Use an older backup; check the drive |
| Automatic backup did not run | Backup drive not mounted, or timer not enabled | `systemctl list-timers`, `journalctl -u shoestring-oee-backup.service` |

---

## Appendix A: Example configurations

Synthetic examples. Settings marked *(planned)* cannot be configured yet.

### A. Manual single-unit assembly

A small cell building control boxes one at a time, two shared tablets, optional USB scanner, one day shift.

| Area | Setting |
|---|---|
| Installation | `HTTP_BIND=0.0.0.0`, `DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,oee-pi.local`, HTTPS with an IT-issued certificate |
| Site organisation | Department `ASSY`, area `ASSY-1`, workstations `TAB-1`, `TAB-2` linked to `ASSY-1` |
| Products | Family `CTRL` (family equivalence off), products `CTRL-S`, `CTRL-L`; operation `OP20` "Final assembly" |
| Jobs | Operators scan item to create (qty 1); job number scan selects then **Start** |
| Calendar | Mon–Fri 07:30–16:00 via API or Django admin; breaks 10:00–10:15 and 12:30–13:00 |
| Downtime reasons | `MAT` operator-selectable unplanned; `MTG` planned non-production, not operator-selectable |
| Quality | Good by Default for new jobs; scrap on Work tab |
| Learning | v1 auto at 10 observations; recalibration manual |
| Backups | Daily timer, USB drive, `--keep 14` |

### B. Batch manufacturing

Batches of 50–500 sleeves, two shifts, travellers with barcodes, counts entered as running totals.

| Area | Setting |
|---|---|
| Cells and stations | Areas `PRESS-1`, `PACK-1`; one PC per area with USB scanner; operators create batch jobs with quantity pad |
| Jobs | Quantity mode batch; planned quantity from scan or order |
| Quantity entry | **Add units** and **Total so far**; confirm when above plan |
| Calendar | 06:00–14:00 and 14:00–22:00, Mon–Fri |
| Scrap and rework reasons | Scrap `DMG`, `MAT`; rework `ASM` on Work tab |
| Quality | Good by Default; OEE Quality uses `FPY_V1` definition with reported first-pass good |
| Orders | Supervisor maintains `ORD-500` on `/admin/orders`; jobs allocate to the order |
| Backups | Daily to a NAS share, `--keep 30`, monthly copy kept for a year |

### C. Automated production with sensors

A semi-automatic machine with a Digital Shoestring sensing module detecting stops; one operator loads and unloads.

| Area | Setting |
|---|---|
| Cells and stations | Cell `AUTO-1`; station `AUTO-1-HMI` |
| Downtime *(planned)* | Sensor detection on for `AUTO-1`; operator must give a reason for sensor-detected stops; overlapping operator and sensor stops count once |
| Workstation | One active job at a time (fixed); operators switch between jobs |
| Learning *(planned)* | Outlier detection on; rework time excluded |
| Security | HTTPS on; the sensing module will connect with its own credentials when MQTT is introduced |

## Appendix B: Recommended defaults at a glance

| Setting | Default | Status |
|---|---|---|
| `HTTP_BIND` / `HTTP_PORT` | `127.0.0.1` / `8080` | Implemented |
| HTTPS | Off; recommended for any networked use | Implemented (optional) |
| `TLS_HSTS_MAX_AGE` | `0`, raise after HTTPS proves reliable | Implemented |
| Reporting database account | Disabled | Implemented |
| Backups | Daily, off the SD card, `--keep 14`, weekly `--full` check | Implemented (timer optional) |
| Operator job creation | `operator,supervisor,administrator` in `JOB_CREATION_ROLES` | Implemented |
| Scan job number | Select job; **Start** begins (scan-to-start only for item/order create) | Implemented |
| Active jobs per workstation | 1 (fixed; parallel production not scheduled) | Implemented |
| Operator-selectable pause reasons | Off per reason until approved in Django admin | Implemented |
| Operator-coded unplanned downtime | Counts against Availability when `OPERATOR_RECORDED` | Implemented |
| Quantity entry | Both methods; "add units" first on operator screen | Implemented |
| Planned-quantity revisions | Supervisors and administrators (API and `/admin/orders`) | Implemented |
| Quality policy for new jobs | Good by Default (`GOOD_BY_DEFAULT_V1`); explicit (`FPY_V1`) available | Implemented |
| Target Learning v1 | Auto at 10 valid observations (`AUTO`) | Implemented |
| Target Learning recalibration | Manual supervisor approval | Implemented |
| Family-level fallback | Off per family until marked equivalent | Planned (R15 amendment) |
| OEE Quality definition | `FPY_V1` with per-job policy good counts | Implemented |
| Product unit cost and selling price | Blank in admin; optional import columns | Implemented |
| Site and workstation labour cost per hour | Blank. A workstation rate overrides the site rate | Implemented |
| Site organisation UI | `/admin/setup` | Implemented |
| Shift calendar React admin | API and Django admin only | Planned |

## Pull-flow production cells

Pull flow is opt-in. Existing standalone workstations, shift-calendar assignments,
and Manning Board plans keep working unchanged. The existing **Assembly area**
stays the parent used by the shift calendar and Manning Board.

1. In **Administration → Site organisation → Production cells**, choose
   **Add production cell**, select its assembly area and set **Flow mode** to
   **Pull flow**.
2. On the cell, use **Add workstation** to build its route. The workstation
   inherits the cell, area and site and is added as the next step. Reorder steps
   before production begins; the final workstation is selected automatically as
   the only output station. Once the cell has production history, the route is
   protected to preserve WIP and historical reporting. Set up a new cell for a
   materially different route instead of rewriting the old one. To move an unused
   workstation between cells, use **Remove from cell** and then **Assign existing
   workstation** on the destination cell. Removing it keeps the workstation record.
3. As a supervisor or administrator, scan an item on step 1's **Cell Schedule**.
   Enter a planned quantity and pick the operation if there is no unambiguous
   default. To create a named order or change its priority, use
   `POST /api/v1/cells/<cell>/schedule/` or
   `PATCH /api/v1/cells/<cell>/schedule/<order>/`. The schedule's **Delete**
   action cancels an unstarted order rather than deleting history. Quantities
   can only be revised before the first pull. The existing CSV importer remains
   for standalone jobs, not pull schedules.
4. Start or claim your shift. At step 1, **Pull & Start** opens the order for
   work. At step 2 onward, **Work on WIP** becomes available as soon as the
   previous step releases good units. No rescanning. In **Live Cockpit**, the
   workstation badge shows your cell and step. The flow strip shows units waiting
   between steps, and the job's count shows only its own available upstream WIP
   (or its remaining scheduled units at step 1).
   When rotating people, choose **Start my shift** at the new workstation with
   the same login. The app closes your previous participation, leaves its
   production job running and joins the new station's active job if there is one.
   Use **End my shift / Handover** when leaving without moving to another station.
   To work on another item at the same workstation, suspend the current job first.
   A suspended step with no units left can be reopened to close once its upstream
   step is complete.

**Making up a shortage:** If the order is still short after a workstation was
completed, start or claim your shift at step 1 and select **Make up shortage**
on the original order in **Jobs & Schedule**. Record the missing piece, then
pull it at each downstream workstation as it becomes available. A completed
step starts a new session on the original job; earlier sessions and their
counts remain in history. Confirm the gross count if adding a replacement
takes it above plan. The order quantity does not change, and the order leaves
the queue after the final step is complete with the required good output.

### Operator: cell overview and workstation benches

Use **Switch** to choose a production cell by assembly area. A cell with one
active workstation opens the existing workstation cockpit directly. Standalone
workstations are still listed under their assembly area. A multi-workstation
cell opens its overview, where the flow strip shows each step, who is clocked in,
and how many units are waiting between steps.

- Tap a workstation to open its **Bench**. Use the bench navigation to return
  to the cell overview or move to a sibling workstation. Looking at a bench
  doesn't clock you in; choose **Start my shift** when you start working there.
- On a dedicated workstation screen, pin the bench so opening Operator on
  that browser returns to it. A direct overview or bench link takes precedence
  over the saved pin. The pin is local to the browser, not to your user account.
- Review good output, pace, hourly output, and the loss breakdown on the cell
  overview. Shift loss totals include upstream workstations; overlapping
  downtime across stations is workstation time, not elapsed cell downtime.
  The shift timeline shows each workstation on a common time axis. Its
  timestamps use the site's time zone.
- **Cell chat** lives on the overview for multi-workstation cells. Post a
  message or attach a photo without choosing a workstation. Older workstation
  messages and production events retain their station labels. Single-station
  cells and standalone workstations keep their original cockpit chat.

**What the counts mean.** Available WIP is upstream accepted output minus units
already processed at the current step. Processed units with quality still pending
reserve upstream units but do not release new WIP. Under explicit quality
confirmation, accept the good units to release them. Under good-by-default,
processed units are released unless recorded as scrap or open rework. A late
disposition cannot retract units the next step already processed; record defects
before downstream work whenever possible.

At a downstream station, choose **Complete step** to stop the workstation
session. If further WIP can still arrive, the step stays available to pull again
with its existing counts. Time between sessions is not recorded as run time
for that step. When the step reaches the planned quantity, it can finish
without waiting for an upstream Complete click. If upstream has definitively
finished below plan, the step can finish after processing every released unit.
Resolve unclassified output and pending rework before finishing a step
permanently. The final workstation's completion is what closes the order
on the cell schedule.

**Targets and OEE.** Each pull workstation learns its own standard for the
product and operation, regardless of crew size. Other stations running in the
same cell do not invalidate its observations. Cell, area, department and site
finished output count only the last step; cell quality includes scrap from all
steps. Cell Availability uses the exit workstation's clock, while Cell
Performance uses the slowest approved step as the cycle-time target. Total
work content is the sum of those step standards, not the capacity target.
If a step has no target, Cell Performance is withheld. With mixed products,
timings are listed per product and operation rather than as one blended value.
