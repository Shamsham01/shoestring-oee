#!/bin/sh
set -eu

case "${1:-}" in
    migrate)
        # One-shot: connects as the migrator (table owner), never as the runtime role.
        python manage.py migrate --noinput
        python manage.py apply_db_privileges
        exit 0
        ;;
    alerts)
        # Idle-gap alert loop (docs/07 R12). Same runtime role as the API.
        if [ "${DJANGO_ALLOW_PRIVILEGED_DB_ROLE:-false}" != "true" ]; then
            python manage.py check_db_role
        fi
        exec python manage.py detect_idle_alerts --loop "${IDLE_ALERT_INTERVAL_SECONDS:-60}"
        ;;
    gunicorn|gunicorn-quiet)
        # gunicorn-quiet (Pi overlay) leaves out the per-request access log.
        if [ "$1" = "gunicorn-quiet" ]; then
            set --
        else
            set -- --access-logfile -
        fi
        if [ "${DJANGO_ALLOW_PRIVILEGED_DB_ROLE:-false}" != "true" ]; then
            python manage.py check_db_role
        fi
        exec gunicorn shoestring_oee.wsgi:application \
            --bind 0.0.0.0:8000 \
            --workers "${GUNICORN_WORKERS:-2}" \
            --threads "${GUNICORN_THREADS:-4}" \
            --worker-class gthread \
            --timeout "${GUNICORN_TIMEOUT:-30}" \
            "$@" \
            --forwarded-allow-ips "*" \
            --no-control-socket
        ;;
esac

exec "$@"
