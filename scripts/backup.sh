#!/bin/sh
# Write a compressed PostgreSQL dump to ./backups (or the directory given as $1).
# Safe while the application is running: pg_dump takes a consistent snapshot.
set -eu

cd "$(dirname "$0")/.."
dest="${1:-backups}"
mkdir -p "$dest"
umask 077

file="$dest/shoestring-oee-$(date -u +%Y%m%dT%H%M%SZ).dump"
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom' > "$file.partial"
mv "$file.partial" "$file"
echo "Backup written to $file"
