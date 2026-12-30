#!/usr/bin/env bash
# Tests for scripts/deploy/compose-files.sh: which Compose files a server loads, and the
# check that PostgreSQL is published only where .env says (FR-PLAT-005, AC-005-06/09).
# The bash -c bodies below are single-quoted on purpose: "$1" expands inside them.
# shellcheck disable=SC2016
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/tests/lib.sh
source "$here/lib.sh"
lib="$here/../deploy/compose-files.sh"

work="$(mktemp -d)"
export DEPLOY_DIR="$work" FAKE_LOG="$work/calls.log" PATH="$here/fakes:$PATH"
: >"$FAKE_LOG"

# args_for <.env content>: prints the compose arguments, or fails like compose_args
args_for() {
  printf '%s\n' "$1" >"$work/.env"
  # shellcheck disable=SC1090
  (source "$lib" && compose_args && printf '%s\n' "${COMPOSE_ARGS[*]}")
}

out="$(args_for 'POSTGRES_USER=u')"; code=$?
check "no DB_BIND_IP: succeeds" test "$code" -eq 0
check "no DB_BIND_IP: only compose.yaml" bash -c '[[ "$1" == *"compose.yaml"* && "$1" != *"compose.db-intranet.yaml"* ]]' _ "$out"
check "no DB_BIND_IP: project directory set" grep -qF -- "--project-directory $work" <<<"$out"

out="$(args_for 'DB_BIND_IP=172.16.1.151')"; code=$?
check "intranet DB_BIND_IP: succeeds" test "$code" -eq 0
check "intranet DB_BIND_IP: loads the override" grep -qF -- "-f $work/compose.db-intranet.yaml" <<<"$out"

out="$(args_for 'DB_BIND_IP="172.16.1.151"')"; code=$?
check "quoted DB_BIND_IP is read unquoted" grep -qF -- "-f $work/compose.db-intranet.yaml" <<<"$out"

for bad in 0.0.0.0 38.60.156.234 '::' 172.32.0.1 '172.16.1.151 ' 127.0.0.1 172.16.1 172.16.1.256 '10.0.0.1:5432'; do
  out="$(args_for "DB_BIND_IP=$bad" 2>&1)"; code=$?
  check "DB_BIND_IP='$bad' is refused" test "$code" -ne 0
  check "DB_BIND_IP='$bad' refusal names the variable" grep -q DB_BIND_IP <<<"$out"
done
for good in 10.1.2.3 172.31.255.254 192.168.0.10; do
  args_for "DB_BIND_IP=$good" >/dev/null 2>&1; code=$?
  check "DB_BIND_IP=$good is accepted" test "$code" -eq 0
done

# check_db_published <.env content> <fake `docker port` output>
published() {
  printf '%s\n' "$1" >"$work/.env"
  # shellcheck disable=SC1090
  (export FAKE_DB_PORT="$2"; source "$lib" && compose_args && check_db_published)
}
published 'DB_BIND_IP=172.16.1.151' '172.16.1.151:5432' >/dev/null 2>&1
check "published on the intranet IP: passes" test $? -eq 0
out="$(published 'DB_BIND_IP=172.16.1.151' "$(printf '172.16.1.151:5432\n0.0.0.0:5432')" 2>&1)"; code=$?
check "also published on 0.0.0.0: fails" test "$code" -ne 0
check "failure shows the actual address" grep -qF '0.0.0.0:5432' <<<"$out"
published 'DB_BIND_IP=172.16.1.151' '' >/dev/null 2>&1
check "configured but not published: fails" test $? -ne 0
published 'POSTGRES_USER=u' '' >/dev/null 2>&1
check "not configured and not published: passes" test $? -eq 0
published 'POSTGRES_USER=u' '127.0.0.1:5432' >/dev/null 2>&1
check "not configured but published: fails" test $? -ne 0

# compose_file_value: the same files as COMPOSE_FILE (relative, ':'-separated)
cf_for() {
  printf '%s
' "$1" >"$work/.env"
  # shellcheck disable=SC1090
  (source "$lib" && compose_args && compose_file_value)
}
check "COMPOSE_FILE with nothing configured" test "$(cf_for 'POSTGRES_USER=u')" = "compose.yaml"
check "COMPOSE_FILE with both overrides" test "$(cf_for "$(printf 'DB_BIND_IP=172.16.1.151
ARCHERY_HOST=h
ARCHERY_UPSTREAM=172.16.1.185:9123')")" = "compose.yaml:compose.db-intranet.yaml:compose.archery.yaml"

# Archery entry on Caddy: both variables or neither; upstream is intranet IPv4:port
out="$(args_for 'POSTGRES_USER=u')"
check "no Archery variables: no Archery override" bash -c '[[ "$1" != *"compose.archery.yaml"* ]]' _ "$out"
out="$(args_for "$(printf 'ARCHERY_HOST=dev-archery.aibaba.asia\nARCHERY_UPSTREAM=172.16.1.185:9123')")"; code=$?
check "Archery configured: succeeds" test "$code" -eq 0
check "Archery configured: loads the override" grep -qF -- "-f $work/compose.archery.yaml" <<<"$out"
for bad in 'ARCHERY_HOST=dev-archery.aibaba.asia' 'ARCHERY_UPSTREAM=172.16.1.185:9123' \
  "$(printf 'ARCHERY_HOST=dev-archery.aibaba.asia\nARCHERY_UPSTREAM=38.60.254.45:9123')" \
  "$(printf 'ARCHERY_HOST=dev-archery.aibaba.asia\nARCHERY_UPSTREAM=172.16.1.185')" \
  "$(printf 'ARCHERY_HOST=dev-archery.aibaba.asia\nARCHERY_UPSTREAM=172.16.1.185:0')" \
  "$(printf 'ARCHERY_HOST=dev-archery.aibaba.asia\nARCHERY_UPSTREAM=172.16.1.185:65536')"; do
  out="$(args_for "$bad" 2>&1)"; code=$?
  check "Archery '${bad//$'\n'/ }' is refused" test "$code" -ne 0
  check "Archery '${bad//$'\n'/ }' refusal names ARCHERY_" grep -q ARCHERY_ <<<"$out"
done

# Monitor entry on Caddy (monitor-entry): same rules as Archery, independent of it
out="$(args_for 'POSTGRES_USER=u')"
check "no Monitor variables: no Monitor override" bash -c '[[ "$1" != *"compose.monitor.yaml"* ]]' _ "$out"
out="$(args_for "$(printf 'MONITOR_HOST=dev-monitor.aibaba.asia\nMONITOR_UPSTREAM=172.16.1.185:18080')")"; code=$?
check "Monitor configured: succeeds" test "$code" -eq 0
check "Monitor configured: loads the override" grep -qF -- "-f $work/compose.monitor.yaml" <<<"$out"
check "Monitor configured: no Archery override" bash -c '[[ "$1" != *"compose.archery.yaml"* ]]' _ "$out"
out="$(args_for "$(printf 'MONITOR_HOST="dev-monitor.aibaba.asia"\nMONITOR_UPSTREAM="172.16.1.185:18080"')")"; code=$?
check "quoted Monitor variables are read unquoted" grep -qF -- "-f $work/compose.monitor.yaml" <<<"$out"
for bad in 'MONITOR_HOST=dev-monitor.aibaba.asia' 'MONITOR_UPSTREAM=172.16.1.185:18080' \
  "$(printf 'MONITOR_HOST=dev-monitor.aibaba.asia\nMONITOR_UPSTREAM=38.60.254.45:18080')" \
  "$(printf 'MONITOR_HOST=dev-monitor.aibaba.asia\nMONITOR_UPSTREAM=172.16.1.185')" \
  "$(printf 'MONITOR_HOST=dev-monitor.aibaba.asia\nMONITOR_UPSTREAM=172.16.1.185:0')" \
  "$(printf 'MONITOR_HOST=dev-monitor.aibaba.asia\nMONITOR_UPSTREAM=172.16.1.185:65536')" \
  "$(printf 'MONITOR_HOST=dev-monitor.aibaba.asia\nMONITOR_UPSTREAM=http://172.16.1.185:18080')"; do
  out="$(args_for "$bad" 2>&1)"; code=$?
  check "Monitor '${bad//$'\n'/ }' is refused" test "$code" -ne 0
  check "Monitor '${bad//$'\n'/ }' refusal names MONITOR_" grep -q MONITOR_ <<<"$out"
done
# MRP entry on Caddy (mrp-entry): same rules; the host variable holds two names
two_hosts='MRP_HOST="dev-mrp-app.aibaba.asia, dev-mrp-admin.aibaba.asia"'
out="$(args_for 'POSTGRES_USER=u')"
check "no MRP variables: no MRP override" bash -c '[[ "$1" != *"compose.mrp.yaml"* ]]' _ "$out"
out="$(args_for "$(printf '%s\nMRP_UPSTREAM=172.16.1.151:18090' "$two_hosts")")"; code=$?
check "MRP configured: succeeds" test "$code" -eq 0
check "MRP configured: loads the override" grep -qF -- "-f $work/compose.mrp.yaml" <<<"$out"
for bad in "$two_hosts" 'MRP_UPSTREAM=172.16.1.151:18090' \
  "$(printf '%s\nMRP_UPSTREAM=38.60.156.234:18090' "$two_hosts")"; do
  out="$(args_for "$bad" 2>&1)"; code=$?
  check "MRP '${bad//$'\n'/ }' is refused" test "$code" -ne 0
  check "MRP '${bad//$'\n'/ }' refusal names MRP_" grep -q MRP_ <<<"$out"
done
check "COMPOSE_FILE with every override" test "$(cf_for "$(printf 'DB_BIND_IP=172.16.1.151
ARCHERY_HOST=h
ARCHERY_UPSTREAM=172.16.1.185:9123
MONITOR_HOST=m
MONITOR_UPSTREAM=172.16.1.185:18080
MRP_HOST=p
MRP_UPSTREAM=172.16.1.151:18090')")" = "compose.yaml:compose.db-intranet.yaml:compose.archery.yaml:compose.monitor.yaml:compose.mrp.yaml"

rm -rf "$work"
finish
