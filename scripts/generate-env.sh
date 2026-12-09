#!/bin/sh
# Create .env from .env.example with freshly generated secrets.
#
#   scripts/generate-env.sh            # new install: refuses to overwrite an existing .env
#   scripts/generate-env.sh --upgrade  # existing install: add missing settings and secrets,
#                                      # never changing a value that is already set
set -eu

cd "$(dirname "$0")/.."

SECRETS="DJANGO_SECRET_KEY POSTGRES_PASSWORD DB_MIGRATOR_PASSWORD DB_APP_PASSWORD"

random() {
    # 48 random bytes, URL-safe base64, no padding.
    head -c 48 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n'
}

is_secret() {
    case " $SECRETS " in *" $1 "*) return 0 ;; esac
    return 1
}

umask 077

if [ "${1:-}" = "--upgrade" ]; then
    [ -e .env ] || { echo "No .env to upgrade; run without --upgrade." >&2; exit 1; }
    added=""
    while IFS= read -r line; do
        case "$line" in ''|'#'*) continue ;; esac
        key="${line%%=*}"
        if ! grep -q "^${key}=" .env; then
            if is_secret "$key"; then
                printf '%s=%s\n' "$key" "$(random)" >> .env
            else
                printf '%s\n' "$line" >> .env
            fi
            added="$added $key"
        elif is_secret "$key" && grep -q "^${key}=$" .env; then
            echo "$key is empty in .env; set it (or delete the line and re-run)." >&2
            exit 1
        fi
    done < .env.example
    echo "Added to .env:${added:- nothing (already up to date)}"
    exit 0
fi

if [ -e .env ]; then
    echo ".env already exists; not overwriting it (use --upgrade to add missing values)." >&2
    exit 1
fi

cp .env.example .env.partial
for key in $SECRETS; do
    sed -i "s|^${key}=.*|${key}=$(random)|" .env.partial
done
mv .env.partial .env

echo "Wrote .env with new secrets (mode 600). Review DJANGO_ALLOWED_HOSTS and HTTP_BIND."
