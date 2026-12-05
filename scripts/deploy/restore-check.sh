#!/usr/bin/env bash
# Restore drill (AC-FR-PLAT-006-04/05): restore the supplied dumps into a throwaway PostgreSQL.
# The business dump checks saiflow_v3.alembic_version; sync dumps check that pg_restore succeeds
# without ACLs (the drill need not have their writer accounts). No live database is touched.
#   restore-check.sh <dump_file> [<dump_file> ...]
set -euo pipefail

[ "$#" -gt 0 ] || { echo "usage: restore-check.sh <dump_file> [<dump_file> ...]" >&2; exit 1; }
for dump in "$@"; do
  [ -s "$dump" ] || { echo "restore-check: $dump is missing or empty" >&2; exit 1; }
done

name="saiflow-restore-check-$$"
password="$(head -c 18 /dev/urandom | base64 | tr -dc 'A-Za-z0-9')"
# shellcheck disable=SC2317,SC2329  # invoked by the EXIT trap (code differs by shellcheck version)
cleanup() { docker rm -f "$name" >/dev/null 2>&1 || true; }
trap cleanup EXIT

docker run -d --name "$name" -e POSTGRES_PASSWORD="$password" -e POSTGRES_DB=restore postgres:18 >/dev/null
for _ in $(seq 60); do
  # TCP probe: the init-time temporary server listens on the Unix socket only.
  docker exec "$name" pg_isready -h 127.0.0.1 -U postgres -d restore >/dev/null 2>&1 && break
  sleep 1
done
docker exec "$name" psql -U postgres -d restore -qc "CREATE ROLE saiflow_v3_app" >/dev/null
# grants and default privileges in the business dump name these accounts too
docker exec "$name" psql -U postgres -d restore -qc "CREATE ROLE saiflow_v3_migrator" >/dev/null
docker exec "$name" psql -U postgres -d restore -qc "CREATE ROLE saiflow_v3_reporter" >/dev/null
docker exec "$name" psql -U postgres -d restore -qc "CREATE ROLE saiflow_v3_query" >/dev/null

status=0
for dump in "$@"; do
  base="$(basename "$dump" .dump)"
  db="${base%-*}"
  [[ "$base" == *-20[0-9]*T*Z ]] || db=saiflow
  business=false
  [ "$db" != saiflow ] || business=true
  if ! [[ "$db" =~ ^[a-z_][a-z0-9_]*$ ]]; then
    echo "restore-check FAILED: $dump has an unsupported database name" >&2
    status=1; continue
  fi
  restore_db="r_$db"
  docker exec "$name" psql -U postgres -d restore -qc "DROP DATABASE IF EXISTS $restore_db" >/dev/null
  docker exec "$name" psql -U postgres -d restore -qc "CREATE DATABASE $restore_db" >/dev/null
  args=(--no-owner --exit-on-error)
  $business || args+=(--no-acl)
  if ! docker exec -i "$name" pg_restore -U postgres -d "$restore_db" "${args[@]}" <"$dump"; then
    echo "restore-check FAILED: $dump (pg_restore failed)" >&2
    status=1; continue
  fi
  if $business; then
    result="$(docker exec "$name" psql -U postgres -d "$restore_db" -tAc \
      "select count(*) from information_schema.tables where table_schema='saiflow_v3' and table_name='alembic_version'")"
    rows="$(docker exec "$name" psql -U postgres -d "$restore_db" -tAc "select count(*) from saiflow_v3.alembic_version" 2>/dev/null || echo 0)"
    if [ "$result" != "1" ] || [ "$rows" -lt 1 ]; then
      echo "restore-check FAILED: $dump (saiflow_v3.alembic_version missing or empty)" >&2
      status=1; continue
    fi
    echo "restore-check OK: $dump — saiflow_v3.alembic_version present ($rows row)"
  else
    echo "restore-check OK: $dump — sync dump restored"
  fi
done
exit "$status"
