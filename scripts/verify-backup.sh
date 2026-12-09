#!/bin/sh
# Check that a backup made by scripts/backup.sh is intact and restorable.
#
#   scripts/verify-backup.sh backups/shoestring-oee-YYYYMMDDTHHMMSSZ.dump [--full]
#
# Always: verifies the SHA-256 checksum (when the .sha256 file is present) and
# that pg_restore can read the archive's table of contents.
# --full: also restores it into a temporary scratch database next to the live
# one, reports row counts, confirms the append-only event trigger exists, then
# drops the scratch database. The live database is never touched.
set -eu

cd "$(dirname "$0")/.."
[ $# -ge 1 ] || { echo "Usage: $0 <backup.dump> [--full]" >&2; exit 2; }
dump="$1"
[ -f "$dump" ] || { echo "No such file: $dump" >&2; exit 1; }

if [ -f "$dump.sha256" ]; then
    (cd "$(dirname "$dump")" && sha256sum --quiet -c "$(basename "$dump").sha256")
    echo "OK    checksum matches"
else
    echo "WARN  no checksum file ($dump.sha256); skipping checksum"
fi

entries=$(docker compose exec -T db pg_restore --list < "$dump" | grep -c ' TABLE DATA ' || true)
[ "$entries" -gt 0 ] || { echo "FAIL  archive lists no table data" >&2; exit 1; }
echo "OK    archive readable ($entries tables with data)"

[ "${2:-}" = "--full" ] || exit 0

scratch_sql() { docker compose exec -T db sh -c "psql -X -q -v ON_ERROR_STOP=1 -U \"\$POSTGRES_USER\" $*"; }
scratch="shoestring_oee_verify_$$"
trap 'scratch_sql "-d postgres -c \"DROP DATABASE IF EXISTS $scratch WITH (FORCE)\"" >/dev/null 2>&1 || true' EXIT
scratch_sql "-d postgres -c \"CREATE DATABASE $scratch\""
docker compose exec -T db sh -c "pg_restore -U \"\$POSTGRES_USER\" -d $scratch --no-owner --no-privileges --exit-on-error" < "$dump"
counts=$(scratch_sql "-d $scratch -At -c \"SELECT (SELECT count(*) FROM events_productionevent) || ' events, ' || (SELECT count(*) FROM jobs_productionjob) || ' jobs, ' || (SELECT count(*) FROM auth_user) || ' users, ' || (SELECT count(*) FROM pg_trigger WHERE tgname LIKE 'production_event_guard%') || ' guard triggers'\"")
echo "OK    full restore into scratch database: $counts"
case "$counts" in
    *" 2 guard triggers") ;;
    *) echo "FAIL  append-only event triggers missing after restore" >&2; exit 1 ;;
esac
