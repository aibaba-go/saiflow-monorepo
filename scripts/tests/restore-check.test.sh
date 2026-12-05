#!/usr/bin/env bash
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/tests/lib.sh
source "$here/lib.sh"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
export FAKE_LOG="$work/calls.log" PATH="$here/fakes:$PATH" FAKE_RESTORE_NEEDS_REPORTER=1
printf 'PGDMP-fake-dump' >"$work/backup.dump"
: >"$FAKE_LOG"
bash "$here/../deploy/restore-check.sh" "$work/backup.dump" >"$work/output.log" 2>&1; code=$?
check "reporting ACL dump restores successfully (AC-FR-PLAT-006-04)" test "$code" -eq 0
reporter=$(grep -n 'CREATE ROLE saiflow_v3_reporter' "$FAKE_LOG" | cut -d: -f1)
restore=$(grep -n 'pg_restore' "$FAKE_LOG" | cut -d: -f1)
check "reporter role exists before restoring grants" test -n "$reporter" -a "$reporter" -lt "$restore"
# The business dump grants schema access to every account db-roles.sql creates, so each must
# exist before pg_restore (sync-query-api added saiflow_v3_query).
for role in $(grep -oE "CREATE ROLE saiflow_v3_[a-z_]+" "$here/../deploy/db-roles.sql" | awk '{print $3}' | sort -u); do
  line=$(grep -n "CREATE ROLE $role\$\|CREATE ROLE $role[^a-z_]" "$FAKE_LOG" | head -1 | cut -d: -f1)
  check "$role exists before restoring grants" test -n "$line" -a "${line:-0}" -lt "$restore"
done
check "restore verifies the migration version" grep -q 'restore-check OK' "$work/output.log"
: >"$FAKE_LOG"
bash "$here/../deploy/restore-check.sh" "$work/missing.dump" >/dev/null 2>&1; code=$?
check "missing dump fails before starting any container" test "$code" -ne 0 -a ! -s "$FAKE_LOG"

# AC-FR-PLAT-006-05: the business dump and every sync database dump are restored
for db in saiflow saiflow_sync saiflow_sync_b; do
  printf 'PGDMP-fake-dump' >"$work/$db-20261203T010000Z.dump"
done
all=("$work/saiflow-20261203T010000Z.dump" "$work/saiflow_sync-20261203T010000Z.dump" "$work/saiflow_sync_b-20261203T010000Z.dump")
: >"$FAKE_LOG"
bash "$here/../deploy/restore-check.sh" "${all[@]}" >"$work/output.log" 2>&1; code=$?
check "three dumps restore successfully" test "$code" -eq 0
check "three restores" test "$(grep -c 'pg_restore' "$FAKE_LOG")" -eq 3
check "business dump checks the migration version" test "$(grep -c 'restore-check OK' "$work/output.log")" -eq 3
check "sync dumps restored without their writer accounts' grants" \
  bash -c "grep 'pg_restore' '$FAKE_LOG' | grep 'r_saiflow_sync_b' | grep -q -- '--no-acl'"
check "business dump keeps its grants" bash -c "grep 'pg_restore' '$FAKE_LOG' | grep 'r_saiflow ' | grep -vq -- '--no-acl'"
: >"$FAKE_LOG"
FAKE_RESTORE_FAIL_DB=r_saiflow_sync_b bash "$here/../deploy/restore-check.sh" "${all[@]}" >"$work/output.log" 2>&1; code=$?
check "one failing restore fails the drill" test "$code" -ne 0
check "failing dump is named" grep -q 'saiflow_sync_b-20261203T010000Z.dump' <<<"$(grep FAILED "$work/output.log")"
check "the other dumps are still checked" test "$(grep -c 'pg_restore' "$FAKE_LOG")" -eq 3
printf 'PGDMP-fake-dump' >"$work/invoice_export-20261203T010000Z.dump"
: >"$FAKE_LOG"
bash "$here/../deploy/restore-check.sh" "$work/invoice_export-20261203T010000Z.dump" >"$work/output.log" 2>&1; code=$?
check "custom sync database restores successfully" test "$code" -eq 0
check "custom sync database skips ACLs" bash -c "grep pg_restore '$FAKE_LOG' | grep -q -- '--no-acl'"
check "custom sync database does not check business schema" bash -c "! grep -q alembic_version '$FAKE_LOG'"
finish
