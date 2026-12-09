#!/bin/sh
# Create or update the least-privilege PostgreSQL roles for Shoestring OEE.
#
# Runs as the bootstrap administrator (POSTGRES_USER) from the one-shot db-init
# Compose service on every `docker compose up`, and from scripts/restore.sh.
# Safe to re-run: it creates missing roles, re-applies role attributes and
# passwords from the environment, and moves ownership of existing application
# objects to the migrator role (this is what upgrades a Phase 2 database, whose
# tables were owned by the bootstrap superuser).
#
#   bootstrap (POSTGRES_USER)   superuser; database administration, backup, restore
#   migrator                    owns the database objects; runs migrations only
#   app                         runtime; DML only, and SELECT/INSERT on events
#   reporting                   read-only on production data (NOLOGIN without a password)
#
# Table-level grants are applied after each migration by
# `manage.py apply_db_privileges`, run as the migrator.
set -eu

: "${PGHOST:=db}"
: "${POSTGRES_DB:?}"
: "${POSTGRES_USER:?}"
: "${POSTGRES_PASSWORD:?}"
: "${DB_MIGRATOR_USER:=shoestring_migrator}"
: "${DB_MIGRATOR_PASSWORD:?Set DB_MIGRATOR_PASSWORD in .env (scripts/generate-env.sh --upgrade)}"
: "${DB_APP_USER:=shoestring_app}"
: "${DB_APP_PASSWORD:?Set DB_APP_PASSWORD in .env (scripts/generate-env.sh --upgrade)}"
: "${DB_REPORTING_USER:=shoestring_reporting}"
: "${DB_REPORTING_PASSWORD:=}"
export PGHOST PGUSER="$POSTGRES_USER" PGPASSWORD="$POSTGRES_PASSWORD"

for name in "$DB_MIGRATOR_USER" "$DB_APP_USER" "$DB_REPORTING_USER"; do
    if [ "$name" = "$POSTGRES_USER" ]; then
        echo "Role $name must differ from POSTGRES_USER (the bootstrap superuser)." >&2
        exit 1
    fi
done
if [ "$DB_MIGRATOR_USER" = "$DB_APP_USER" ] || [ "$DB_MIGRATOR_USER" = "$DB_REPORTING_USER" ] \
    || [ "$DB_APP_USER" = "$DB_REPORTING_USER" ]; then
    echo "DB_MIGRATOR_USER, DB_APP_USER and DB_REPORTING_USER must be distinct." >&2
    exit 1
fi

for _ in $(seq 1 30); do
    pg_isready -q -d postgres && break
    sleep 1
done

psql() {
    command psql -X -q -v ON_ERROR_STOP=1 \
        -v db="$POSTGRES_DB" \
        -v migrator="$DB_MIGRATOR_USER" -v migrator_password="$DB_MIGRATOR_PASSWORD" \
        -v app="$DB_APP_USER" -v app_password="$DB_APP_PASSWORD" \
        -v reporting="$DB_REPORTING_USER" -v reporting_password="$DB_REPORTING_PASSWORD" \
        "$@"
}

echo "Provisioning roles in $POSTGRES_DB..."
psql -d postgres <<'SQL'
SELECT format('CREATE ROLE %I', r)
FROM unnest(ARRAY[:'migrator', :'app', :'reporting']) AS r
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r)
\gexec

-- Re-applied every run so manual drift (for example a role granted SUPERUSER) is undone.
SELECT format('ALTER ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT PASSWORD %L',
              :'migrator', :'migrator_password')
\gexec
SELECT format('ALTER ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT PASSWORD %L',
              :'app', :'app_password')
\gexec
SELECT CASE WHEN :'reporting_password' = ''
    THEN format('ALTER ROLE %I NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT PASSWORD NULL',
                :'reporting')
    ELSE format('ALTER ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT PASSWORD %L',
                :'reporting', :'reporting_password')
END
\gexec

-- None of the application roles may be a member of another role (for example
-- pg_write_all_data or the bootstrap superuser), which would widen its privileges.
SELECT format('REVOKE %I FROM %I', g.rolname, m.rolname)
FROM pg_auth_members am
JOIN pg_roles g ON g.oid = am.roleid
JOIN pg_roles m ON m.oid = am.member
WHERE m.rolname IN (:'migrator', :'app', :'reporting')
\gexec

SELECT format('ALTER DATABASE %I OWNER TO %I', :'db', :'migrator')
\gexec
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', :'db')
\gexec
SELECT format('REVOKE ALL ON DATABASE %I FROM %I, %I', :'db', :'app', :'reporting')
\gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO %I, %I', :'db', :'app', :'reporting')
\gexec
SQL

psql -d "$POSTGRES_DB" <<'SQL'
SELECT set_config('shoestring.migrator', :'migrator', false) AS migrator_setting \gset

REVOKE ALL ON SCHEMA public FROM PUBLIC;
SELECT format('REVOKE ALL ON SCHEMA public FROM %I, %I', :'app', :'reporting')
\gexec
SELECT format('GRANT USAGE ON SCHEMA public TO %I, %I', :'app', :'reporting')
\gexec
SELECT format('ALTER SCHEMA public OWNER TO %I', :'migrator')
\gexec

-- Hand every application object to the migrator. Sequences owned by a table
-- column (serial/identity) follow their table and cannot be altered directly.
DO $$
DECLARE
    migrator text := current_setting('shoestring.migrator');
    obj record;
BEGIN
    FOR obj IN
        SELECT c.oid::regclass AS name, c.relkind
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f')
          AND pg_get_userbyid(c.relowner) <> migrator
          AND NOT (c.relkind = 'S' AND EXISTS (
                SELECT 1 FROM pg_depend d
                WHERE d.objid = c.oid AND d.classid = 'pg_class'::regclass
                  AND d.deptype IN ('a', 'i')))
    LOOP
        EXECUTE format('ALTER %s %s OWNER TO %I',
            CASE obj.relkind WHEN 'S' THEN 'SEQUENCE' WHEN 'v' THEN 'VIEW'
                             WHEN 'm' THEN 'MATERIALIZED VIEW' WHEN 'f' THEN 'FOREIGN TABLE'
                             ELSE 'TABLE' END,
            obj.name, migrator);
    END LOOP;
    FOR obj IN
        SELECT p.oid::regprocedure AS name
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public' AND pg_get_userbyid(p.proowner) <> migrator
    LOOP
        EXECUTE format('ALTER ROUTINE %s OWNER TO %I', obj.name, migrator);
    END LOOP;
END
$$;
SQL

echo "Roles ready: migrator=$DB_MIGRATOR_USER app=$DB_APP_USER reporting=$DB_REPORTING_USER" \
    "($( [ -n "$DB_REPORTING_PASSWORD" ] && echo login || echo nologin ))"
