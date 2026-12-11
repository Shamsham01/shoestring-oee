# Shoestring OEE

Open-source production tracking and OEE (Overall Equipment Effectiveness) for
small manufacturers, designed for a Raspberry Pi (64-bit) on the factory network
and for the [Digital Shoestring](https://www.digitalshoestring.net/) ecosystem.

> **Status.** Production tracking, shift calendars, Target Learning, OEE, and the
> supervisor Home are in place. A supervisor downloads the current Home filter as CSV.
> Power BI uses that same extract ([docs/16](docs/16-power-bi.md)). The database port
> is not published. MQTT and Grafana are not in this Compose file. The requirements
> baseline remains [docs/07](docs/07-manufacturing-requirements.md).

## What is here

| Part | Technology |
|---|---|
| Backend | Django 5.2 LTS + Django REST Framework, one modular service (`backend/`) |
| Database | PostgreSQL 17, the only authoritative store |
| Frontend | React 19 single-page app served by nginx (`frontend/`) |
| Deployment | Docker Compose: `db`, `backend`, `frontend`, plus two one-shot setup containers (`db-init` creates the database roles, `migrate` applies migrations) |

The API is versioned under `/api/v1/` and documented at `/api/v1/docs/` (log in first).

## Quick start

Requirements: Docker Engine with the Compose plugin, on 64-bit Linux (amd64 or arm64).

```sh
scripts/generate-env.sh              # creates .env with random secrets
docker compose up -d --build --wait  # builds and starts the stack

# create the first administrator (prompts for a password)
docker compose exec backend python manage.py create_user admin --role administrator

# optional: load the fictional "Example Site" master data
docker compose exec backend python manage.py load_example_site
```

Open <http://localhost:8080>. To serve tablets on the local network, set
`HTTP_BIND=0.0.0.0` and add the machine's host name or address to
`DJANGO_ALLOWED_HOSTS` in `.env`, then run `docker compose up -d`.

Stop with `docker compose down` (data is kept in the `pgdata` volume).
`docker compose down -v` **deletes all data**.

Upgrading an existing installation: run `scripts/generate-env.sh --upgrade` (adds
any new settings to `.env`), then `docker compose up -d --build --force-recreate --wait`.
`--force-recreate` makes the one-shot `migrate` container run the new image;
the database volume is kept.

HTTPS: optional, with a certificate you provide; see
[docs/10 §3](docs/10-phase-2-1-security.md#3-tls-and-https).

A supervisor can download the current Home filter as CSV. The same read is
`manage.py export` for a USB copy. Power BI uses that file and the OEE definition
already on the screen. See [docs/16](docs/16-power-bi.md).

Backups: `scripts/backup.sh [DEST] [--keep N]` writes a checksummed dump,
`scripts/verify-backup.sh <file> [--full]` checks it, and
`scripts/restore.sh <file> --yes` restores one. Keep backups off the Pi's SD card.
See [docs/10 §4](docs/10-phase-2-1-security.md#4-database-backups).

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) and
[docs/06-phase-2-implementation.md](docs/06-phase-2-implementation.md).

## Documentation

1. [Repository audit](docs/01-repository-audit.md)
2. [Architecture](docs/02-proposed-architecture.md)
3. [Roadmap](docs/03-development-roadmap.md)
4. [Data architecture](docs/04-data-architecture.md)
5. [Open-source strategy](docs/05-open-source-strategy.md)
6. [Phase 2 implementation](docs/06-phase-2-implementation.md)
7. [Manufacturing requirements baseline](docs/07-manufacturing-requirements.md)
8. [Administrator configuration guide](docs/08-admin-configuration-guide.md)
9. [Phase 3 design](docs/09-phase-3-design.md)
10. [Phase 2.1 security hardening](docs/10-phase-2-1-security.md)
11. [Phase 3a implementation plan](docs/11-phase-3a-implementation-plan.md) (approved; in progress)
12. [Phase 3a implementation report](docs/12-phase-3a-implementation.md)
13. [Operator guide](docs/13-operator-guide.md)
14. [Phase 3c pilot readiness](docs/14-phase-3c-pilot.md)
15. [Remaining development roadmap](docs/15-remaining-development-roadmap.md) (planning)
16. [Reporting extract and Power BI](docs/16-power-bi.md)

## Licence

GPL-3.0-only (provisional). See [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md).
This is a community project and not an official Digital Shoestring product.
