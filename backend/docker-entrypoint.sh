#!/bin/sh
set -eu

if [ "${1:-}" = "gunicorn" ]; then
    if [ "${DJANGO_MIGRATE_ON_START:-true}" = "true" ]; then
        python manage.py migrate --noinput
    fi
    exec gunicorn shoestring_oee.wsgi:application \
        --bind 0.0.0.0:8000 \
        --workers "${GUNICORN_WORKERS:-2}" \
        --threads "${GUNICORN_THREADS:-4}" \
        --worker-class gthread \
        --timeout "${GUNICORN_TIMEOUT:-30}" \
        --access-logfile - \
        --forwarded-allow-ips "*"
fi

exec "$@"
