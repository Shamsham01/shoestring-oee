#!/bin/sh
# End-to-end checks against a running Compose stack, through the published nginx
# port only (the same path a browser uses).
#
#   scripts/smoke-test.sh                 # health, auth, CSRF, roles, SPA routing
#   scripts/smoke-test.sh --persistence   # also restart and recreate containers
set -eu

cd "$(dirname "$0")/.."
# Read only the port; sourcing .env would export values that override Compose's own.
port="${HTTP_PORT:-$(sed -n 's/^HTTP_PORT=//p' .env 2>/dev/null | tail -1)}"
# For the HTTPS overlay: SMOKE_BASE_URL=https://localhost:8443 SMOKE_CA=certs/ca.crt
# and SMOKE_HTTP_URL=http://localhost:8080 to check the redirect.
BASE="${SMOKE_BASE_URL:-http://127.0.0.1:${port:-8080}}"
curl() { command curl ${SMOKE_CA:+--cacert "$SMOKE_CA"} "$@"; }
LOG="$(mktemp)"
JAR="$(mktemp)"
HDR="$(mktemp)"
OUT="$(mktemp)"
trap 'rm -f "$JAR" "$LOG" "$HDR" "$OUT"' EXIT
compose() { # run docker compose quietly, showing its output only on failure
    if ! docker compose "$@" >"$LOG" 2>&1; then
        cat "$LOG" >&2
        echo "FAIL  docker compose $*" >&2
        exit 1
    fi
}
FAILURES=0

pass() { echo "PASS  $1"; }
fail() { echo "FAIL  $1"; FAILURES=$((FAILURES + 1)); }
check() { # check <description> <expected> <actual>
    if [ "$2" = "$3" ]; then pass "$1"; else fail "$1 (expected $2, got $3)"; fi
}
# Send Origin as a browser does, so Django's CSRF origin check is exercised.
status() { curl -s -o /dev/null -w '%{http_code}' -H "Origin: $BASE" "$@"; }
body() { curl -s -H "Origin: $BASE" "$@"; }
csrf_token() { awk '$6 == "csrftoken" { print $7 }' "$JAR"; }

SMOKE_USER=smoke-admin
SMOKE_PASSWORD="$(head -c 24 /dev/urandom | base64 | tr -d '/+=\n')"
export SMOKE_PASSWORD

run_checks() {
    check "health endpoint is 200" 200 "$(status "$BASE/api/v1/health/")"
    case "$(body "$BASE/api/v1/health/")" in
        *'"database":"ok"'*) pass "health reports database ok" ;;
        *) fail "health reports database ok" ;;
    esac
    check "nginx health" 200 "$(status "$BASE/healthz")"
    check "anonymous /me is 401" 401 "$(status "$BASE/api/v1/auth/me/")"
    check "anonymous job list is 401" 401 "$(status "$BASE/api/v1/jobs/")"
    check "anonymous start is 401" 401 "$(status -X POST -H 'Content-Type: application/json' \
        -d '{}' "$BASE/api/v1/production/start/")"
    case "$(body "$BASE/api/v1/auth/me/")" in
        *'"error":{"code":"not_authenticated"'*) pass "401 uses the error envelope" ;;
        *) fail "401 uses the error envelope" ;;
    esac
    check "anonymous API docs are 401" 401 "$(status "$BASE/api/v1/docs/")"
    check "unknown API path is JSON 404" 404 "$(status "$BASE/api/v1/nope/")"

    check "SPA index served" 200 "$(status "$BASE/")"
    check "SPA deep link /operator falls back to index" 200 "$(status "$BASE/operator")"
    # Header names are case-insensitive (and lower-case over HTTP/2).
    if curl -sI "$BASE/" | grep -qi "^content-security-policy: default-src 'self'"; then
        pass "SPA sends a CSP"; else fail "SPA sends a CSP"; fi
    check "Django static files served through nginx" 200 "$(status "$BASE/static/admin/css/base.css")"

    rm -f "$JAR"
    check "CSRF cookie issued" 204 "$(status -c "$JAR" "$BASE/api/v1/auth/csrf/")"
    check "login without CSRF token is rejected" 403 "$(status -b "$JAR" -H 'Content-Type: application/json' \
        -d "{\"username\":\"$SMOKE_USER\",\"password\":\"$SMOKE_PASSWORD\"}" "$BASE/api/v1/auth/login/")"
    check "login from a foreign Origin is rejected" 403 "$(curl -s -o /dev/null -w '%{http_code}' \
        -b "$JAR" -H 'Origin: http://evil.example' -H 'Content-Type: application/json' \
        -H "X-CSRFToken: $(csrf_token)" -d "{\"username\":\"$SMOKE_USER\",\"password\":\"$SMOKE_PASSWORD\"}" \
        "$BASE/api/v1/auth/login/")"
    check "wrong password is 401" 401 "$(status -b "$JAR" -c "$JAR" -H 'Content-Type: application/json' \
        -H "X-CSRFToken: $(csrf_token)" -d "{\"username\":\"$SMOKE_USER\",\"password\":\"wrong\"}" \
        "$BASE/api/v1/auth/login/")"
    check "login with CSRF token" 200 "$(status -b "$JAR" -c "$JAR" -H 'Content-Type: application/json' \
        -H "X-CSRFToken: $(csrf_token)" -d "{\"username\":\"$SMOKE_USER\",\"password\":\"$SMOKE_PASSWORD\"}" \
        "$BASE/api/v1/auth/login/")"
    case "$(body -b "$JAR" "$BASE/api/v1/auth/me/")" in
        *'"administrator"'*) pass "/me returns roles for the session" ;;
        *) fail "/me returns roles for the session" ;;
    esac
    check "administrator can read system status" 200 "$(status -b "$JAR" "$BASE/api/v1/system/status/")"
    check "authenticated API docs are 200" 200 "$(status -b "$JAR" "$BASE/api/v1/docs/")"
    check "authenticated schema is 200" 200 "$(status -b "$JAR" "$BASE/api/v1/schema/")"
    case "$BASE" in https://*)
        check "CSRF cookie is Secure over HTTPS" TRUE "$(awk '$6 == "csrftoken" { print $4 }' "$JAR")"
        check "session cookie is Secure over HTTPS" TRUE "$(awk '$6 == "sessionid" { print $4 }' "$JAR")"
        if curl -sI "$BASE/" | grep -qi '^strict-transport-security: max-age='; then
            pass "HTTPS responses carry HSTS"; else fail "HTTPS responses carry HSTS"; fi
        if [ -n "${SMOKE_HTTP_URL:-}" ]; then
            redirect="$(command curl -s -o /dev/null -w '%{http_code} %{redirect_url}' "$SMOKE_HTTP_URL/operator")"
            check "plain HTTP redirects to HTTPS" "301 $BASE/operator" "$redirect"
            check "plain HTTP still answers container health" 200 \
                "$(command curl -s -o /dev/null -w '%{http_code}' "$SMOKE_HTTP_URL/healthz")"
        fi
        ;;
    esac
    # The upgrade job compares the event count before and after this script.
    # Only the persistence run, which is the Compose job, may record the job flow.
    if [ "$PRODUCTION_FLOW" = 1 ]; then
        production_flow
    fi
    check "logout without CSRF token is rejected" 403 "$(status -b "$JAR" -X POST "$BASE/api/v1/auth/logout/")"
    check "logout" 204 "$(status -b "$JAR" -c "$JAR" -X POST -H "X-CSRFToken: $(csrf_token)" "$BASE/api/v1/auth/logout/")"
    check "session ended after logout" 401 "$(status -b "$JAR" "$BASE/api/v1/auth/me/")"
}

manage() { docker compose exec -T -e SMOKE_PASSWORD backend python manage.py "$@"; }

# One JSON field, dotted, with a numeric segment for a list index. Empty if missing.
json_get() {
    python3 -c '
import json, sys
try:
    cur = json.load(open(sys.argv[1]))
    for part in sys.argv[2].split("."):
        cur = cur[int(part)] if part.isdigit() else cur[part]
except Exception:
    cur = None
print("" if cur is None else cur)
' "$1" "$2"
}

# post_command <description> <idempotency key> <path under /api/v1/> <json body>
post_command() {
    code="$(curl -s -D "$HDR" -o "$OUT" -w '%{http_code}' -H "Origin: $BASE" \
        -b "$JAR" -c "$JAR" -H 'Content-Type: application/json' \
        -H "X-CSRFToken: $(csrf_token)" -H "Idempotency-Key: $2" \
        -d "$4" "$BASE/api/v1/$3")"
    case "$code" in
        201)
            if grep -qi '^idempotent-replayed:' "$HDR"; then
                fail "$1 (a first success carried a replay header)"
            else
                pass "$1"
            fi
            ;;
        200)
            if grep -qi '^idempotent-replayed: true' "$HDR"; then
                pass "$1 (replay)"
            else
                fail "$1 (200 without Idempotent-Replayed)"
            fi
            ;;
        *) fail "$1 (expected 201 or 200, got $code)" ;;
    esac
}

# Full job flow through nginx. Uses new job numbers so the persistence marker
# on JOB-0001 is left alone. Stable keys make the second run a replay.
production_flow() {
    ids="$(manage shell -c "
import json
from apps.masterdata.models import Operation, Product, ReasonCode, Station
print(json.dumps({
    'station': str(Station.objects.get(code='ST-01').pk),
    'product': str(Product.objects.get(code='WIDGET-A100').pk),
    'operation': str(Operation.objects.get(code='OP20').pk),
    'reason': str(ReasonCode.objects.get(kind='PAUSE', code='P-MAT').pk),
}))
" | tail -1)"
    station="$(printf '%s' "$ids" | python3 -c 'import json,sys; print(json.load(sys.stdin)["station"])')"
    product="$(printf '%s' "$ids" | python3 -c 'import json,sys; print(json.load(sys.stdin)["product"])')"
    operation="$(printf '%s' "$ids" | python3 -c 'import json,sys; print(json.load(sys.stdin)["operation"])')"
    reason="$(printf '%s' "$ids" | python3 -c 'import json,sys; print(json.load(sys.stdin)["reason"])')"
    create_body() {
        python3 -c 'import json,sys; print(json.dumps({
            "job_number": sys.argv[1], "product": sys.argv[2], "operation": sys.argv[3],
            "station": sys.argv[4], "quantity_mode": "BATCH", "planned_quantity": 4}))' "$@"
    }
    post_command "create smoke job A" smoke-create-a jobs/ \
        "$(create_body JOB-SMOKE-A "$product" "$operation" "$station")"
    job_a="$(json_get "$OUT" job.id)"
    post_command "create smoke job B" smoke-create-b jobs/ \
        "$(create_body JOB-SMOKE-B "$product" "$operation" "$station")"
    job_b="$(json_get "$OUT" job.id)"
    post_command "start smoke job A" smoke-start-a production/start/ \
        "$(python3 -c 'import json,sys; print(json.dumps({"station":sys.argv[1],"job":sys.argv[2]}))' \
            "$station" "$job_a")"
    session="$(json_get "$OUT" session.id)"
    post_command "pause smoke job A" smoke-pause-a production/pause/ \
        "$(python3 -c 'import json,sys; print(json.dumps({"session":sys.argv[1]}))' "$session")"
    pause_event="$(json_get "$OUT" events.0.id)"
    post_command "set smoke pause reason" smoke-reason-a production/pause-reason/ \
        "$(python3 -c 'import json,sys; print(json.dumps({"session":sys.argv[1],"pause_event":sys.argv[2],"reason":sys.argv[3]}))' \
            "$session" "$pause_event" "$reason")"
    post_command "resume smoke job A" smoke-resume-a production/resume/ \
        "$(python3 -c 'import json,sys; print(json.dumps({"session":sys.argv[1]}))' "$session")"
    post_command "record smoke quantity" smoke-qty-a production/quantity/ \
        "$(python3 -c 'import json,sys; print(json.dumps({"session":sys.argv[1],"method":"ADDITIONAL","value":2}))' \
            "$session")"
    post_command "switch to smoke job B" smoke-start-b production/start/ \
        "$(python3 -c 'import json,sys; print(json.dumps({"station":sys.argv[1],"job":sys.argv[2]}))' \
            "$station" "$job_b")"
    session_b="$(json_get "$OUT" session.id)"
    post_command "complete smoke job B" smoke-complete-b production/complete/ \
        "$(python3 -c 'import json,sys; print(json.dumps({"session":sys.argv[1],"final_quantity":{"method":"ADDITIONAL","value":4}}))' \
            "$session_b")"
    check "smoke job history is readable" 200 "$(status -b "$JAR" "$BASE/api/v1/jobs/$job_a/events/")"
    check "smoke workstation state is readable" 200 "$(status -b "$JAR" "$BASE/api/v1/stations/$station/")"
    check "smoke start is stored once" 1 "$(manage shell -c \
        "from apps.events.models import ProductionEvent as E; print(E.objects.filter(idempotency_key='smoke-start-a').count())" \
        | tail -1)"
}

event_count() {
    manage shell -c "from apps.events.models import ProductionEvent as E; print(E.objects.filter(idempotency_key='smoke-persistence').count())" | tail -1
}

db_role_checks() {
    # Runs inside the backend container on its own (runtime) database connection.
    out="$(manage shell -c "
from django.db import connection, transaction
def attempt(sql, setup=None):
    try:
        with transaction.atomic(), connection.cursor() as c:
            if setup:
                c.execute(setup)
            c.execute(sql)
        return 'allowed'
    except Exception as exc:
        return getattr(getattr(exc, '__cause__', None), 'sqlstate', None) or type(exc).__name__
with connection.cursor() as c:
    c.execute('SELECT current_user, rolsuper FROM pg_roles WHERE rolname = current_user')
    print('role', *c.fetchone())
t = 'events_productionevent'
flag = \"SELECT set_config('shoestring_oee.allow_event_maintenance', 'on', true)\"
print('update', attempt(f'UPDATE {t} SET quantity = quantity'))
print('delete', attempt(f'DELETE FROM {t}'))
print('truncate', attempt(f'TRUNCATE {t}'))
print('flag-update', attempt(f'UPDATE {t} SET quantity = quantity', flag))
print('disable-trigger', attempt(f'ALTER TABLE {t} DISABLE TRIGGER ALL'))
print('replication-role', attempt('SET session_replication_role = replica'))
print('create-table', attempt('CREATE TABLE smoke_sneaky (id int)'))
print('select', attempt(f'SELECT count(*) FROM {t}'))
" 2>&1)"
    role_line="$(echo "$out" | grep '^role ')"
    case "$role_line" in
        "role "*" False") pass "backend connects as unprivileged role (${role_line#role })" ;;
        *) fail "backend connects as unprivileged role (got: $role_line)" ;;
    esac
    for op in update delete truncate flag-update disable-trigger replication-role create-table; do
        check "runtime role cannot $op events" "$op 42501" "$(echo "$out" | grep "^$op ")"
    done
    check "runtime role can read events" "select allowed" "$(echo "$out" | grep '^select ')"
}

# Set before run_checks. The plain smoke used after an upgrade must not insert events.
PRODUCTION_FLOW=0
if [ "${1:-}" = "--persistence" ]; then
    PRODUCTION_FLOW=1
fi

echo "== Preparing smoke-test user"
manage create_user "$SMOKE_USER" --role administrator --password-env SMOKE_PASSWORD >/dev/null

if [ "$PRODUCTION_FLOW" = 1 ]; then
    echo "== Example site"
    manage load_example_site >/dev/null
fi

echo "== API, auth and SPA checks"
run_checks

echo "== Database role checks"
db_role_checks

if [ "${1:-}" = "--persistence" ]; then
    echo "== Persistence checks"
    manage load_example_site >/dev/null
    manage shell -c "
from apps.events.models import ProductionEvent, EventType, EventSource
from apps.events.services import record_event
from apps.jobs.models import ProductionJob
from datetime import datetime, UTC
job = ProductionJob.objects.order_by('job_number').first()
record_event(idempotency_key='smoke-persistence', event_type=EventType.JOB_STARTED,
             source=EventSource.SYSTEM, occurred_at=datetime(2026, 1, 1, tzinfo=UTC), site=job.site, job=job,
             product=job.product, operation=job.operation, cell=job.cell)
" >/dev/null
    check "event recorded" 1 "$(event_count)"

    compose restart
    compose up -d --wait
    check "event survives container restart" 1 "$(event_count)"

    compose down
    compose up -d --wait
    check "event survives container removal and recreation" 1 "$(event_count)"
    run_checks
fi

manage shell -c "from django.contrib.auth import get_user_model as g; g().objects.filter(username='$SMOKE_USER').update(is_active=False)" >/dev/null

if [ "$FAILURES" -ne 0 ]; then
    echo "$FAILURES check(s) failed"
    exit 1
fi
echo "All smoke checks passed"
