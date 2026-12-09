#!/bin/sh
# Create .env from .env.example with freshly generated secrets.
# Refuses to overwrite an existing .env (that would orphan the database password).
set -eu

cd "$(dirname "$0")/.."

if [ -e .env ]; then
    echo ".env already exists; not overwriting it." >&2
    exit 1
fi

random() {
    # 48 random bytes, URL-safe base64, no padding.
    head -c 48 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n'
}

umask 077
sed -e "s|^DJANGO_SECRET_KEY=.*|DJANGO_SECRET_KEY=$(random)|" \
    -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(random)|" \
    .env.example > .env

echo "Wrote .env with new secrets (mode 600). Review DJANGO_ALLOWED_HOSTS and HTTP_BIND."
