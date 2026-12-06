#!/usr/bin/env bash
# Applies db-roles.sql (database accounts, idempotent) inside the postgres container.
# Called by remote-deploy.sh before migrations, and by the CI stack job.
#   DEPLOY_DIR=/opt/saiflow bash db-roles.sh           # apply
#   DEPLOY_DIR=/opt/saiflow bash db-roles.sh --check   # only check DB_MIGRATE_PASSWORD is set
# The migration password is read from $DEPLOY_DIR/.env and passed by name through the
# environment, so it never appears on a command line. One pair of surrounding quotes is
# removed, the way docker compose reads the same line (M5).
set -euo pipefail

DEPLOY_DIR="${DEPLOY_DIR:-/opt/saiflow}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
value="$(sed -n 's/^DB_MIGRATE_PASSWORD=//p' "$DEPLOY_DIR/.env" | tail -n 1)"
case "$value" in
  \"*\") value="${value#\"}"; value="${value%\"}" ;;
  \'*\') value="${value#\'}"; value="${value%\'}" ;;
esac
if [ -z "$value" ]; then
  echo "db-roles: DB_MIGRATE_PASSWORD missing in $DEPLOY_DIR/.env (docs/deployment/README.md)" >&2
  exit 2
fi
[ "${1:-}" = "--check" ] && exit 0
export DB_MIGRATE_PASSWORD="$value"
report_value="$(sed -n 's/^REPORT_DB_PASSWORD=//p' "$DEPLOY_DIR/.env" | tail -n 1)"
case "$report_value" in
  \"*\") report_value="${report_value#\"}"; report_value="${report_value%\"}" ;;
  \'*\') report_value="${report_value#\'}"; report_value="${report_value%\'}" ;;
esac
export REPORT_DB_PASSWORD="$report_value"
query_value="$(sed -n 's/^QUERY_DB_PASSWORD=//p' "$DEPLOY_DIR/.env" | tail -n 1)"
case "$query_value" in
  \"*\") query_value="${query_value#\"}"; query_value="${query_value%\"}" ;;
  \'*\') query_value="${query_value#\'}"; query_value="${query_value%\'}" ;;
esac
export QUERY_DB_PASSWORD="$query_value"
reader_value="$(sed -n 's/^SYNC_READER_PASSWORD=//p' "$DEPLOY_DIR/.env" | tail -n 1)"
case "$reader_value" in
  \"*\") reader_value="${reader_value#\"}"; reader_value="${reader_value%\"}" ;;
  \'*\') reader_value="${reader_value#\'}"; reader_value="${reader_value%\'}" ;;
esac
export SYNC_READER_PASSWORD="$reader_value"
sync_value="$(sed -n 's/^SYNC_DB_PASSWORD=//p' "$DEPLOY_DIR/.env" | tail -n 1)"
case "$sync_value" in
  \"*\") sync_value="${sync_value#\"}"; sync_value="${sync_value%\"}" ;;
  \'*\') sync_value="${sync_value#\'}"; sync_value="${sync_value%\'}" ;;
esac
export SYNC_DB_PASSWORD="$sync_value"

docker compose --project-directory "$DEPLOY_DIR" -f "$DEPLOY_DIR/compose.yaml" \
  exec -T -e QUERY_DB_PASSWORD -e SYNC_DB_PASSWORD -e DB_MIGRATE_PASSWORD -e REPORT_DB_PASSWORD postgres \
  sh -c 'psql -q -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d saiflow' <"$here/db-roles.sql"
# The default sync database and its writer (result-sync-db D1); the app never reads this password.
if [ -n "$sync_value" ]; then
  docker compose --project-directory "$DEPLOY_DIR" -f "$DEPLOY_DIR/compose.yaml" \
    exec -T -e SYNC_DB_PASSWORD -e SYNC_READER_PASSWORD postgres \
    sh -c 'psql -q -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d saiflow -v sync_db=saiflow_sync -v sync_user=saiflow_sync_writer' \
    <"$here/sync-db.sql"
else
  echo "db-roles: SYNC_DB_PASSWORD not set, default sync database skipped (docs/deployment/README.md)"
fi
echo "db-roles: accounts ready"
