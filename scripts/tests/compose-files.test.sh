#!/usr/bin/env bash
# Tests for scripts/deploy/compose-files.sh: which Compose files a server loads, and the
# check that PostgreSQL is published only where .env says (FR-PLAT-005, AC-005-06/07).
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

rm -rf "$work"
finish
