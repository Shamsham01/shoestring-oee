#!/bin/sh
# Replace the database with the contents of a dump made by scripts/backup.sh.
#
#   scripts/restore.sh backups/shoestring-oee-YYYYMMDDTHHMMSSZ.dump --yes
#
# All data written since the backup is lost. Objects are restored as the
# migrator role, role grants are re-applied, and every event is re-stamped so the
# reporting watermark epoch rotates and reporting consumers reload in full.
# Works with dumps from Phase 2 (owned by the bootstrap superuser) as well.
set -eu

cd "$(dirname "$0")/.."

if [ $# -ne 2 ] || [ "$2" != "--yes" ]; then
    echo "Usage: $0 <backup.dump> --yes   (destroys the current database)" >&2
    exit 2
fi
dump="$1"
[ -f "$dump" ] || { echo "No such file: $dump" >&2; exit 1; }
if [ -f "$dump.sha256" ]; then
    (cd "$(dirname "$dump")" && sha256sum --quiet -c "$(basename "$dump").sha256") \
        || { echo "Checksum mismatch for $dump; refusing to restore." >&2; exit 1; }
fi

echo "Stopping application containers..."
docker compose stop frontend backend alerts

echo "Recreating database..."
docker compose exec -T db sh -c '
    psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres \
        -c "DROP DATABASE IF EXISTS \"$POSTGRES_DB\" WITH (FORCE)" \
        -c "CREATE DATABASE \"$POSTGRES_DB\""'
docker compose run --rm --no-deps db-init

echo "Restoring $dump..."
# The db-init container already holds the role names and bootstrap credentials.
docker compose run --rm --no-deps -T --entrypoint sh db-init -c \
    'PGPASSWORD="$POSTGRES_PASSWORD" pg_restore -h "$PGHOST" -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
        --role="$DB_MIGRATOR_USER" --no-owner --no-privileges --exit-on-error' < "$dump"

echo "Applying migrations, grants and re-stamping events..."
docker compose run --rm --no-deps migrate
docker compose run --rm --no-deps migrate python manage.py restamp_event_txids

echo "Starting application..."
docker compose up -d --wait
echo "Restore complete."
