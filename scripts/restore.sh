#!/bin/sh
# Replace the database with the contents of a dump made by scripts/backup.sh.
#
#   scripts/restore.sh backups/shoestring-oee-YYYYMMDDTHHMMSSZ.dump --yes
#
# All data written since the backup is lost. Afterwards every event is re-stamped
# and the reporting watermark epoch rotates, so reporting consumers reload in full.
set -eu

cd "$(dirname "$0")/.."

if [ $# -ne 2 ] || [ "$2" != "--yes" ]; then
    echo "Usage: $0 <backup.dump> --yes   (destroys the current database)" >&2
    exit 2
fi
dump="$1"
[ -f "$dump" ] || { echo "No such file: $dump" >&2; exit 1; }

echo "Stopping application containers..."
docker compose stop frontend backend

echo "Recreating database..."
docker compose exec -T db sh -c '
    psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres \
        -c "DROP DATABASE IF EXISTS \"$POSTGRES_DB\" WITH (FORCE)" \
        -c "CREATE DATABASE \"$POSTGRES_DB\" OWNER \"$POSTGRES_USER\""'

echo "Restoring $dump..."
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --exit-on-error' < "$dump"

echo "Applying migrations and re-stamping events..."
docker compose run --rm --no-deps backend python manage.py migrate --noinput
docker compose run --rm --no-deps backend python manage.py restamp_event_txids

echo "Starting application..."
docker compose up -d --wait
echo "Restore complete."
