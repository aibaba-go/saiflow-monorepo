#!/usr/bin/env bash
# Tests for scripts/deploy/remote-deploy.sh with a fake docker (FR-PLAT-005, AC-005-05).
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/tests/lib.sh
source "$here/lib.sh"
script="$here/../deploy/remote-deploy.sh"

setup() {
  work="$(mktemp -d)"
  printf 'POSTGRES_USER=u\nIMAGE_TAG=oldsha\nAPP_HOST=a\nDB_MIGRATE_PASSWORD=mig-secret-9\n' >"$work/.env"
  cp "$here/../deploy/db-roles.sh" "$here/../deploy/db-roles.sql" "$here/../deploy/sync-db.sql" "$here/../deploy/secrets-perms.sh" \
    "$here/../deploy/secrets-fix.sh" "$here/../deploy/compose-files.sh" "$work/" 2>/dev/null || true
  # backup.sh has its own test; here a stand-in records the call (and can fail)
  # shellcheck disable=SC2016  # $FAKE_LOG and $FAKE_BACKUP_FAIL expand when the stand-in runs
  printf '#!/usr/bin/env bash\necho "backup.sh" >>"$FAKE_LOG"\n[ -z "${FAKE_BACKUP_FAIL:-}" ]\n' \
    >"$work/backup.sh"
  export DEPLOY_DIR="$work" MONITOR_DIR="$work/monitor" FAKE_LOG="$work/calls.log" PATH="$here/fakes:$PATH"
  unset FAKE_MIGRATE_FAIL FAKE_ROLES_FAIL FAKE_BACKUP_FAIL FAKE_DB_PORT
  : >"$FAKE_LOG"
}
order_of() { grep -n -- "$1" "$FAKE_LOG" | head -n1 | cut -d: -f1; }

setup
printf 'bot\ntoken-123\n' | bash "$script" newsha >/dev/null 2>&1; code=$?
check "normal deploy exits 0" test "$code" -eq 0
check "IMAGE_TAG updated" grep -qx 'IMAGE_TAG=newsha' "$work/.env"
check "other .env lines kept" grep -qx 'APP_HOST=a' "$work/.env"
l=$(order_of 'login ghcr.io'); p=$(order_of 'compose.* pull'); pg=$(order_of 'up -d .*postgres$')
m=$(order_of 'alembic upgrade head'); u=$(order_of 'up -d --remove-orphans'); o=$(order_of 'logout ghcr.io')
check "order login<pull<postgres<migrate<up<logout" \
  test -n "$o" -a "$l" -lt "$p" -a "$p" -lt "$pg" -a "$pg" -lt "$m" -a "$m" -lt "$u" -a "$u" -lt "$o"
r=$(order_of 'exec -T caddy caddy reload')
check "caddy config reloaded after up" test -n "$r" -a "$u" -lt "$r" -a "$r" -lt "$o"
# ocr-scan-flow: the secrets folder is put right after the pull, before anything starts
s=$(order_of 'secrets-fix.sh')
check "order pull<secrets fix<postgres" test -n "$s" -a "$p" -lt "$s" -a "$s" -lt "$pg"
check "token not in call log" bash -c "! grep -q token-123 '$FAKE_LOG'"
# harden-identity: roles set up, then migrations run as the migration account
roles=$(order_of 'exec -T -e QUERY_DB_PASSWORD -e SYNC_DB_PASSWORD -e DB_MIGRATE_PASSWORD -e REPORT_DB_PASSWORD postgres')
check "order postgres<roles<migrate" test -n "$roles" -a "$pg" -lt "$roles" -a "$roles" -lt "$m"
check "migrations run in the migrate service" grep -q 'run --rm saiflow-be-migrate alembic upgrade head' "$FAKE_LOG"
check "migration password not in call log" bash -c "! grep -q mig-secret-9 '$FAKE_LOG'"
b=$(order_of 'backup.sh')
check "order roles<backup<migrate" test -n "$b" -a "$roles" -lt "$b" -a "$b" -lt "$m"
check "previous tag kept for rollback" grep -qx 'PREVIOUS_IMAGE_TAG=oldsha' "$work/.env"
printf 'bot\ntoken-123\n' | bash "$script" newsha >/dev/null 2>&1
check "redeploying the same tag keeps the previous tag" grep -qx 'PREVIOUS_IMAGE_TAG=oldsha' "$work/.env"
rm -rf "$work"

setup
printf 'bot\ntoken-123\n' | FAKE_BACKUP_FAIL=1 bash "$script" newsha >/dev/null 2>&1; code=$?
check "backup failure exits non-zero" test "$code" -ne 0
check "backup failure skips migrate and up" bash -c "! grep -q -e 'saiflow-be-migrate alembic' -e 'up -d --remove-orphans' '$FAKE_LOG'"
rm -rf "$work"

setup
grep -v '^DB_MIGRATE_PASSWORD=' "$work/.env" >"$work/.env.new" && mv "$work/.env.new" "$work/.env"
out="$(printf 'bot\ntoken-123\n' | bash "$script" newsha 2>&1)"; code=$?
check "missing DB_MIGRATE_PASSWORD exits non-zero" test "$code" -ne 0
check "missing DB_MIGRATE_PASSWORD is named" grep -q DB_MIGRATE_PASSWORD <<<"$out"
check "missing DB_MIGRATE_PASSWORD changes nothing" test ! -s "$FAKE_LOG"
check "missing DB_MIGRATE_PASSWORD keeps IMAGE_TAG" grep -qx 'IMAGE_TAG=oldsha' "$work/.env"
rm -rf "$work"

# M5: a quoted value in .env reaches psql without the quotes, as compose would read it
for quoted in '"mig-secret-9"' "'mig-secret-9'"; do
  setup
  grep -v '^DB_MIGRATE_PASSWORD=' "$work/.env" >"$work/.env.new" && mv "$work/.env.new" "$work/.env"
  echo "DB_MIGRATE_PASSWORD=$quoted" >>"$work/.env"
  export FAKE_ENV_LOG="$work/roles.env"
  printf 'bot\ntoken-123\n' | bash "$script" newsha >/dev/null 2>&1; code=$?
  check "quoted password $quoted deploys" test "$code" -eq 0
  check "quoted password $quoted reaches psql unquoted" test "$(cat "$work/roles.env")" = "mig-secret-9"
  unset FAKE_ENV_LOG
  rm -rf "$work"
done

# M5: an empty quoted value counts as missing, before anything changes
setup
grep -v '^DB_MIGRATE_PASSWORD=' "$work/.env" >"$work/.env.new" && mv "$work/.env.new" "$work/.env"
echo 'DB_MIGRATE_PASSWORD=""' >>"$work/.env"
printf 'bot\ntoken-123\n' | bash "$script" newsha >/dev/null 2>&1; code=$?
check "empty quoted password exits non-zero" test "$code" -ne 0
check "empty quoted password changes nothing" test ! -s "$FAKE_LOG"
rm -rf "$work"

setup
printf 'bot\ntoken-123\n' | FAKE_ROLES_FAIL=1 bash "$script" newsha >/dev/null 2>&1; code=$?
check "role setup failure exits non-zero" test "$code" -ne 0
check "role setup failure skips migrate and up" bash -c "! grep -q -e 'saiflow-be-migrate alembic' -e 'up -d --remove-orphans' '$FAKE_LOG'"
rm -rf "$work"

setup
printf 'bot\ntoken-123\n' | FAKE_MIGRATE_FAIL=1 bash "$script" newsha >/dev/null 2>&1; code=$?
check "migration failure exits non-zero" test "$code" -ne 0
check "migration failure skips final up" bash -c "! grep -q 'up -d --remove-orphans' '$FAKE_LOG'"
check "migration failure still logs out" grep -q 'logout ghcr.io' "$FAKE_LOG"
rm -rf "$work"

setup
bash "$script" >/dev/null 2>&1; code=$?
check "missing image tag exits non-zero" test "$code" -ne 0
check "missing image tag does nothing" test ! -s "$FAKE_LOG"
rm -rf "$work"

# db-intranet-access: DB_BIND_IP publishes PostgreSQL on the intranet IP only (AC-FR-PLAT-005-09)
setup
echo 'DB_BIND_IP=172.16.1.151' >>"$work/.env"
printf 'bot
token-123
' | FAKE_DB_PORT='172.16.1.151:5432' bash "$script" newsha >/dev/null 2>&1; code=$?
check "intranet deploy exits 0" test "$code" -eq 0
check "intranet deploy pulls with the override" grep -q 'compose.db-intranet.yaml.* pull' "$FAKE_LOG"
check "intranet deploy starts with the override" grep -q 'compose.db-intranet.yaml.* up -d --remove-orphans' "$FAKE_LOG"
# plain `docker compose` in /opt/saiflow (README commands) must load the same files
check "intranet deploy records COMPOSE_FILE" grep -qx 'COMPOSE_FILE=compose.yaml:compose.db-intranet.yaml' "$work/.env"
printf 'bot
token-123
' | FAKE_DB_PORT='172.16.1.151:5432' bash "$script" newsha >/dev/null 2>&1
check "COMPOSE_FILE written once on redeploy" test "$(grep -c '^COMPOSE_FILE=' "$work/.env")" -eq 1
rm -rf "$work"

setup
echo 'DB_BIND_IP=172.16.1.151' >>"$work/.env"
out="$(printf 'bot
token-123
' | FAKE_DB_PORT='0.0.0.0:5432' bash "$script" newsha 2>&1)"; code=$?
check "published elsewhere fails the deploy" test "$code" -ne 0
check "published elsewhere is reported" grep -qF '0.0.0.0:5432' <<<"$out"
check "published elsewhere still logs out" grep -q 'logout ghcr.io' "$FAKE_LOG"
rm -rf "$work"

setup
printf 'bot
token-123
' | FAKE_DB_PORT='127.0.0.1:5432' bash "$script" newsha >/dev/null 2>&1; code=$?
check "published without DB_BIND_IP fails the deploy" test "$code" -ne 0
rm -rf "$work"

setup
echo 'DB_BIND_IP=0.0.0.0' >>"$work/.env"
out="$(printf 'bot
token-123
' | bash "$script" newsha 2>&1)"; code=$?
check "public DB_BIND_IP exits non-zero" test "$code" -ne 0
check "public DB_BIND_IP is named" grep -q DB_BIND_IP <<<"$out"
check "public DB_BIND_IP changes nothing" test ! -s "$FAKE_LOG"
check "public DB_BIND_IP keeps IMAGE_TAG" grep -qx 'IMAGE_TAG=oldsha' "$work/.env"
rm -rf "$work"

setup
echo 'COMPOSE_FILE=compose.yaml:compose.db-intranet.yaml' >>"$work/.env"
printf 'bot
token-123
' | bash "$script" newsha >/dev/null 2>&1; code=$?
check "unconfigured deploy exits 0" test "$code" -eq 0
check "unconfigured deploy drops a stale COMPOSE_FILE" bash -c "! grep -q '^COMPOSE_FILE=' '$work/.env'"
rm -rf "$work"
setup
mkdir -p "$MONITOR_DIR"
printf 'services: {}\n' >"$MONITOR_DIR/business-telemetry.yaml"
cp "$here/../monitoring/Dockerfile.autoinstrument" "$here/../monitoring/requirements-autoinstrument.txt" "$work/"
printf 'bot\ntoken-123\n' | bash "$script" newsha-test >/dev/null 2>&1; code=$?
check "instrumented TEST deploy exits 0" test "$code" -eq 0
check "instrumented image rebuilt from the selected release" grep -q 'build.*BUSINESS_IMAGE=ghcr.io/aibaba-go/saiflow-be-api:newsha-test.*saiflow-be-auto:newsha-test' "$FAKE_LOG"
check "instrumented TEST uses the telemetry override" grep -q 'business-telemetry.yaml.*up -d --remove-orphans' "$FAKE_LOG"
check "instrumented TEST persists the new image" grep -qx 'OTEL_BUSINESS_IMAGE=saiflow-be-auto:newsha-test' "$work/.env"
check "instrumented TEST persists the telemetry override" grep -q '^COMPOSE_FILE=.*business-telemetry.yaml' "$work/.env"
p=$(order_of 'compose.* pull'); b=$(order_of 'docker build'); u=$(order_of 'up -d --remove-orphans')
check "instrumented image built after pull and before restart" test -n "$b" -a "$p" -lt "$b" -a "$b" -lt "$u"
rm -rf "$work"

setup
mkdir -p "$MONITOR_DIR"
printf 'services: {}\n' >"$MONITOR_DIR/business-telemetry.yaml"
cp "$here/../monitoring/Dockerfile.autoinstrument" "$here/../monitoring/requirements-autoinstrument.txt" "$work/"
printf 'bot\ntoken-123\n' | bash "$script" newsha-production >/dev/null 2>&1; code=$?
check "production keeps standard deploy behavior" test "$code" -eq 0
check "production never activates the TEST telemetry override" bash -c "! grep -q -e 'docker build' -e 'business-telemetry.yaml' '$FAKE_LOG'"
rm -rf "$work"
finish
