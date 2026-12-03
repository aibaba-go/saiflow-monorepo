#!/usr/bin/env bash
# Daily database backup (FR-PLAT-006), run by saiflow-backup.timer as `deploy`:
#   1. pg_dump (custom format) of every database in the instance — the business database and
#      each sync database (result-sync-db) — into $DEPLOY_DIR/backups/<db>-<UTC>.dump
#   2. copy each to the GCS backup bucket at once (bucket lifecycle deletes after 30 days)
#   3. delete local dumps older than 7 days (also when an upload failed)
# One database failing does not stop the others; any failure makes the run fail (journalctl).
set -euo pipefail

DEPLOY_DIR="${DEPLOY_DIR:-/opt/saiflow}"
GCS_KEY_FILE="${GCS_KEY_FILE:-$DEPLOY_DIR/secrets/gcs-backup.json}"
backups="$DEPLOY_DIR/backups"

log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*"; }

if [ -z "${BACKUP_BUCKET:-}" ] && [ -f "$DEPLOY_DIR/.env" ]; then
  BACKUP_BUCKET="$(sed -n 's/^BACKUP_BUCKET=//p' "$DEPLOY_DIR/.env" | tail -n1)"
fi
: "${BACKUP_BUCKET:?BACKUP_BUCKET is not set}"

mkdir -p "$backups"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
compose=(docker compose --project-directory "$DEPLOY_DIR" -f "$DEPLOY_DIR/compose.yaml")

# shellcheck disable=SC2016  # $POSTGRES_USER must expand inside the container
if ! databases="$("${compose[@]}" exec -T postgres sh -c \
  'psql -U "$POSTGRES_USER" -d saiflow -tAc "SELECT datname FROM pg_database WHERE NOT datistemplate AND datname <> '"'postgres'"' ORDER BY datname"')"; then
  log "backup: dump failed (cannot list databases)"
  exit 1
fi

status=0
failed=()
while IFS= read -r db; do
  [ -n "$db" ] || continue
  if ! [[ "$db" =~ ^[a-z_][a-z0-9_]*$ ]]; then
    log "backup: dump failed for database with an unsupported name (skipped)"
    status=1; failed+=("(unsupported name)")
    continue
  fi
  name="$db-$stamp.dump"
  partial="$backups/$name.partial"
  # Docker forwards stdin; keep it from consuming the remaining database list.
  # shellcheck disable=SC2016  # $POSTGRES_USER must expand inside the container
  if ! "${compose[@]}" exec -T postgres sh -c "pg_dump -U \"\$POSTGRES_USER\" -Fc $db" </dev/null >"$partial"; then
    rm -f "$partial"
    log "backup: dump failed for $db"
    status=1; failed+=("$db")
    continue
  fi
  mv "$partial" "$backups/$name"
  log "backup: dump written $name ($(wc -c <"$backups/$name") bytes)"

  if docker run --rm \
    -v "$GCS_KEY_FILE:/key.json:ro" -v "$backups:/backups:ro" \
    google/cloud-sdk:slim sh -c \
    "gcloud auth activate-service-account --key-file=/key.json --quiet && gcloud storage cp /backups/$name ${BACKUP_BUCKET%/}/$name" ; then
    log "backup: uploaded $name to ${BACKUP_BUCKET%/}/"
  else
    log "backup: upload failed for $name (local copy kept)"
    status=1; failed+=("$db")
  fi
done <<<"$databases"

find "$backups" -maxdepth 1 -name '*.dump' -mtime +7 -print -delete | while read -r old; do
  log "backup: removed old local backup $(basename "$old")"
done
[ "$status" -eq 0 ] || log "backup: failed databases: ${failed[*]}"
exit "$status"
