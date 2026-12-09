# Shoestring OEE

Open-source production tracking and OEE (Overall Equipment Effectiveness) for
small manufacturers, designed for a Raspberry Pi (64-bit) on the factory network
and for the [Digital Shoestring](https://www.digitalshoestring.net/) ecosystem.

> **Status: foundation build (Phase 2).** The platform runs (database, API,
> authentication, app shell), but production tracking screens, downtime, quality
> and OEE features are not implemented yet. See [docs/03](docs/03-development-roadmap.md).

## What is here

| Part | Technology |
|---|---|
| Backend | Django 5.2 LTS + Django REST Framework, one modular service (`backend/`) |
| Database | PostgreSQL 17, the only authoritative store |
| Frontend | React 19 single-page app served by nginx (`frontend/`) |
| Deployment | Docker Compose: `db`, `backend`, `frontend` |

The API is versioned under `/api/v1/` and documented at `/api/v1/docs/` (log in first).

## Quick start

Requirements: Docker Engine with the Compose plugin, on 64-bit Linux (amd64 or arm64).

```sh
scripts/generate-env.sh              # creates .env with random secrets
docker compose up -d --build --wait  # builds and starts all three services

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

Backups: `scripts/backup.sh` writes a dump to `backups/`, and
`scripts/restore.sh <file> --yes` restores one. See
[docs/06](docs/06-phase-2-implementation.md#backup-and-restore).

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md) and
[docs/06-phase-2-implementation.md](docs/06-phase-2-implementation.md).

## Documentation

1. [Repository audit](docs/01-repository-audit.md)
2. [Architecture](docs/02-proposed-architecture.md)
3. [Roadmap](docs/03-development-roadmap.md)
4. [Data architecture](docs/04-data-architecture.md)
5. [Open-source strategy](docs/05-open-source-strategy.md)
6. [Phase 2 implementation](docs/06-phase-2-implementation.md)

## Licence

GPL-3.0-only (provisional). See [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md).
This is a community project and not an official Digital Shoestring product.
