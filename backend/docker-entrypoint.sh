#!/bin/sh
set -eu

case "${1:-}" in
    migrate)
        # One-shot: connects as the migrator (table owner), never as the runtime role.
        python manage.py migrate --noinput
        python manage.py apply_db_privileges
        exit 0
        ;;
    gunicorn)
        if [ "${DJANGO_ALLOW_PRIVILEGED_DB_ROLE:-false}" != "true" ]; then
            python manage.py check_db_role
        fi
        exec gunicorn shoestring_oee.wsgi:application \
            --bind 0.0.0.0:8000 \
            --workers "${GUNICORN_WORKERS:-2}" \
            --threads "${GUNICORN_THREADS:-4}" \
            --worker-class gthread \
            --timeout "${GUNICORN_TIMEOUT:-30}" \
            --access-logfile - \
            --forwarded-allow-ips "*" \
            --no-control-socket
        ;;
esac

exec "$@"
