#!/bin/sh
# Write a compressed PostgreSQL dump plus a SHA-256 checksum file.
#
#   scripts/backup.sh [DEST] [--keep N]
#
# DEST defaults to ./backups. Point it at storage that is NOT the Raspberry Pi's
# SD card (USB drive, NAS mount) so a card failure does not take the backups too.
# --keep N (or BACKUP_KEEP=N) deletes all but the newest N dumps in DEST after a
# successful backup; without it nothing is ever deleted.
#
# Safe while the application is running: pg_dump takes a consistent snapshot.
# Suitable for cron or the systemd timer in deploy/systemd/ (see docs/10).
set -eu

cd "$(dirname "$0")/.."
dest=backups
keep="${BACKUP_KEEP:-}"
while [ $# -gt 0 ]; do
    case "$1" in
        --keep) keep="${2:?--keep needs a number}"; shift 2 ;;
        -*) echo "Unknown option $1" >&2; exit 2 ;;
        *) dest="$1"; shift ;;
    esac
done
case "$keep" in ''|*[!0-9]*|0) [ -z "$keep" ] || { echo "--keep must be a positive number" >&2; exit 2; } ;; esac

mkdir -p "$dest"
umask 077

name="shoestring-oee-$(date -u +%Y%m%dT%H%M%SZ).dump"
file="$dest/$name"
trap 'rm -f "$file.partial"' EXIT
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom' > "$file.partial"

# A dump that pg_restore cannot list is unusable; fail now rather than at restore time.
if ! docker compose exec -T db pg_restore --list < "$file.partial" > /dev/null; then
    echo "Backup FAILED: pg_restore cannot read the dump" >&2
    exit 1
fi
mv "$file.partial" "$file"
(cd "$dest" && sha256sum "$name" > "$name.sha256")
echo "Backup written to $file ($(wc -c < "$file") bytes, checksum in $name.sha256)"

if [ -n "$keep" ]; then
    # Timestamped names sort chronologically; keep the newest $keep.
    ls -1 "$dest" | grep -E '^shoestring-oee-[0-9]{8}T[0-9]{6}Z\.dump$' | sort -r | tail -n +"$((keep + 1))" |
        while IFS= read -r old; do
            rm -f "$dest/$old" "$dest/$old.sha256"
            echo "Removed old backup $old"
        done
fi
