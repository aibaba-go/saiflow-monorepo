#!/usr/bin/env bash
# Static checks on the sync database template (scripts/deploy/sync-db.sql, FR-ENTRY-010):
# one writer account per sync database, no administrative privileges, no hard-coded password.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/tests/lib.sh
source "$here/lib.sh"
sql="$here/../deploy/sync-db.sql"

has() { grep -qF -- "$1" "$sql"; }
check "password read from the environment" has '\getenv sync_password SYNC_DB_PASSWORD'
check "database and role created with \\gexec" has '\gexec'
check "writer has no administrative privileges" has 'NOSUPERUSER NOCREATEDB NOCREATEROLE'
check "writer connection limit covers sync and two query pools" has 'CONNECTION LIMIT 17'
check "PUBLIC cannot connect to the sync database" \
  has 'REVOKE CONNECT, TEMPORARY ON DATABASE :"sync_db" FROM PUBLIC;'
check "writer can connect and create temp tables" \
  has 'GRANT CONNECT, TEMPORARY ON DATABASE :"sync_db" TO :"sync_user";'
check "nobody creates objects in public" has 'REVOKE CREATE ON SCHEMA public FROM PUBLIC;'
check "writer has DML on existing tables" \
  has 'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO :"sync_user";'
check "writer gets DML on tables created later" has 'ALTER DEFAULT PRIVILEGES FOR ROLE'
check "writer can use sequences" \
  has 'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO :"sync_user";'
check "no hard-coded password" bash -c "! grep -qF \"PASSWORD '\" '$sql'"
wf="$here/../../.github/workflows"
check "deploy copies sync-db.sql to the server" grep -q 'scripts/deploy/sync-db.sql' "$wf/deploy.yml"
check "CI stack creates the default sync database" grep -q 'SYNC_DB_PASSWORD=' "$wf/ci.yml"

# db-roles.sh without SYNC_DB_PASSWORD skips the sync database instead of failing the deploy
work="$(mktemp -d)"
printf 'DB_MIGRATE_PASSWORD=m\n' >"$work/.env"
export FAKE_LOG="$work/calls.log"
: >"$FAKE_LOG"
DEPLOY_DIR="$work" PATH="$here/fakes:$PATH" bash "$here/../deploy/db-roles.sh" >/dev/null 2>&1
check "no sync password: deploy still succeeds" test "$?" -eq 0
check "no sync password: sync-db.sql not applied" bash -c "! grep -q -- '-v sync_db=' '$FAKE_LOG'"
printf 'SYNC_DB_PASSWORD="s3"\n' >>"$work/.env"
: >"$FAKE_LOG"
DEPLOY_DIR="$work" PATH="$here/fakes:$PATH" bash "$here/../deploy/db-roles.sh" >/dev/null 2>&1
check "sync password: sync-db.sql applied after db-roles.sql" bash -c \
  "grep -n 'REPORT_DB_PASSWORD postgres' '$FAKE_LOG' | head -1 | grep -q '^1:' && grep -q 'exec -T -e SYNC_DB_PASSWORD -e SYNC_READER_PASSWORD postgres' '$FAKE_LOG'"
check "query and fallback passwords are passed by name" grep -qF -- '-e QUERY_DB_PASSWORD -e SYNC_DB_PASSWORD' "$FAKE_LOG"
check "sync password not in call log" bash -c "! grep -q s3 '$FAKE_LOG'"
rm -rf "$work"
finish
